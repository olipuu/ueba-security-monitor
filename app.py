import logging
import os
import sqlite3
from dataclasses import replace
from datetime import date
from pathlib import Path

import streamlit as st

from engine import METHODS
from monitor.analysis import EVENT_TYPES, OUTCOMES, RISK, SCENARIOS, Filters, dashboard_summary, decorate, select
from monitor.security import DETAIL_ROLES, ROLES
from monitor.store import MAX_SEED, Store
from monitor.views import (RISK_HELP, analytics, dashboard, employee_page, event_log, history_page, period_widget,
                           table)

ROOT = Path(__file__).resolve().parent
PAGES = ['Мониторинг', 'Сотрудники', 'Журнал событий', 'История', 'Аналитика', 'Управление', 'Аудит']
LOG = logging.getLogger(__name__)
BRAND = ('<div class="ueba-brand"><div class="ueba-mark" aria-hidden="true">U</div>'
         '<div><strong>UEBA</strong><small>Security Monitor v2.0</small></div></div>')


@st.cache_resource
def storage(path):
    return Store(path)


@st.cache_data(max_entries=20, show_spinner=False)
def snapshot(path, seed, created_at, _store, _token):
    # Saved runs are immutable synthetic samples. Authorization is checked before each use.
    return decorate(_store.observations(_token, seed))


@st.cache_data(max_entries=20, show_spinner=False)
def observer_panel(path, seed, created_at, filters, _store, _token):
    return _store.observer_summary(_token, seed, filters)


def reset_session(token=None):
    st.session_state.clear()
    if token:
        st.session_state['token'] = token


def flash(message):
    st.session_state['notice'] = message
    st.rerun()


def set_auth_view(view):
    st.session_state['auth_view'] = view


def registration(store):
    st.title('Регистрация')
    st.caption('Наблюдателю доступен просмотр панели мониторинга.')
    with st.form('registration', clear_on_submit=True):
        name = st.text_input('Логин', max_chars=40, autocomplete='username')
        password = st.text_input('Пароль', type='password', max_chars=256, autocomplete='new-password',
                                 help='Минимум 12 символов.')
        confirm = st.text_input('Повторите пароль', type='password', max_chars=256, autocomplete='new-password')
        submit = st.form_submit_button('Создать учётную запись', type='primary', width='stretch')
    st.button('Вернуться ко входу', type='tertiary', key='registration_back',
              on_click=set_auth_view, args=('login',))
    if submit:
        if password != confirm:
            st.error('Пароли не совпадают.')
            return
        try:
            store.register(name, password)
        except ValueError as exc:
            st.error(str(exc))
        else:
            st.session_state.pop('auth_view', None)
            st.session_state['registration_notice'] = True
            st.rerun()


def sign_in(store):
    setup = store.needs_setup()
    with st.container(border=True, key='auth_panel'):
        st.html(BRAND)
        if not setup and st.session_state.get('auth_view') == 'register':
            registration(store)
            return
        st.title('Первичная настройка' if setup else 'Вход в систему')
        if st.session_state.pop('registration_notice', False):
            st.success('Учётная запись создана. Войдите с новым логином и паролем.')
        st.caption('Создайте локальную учётную запись администратора.' if setup else
                   'Рабочее пространство анализа синтетических наблюдений.')
        with st.form('credentials', clear_on_submit=True):
            name = st.text_input('Логин', max_chars=40, autocomplete='username')
            password = st.text_input('Пароль', type='password', max_chars=256,
                                     autocomplete='new-password' if setup else 'current-password')
            if setup:
                confirm = st.text_input('Повторите пароль', type='password', max_chars=256, autocomplete='new-password')
            submit = st.form_submit_button('Создать администратора' if setup else 'Войти', type='primary', width='stretch')
        if not setup:
            st.button('Зарегистрироваться', type='tertiary', key='open_registration',
                      on_click=set_auth_view, args=('register',))
        if not submit:
            return
        try:
            if setup:
                if password != confirm:
                    st.error('Пароли не совпадают.')
                    return
                store.bootstrap(name, password)
            token = store.sign_in(name, password)
        except ValueError as exc:
            st.error(str(exc) if setup else 'Не удалось войти. Проверьте данные и повторите попытку позже.')
            return
        if not token:
            st.error('Не удалось войти. Проверьте данные и повторите попытку позже.')
            return
        reset_session(token)
        if setup:
            settings = store.settings(token)
            try:
                with st.spinner('Создаём первый синтетический эксперимент…'):
                    store.save_experiment(token, settings[0])
            except (ValueError, sqlite3.Error):
                LOG.exception('Initial experiment could not be saved')
                st.session_state['setup_error'] = True
        st.rerun()


