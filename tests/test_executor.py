import os
import sys
import subprocess
import unittest

from app.core.executor import (BOOT_ROOT, BOOT_SUDO, ShellExecutor, SSHExecutor,
                               _make_askpass_wrapper, _remote)
from app.core.models import (AuthFailed, CommandResult, ConnectionFailed, SSHCredentials)
from tests.helpers import env_with_stubs, make_stub_dir

# Заглушка sudo: читает пароль из первой строки stdin, потом выполняет команду.
SUDO_STUB = '''IFS= read -r pw
[ "$pw" = "secret" ] || { echo "sudo: incorrect password attempt" >&2; exit 1; }
shift 3
exec "$@"'''


class BootstrapScripts(unittest.TestCase):
    def test_commands_cannot_swallow_the_rest_of_the_script(self):
        # `cat` читает stdin; если бы скрипт шёл через stdin, "two" бы пропало
        res = ShellExecutor().run("echo one\ncat >/dev/null\necho two\n")
        self.assertEqual(res.out, "one\ntwo")

    def test_exit_code_is_propagated(self):
        self.assertEqual(ShellExecutor().run("exit 7").rc, 7)

    def test_timeout_kills_process(self):
        res = ShellExecutor().run("sleep 5", timeout=1)
        self.assertTrue(res.timed_out)

    def test_sudo_variant_splits_password_and_script(self):
        stubs = make_stub_dir({"sudo": SUDO_STUB})
        env = env_with_stubs(stubs)
        ok = subprocess.run(["sh", "-c", BOOT_SUDO], input="secret\necho hi; cat >/dev/null; echo done\n",
                            capture_output=True, text=True, env=env)
        self.assertEqual(ok.stdout.split(), ["hi", "done"])
        self.assertEqual(ok.returncode, 0)

    def test_sudo_variant_wrong_password(self):
        stubs = make_stub_dir({"sudo": SUDO_STUB})
        bad = subprocess.run(["sh", "-c", BOOT_SUDO], input="nope\necho should-not-run\n",
                             capture_output=True, text=True, env=env_with_stubs(stubs))
        self.assertNotEqual(bad.returncode, 0)
        self.assertNotIn("should-not-run", bad.stdout)

    def test_remote_wrapper_survives_a_second_shell_level(self):
        # удалённая оболочка разберёт строку ещё раз - результат должен совпасть
        out = subprocess.run(["sh", "-c", _remote(BOOT_ROOT)], input="echo 'a b' \"c\"\n",
                             capture_output=True, text=True)
        self.assertEqual(out.stdout.strip(), "a b c")


class SSHCommandLine(unittest.TestCase):
    def _exec(self, **kw):
        return SSHExecutor(SSHCredentials("10.0.0.5", "root", port=2200, **kw))

    def test_password_never_in_argv(self):
        ex = self._exec(password="S3cret!")
        argv = ex._argv(_remote(BOOT_ROOT))
        self.assertNotIn("S3cret!", " ".join(argv))
        env = ex._env()
        self.assertEqual(env["LAS_SSH_PASSWORD"], "S3cret!")
        self.assertEqual(env["SSH_ASKPASS_REQUIRE"], "force")
        self.assertNotIn("BatchMode=yes", argv)
        self.assertIn("2200", argv)
        ex.close()

    def test_key_mode_is_batch_and_key_only(self):
        ex = self._exec(key_path="/k/id")
        argv = ex._argv("true")
        self.assertIn("BatchMode=yes", argv)
        self.assertIn("IdentitiesOnly=yes", argv)
        self.assertIn("/k/id", argv)
        ex.close()

    def test_askpass_wrapper_prints_password(self):
        ex = self._exec(password="pa ss'w\"rd")
        env = ex._env()  # окружение, с которым ssh запустит обёртку
        out = subprocess.run([env["SSH_ASKPASS"]], capture_output=True, text=True, env=env)
        self.assertEqual(out.stdout.strip(), "pa ss'w\"rd")
        ex.close()

    def test_askpass_works_with_cyrillic_and_spaces_in_paths(self):
        # Папка программы вида «D:\\Ян\\Проект (1)\\...»: обёртка не должна зависеть от кодировки путей.
        import shutil
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "Проект Ян (1)"
            folder.mkdir()
            script = folder / "askpass.py"
            shutil.copy(Path(__file__).parent.parent / "app" / "core" / "askpass.py", script)
            wrapper = _make_askpass_wrapper(folder)
            self.assertTrue(wrapper.read_bytes().isascii())   # в обёртке нет путей и не-ASCII
            env = {**os.environ, "LAS_PY": sys.executable, "LAS_ASKPASS_SCRIPT": str(script),
                   "LAS_SSH_PASSWORD": "пароль 123"}
            out = subprocess.run([str(wrapper)], capture_output=True, env=env)
            self.assertEqual(out.stdout.decode("utf-8").strip(), "пароль 123")

    def test_error_classification(self):
        cases = [
            ("root@h: Permission denied (publickey,password).", AuthFailed),
            ("ssh: connect to host h port 22: Connection refused", ConnectionFailed),
            ("ssh: Could not resolve hostname x", ConnectionFailed),
            ("Host key verification failed.", ConnectionFailed),
        ]
        for text, exc in cases:
            with self.subTest(text=text), self.assertRaises(exc):
                SSHExecutor._raise_for_ssh_failure(CommandResult(255, text))

    def test_script_failure_is_not_a_connection_error(self):
        SSHExecutor._raise_for_ssh_failure(CommandResult(1, "apt failed"))  # не бросает


if __name__ == "__main__":
    unittest.main()
