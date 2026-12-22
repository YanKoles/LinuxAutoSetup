import sqlite3
import unittest
from unittest import mock

from app.core import runner, wsl
from app.core.models import OSInfo, SetupError, StepFailed
from app.core.registry import (DATABASE, LINUX_TAB, TABS, WSL_TAB, parse_interval_hours,
                               validate_feature, validate_params, validate_selection)
from app.core.services import SERVICES
from tests.helpers import ScriptedExecutor, make_ctx

SPECIAL = {"ssh", "wsl_setup", "wsl_user", "wsl_systemd", "wsl_remove"}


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

    def test_wsl_user_accepts_uppercase_latin_and_cyrillic(self):
        feature = next(f for f in WSL_TAB.features if f.id == "wsl_user")
        for name in ("Admin", "Иван", "администратор", "Ёлка", "_Иван", "Иван2"):
            with self.subTest(name=name):
                self.assertEqual(validate_feature(feature, {"username": name,
                                                            "password": "pw", "confirm": "pw"}), [])
        for bad in ("Иван Петров", "Иван;id", "Иван!", "1Иван", "-Иван"):
            with self.subTest(name=bad):
                self.assertTrue(validate_feature(feature, {"username": bad, "password": "pw",
                                                           "confirm": "pw"}))

    def test_docker_user_accepts_cyrillic(self):
        docker = next(f for f in WSL_TAB.features if f.id == "docker")
        self.assertEqual(validate_feature(docker, {"user": "Иван"}), [])
        self.assertEqual(validate_feature(docker, {"user": "user.name"}), [])
        self.assertTrue(validate_feature(docker, {"user": "Иван Петров"}))

    def test_wsl1_cannot_be_combined_with_systemd_or_services(self):
        selected = {"wsl_setup": {"wsl_version": "1"}, "nginx": {}, "wsl_systemd": {}}
        self.assertTrue(validate_selection(WSL_TAB, selected))
        self.assertEqual(validate_selection(WSL_TAB, {**selected, "wsl_setup": {"wsl_version": "2"}}), [])
        self.assertEqual(validate_selection(WSL_TAB, {"wsl_setup": {"wsl_version": "1"}}), [])
        self.assertEqual(validate_selection(WSL_TAB, {"wsl_setup": {"wsl_version": "1"}, "wsl_user": {}}), [])
        self.assertEqual(validate_selection(LINUX_TAB, {"wsl_setup": {"wsl_version": "1"}, "nginx": {}}), [])

    def test_wsl_remove_validation(self):
        feature = next(f for f in WSL_TAB.features if f.id == "wsl_remove")
        self.assertEqual(validate_feature(feature, {"distros": ["Ubuntu"], "remove_wsl": False}), [])
        self.assertEqual(validate_feature(feature, {"distros": [], "remove_wsl": True}), [])
        self.assertEqual(validate_feature(feature, {"distros": ["Ubuntu", "AlmaLinux-10"],
                                                  "remove_wsl": True}), [])
        self.assertTrue(validate_feature(feature, {"distros": [], "remove_wsl": False}))
        self.assertTrue(validate_feature(feature, {"distros": ["Ubuntu; rm -rf /"], "remove_wsl": False}))
        self.assertTrue(validate_feature(feature, {"distros": "Ubuntu", "remove_wsl": False}))

    def test_wsl_remove_cannot_be_combined_with_other_functions(self):
        self.assertEqual(validate_selection(WSL_TAB, {"wsl_remove": {"distros": ["Ubuntu"]}}), [])
        self.assertTrue(validate_selection(WSL_TAB, {"wsl_remove": {"distros": ["Ubuntu"]}, "nginx": {}}))
        self.assertTrue(validate_selection(WSL_TAB, {"wsl_remove": {}, "wsl_setup": {}}))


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

    LIST_VERBOSE = ("  NAME            STATE           VERSION\n"
                    "* Ubuntu          Running         2\n"
                    "  AlmaLinux-10    Stopped         1\n")

    def test_parse_versions_from_list_verbose(self):
        self.assertEqual(wsl.parse_versions(self.LIST_VERBOSE),
                         {"Ubuntu": "2", "AlmaLinux-10": "1"})

    def test_distro_version_lookup_is_case_insensitive(self):
        with mock.patch.object(wsl, "run_wsl", return_value=(0, self.LIST_VERBOSE)):
            self.assertEqual(wsl.distro_version("almalinux-10"), "1")
            self.assertIsNone(wsl.distro_version("Debian"))

    def test_wsl1_message_explains_conversion(self):
        text = wsl.wsl1_message("AlmaLinux-10")
        self.assertIn("WSL 1", text)
        self.assertIn("wsl --set-version AlmaLinux-10 2", text)

    def test_useradd_command_uses_badname_only_for_nonclassic_names(self):
        self.assertIn("--badname", wsl.useradd_command("Admin"))
        self.assertIn("--badname", wsl.useradd_command("Иван"))
        self.assertNotIn("--badname", wsl.useradd_command("ivan"))

    def test_create_user_uses_badname_for_cyrillic(self):
        ex = ScriptedExecutor()
        ctx, _ = make_ctx(ex)
        wsl.create_user(ctx, "Иван", "pw")
        self.assertIn("useradd --badname -m -s /bin/bash", ex.scripts[-1])
        self.assertIn("'Иван'", ex.scripts[-1])
        self.assertIn("usermod -aG", ex.scripts[-1])

    def test_create_user_without_sudo_does_not_add_admin_group(self):
        ex = ScriptedExecutor()
        ctx, _ = make_ctx(ex)
        wsl.create_user(ctx, "ivan", "pw", sudo=False)
        self.assertNotIn("usermod -aG", ex.scripts[-1])
        self.assertNotIn("addgroup", ex.scripts[-1])
        self.assertIn("Права sudo не выданы", ex.scripts[-1])

    def test_ensure_wsl_and_distro_converts_existing_wsl1_to_wsl2(self):
        logged: list[tuple[str, str]] = []
        with mock.patch.object(wsl, "is_windows", return_value=True), \
             mock.patch.object(wsl, "wsl_available", return_value=True), \
             mock.patch.object(wsl, "is_installed", return_value=True), \
             mock.patch.object(wsl, "distro_version", side_effect=["1", "2"]), \
             mock.patch.object(wsl, "run_wsl", return_value=(0, "")) as run:
            wsl.ensure_wsl_and_distro(lambda lvl, txt: logged.append((lvl, txt)),
                                      "AlmaLinux-10", "2")
        calls = [c.args[0] for c in run.call_args_list]
        self.assertIn(["--set-version", "AlmaLinux-10", "2"], calls)
        self.assertIn(["--set-default", "AlmaLinux-10"], calls)
        self.assertTrue(any("переведён в WSL 2" in txt for _, txt in logged))
        self.assertTrue(any("по умолчанию" in txt for _, txt in logged))

    def test_systemd_running_checks_marker(self):
        ex = ScriptedExecutor([("LAS_SYSTEMD_OK", 0, "LAS_SYSTEMD_OK")])
        ctx, _ = make_ctx(ex)
        self.assertTrue(wsl.systemd_running(ctx))
        ctx, _ = make_ctx(ScriptedExecutor())
        self.assertFalse(wsl.systemd_running(ctx))

    def test_wait_systemd_substitutes_timeout(self):
        ex = ScriptedExecutor()
        ctx, _ = make_ctx(ex)
        self.assertTrue(wsl.wait_systemd(ctx, seconds=5))
        self.assertIn('-lt 5', ex.scripts[-1])