def experiment_sidebar(store, token, editable):
    default_seed, default_method = store.settings(token)
    runs = {run['seed']: run for run in store.experiments(token)}
    seeds = list(runs)
    pending = st.session_state.pop('select_seed', None)
    if pending in runs:
        st.session_state['saved_seed'] = pending
    elif seeds and 'saved_seed' not in st.session_state:
        st.session_state['saved_seed'] = default_seed if default_seed in runs else seeds[0]
    if not seeds:
        st.caption('Сохранённых экспериментов пока нет.')
    seed = st.selectbox('Сохранённый эксперимент', seeds, key='saved_seed', disabled=not seeds,
                        index=None, format_func=lambda value: f'Seed {value}', placeholder='Нет сохранённых запусков')
    if editable:
        with st.expander('Новый эксперимент', expanded=not seeds):
            with st.form('new_experiment'):
                new_seed = st.number_input('Seed', min_value=0, max_value=MAX_SEED, value=default_seed, step=1)
                submit = st.form_submit_button('Рассчитать и сохранить', width='stretch')
            if submit:
                try:
                    with st.spinner('Выполняется генерация и анализ…'):
                        saved = store.save_experiment(token, new_seed)
                except ValueError as exc:
                    st.error(str(exc))
                else:
                    st.session_state['select_seed'] = new_seed
                    flash(f'Эксперимент seed {new_seed} сохранён.' if saved else f'Открыт ранее сохранённый seed {new_seed}.')
    method = st.selectbox('Алгоритм', METHODS, index=METHODS.index(default_method), key='display_method')
    return runs.get(seed), method


def data_filters(run, method, details):
    first, last = date.fromisoformat(run['first_day']), date.fromisoformat(run['last_day'])
    dates = period_widget('Период наблюдения', first, last, (first, last), f"period_{run['seed']}")
    employee, event_type, scenario, risk, outcome = '', None, None, None, None
    if details:
        with st.expander('Поиск и фильтры'):
            employee = st.text_input('Идентификатор сотрудника', max_chars=40, placeholder='User_017')
            event_type = st.selectbox('Тип активности', [None, *EVENT_TYPES],
                                      format_func=lambda x: EVENT_TYPES.get(x, 'Все типы'))
            scenario = st.selectbox('Тип в разметке', [None, *SCENARIOS],
                                    format_func=lambda x: SCENARIOS.get(x, 'Все сценарии'))
            risk = st.selectbox('Уровень риска', [None, 2, 1, 0, -1],
                                format_func=lambda x: RISK.get(x, 'Все уровни'), help=RISK_HELP)
            outcome = st.selectbox('Результат анализа', [None, *OUTCOMES],
                                   format_func=lambda x: OUTCOMES.get(x, 'Все результаты'))
    if dates is None:
        return None, (first, last)
    return Filters(*dates, method, employee, event_type, scenario, risk, outcome), (first, last)


def admin(store, token, account):
    people, staff, settings = st.tabs(['Учётные записи', 'Справочник сотрудников', 'Настройки'])
    with people:
        accounts = store.list_accounts(token)
        table([{'Логин': row['username'], 'Роль': ROLES[row['role']],
                'Доступ': 'Активен' if row['enabled'] else 'Отключён'} for row in accounts])
        left, right = st.columns(2, gap='medium')
        with left, st.form('create_account', clear_on_submit=True):
            st.subheader('Новая учётная запись')
            name = st.text_input('Новый логин', max_chars=40)
            role = st.selectbox('Роль новой записи', ['analyst', 'viewer', 'admin'], format_func=ROLES.__getitem__)
            password = st.text_input('Пароль новой записи', type='password', max_chars=256, autocomplete='new-password')
            if st.form_submit_button('Создать учётную запись', width='stretch'):
                try:
                    store.create_account(token, name, password, role)
                except ValueError as exc:
                    st.error(str(exc))
                else:
                    flash('Учётная запись создана.')
        with right, st.container(border=True):
            st.subheader('Изменение доступа')
            lookup = {row['id']: row for row in accounts}
            target_id = st.selectbox('Учётная запись', list(lookup), format_func=lambda i: lookup[i]['username'])
            target = lookup[target_id]
            own = account['id'] == target['id']
            with st.form(f'edit_account_{target_id}', clear_on_submit=True, border=False):
                role = st.selectbox('Роль записи', list(ROLES), index=list(ROLES).index(target['role']),
                                    format_func=ROLES.__getitem__, disabled=own)
                enabled = st.checkbox('Доступ разрешён', value=bool(target['enabled']), disabled=own)
                password = st.text_input('Новый пароль (необязательно)', type='password', max_chars=256, autocomplete='new-password')
                if st.form_submit_button('Сохранить изменения', width='stretch'):
                    try:
                        changed = store.update_account(token, target_id, role, enabled, password)
                    except ValueError as exc:
                        st.error(str(exc))
                    else:
                        if changed and own:
                            reset_session()
                        flash('Учётная запись обновлена.' if changed else 'Значения уже сохранены.')
    with staff:
        st.caption('При регистрации создаётся запись в справочнике. Наблюдения появляются только при формировании данных системой.')
        with st.form('register_employee', clear_on_submit=True):
            name = st.text_input('Идентификатор нового сотрудника', max_chars=40)
            if st.form_submit_button('Зарегистрировать сотрудника'):
                try:
                    store.register_employee(token, name)
                except ValueError as exc:
                    st.error(str(exc))
                else:
                    flash('Сотрудник добавлен в справочник.')
        table([{'Сотрудник': user} for user in store.employees(token)], height=250)
    with settings:
        old_seed, old_method = store.settings(token)
        st.caption('Значения используются при открытии новой сессии. Сохранённые эксперименты остаются в истории.')
        with st.form('settings'):
            seed = st.number_input('Seed по умолчанию', min_value=0, max_value=MAX_SEED, value=old_seed, step=1)
            method = st.selectbox('Алгоритм по умолчанию', METHODS, index=METHODS.index(old_method))
            if st.form_submit_button('Сохранить настройки', type='primary'):
                store.set_defaults(token, seed, method)
                flash('Настройки сохранены.')


