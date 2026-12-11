import secrets
import sqlite3
import time
from contextlib import contextmanager, closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from engine import FEATURES, METHODS, run
from monitor.analysis import Filters, dashboard_summary, decorate, select
from monitor.security import (DETAIL_ROLES, LOCK_SECONDS, MAX_ATTEMPTS, ROLES, SESSION_SECONDS,
                              check_password, identifier, new_password, session_digest)

MODEL_DAY_ONE = date(2026, 1, 1)
MAX_SEED = 100_000
PREDICTIONS = [column for method in METHODS for column in (method, f'{method}_score')]
EVENT_COLUMNS = ['user', 'day', 'observed_at', *FEATURES, 'scenario', 'label', *PREDICTIONS]


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def seed_value(seed):
    if type(seed) is not int or not 0 <= seed <= MAX_SEED:
        raise ValueError(f'Seed должен быть целым числом от 0 до {MAX_SEED}.')
    return seed


class Store:
    def __init__(self, path):
        self.path = Path(path).resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.executescript(Path(__file__).with_name('schema.sql').read_text(encoding='utf-8'))

    @contextmanager
    def connect(self, *, write=False):
        with closing(sqlite3.connect(self.path, timeout=15)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA foreign_keys=ON')
            if write:
                db.execute('BEGIN IMMEDIATE')
            yield db

    @staticmethod
    def log(db, actor, action, detail=''):
        db.execute('INSERT INTO audit (occurred_at, actor, action, detail) VALUES (?, ?, ?, ?)',
                   (utc_now(), actor, action, detail))

    @staticmethod
    def active_account(db, token):
        if not token:
            return None
        return db.execute('''SELECT a.id, a.username, a.role FROM sessions AS s
                             JOIN accounts AS a ON a.id=s.account_id
                             WHERE s.digest=? AND s.expires>? AND a.enabled=1''',
                          (session_digest(token), int(time.time()))).fetchone()

    def require(self, db, token, roles=tuple(ROLES)):
        user = self.active_account(db, token)
        if user is None or user['role'] not in roles:
            raise PermissionError('Недостаточно прав или срок действия сессии истёк.')
        return user

    def current_account(self, token):
        with self.connect() as db:
            user = self.active_account(db, token)
            return dict(user) if user else None

    def needs_setup(self):
        with self.connect() as db:
            return db.execute('SELECT COUNT(*) FROM accounts').fetchone()[0] == 0

    @staticmethod
    def _insert_account(db, username, role, salt, digest):
        if db.execute('SELECT 1 FROM accounts WHERE username=?', (username,)).fetchone():
            raise ValueError('Учётная запись с таким именем уже существует.')
        db.execute('INSERT INTO accounts (username,role,salt,digest) VALUES (?,?,?,?)',
                   (username, role, salt, digest))

    def bootstrap(self, username, password):
        username = identifier(username)
        salt, digest = new_password(password)
        with self.connect(write=True) as db:
            if db.execute('SELECT 1 FROM accounts LIMIT 1').fetchone():
                raise ValueError('Администратор уже создан. Войдите в систему.')
            self._insert_account(db, username, 'admin', salt, digest)
            self.log(db, username, 'Создание администратора', 'Первичная настройка')

    def register(self, username, password):
        username = identifier(username)
        salt, digest = new_password(password)
        with self.connect(write=True) as db:
            if not db.execute("SELECT 1 FROM accounts WHERE role='admin' AND enabled=1 LIMIT 1").fetchone():
                raise ValueError('Сначала завершите первичную настройку.')
            self._insert_account(db, username, 'viewer', salt, digest)
            self.log(db, username, 'Самостоятельная регистрация', ROLES['viewer'])

    def sign_in(self, username, password):
        username = identifier(username)
        with self.connect() as db:
            account = db.execute('SELECT * FROM accounts WHERE username=?', (username,)).fetchone()
        now = int(time.time())
        if account is not None and account['locked_until'] > now:
            return None
        salt = account['salt'] if account else bytes(16)
        digest = account['digest'] if account else bytes(32)
        matches = check_password(password, salt, digest)
        if account is None:
            return None
        with self.connect(write=True) as db:
            current = db.execute('SELECT * FROM accounts WHERE id=?', (account['id'],)).fetchone()
            if not current['enabled'] or current['digest'] != digest or current['locked_until'] > now:
                return None
            if not matches:
                count = current['failures'] + 1
                locked = count >= MAX_ATTEMPTS
                db.execute('UPDATE accounts SET failures=?, locked_until=? WHERE id=?',
                           (0 if locked else count, now + LOCK_SECONDS if locked else 0, current['id']))
                self.log(db, current['username'], 'Неудачный вход')
                return None
            token = secrets.token_urlsafe(32)
            db.execute('DELETE FROM sessions WHERE expires<=?', (now,))
            db.execute('INSERT INTO sessions VALUES (?,?,?)', (session_digest(token), current['id'], now + SESSION_SECONDS))
            db.execute('UPDATE accounts SET failures=0, locked_until=0 WHERE id=?', (current['id'],))
            self.log(db, current['username'], 'Вход', ROLES[current['role']])
            return token

    def sign_out(self, token):
        with self.connect(write=True) as db:
            account = self.active_account(db, token)
            if account:
                db.execute('DELETE FROM sessions WHERE digest=?', (session_digest(token),))
                self.log(db, account['username'], 'Выход')

    def list_accounts(self, token):
        with self.connect() as db:
            self.require(db, token, ('admin',))
            return [dict(row) for row in db.execute('SELECT id,username,role,enabled FROM accounts ORDER BY username')]

    def create_account(self, token, username, password, role):
        username = identifier(username)
        if role not in ROLES:
            raise ValueError('Выберите существующую роль.')
        with self.connect() as db:
            self.require(db, token, ('admin',))
        salt, digest = new_password(password)
        with self.connect(write=True) as db:
            actor = self.require(db, token, ('admin',))
            self._insert_account(db, username, role, salt, digest)
            self.log(db, actor['username'], 'Создание учётной записи', f'{username} · {ROLES[role]}')

    def update_account(self, token, account_id, role, enabled, password=''):
        if role not in ROLES:
            raise ValueError('Выберите существующую роль.')
        with self.connect() as db:
            self.require(db, token, ('admin',))
        replacement = new_password(password) if password else None
        with self.connect(write=True) as db:
            actor = self.require(db, token, ('admin',))
            target = db.execute('SELECT * FROM accounts WHERE id=?', (account_id,)).fetchone()
            if target is None:
                raise ValueError('Учётная запись не найдена.')
            if actor['id'] == account_id and (role != 'admin' or not enabled):
                raise ValueError('Собственная учётная запись администратора должна оставаться активной.')
            changes = []
            if target['role'] != role:
                changes.append(f"роль {ROLES[target['role']]} → {ROLES[role]}")
            if target['enabled'] != enabled:
                changes.append('доступ включён' if enabled else 'доступ отключён')
            if replacement:
                changes.append('пароль обновлён')
            if changes:
                salt, digest = replacement if replacement else (target['salt'], target['digest'])
                db.execute('UPDATE accounts SET role=?, enabled=?, salt=?, digest=?, failures=0, locked_until=0 WHERE id=?',
                           (role, int(enabled), salt, digest, account_id))
                db.execute('DELETE FROM sessions WHERE account_id=?', (account_id,))
                self.log(db, actor['username'], 'Изменение учётной записи', f"{target['username']} · {', '.join(changes)}")
            return bool(changes)

    def settings(self, token):
        with self.connect() as db:
            self.require(db, token)
            result = dict(db.execute('SELECT key,value FROM settings'))
            return int(result['default_seed']), result['default_method']

    def set_defaults(self, token, seed, method):
        seed_value(seed)
        if method not in METHODS:
            raise ValueError('Выберите один из трёх алгоритмов.')
        with self.connect(write=True) as db:
            actor = self.require(db, token, ('admin',))
            db.executemany('UPDATE settings SET value=? WHERE key=?', ((str(seed), 'default_seed'), (method, 'default_method')))
            self.log(db, actor['username'], 'Изменение настроек', f'Seed {seed} · {method}')

    def register_employee(self, token, user):
        user = identifier(user)
        with self.connect(write=True) as db:
            actor = self.require(db, token, ('admin',))
            if db.execute('SELECT 1 FROM employees WHERE user=?', (user,)).fetchone():
                raise ValueError('Сотрудник с таким идентификатором уже существует.')
            db.execute('INSERT INTO employees VALUES (?,?)', (user, utc_now()))
            self.log(db, actor['username'], 'Регистрация сотрудника', user)

    def employees(self, token):
        with self.connect() as db:
            self.require(db, token, DETAIL_ROLES)
            return [row[0] for row in db.execute('SELECT user FROM employees ORDER BY user')]

    def experiments(self, token):
        with self.connect() as db:
            self.require(db, token)
            return [dict(row) for row in db.execute('SELECT * FROM experiments ORDER BY seed')]

    def save_experiment(self, token, seed):
        seed_value(seed)
        with self.connect() as db:
            self.require(db, token, DETAIL_ROLES)
            if db.execute('SELECT 1 FROM experiments WHERE seed=?', (seed,)).fetchone():
                return False
        observations, test, _ = run(seed)
        rows = observations.join(test[PREDICTIONS])
        rows['observed_at'] = [
            (datetime.combine(MODEL_DAY_ONE, datetime.min.time()) + timedelta(days=day-1, seconds=round(hour*3600)))
            .isoformat(sep=' ', timespec='seconds') for day, hour in zip(rows.day, rows.hour, strict=True)
        ]
        values = rows[EVENT_COLUMNS].astype(object).where(rows[EVENT_COLUMNS].notna(), None)
        with self.connect(write=True) as db:
            actor = self.require(db, token, DETAIL_ROLES)
            now = utc_now()
            inserted = db.execute('INSERT OR IGNORE INTO experiments VALUES (?,?,?,?)', (
                seed, MODEL_DAY_ONE.isoformat(), (MODEL_DAY_ONE + timedelta(days=int(rows.day.max())-1)).isoformat(), now,
            ))
            if not inserted.rowcount:
                return False
            db.executemany('INSERT OR IGNORE INTO employees VALUES (?,?)', ((user, now) for user in rows.user.unique()))
            placeholders = ','.join('?' for _ in range(len(EVENT_COLUMNS) + 1))
            db.executemany(f'INSERT INTO observations (seed,{",".join(EVENT_COLUMNS)}) VALUES ({placeholders})',
                           ((seed, *row) for row in values.itertuples(index=False, name=None)))
            self.log(db, actor['username'], 'Сохранение эксперимента', f'Seed {seed} · {len(rows)} наблюдений')
            return True

    def observations(self, token, seed):
        seed_value(seed)
        with self.connect() as db:
            self.require(db, token, DETAIL_ROLES)
            return pd.read_sql_query('SELECT * FROM observations WHERE seed=? ORDER BY day,user', db, params=(seed,))

    def observer_summary(self, token, seed, filters):
        seed_value(seed)
        with self.connect() as db:
            self.require(db, token, ('viewer',))
            experiment = db.execute('SELECT first_day,last_day FROM experiments WHERE seed=?', (seed,)).fetchone()
            if experiment is None or filters.method not in METHODS:
                raise ValueError('Укажите сохранённый эксперимент и поддерживаемый алгоритм.')
            if not experiment['first_day'] <= filters.start.isoformat() <= filters.end.isoformat() <= experiment['last_day']:
                raise ValueError('Период должен находиться в пределах эксперимента.')
            rows = pd.read_sql_query('SELECT * FROM observations WHERE seed=? ORDER BY day,user', db, params=(seed,))
        display = Filters(filters.start, filters.end, filters.method)
        return dashboard_summary(select(decorate(rows), display), display, anonymous=True)

    def export(self, token, action_detail, payload):
        with self.connect(write=True) as db:
            actor = self.require(db, token, DETAIL_ROLES)
            self.log(db, actor['username'], 'Экспорт', action_detail)
        return payload

    def audit(self, token):
        with self.connect() as db:
            self.require(db, token, ('admin',))
            return pd.read_sql_query('SELECT occurred_at,actor,action,detail FROM audit ORDER BY id DESC', db)
