"""Реальное выполнение shell-кода проверки (probe) с заглушками вместо apt/dpkg.

В отличие от тестов с ScriptedExecutor здесь код действительно исполняется
оболочкой, поэтому проверяется и логика самого скрипта.
"""
import unittest

from app.core.executor import ShellExecutor
from app.core.services.nginx import Nginx
from tests.helpers import env_with_stubs, make_ctx, make_stub_dir


def stubs(installed: bool, update: bool, nginx_bin: bool = True) -> dict[str, str]:
    result = {
        "dpkg-query": 'echo -n "install ok installed"' if installed else "exit 1",
        "apt-get": ('case "$*" in *"-s install --only-upgrade"*) '
                    + ('echo "Inst nginx [1.24] (1.26 repo)";; ' if update else ';; ')
                    + '*) echo "apt-get $*";; esac'),
        "apt-cache": "exit 0",
    }
    if nginx_bin:
        result["nginx"] = "exit 0"
    return result


class ProbeWithRealShell(unittest.TestCase):
    def probe(self, **kw):
        folder = make_stub_dir(stubs(**kw))
        ctx, _ = make_ctx(ShellExecutor(env_with_stubs(folder)), "debian")
        return Nginx().probe(ctx)

    def test_installed_with_update(self):
        state = self.probe(installed=True, update=True)
        self.assertEqual((state.installed, state.updates, state.has_binary), (["nginx"], ["nginx"], True))

    def test_installed_up_to_date(self):
        state = self.probe(installed=True, update=False)
        self.assertEqual((state.installed, state.updates), (["nginx"], []))

    def test_not_installed(self):
        state = self.probe(installed=False, update=False, nginx_bin=False)
        self.assertFalse(state.is_present)

    def test_full_run_installs_when_missing(self):
        folder = make_stub_dir(stubs(installed=False, update=False, nginx_bin=False))
        ex = ShellExecutor(env_with_stubs(folder))
        ctx, log = make_ctx(ex, "debian")
        Nginx().run(ctx, {})
        self.assertTrue(any("не установлен" in t for _, t in log))
        self.assertTrue(any("apt-get install -y nginx" in t for lvl, t in log if lvl == "out"))



# Реальный запуск скрипта автообновления: проверяем логику интервала (метка времени).
class AutoupdateIntervalRealShell(unittest.TestCase):
    def build_script(self, tmp: str) -> tuple[str, str, str]:
        import re
        from app.core.services.autoupdate import TEMPLATE
        from app.core.pkgmgr import get_package_manager
        pm = get_package_manager("debian")
        text = (TEMPLATE.replace("@ID@", "t").replace("@HOURS@", "24")
                .replace("@REFRESH@", pm.refresh()).replace("@UPGRADE@", pm.upgrade(["nginx"])))
        found = re.search(r"<<'LAS_EOF_SCRIPT'\n(.*?)\nLAS_EOF_SCRIPT", text, re.S)
        assert found is not None, "в шаблоне автообновления нет вложенного скрипта"
        inner = found.group(1)
        stamp = f"{tmp}/stamp"
        return inner.replace("/var/lib/las-autoupdate-t.stamp", stamp), stamp, f"{tmp}/calls"

    # Сколько раз «apt-get» был вызван с --only-upgrade (читаем файл-журнал заглушки).
    @staticmethod
    def count(calls: str) -> int:
        with open(calls, encoding="utf-8") as fh:
            return fh.read().count("--only-upgrade")

    # Записывает текст в файл (метка времени последнего обновления).
    @staticmethod
    def write(path: str, text: str) -> None:
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)

    def run_script(self, script: str, calls: str, *args: str) -> None:
        import subprocess
        folder = make_stub_dir({"apt-get": f'echo "$*" >> {calls}'})
        subprocess.run(["sh", "-c", script, "las", *args], env=env_with_stubs(folder), check=True,
                       capture_output=True)

    def test_cron_runs_only_after_interval(self):
        import os, tempfile, time
        with tempfile.TemporaryDirectory() as tmp:
            script, stamp, calls = self.build_script(tmp)
            self.run_script(script, calls, "--cron")            # метки нет -> обновляет
            self.assertTrue(os.path.exists(stamp))
            self.run_script(script, calls, "--cron")            # метка свежая -> пропускает
            self.assertEqual(self.count(calls), 1)
            old = time.time() - 25 * 3600                       # прошло больше 24 ч -> снова обновляет
            self.write(stamp, str(int(old)))
            self.run_script(script, calls, "--cron")
            self.assertEqual(self.count(calls), 2)

    def test_manual_or_timer_run_ignores_stamp(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            script, stamp, calls = self.build_script(tmp)
            self.run_script(script, calls)                      # без --cron
            self.run_script(script, calls)
            self.assertEqual(self.count(calls), 2)


if __name__ == "__main__":
    unittest.main()
