import unittest
from unittest import mock

from app.core import wsl
from app.core.registry import (DATABASE, LINUX_TAB, TABS, WSL_TAB, parse_interval_hours,
                               validate_feature, validate_params)
from app.core.services import SERVICES

SPECIAL = {"ssh", "wsl_setup", "wsl_user", "wsl_systemd"}


class RegistryConsistency(unittest.TestCase):
    def test_every_feature_has_a_handler(self):
        for tab in TABS:
            for feature in tab.features:
                with self.subTest(feature=feature.id):
                    self.assertTrue(feature.id in SERVICES or feature.id in SPECIAL)

    def test_descriptions_and_unique_option_ids(self):
        for tab in TABS:
            for feature in tab.features:
                self.assertGreater(len(feature.description), 40, feature.id)
                ids = [o.id for o in feature.options]
                self.assertEqual(len(ids), len(set(ids)), feature.id)

    def test_service_features_have_update_and_firewall_flags(self):
        for tab in TABS:
            by_id = {f.id: {o.id for o in f.options} for f in tab.features}
            for fid in SERVICES:
                self.assertIn("autoupdate", by_id[fid], (tab.id, fid))
                self.assertIn("configure", by_id[fid], (tab.id, fid))
            self.assertIn("firewall", by_id["nginx"], tab.id)

    def test_tabs_contain_all_required_functions(self):
        linux = {f.id for f in LINUX_TAB.features}
        self.assertTrue({"ssh", "nginx", "docker", "cronie", "database", "certbot"} <= linux)
        wsl_ids = {f.id for f in WSL_TAB.features}
        self.assertTrue({"wsl_setup", "wsl_user", "nginx", "docker", "cronie", "database", "certbot"} <= wsl_ids)


class Validation(unittest.TestCase):
    def test_linux_params(self):
        good = {"host": "192.168.1.10", "port": "22", "user": "root", "password": "x"}
        self.assertEqual(validate_params(LINUX_TAB, good), [])
        self.assertTrue(validate_params(LINUX_TAB, {**good, "host": "bad host; rm -rf /"}))
        self.assertTrue(validate_params(LINUX_TAB, {**good, "port": "70000"}))
        self.assertTrue(validate_params(LINUX_TAB, {**good, "user": "ro ot"}))
        self.assertTrue(validate_params(LINUX_TAB, {**good, "password": ""}))

    def test_certbot_requires_both_or_none(self):
        certbot = next(f for f in LINUX_TAB.features if f.id == "certbot")
        self.assertEqual(validate_feature(certbot, {"domain": "", "email": ""}), [])
        self.assertEqual(validate_feature(certbot, {"domain": "example.com", "email": "a@b.co"}), [])
        self.assertTrue(validate_feature(certbot, {"domain": "example.com", "email": ""}))
        self.assertTrue(validate_feature(certbot, {"domain": "not a domain", "email": "a@b.co"}))

    def test_wsl_user_validation(self):
        feature = next(f for f in WSL_TAB.features if f.id == "wsl_user")
        ok = {"username": "dev", "password": "pw", "confirm": "pw"}
        self.assertEqual(validate_feature(feature, ok), [])
        self.assertTrue(validate_feature(feature, {**ok, "confirm": "other"}))
        self.assertTrue(validate_feature(feature, {**ok, "username": "Root User"}))
        self.assertTrue(validate_feature(feature, {**ok, "password": "", "confirm": ""}))


class IntervalAndDatabase(unittest.TestCase):
    def test_interval_parsing(self):
        self.assertEqual(parse_interval_hours("1 недели"), 168)   # по умолчанию - неделя
        self.assertEqual(parse_interval_hours("3 дни"), 72)
        self.assertEqual(parse_interval_hours("12 часы"), 12)
        for bad in ("", "0 дни", "-1 дни", "x дни", "5", "5 года", "1000 часы", "1 2 дни"):
            self.assertIsNone(parse_interval_hours(bad), bad)

    def test_interval_validated_only_when_autoupdate_is_on(self):
        nginx = next(f for f in LINUX_TAB.features if f.id == "nginx")
        self.assertEqual(validate_feature(nginx, {"autoupdate": False, "interval": "мусор"}), [])
        self.assertTrue(validate_feature(nginx, {"autoupdate": True, "interval": "мусор"}))
        self.assertEqual(validate_feature(nginx, {"autoupdate": True, "interval": "2 дни"}), [])

    def test_every_service_offers_interval_defaulting_to_week(self):
        for tab in TABS:
            for f in tab.features:
                if f.id in ("nginx", "docker", "cronie", "database", "certbot"):
                    opt = next(o for o in f.options if o.id == "interval")
                    self.assertEqual(opt.default, "1 недели")
                    self.assertEqual(opt.depends, "autoupdate")

    def test_database_offers_three_engines(self):
        engine = next(o for o in DATABASE.options if o.id == "engine")
        self.assertEqual(set(engine.choices), {"MySQL", "MariaDB", "PostgreSQL"})


class WslHelpers(unittest.TestCase):
    ONLINE = ("The following is a list of valid distributions that can be installed.\n"
              "NAME                   FRIENDLY NAME\n"
              "Ubuntu                 Ubuntu\n"
              "Debian                 Debian GNU/Linux\n"
              "Ubuntu-24.04           Ubuntu 24.04 LTS\n")

    def test_list_online_parsing(self):
        with mock.patch.object(wsl, "run_wsl", return_value=(0, self.ONLINE)):
            self.assertEqual(wsl.list_online(), ["Ubuntu", "Debian", "Ubuntu-24.04"])

    def test_list_online_falls_back_when_offline(self):
        with mock.patch.object(wsl, "run_wsl", return_value=(1, "")):
            self.assertEqual(wsl.list_online(), wsl.FALLBACK_DISTROS)

    def test_utf16_output_is_decoded(self):
        raw = "Ubuntu\r\nDebian\r\n".encode("utf-16-le")
        self.assertEqual(wsl._decode(raw).split(), ["Ubuntu", "Debian"])

    def test_not_windows_is_reported(self):
        with mock.patch.object(wsl, "is_windows", return_value=False):
            self.assertFalse(wsl.wsl_available())


if __name__ == "__main__":
    unittest.main()
