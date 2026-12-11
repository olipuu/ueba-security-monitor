import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from monitor.store import Store

PASSWORD = 'UI test credential only'
APP_PATH = Path(__file__).resolve().parents[1] / 'app.py'


class MonitorUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.path = Path(temporary.name) / 'interface.sqlite'
        store = Store(cls.path)
        store.bootstrap('ui_admin', PASSWORD)
        token = store.sign_in('ui_admin', PASSWORD)
        store.create_account(token, 'ui_analyst', PASSWORD, 'analyst')
        store.create_account(token, 'ui_observer', PASSWORD, 'viewer')
        store.save_experiment(token, 42)
        store.sign_out(token)

    def login(self, username):
        app = AppTest.from_file(str(APP_PATH), default_timeout=20).run()
        self.assertEqual(app.title[0].value, 'Вход в систему')
        app.text_input[0].set_value(username)
        app.text_input[1].set_value(PASSWORD)
        app.button[0].click().run()
        self.assertEqual(app.title[0].value, 'Мониторинг')
        self.assertFalse(app.exception)
        return app

    def test_viewer_dashboard_and_logout(self):
        with patch.dict(os.environ, {'UEBA_MONITOR_DB': str(self.path)}):
            app = self.login('ui_observer')
            self.assertEqual(app.radio[0].options, ['Мониторинг'])
            self.assertEqual([button.label for button in app.button], ['Выйти'])
            app.button[0].click().run()
            self.assertEqual(app.title[0].value, 'Вход в систему')
            self.assertFalse(app.exception)

    def test_analyst_views_and_training_only_period(self):
        with patch.dict(os.environ, {'UEBA_MONITOR_DB': str(self.path)}):
            app = self.login('ui_analyst')
            self.assertNotIn('Управление', app.radio[0].options)
            for name in ('Сотрудники', 'Журнал событий', 'История', 'Аналитика'):
                app.radio[0].set_value(name).run()
                self.assertEqual(app.title[0].value, name)
                self.assertFalse(app.exception)
            app.date_input[0].set_value((date(2026, 1, 1), date(2026, 1, 20))).run()
            self.assertIn('В текущей выборке нет тестовых данных', app.info[0].value)
            self.assertFalse(app.exception)

    def test_self_registration_links_validation_and_viewer_access(self):
        with patch.dict(os.environ, {'UEBA_MONITOR_DB': str(self.path)}):
            app = AppTest.from_file(str(APP_PATH), default_timeout=20).run()
            app.button(key='open_registration').click().run()
            self.assertEqual(app.title[0].value, 'Регистрация')
            app.button(key='registration_back').click().run()
            self.assertEqual(app.title[0].value, 'Вход в систему')
            app.button(key='open_registration').click().run()
            self.assertEqual(app.title[0].value, 'Регистрация')

            def submit(name, confirmation=PASSWORD):
                for widget, value in zip(app.text_input, (name, PASSWORD, confirmation), strict=True):
                    widget.set_value(value)
                app.button[0].click().run()

            submit('self_registered', 'different password')
            self.assertEqual(app.error[0].value, 'Пароли не совпадают.')
            submit('UI_ADMIN')
            self.assertIn('уже существует', app.error[0].value)
            submit('self_registered')
            self.assertEqual(app.title[0].value, 'Вход в систему')
            self.assertIn('Учётная запись создана', app.success[0].value)
            app.text_input[0].set_value('self_registered')
            app.text_input[1].set_value(PASSWORD)
            app.button[0].click().run()
            self.assertEqual(app.radio[0].options, ['Мониторинг'])
            self.assertFalse(app.exception)

            store = Store(self.path)
            token = store.sign_in('ui_admin', PASSWORD)
            registrations = store.audit(token).query('action == "Самостоятельная регистрация"')
            self.assertIn('self_registered', registrations.actor.to_list())
            store.sign_out(token)

    def test_first_run_requires_administrator_setup(self):
        fresh_db = self.path.with_name('before_setup.sqlite')
        with patch.dict(os.environ, {'UEBA_MONITOR_DB': str(fresh_db)}):
            app = AppTest.from_file(str(APP_PATH), default_timeout=20).run()
            self.assertEqual(app.title[0].value, 'Первичная настройка')
            self.assertEqual([button.label for button in app.button], ['Создать администратора'])
            store = Store(fresh_db)
            with self.assertRaisesRegex(ValueError, 'первичную настройку'):
                store.register('too_early', PASSWORD)
            self.assertTrue(store.needs_setup())


if __name__ == '__main__':
    unittest.main()
