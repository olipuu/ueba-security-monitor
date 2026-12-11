import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from engine import METHODS, run
from monitor.analysis import Filters, between, daily, decorate, employee_table, event_table, overview, quality, select
from monitor.security import MAX_ATTEMPTS
from monitor.store import Store

TEST_PASSWORD = 'password used only in tests'


class MonitorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.path = Path(cls.temp.name) / 'dashboard.sqlite'
        cls.store = Store(cls.path)
        cls.store.bootstrap('tester', TEST_PASSWORD)
        cls.admin = cls.store.sign_in('tester', TEST_PASSWORD)
        cls.store.create_account(cls.admin, 'analyst_account', TEST_PASSWORD, 'analyst')
        cls.store.create_account(cls.admin, 'observer_account', TEST_PASSWORD, 'viewer')
        cls.analyst = cls.store.sign_in('analyst_account', TEST_PASSWORD)
        cls.observer = cls.store.sign_in('observer_account', TEST_PASSWORD)
        cls.store.save_experiment(cls.admin, 42)
        cls.events = decorate(cls.store.observations(cls.admin, 42))

    def test_seed_persistence_without_duplicates(self):
        reopened = Store(self.path)
        self.assertFalse(reopened.save_experiment(self.admin, 42))
        current = decorate(reopened.observations(self.admin, 42))
        pd.testing.assert_frame_equal(current, self.events)
        self.assertEqual(len(current), 3000)
        self.assertFalse(current.duplicated(['seed', 'user', 'day']).any())
        self.assertTrue(current.loc[current.day.le(20), METHODS].isna().all().all())

    def test_two_concurrent_saves_create_one_run(self):
        with ThreadPoolExecutor(max_workers=2) as jobs:
            result = list(jobs.map(lambda token: self.store.save_experiment(token, 43), (self.admin, self.analyst)))
        self.assertEqual(sorted(result), [False, True])
        self.assertEqual(len(self.store.observations(self.admin, 43)), 3000)

    def test_three_methods_match_original_experiment(self):
        before, predictions, metrics = run(42)
        self.assertEqual(self.events.label.sum(), before.label.sum())
        actual = self.events.set_index(['user', 'day']).sort_index()
        expected = predictions.set_index(['user', 'day']).sort_index()
        for method in METHODS:
            pd.testing.assert_series_equal(actual.loc[expected.index, method].astype(int), expected[method])
            field = f'{method}_score'
            pd.testing.assert_series_equal(actual.loc[expected.index, field], expected[field])
        pd.testing.assert_frame_equal(quality(self.events)[metrics.columns], metrics)

    def test_filters_and_calendar_counts(self):
        candidate = self.events.loc[self.events.scenario.eq('new_device') & self.events.LOF.eq(1) & self.events.risk.eq(1)].iloc[0]
        filters = Filters(date(2026, 1, 21), date(2026, 1, 30), 'LOF', employee=candidate.user.upper(),
                          event_type='new_device', scenario='new_device', risk=1, outcome='alert')
        rows = select(self.events, filters)
        self.assertGreater(len(rows), 0)
        self.assertEqual(set(rows.risk), {1})
        self.assertEqual(set(rows.LOF), {1})
        self.assertEqual(set(rows.new_device), {1})
        self.assertEqual(set(rows.scenario), {'new_device'})
        self.assertEqual(set(rows.user), {candidate.user})
        self.assertEqual(daily(rows, 'LOF', filters.start, filters.end).alerts.sum(), len(rows))
        self.assertEqual(overview(self.events, 'DBSCAN')['alerts'], 84)
        training = between(self.events, date(2026, 1, 1), date(2026, 1, 20))
        self.assertEqual(overview(training, 'LOF')['tested'], 0)
        self.assertEqual(set(training.risk), {-1})

    def test_employee_registration_and_profile(self):
        self.store.register_employee(self.admin, 'Operator_new')
        report = employee_table(self.events, 'DBSCAN', self.store.employees(self.analyst)).set_index('user')
        self.assertEqual(report.loc['Operator_new', 'count'], 0)
        self.assertEqual(report.loc['Operator_new', 'risk'], -1)
        self.assertEqual(report.loc['User_017', 'count'], 30)
        self.assertEqual(report.loc['User_017', 'risk'], self.events.loc[self.events.user.eq('User_017'), 'risk'].max())

    def test_roles_and_access_constraints(self):
        for action in (lambda: self.store.observations(self.observer, 42),
                       lambda: self.store.employees(self.observer),
                       lambda: self.store.save_experiment(self.observer, 44),
                       lambda: self.store.export(self.observer, 'CSV', b'blocked'),
                       lambda: self.store.audit(self.analyst),
                       lambda: self.store.create_account(self.analyst, 'new_user', TEST_PASSWORD, 'admin'),
                       lambda: self.store.set_defaults(self.analyst, 5, 'LOF'),
                       lambda: self.store.register_employee(self.analyst, 'not_allowed')):
            with self.assertRaises(PermissionError):
                action()
        filters = Filters(date(2026, 1, 1), date(2026, 1, 30), 'LOF', employee='User_017')
        report = self.store.observer_summary(self.observer, 42, filters)
        self.assertEqual(report['counts']['observations'], 3000)
        self.assertTrue(report['top'].Сотрудник.str.startswith('Место ').all())

    def test_export_and_append_only_audit(self):
        events = self.events[self.events.DBSCAN.eq(1)].head(3)
        encoded = event_table(events, 'DBSCAN').to_csv(index=False).encode('utf-8-sig')
        self.assertEqual(self.store.export(self.analyst, 'CSV · три события', encoded), encoded)
        self.assertIn('CSV · три события', set(self.store.audit(self.admin).detail))
        with closing(sqlite3.connect(self.path)) as db:
            for statement in ('UPDATE audit SET actor="x"', 'DELETE FROM audit'):
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute(statement)

    def test_security_and_session_revocation(self):
        self.store.create_account(self.admin, 'temporary', TEST_PASSWORD, 'analyst')
        before = self.store.sign_in('temporary', TEST_PASSWORD)
        target = next(row for row in self.store.list_accounts(self.admin) if row['username'] == 'temporary')
        self.store.update_account(self.admin, target['id'], 'viewer', True)
        self.assertIsNone(self.store.current_account(before))
        next_token = self.store.sign_in('temporary', TEST_PASSWORD)
        self.assertEqual(self.store.current_account(next_token)['role'], 'viewer')
        self.store.sign_out(next_token)
        self.assertIsNone(self.store.current_account(next_token))
        primary = self.store.current_account(self.admin)
        with self.assertRaises(ValueError):
            self.store.update_account(self.admin, primary['id'], 'viewer', True)
        with closing(sqlite3.connect(self.path)) as db:
            salt, digest = db.execute('SELECT salt,digest FROM accounts WHERE id=?', (target['id'],)).fetchone()
            self.assertEqual((len(salt), len(digest)), (16, 32))
            self.assertNotEqual(digest, TEST_PASSWORD.encode())

    def test_lockout_and_expiry(self):
        isolated = Store(self.path.with_name('expiry.sqlite'))
        isolated.bootstrap('lock_test', TEST_PASSWORD)
        with patch('monitor.store.time.time', return_value=2_000_000_000):
            for _ in range(MAX_ATTEMPTS):
                self.assertIsNone(isolated.sign_in('lock_test', 'bad password'))
            self.assertIsNone(isolated.sign_in('lock_test', TEST_PASSWORD))
        with patch('monitor.store.time.time', return_value=2_000_000_061):
            valid = isolated.sign_in('lock_test', TEST_PASSWORD)
            self.assertIsNotNone(isolated.current_account(valid))
        with patch('monitor.store.time.time', return_value=2_000_100_000):
            self.assertIsNone(isolated.current_account(valid))


if __name__ == '__main__':
    unittest.main()
