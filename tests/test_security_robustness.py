# Тесты защиты от некорректного ввода, утечки паролей и сбоев при работе с файлами.
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app import paths, settings
from app.core.registry import (DATABASE, LINUX_TAB, WSL_TAB, validate_feature,
                               validate_params)
from app.core.security import MASK, MAX_SECRET, Redactor, check_text, has_control_chars
from app.core.services import service_class
from app.core.models import StepFailed
from app.single_instance import SingleInstance

GOOD_LINUX = {"host": "192.168.1.10", "port": "22", "user": "root", "password": "secret"}


class InputValidation(unittest.TestCase):
    # Перевод строки в пароле превратил бы остаток пароля в команду для sudo.
    def test_password_with_newline_is_rejected(self):
        errors = validate_params(LINUX_TAB, {**GOOD_LINUX, "password": "abc\nrm -rf /"})
        self.assertTrue(errors)

    def test_too_long_values_are_rejected(self):
        self.assertTrue(validate_params(LINUX_TAB, {**GOOD_LINUX, "password": "x" * (MAX_SECRET + 1)}))
        self.assertTrue(validate_params(LINUX_TAB, {**GOOD_LINUX, "host": "a" * 300}))
        self.assertTrue(validate_params(LINUX_TAB, {**GOOD_LINUX, "user": "u" * 40}))

    def test_host_cannot_look_like_an_ssh_option(self):
        self.assertTrue(validate_params(LINUX_TAB, {**GOOD_LINUX, "host": "-oProxyCommand=calc"}))

    def test_port_must_be_in_range(self):
        for port in ("0", "65536", "-1", "22a", "", " "):
            with self.subTest(port=port):
                self.assertTrue(validate_params(LINUX_TAB, {**GOOD_LINUX, "port": port}))

    def test_good_values_pass(self):
        self.assertEqual(validate_params(LINUX_TAB, GOOD_LINUX), [])
        self.assertEqual(validate_params(WSL_TAB, {"distro": "Ubuntu-24.04"}), [])

    def test_hand_typed_distro_is_checked(self):
        for bad in ("Ubuntu; calc", "Ubuntu && del", "../x", "-d evil"):
            with self.subTest(distro=bad):
                self.assertTrue(validate_params(WSL_TAB, {"distro": bad}))

    def test_unknown_database_engine_is_rejected(self):
        self.assertTrue(validate_feature(DATABASE, {"engine": "Oracle"}))
        with self.assertRaises(StepFailed):
            service_class("database", {"engine": "Oracle"})

    def test_db_password_with_control_chars_is_rejected(self):
        self.assertTrue(validate_feature(DATABASE, {"engine": "MySQL", "db_password": "a\x00b"}))

    def test_control_char_helpers(self):
        self.assertTrue(has_control_chars("a\rb"))
        self.assertFalse(has_control_chars("пароль с пробелами и 'кавычками'"))
        self.assertIsNone(check_text("ok", 10))
        self.assertIsNotNone(check_text("toolong", 3))


class SecretMasking(unittest.TestCase):
    def test_password_never_reaches_log(self):
        r = Redactor(["S3cret!", "db-pass"])
        line = r.mask("mysql -p'S3cret!' ... ALTER USER root IDENTIFIED BY 'db-pass'")
        self.assertNotIn("S3cret!", line)
        self.assertNotIn("db-pass", line)
        self.assertIn(MASK, line)

    def test_short_or_empty_secrets_do_not_spoil_log(self):
        r = Redactor(["", "a"])
        self.assertEqual(r.mask("all apt packages"), "all apt packages")

    def test_clear_forgets_secrets(self):
        r = Redactor(["topsecret"])
        r.clear()
        self.assertEqual(r.mask("topsecret"), "topsecret")


class SettingsRobustness(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        folder = Path(self.tmp.name)
        self.file = folder / "settings.json"
        self.patches = [mock.patch.object(settings, "SETTINGS_FILE", self.file),
                        mock.patch.object(settings, "LOG_DIR", folder / "Logs"),
                        mock.patch.object(settings, "ensure_data_dirs", lambda: None)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_corrupted_or_foreign_settings_are_ignored(self):
        for content in ("{не json", "[1, 2, 3]", '"text"', ""):
            with self.subTest(content=content):
                self.file.write_text(content, encoding="utf-8")
                self.assertEqual(settings.load_settings(), {})
                self.assertEqual(settings.remembered_params("linux"), {})
                self.assertEqual(settings.load_zoom(), 1.0)

    def test_strange_values_are_not_put_into_fields(self):
        self.file.write_text('{"linux": {"host": ["x"], "user": "' + "u" * 1000 + '", "port": "22",'
                             ' "password": "leak"}, "ui": {"zoom": "NaN"}}', encoding="utf-8")
        self.assertEqual(settings.remembered_params("linux"), {"port": "22"})
        self.assertEqual(settings.load_zoom(), 1.0)

    def test_passwords_are_never_saved(self):
        settings.save_settings("linux", GOOD_LINUX)
        text = self.file.read_text(encoding="utf-8")
        self.assertNotIn("secret", text)
        self.assertIn("192.168.1.10", text)
        self.assertEqual(list(self.file.parent.glob("*.tmp")), [])  # временный файл не остался

    def test_old_logs_are_removed(self):
        logs = Path(self.tmp.name) / "Logs"
        logs.mkdir()
        old, new = logs / "2020-01-01.txt", logs / "today.txt"
        old.write_text("x")
        new.write_text("y")
        import os
        import time
        long_ago = time.time() - 40 * 86400
        os.utime(old, (long_ago, long_ago))
        self.assertEqual(settings.cleanup_old_logs(), 1)
        self.assertFalse(old.exists())
        self.assertTrue(new.exists())

    def test_log_file_is_txt_in_logs_folder(self):
        logs = Path(self.tmp.name) / "Logs"
        logs.mkdir()
        settings.write_log_line("info", "проверка журнала")
        files = list(logs.glob("*.txt"))
        self.assertEqual(len(files), 1, files)
        self.assertTrue(files[0].name.endswith(".txt"))
        self.assertIn("[info] проверка журнала", files[0].read_text(encoding="utf-8"))
        self.assertEqual(paths.LOG_DIR, paths.APP_ROOT / "Logs")


class SingleInstanceLock(unittest.TestCase):
    def test_second_copy_cannot_start(self):
        with tempfile.TemporaryDirectory() as tmp:
            lock_path = Path(tmp) / "app.lock"
            first, second = SingleInstance(lock_path), SingleInstance(lock_path)
            self.assertTrue(first.acquire())
            self.assertFalse(second.acquire())
            first.release()
            self.assertTrue(second.acquire())   # после выхода первой копии - можно
            second.release()


if __name__ == "__main__":
    unittest.main()