def audit_page(store, token):
    audit = store.audit(token)
    left, right = st.columns(2)
    with left:
        text = st.text_input('Поиск по пользователю или описанию', max_chars=80).strip()
    with right:
        kinds = sorted(audit.action.unique())
        action = st.selectbox('Действие', [None, *kinds], format_func=lambda x: x or 'Все действия')
    if text:
        audit = audit.loc[audit.actor.str.contains(text, case=False, regex=False) |
                          audit.detail.str.contains(text, case=False, regex=False)]
    if action:
        audit = audit.loc[audit.action.eq(action)]
    st.caption(f'Записей — {len(audit)} · время UTC')
    table(audit.rename(columns={'occurred_at': 'Дата и время (UTC)', 'actor': 'Пользователь',
                                'action': 'Действие', 'detail': 'Описание'}), height=510)


def workspace(store, token, account):
    role = account['role']
    editable = role in DETAIL_ROLES
    pages = PAGES if role == 'admin' else PAGES[:5] if editable else PAGES[:1]
    with st.sidebar:
        st.html(BRAND)
        page = st.radio('Навигация', pages, key='workspace_page')
        st.divider()
        if page in PAGES[:5]:
            run, method = experiment_sidebar(store, token, editable)
            filters, bounds = data_filters(run, method, editable) if run else (None, None)
            st.divider()
        st.caption(f"{account['username']} · {ROLES[role]}")
        if st.button('Выйти', width='stretch'):
            store.sign_out(token)
            reset_session()
            st.rerun()
    st.title(page)
    if notice := st.session_state.pop('notice', None):
        st.success(notice)
    if page == 'Управление':
        admin(store, token, account)
        return
    if page == 'Аудит':
        audit_page(store, token)
        return
    if not run:
        if st.session_state.pop('setup_error', False):
            st.warning('Первый эксперимент не удалось сохранить. Повторите расчёт в боковой панели.')
        st.info('Выберите или рассчитайте эксперимент в боковой панели.' if editable else
                'Сохранённый эксперимент появится после расчёта аналитиком или администратором.')
        return
    if filters is None:
        st.info('Выберите начало и конец периода в боковой панели.')
        return
    st.html(f'<div class="ueba-strip"><b>Синтетические данные</b><span>Seed {run["seed"]}</span>'
            f'<span>{filters.start:%d.%m.%Y} — {filters.end:%d.%m.%Y}</span><span>{method}</span></div>')
    if not editable:
        dashboard(observer_panel(str(store.path), run['seed'], run['created_at'], filters, store, token), filters)
        return
    full = snapshot(str(store.path), run['seed'], run['created_at'], store, token)
    selected = select(full, filters)
    if page == 'Мониторинг':
        dashboard(dashboard_summary(selected, filters), filters)
    elif page == 'Сотрудники':
        employee_page(full, selected, filters, store.employees(token))
    elif page == 'Журнал событий':
        event_log(store, token, selected, filters, run['seed'])
    elif page == 'История':
        history_page(select(full, replace(filters, start=bounds[0], end=bounds[1])), filters, bounds, run['seed'])
    elif page == 'Аналитика':
        analytics(store, token, full, selected, filters, run['seed'])


def main():
    st.set_page_config(page_title='UEBA Security Monitor v2.0', layout='wide', initial_sidebar_state='auto')
    st.html((ROOT / 'monitor' / 'theme.css').read_text(encoding='utf-8'))
    try:
        store = storage(os.environ.get('UEBA_MONITOR_DB', str(ROOT / 'data' / 'monitor.sqlite')))
        token = st.session_state.get('token')
        account = store.current_account(token)
        if account:
            workspace(store, token, account)
        else:
            if token:
                reset_session()
            sign_in(store)
    except PermissionError as exc:
        reset_session()
        st.error(str(exc))
        st.button('Вернуться ко входу')
    except (OSError, sqlite3.Error):
        LOG.exception('Monitor storage error')
        st.error('Не удалось обратиться к базе мониторинга. Проверьте доступность локальной папки данных и повторите запуск.')


if __name__ == '__main__':
    main()
