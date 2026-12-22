"""Сценарии установки/обновления сервисов: проверяем решения, а не текст команд."""
import unittest

from app.core.models import StepFailed
from app.core.services import DATABASES, SERVICES, service_class
from app.core.services.nginx import Nginx
from tests.helpers import FAMILIES, ScriptedExecutor, make_ctx, shell_syntax_ok

ALL_OPTS = {"configure": True, "autoupdate": True, "firewall": True, "user": "bob",
            "db_password": "p'a\\ss", "interval": "2 дни", "domain": "example.com", "email": "a@b.co"}


class InstallDecisions(unittest.TestCase):
    def test_not_installed_gets_installed(self):
        ex = ScriptedExecutor()  # пустые ответы: ничего не найдено, пакет «доступен»
        ctx, log = make_ctx(ex)
        Nginx().run(ctx, {})
        self.assertTrue(ex.ran("apt-get install -y nginx"))
        self.assertFalse(ex.ran("install -y --only-upgrade"))

    def test_installed_and_current_does_nothing(self):
        ex = ScriptedExecutor([("LAS_PKG", 0, "LAS_BIN nginx\nLAS_PKG nginx\n")])
        ctx, log = make_ctx(ex)
        Nginx().run(ctx, {})
        self.assertFalse(ex.ran("install -y nginx"))
        self.assertFalse(ex.ran("install -y --only-upgrade"))
        self.assertTrue(any("актуальная версия" in t for _, t in log))

    def test_update_available_upgrades_without_reinstall(self):
        ex = ScriptedExecutor([("LAS_PKG", 0, "LAS_BIN nginx\nLAS_PKG nginx\nLAS_UPD nginx\n")])
        ctx, log = make_ctx(ex)
        Nginx().run(ctx, {})
        self.assertTrue(ex.ran("install -y --only-upgrade nginx"))
        self.assertFalse(ex.ran("apt-get install -y nginx"))

    def test_binary_without_package_skips_update_check(self):
        ex = ScriptedExecutor([("LAS_PKG", 0, "LAS_BIN nginx\n")])
        ctx, log = make_ctx(ex)
        Nginx().run(ctx, {})
        self.assertFalse(ex.ran("apt-get install"))
        self.assertTrue(any(lvl == "warn" and "не из репозитория" in t for lvl, t in log))

    def test_package_variants_fall_back(self):
        # если первого варианта пакета нет в репозитории - берём следующий (docker-ce -> docker -> moby-engine)
        ex = ScriptedExecutor([("info docker-ce", 1, ""), ("info docker ", 1, "")])
        ctx, _ = make_ctx(ex, "rhel")
        service_class("docker", {})().run(ctx, {})
        self.assertTrue(ex.ran("install -y moby-engine"))
        self.assertFalse(ex.ran("install -y docker-ce"))

    def test_nothing_available_raises(self):
        ex = ScriptedExecutor([("apt-cache show", 1, "")])
        ctx, _ = make_ctx(ex, "debian")
        with self.assertRaises(StepFailed):
            Nginx().run(ctx, {})

    def test_docker_uses_official_script_when_repo_has_no_docker(self):
        ex = ScriptedExecutor([("rpm -q", 1, ""), ("info", 1, "")])
        ctx, _ = make_ctx(ex, "rhel")
        service_class("docker", {})().run(ctx, {})
        self.assertTrue(ex.ran("get.docker.com"))

    def test_certbot_adds_epel_on_rhel_clones_only(self):
        ctx_rhel_ex = ScriptedExecutor()
        ctx, _ = make_ctx(ctx_rhel_ex, "rhel")
        ctx.os = type(ctx.os)("rocky", ("rhel",), "Rocky", "9", "rhel")
        service_class("certbot", {})().run(ctx, {})
        self.assertTrue(ctx_rhel_ex.ran("epel-release"))

        fedora_ex = ScriptedExecutor()
        ctx, _ = make_ctx(fedora_ex, "rhel")
        ctx.os = type(ctx.os)("fedora", (), "Fedora", "40", "rhel")
        service_class("certbot", {})().run(ctx, {})
        self.assertFalse(fedora_ex.ran("epel-release"))