class Wsl1Guard(unittest.TestCase):
    def test_services_are_blocked_on_wsl1_with_explanation(self):
        job = runner.Job("wsl", {"distro": "AlmaLinux-10"}, {"nginx": {"configure": True}})
        with mock.patch.object(wsl, "is_windows", return_value=True), \
             mock.patch.object(wsl, "is_installed", return_value=True), \
             mock.patch.object(wsl, "distro_version", return_value="1"):
            with self.assertRaises(SetupError) as cm:
                runner.run_job(job, lambda lvl, txt: None)
        self.assertIn("wsl --set-version AlmaLinux-10 2", str(cm.exception))


class Wsl2SystemdOrder(unittest.TestCase):
    def test_service_without_systemd_flag_enables_restarts_waits_then_installs(self):
        events: list[str] = []
        logged: list[tuple[str, str]] = []

        class FakeService:
            def run(self, ctx, opts):
                events.append("service")

        job = runner.Job("wsl", {"distro": "Ubuntu"}, {"nginx": {"configure": True}})
        with mock.patch.object(wsl, "is_windows", return_value=True), \
             mock.patch.object(wsl, "is_installed", return_value=True), \
             mock.patch.object(wsl, "distro_version", return_value="2"), \
             mock.patch.object(runner, "detect_os", return_value=OSInfo("test", (), "Test", "1", "debian")), \
             mock.patch.object(wsl, "systemd_running", return_value=False), \
             mock.patch.object(wsl, "enable_systemd", side_effect=lambda ctx: events.append("enable")), \
             mock.patch.object(wsl, "restart_distro", side_effect=lambda *a: events.append("restart")), \
             mock.patch.object(wsl, "wait_systemd", side_effect=lambda ctx: (events.append("wait"), True)[1]), \
             mock.patch.object(runner, "service_class", return_value=FakeService):
            result = runner.run_job(job, lambda lvl, txt: logged.append((lvl, txt)))
        self.assertEqual(events, ["enable", "restart", "wait", "service"])
        self.assertTrue(result.ok)
        self.assertTrue(any("включаю его автоматически" in txt for _, txt in logged))

    def test_created_user_is_saved_to_local_database(self):
        events: list[str] = []
        logged: list[tuple[str, str]] = []

        class FakeService:
            def run(self, ctx, opts):
                events.append("service")

        job = runner.Job("wsl", {"distro": "Ubuntu"},
                         {"wsl_user": {"username": " yan ", "password": "Secret123",
                                       "confirm": "Secret123", "sudo": False}})
        with mock.patch.object(wsl, "is_windows", return_value=True), \
             mock.patch.object(wsl, "is_installed", return_value=True), \
             mock.patch.object(runner, "detect_os", return_value=OSInfo("test", (), "Test", "1", "debian")), \
             mock.patch.object(wsl, "create_user", side_effect=lambda ctx, *a, **k: events.append("create")), \
             mock.patch.object(runner.userdb, "save_user") as save:
            result = runner.run_job(job, lambda lvl, txt: logged.append((lvl, txt)))
        self.assertTrue(result.ok)
        self.assertEqual(events, ["create"])
        save.assert_called_once_with("Ubuntu", "yan", "Secret123", False)
        self.assertTrue(any("сохранён в локальной базе" in txt for _, txt in logged))
        self.assertFalse(any("Secret123" in txt for _, txt in logged), "пароль не должен попадать в журнал")

    def test_database_error_does_not_cancel_created_user(self):
        ctx, logged = make_ctx(ScriptedExecutor())
        with mock.patch.object(runner.userdb, "save_user",
                               side_effect=sqlite3.OperationalError("busy")):
            runner._remember_wsl_user(ctx, "Ubuntu", {"username": "yan", "password": "pw",
                                                      "sudo": True})
        self.assertTrue(any(lvl == "warn" and "не сохранён" in txt for lvl, txt in logged))

    def test_running_systemd_is_not_restarted(self):
        job = runner.Job("wsl", {"distro": "Ubuntu"}, {"wsl_systemd": {}})
        with mock.patch.object(wsl, "is_windows", return_value=True), \
             mock.patch.object(wsl, "is_installed", return_value=True), \
             mock.patch.object(wsl, "distro_version", return_value="2"), \
             mock.patch.object(runner, "detect_os", return_value=OSInfo("test", (), "Test", "1", "debian")), \
             mock.patch.object(wsl, "systemd_running", return_value=True), \
             mock.patch.object(wsl, "enable_systemd", return_value=False), \
             mock.patch.object(wsl, "restart_distro") as restart, \
             mock.patch.object(wsl, "wait_systemd") as wait:
            result = runner.run_job(job, lambda lvl, txt: None)
        self.assertTrue(result.ok)
        restart.assert_not_called()
        wait.assert_not_called()


