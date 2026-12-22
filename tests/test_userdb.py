"""Тесты локальной базы данных пользователей WSL (SQLite)."""
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app import paths
from app.core import userdb


class UserDbTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "data" / "users.db"
        self.patch = mock.patch.object(userdb, "USERS_DB", self.db)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def test_empty_db_is_created_and_returns_empty_list(self):
        self.assertEqual(userdb.list_users(), [])
        self.assertTrue(self.db.exists())
        self.assertIn("Сохранённых пользователей пока нет", userdb.format_users([]))

    def test_save_list_and_update_user(self):
        userdb.save_user("Ubuntu", "yan", "pw1", True)
        userdb.save_user("AlmaLinux-10", "admin", "pw2")
        users = userdb.list_users()
        self.assertEqual(len(users), 2)
        by_name = {u.username: u for u in users}
        self.assertEqual(by_name["yan"].distro, "Ubuntu")
        self.assertEqual(by_name["yan"].password, "pw1")
        self.assertTrue(by_name["yan"].sudo)
        self.assertFalse(by_name["admin"].sudo)
        first_id = by_name["yan"].id

        userdb.save_user("Ubuntu", "yan", "pw3", False)
        users = userdb.list_users()
        self.assertEqual(len(users), 2)
        yan = next(u for u in users if u.username == "yan")
        self.assertEqual(yan.id, first_id)
        self.assertEqual(yan.password, "pw3")
        self.assertFalse(yan.sudo)

    def test_format_lists_credentials_for_dialog(self):
        userdb.save_user("Ubuntu", "yan", "pw1", True)
        text = userdb.format_users(userdb.list_users())
        for fragment in ("Ubuntu", "yan", "pw1", "sudo: да"):
            self.assertIn(fragment, text)

    def test_delete_distro_removes_only_its_users(self):
        userdb.save_user("Ubuntu", "yan", "pw1", True)
        userdb.save_user("Ubuntu", "admin", "pw2", False)
        userdb.save_user("AlmaLinux-10", "admin", "pw3", True)
        self.assertEqual(userdb.delete_distro("Ubuntu"), 2)
        users = userdb.list_users()
        self.assertEqual([u.username for u in users], ["admin"])
        self.assertEqual(users[0].distro, "AlmaLinux-10")
        self.assertEqual(userdb.delete_distro("Ubuntu"), 0)

    def test_db_file_has_owner_only_permissions_on_posix(self):
        userdb.init_db()
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(self.db.stat().st_mode), 0o600)
        self.assertEqual(paths.USERS_DB, paths.DATA_DIR / "users.db")


if __name__ == "__main__":
    unittest.main()