class OptionsAreHonoured(unittest.TestCase):
    def test_configure_and_autoupdate_are_optional(self):
        ex = ScriptedExecutor()
        ctx, _ = make_ctx(ex)
        Nginx().run(ctx, {"configure": False, "autoupdate": False})
        self.assertFalse(ex.ran("las-hardening.conf"))
        self.assertFalse(ex.ran("las-autoupdate"))

    def test_autoupdate_creates_timer_and_cron_fallbacks(self):
        ex = ScriptedExecutor([("LAS_PKG", 0, "LAS_PKG nginx\n")])
        ctx, _ = make_ctx(ex)
        Nginx().run(ctx, {"autoupdate": True})
        script = next(s for s in ex.scripts if "las-autoupdate-nginx.sh" in s)
        for fragment in ("OnUnitActiveSec=168h", "/etc/crontabs/root", "/etc/cron.d/las-autoupdate-nginx", "--cron",
                         "install -y --only-upgrade nginx"):
            self.assertIn(fragment, script)

    def test_firewall_always_opens_ssh_port_first(self):
        ex = ScriptedExecutor()
        ctx, _ = make_ctx(ex, "debian", ssh_port=2222)
        Nginx().run(ctx, {"configure": True, "firewall": True})
        script = next(s for s in ex.scripts if "ufw --force enable" in s)
        self.assertLess(script.index("ufw allow 2222/tcp"), script.index("ufw --force enable"))
        self.assertIn("ufw allow 80/tcp", script)
        self.assertIn("ufw allow 443/tcp", script)

    def test_firewall_failure_does_not_abort_nginx(self):
        ex = ScriptedExecutor([("ufw --force enable", 1, "boom")])
        ctx, log = make_ctx(ex, "debian")
        Nginx().run(ctx, {"configure": True, "firewall": True})  # не должно бросать
        self.assertTrue(any("Файрвол настроить не удалось" in t for _, t in log))

    def test_firewalld_used_on_rhel_and_suse(self):
        for family in ("rhel", "suse"):
            ex = ScriptedExecutor()
            ctx, _ = make_ctx(ex, family, ssh_port=22)
            Nginx().run(ctx, {"configure": True, "firewall": True})
            self.assertTrue(ex.ran("firewall-cmd --permanent --add-port=80/tcp"), family)

    def test_mysql_password_is_sql_escaped(self):
        ex = ScriptedExecutor()
        ctx, _ = make_ctx(ex)
        DATABASES["MySQL"]().run(ctx, {"configure": True, "db_password": "p'a\\ss", "interval": "2 дни"})
        script = next(s for s in ex.scripts if "ALTER USER" in s)
        self.assertIn("IDENTIFIED BY 'p''a\\\\ss'", script)

    def test_postgres_password_is_escaped_and_uses_stdin(self):
        ex = ScriptedExecutor()
        ctx, _ = make_ctx(ex, "debian")
        DATABASES["PostgreSQL"]().run(ctx, {"configure": True, "db_password": "it's"})
        script = next(s for s in ex.scripts if "ALTER USER postgres" in s)
        self.assertIn("PASSWORD 'it''s'", script)
        self.assertNotIn("it's", script.replace("it''s", ""))  # пароль не в командной строке

    def test_mysql_unavailable_suggests_mariadb(self):
        for family in ("arch", "suse", "alpine"):
            ctx, _ = make_ctx(ScriptedExecutor(), family)
            with self.assertRaises(StepFailed) as cm:
                DATABASES["MySQL"]().run(ctx, {})
            self.assertIn("MariaDB", str(cm.exception), family)

    def test_database_engine_selects_class(self):
        for engine, cls in DATABASES.items():
            self.assertIs(service_class("database", {"engine": engine}), cls)

    def test_autoupdate_interval_is_applied(self):
        # 2 дня = 48 часов: попадает и в таймер systemd, и в проверку возраста метки
        ex = ScriptedExecutor([("LAS_PKG", 0, "LAS_PKG nginx\n")])
        ctx, _ = make_ctx(ex)
        Nginx().run(ctx, {"autoupdate": True, "interval": "2 дни"})
        script = next(s for s in ex.scripts if "las-autoupdate-nginx.sh" in s)
        self.assertIn("OnUnitActiveSec=48h", script)
        self.assertIn("INTERVAL=$((48 * 3600))", script)

    def test_autoupdate_default_is_one_week(self):
        ex = ScriptedExecutor([("LAS_PKG", 0, "LAS_PKG nginx\n")])
        ctx, _ = make_ctx(ex)
        Nginx().run(ctx, {"autoupdate": True})  # интервал не задан
        self.assertTrue(any("OnUnitActiveSec=168h" in s for s in ex.scripts))


class GeneratedScriptsAreValidShell(unittest.TestCase):
    def test_every_service_on_every_family(self):
        checked = 0
        for family in FAMILIES:
            # все функции, а для «database» - все три СУБД
            cases = [(fid, {**ALL_OPTS}) for fid in SERVICES if fid != "database"]
            cases += [("database", {**ALL_OPTS, "engine": e}) for e in DATABASES]
            for fid, opts in cases:
                if fid == "database" and opts["engine"] == "MySQL" and family in ("arch", "suse", "alpine"):
                    continue  # MySQL там недоступен - отдельный тест ниже
                ex = ScriptedExecutor()
                ctx, _ = make_ctx(ex, family, ssh_port=22)
                service_class(fid, opts)().run(ctx, opts)
                for script in ex.scripts:
                    ok, err = shell_syntax_ok(script)
                    self.assertTrue(ok, f"{family}/{fid}/{opts.get('engine', '')}: {err}")
                    checked += 1
        self.assertGreater(checked, 100)


if __name__ == "__main__":
    unittest.main()