class WslRemoval(unittest.TestCase):
    @staticmethod
    def _fake(distros: list[str], fail: set[str] | None = None):
        fail = fail or set()
        calls: list[list[str]] = []

        def fake_run(args, timeout=120):
            calls.append(list(args))
            if args[:1] == ["--unregister"]:
                if args[1] in fail:
                    return 1, "ошибка"
                if args[1] in distros:
                    distros.remove(args[1])
                return 0, "Операция успешно завершена."
            return 0, ""

        return calls, fake_run

    def test_selected_distros_removed_one_after_another(self):
        distros = ["AlmaLinux-10", "Ubuntu"]
        calls, fake_run = self._fake(distros)
        logged: list[tuple[str, str]] = []
        with mock.patch.object(wsl, "list_installed", side_effect=lambda: list(distros)), \
             mock.patch.object(wsl, "run_wsl", side_effect=fake_run), \
             mock.patch.object(wsl.userdb, "delete_distro", return_value=2) as delete:
            wsl.remove_distributions(lambda lvl, txt: logged.append((lvl, txt)),
                                     ["Ubuntu", "AlmaLinux-10"])
        self.assertEqual(distros, [])
        self.assertEqual([c for c in calls if c[0] == "--unregister"],
                         [["--unregister", "Ubuntu"], ["--unregister", "AlmaLinux-10"]])
        self.assertEqual([c.args[0] for c in delete.call_args_list], ["Ubuntu", "AlmaLinux-10"])
        messages = [text for _, text in logged]
        self.assertTrue(any("1 из 2" in text and "Ubuntu" in text for text in messages))
        self.assertTrue(any("2 из 2" in text and "AlmaLinux-10" in text for text in messages))
        self.assertTrue(any("Удаление завершено" in text for text in messages))

    def test_remove_all_then_uninstall_wsl(self):
        distros = ["Ubuntu", "AlmaLinux-10"]
        calls, fake_run = self._fake(distros)
        logged: list[tuple[str, str]] = []
        with mock.patch.object(wsl, "list_installed", side_effect=lambda: list(distros)), \
             mock.patch.object(wsl, "run_wsl", side_effect=fake_run), \
             mock.patch.object(wsl, "is_admin", return_value=True), \
             mock.patch.object(wsl.userdb, "delete_distro", return_value=0):
            wsl.remove_distributions(lambda lvl, txt: logged.append((lvl, txt)), [], remove_wsl=True)
        self.assertEqual(distros, [])
        self.assertEqual(calls, [["--unregister", "Ubuntu"], ["--unregister", "AlmaLinux-10"],
                                 ["--shutdown"], ["--uninstall"]])
        self.assertTrue(any("Подсистема WSL удалена" in text for _, text in logged))

    def test_failed_distro_does_not_stop_the_next_one(self):
        distros = ["Ubuntu", "AlmaLinux-10"]
        calls, fake_run = self._fake(distros, fail={"Ubuntu"})
        with mock.patch.object(wsl, "list_installed", side_effect=lambda: list(distros)), \
             mock.patch.object(wsl, "run_wsl", side_effect=fake_run), \
             mock.patch.object(wsl.userdb, "delete_distro", return_value=0):
            with self.assertRaises(StepFailed) as cm:
                wsl.remove_distributions(lambda lvl, txt: None, ["Ubuntu", "AlmaLinux-10"])
        self.assertEqual([c[1] for c in calls if c[0] == "--unregister"],
                         ["Ubuntu", "AlmaLinux-10"])
        self.assertEqual(distros, ["Ubuntu"])
        self.assertIn("Ubuntu", str(cm.exception))

    def test_no_installed_selected_distro_is_an_error(self):
        with mock.patch.object(wsl, "list_installed", return_value=["Ubuntu"]):
            with self.assertRaises(StepFailed):
                wsl.remove_distributions(lambda lvl, txt: None, ["Несуществующий"])

    def test_runner_uses_wsl_remove_feature(self):
        job = runner.Job("wsl", {"distro": "Ubuntu"},
                         {"wsl_remove": {"distros": ["Ubuntu"], "remove_wsl": True}})
        with mock.patch.object(wsl, "remove_distributions") as remove:
            result = runner.run_job(job, lambda lvl, txt: None)
        self.assertTrue(result.ok)
        self.assertEqual(remove.call_args.args[1:], (["Ubuntu"], True))

    def test_runner_reports_removal_error_as_failed_step(self):
        job = runner.Job("wsl", {"distro": "Ubuntu"},
                         {"wsl_remove": {"distros": ["Ubuntu"], "remove_wsl": False}})
        with mock.patch.object(wsl, "remove_distributions", side_effect=StepFailed("не вышло")):
            result = runner.run_job(job, lambda lvl, txt: None)
        self.assertFalse(result.ok)
        self.assertIn("не вышло", result.steps[0][2])


if __name__ == "__main__":
    unittest.main()
