"""Общие помощники для тестов."""
from __future__ import annotations

import os
import stat
import subprocess
import tempfile
from pathlib import Path

from app.core.context import Context
from app.core.executor import Executor
from app.core.models import CommandResult, OSInfo

FAMILIES = ("debian", "rhel", "arch", "suse", "alpine")


class ScriptedExecutor(Executor):
    """Исполнитель-«сценарий»: записывает скрипты и отвечает по заготовленным правилам.

    ``rules`` - список (подстрока, код, вывод); срабатывает первое совпадение.
    """

    label = "scripted"

    def __init__(self, rules: list[tuple[str, int, str]] | None = None) -> None:
        self.rules = rules or []
        self.scripts: list[str] = []

    def run(self, script, *, timeout=900, on_line=None):
        self.scripts.append(script)
        for needle, rc, out in self.rules:
            if needle in script:
                return CommandResult(rc, out)
        return CommandResult(0, "")

    def ran(self, needle: str) -> bool:
        return any(needle in s for s in self.scripts)


def make_ctx(executor: Executor, family: str = "debian", **kw) -> tuple[Context, list[tuple[str, str]]]:
    log: list[tuple[str, str]] = []
    info = OSInfo("test", (), "Test OS", "1", family)
    return Context(executor, info, lambda lvl, txt: log.append((lvl, txt)), **kw), log


def shell_syntax_ok(script: str) -> tuple[bool, str]:
    """Проверка синтаксиса POSIX sh (dash, если есть - он строже bash)."""
    shell = "dash" if subprocess.run(["which", "dash"], capture_output=True).returncode == 0 else "sh"
    with tempfile.NamedTemporaryFile("w", suffix=".sh", delete=False, encoding="utf-8") as fh:
        fh.write(script)
    try:
        res = subprocess.run([shell, "-n", fh.name], capture_output=True, text=True)
        return res.returncode == 0, res.stderr
    finally:
        os.unlink(fh.name)


def make_stub_dir(stubs: dict[str, str]) -> Path:
    """Создаёт временную папку с исполняемыми заглушками команд."""
    folder = Path(tempfile.mkdtemp(prefix="las-stubs-"))
    for name, body in stubs.items():
        path = folder / name
        path.write_text("#!/bin/sh\n" + body + "\n")
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return folder


def env_with_stubs(folder: Path) -> dict:
    env = dict(os.environ)
    env["PATH"] = f"{folder}:{env['PATH']}"
    return env
