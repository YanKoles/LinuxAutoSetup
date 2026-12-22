"""Исполнители команд.

Все сервисы настраиваются одинаково: ядро формирует sh-скрипт и передаёт его
исполнителю. Исполнитель знает только, КАК донести скрипт до нужной машины:

* ``SSHExecutor``   - удалённый Linux по SSH (системный OpenSSH, без сторонних
  библиотек Python, поэтому программа остаётся переносимой);
* ``WSLExecutor``   - дистрибутив WSL на этом же компьютере с Windows;
* ``ShellExecutor`` - локальный ``sh`` (для тестов и отладки).

Скрипт отправляется через stdin, поэтому не нужно ничего экранировать, а
пароли не видны в списке процессов.
"""
from __future__ import annotations

import os
import shlex
import stat
import subprocess
import sys
import tempfile
import threading
from abc import ABC, abstractmethod
from collections.abc import Callable
from pathlib import Path

from .models import (AuthFailed, CommandResult, ConnectionFailed, NotRoot,
                     SSHCredentials)

# Функция, получающая очередную строку вывода.
LineCallback = Callable[[str], None]

# Скрипт приходит в stdin, но НЕ исполняется прямо из него: иначе любая команда
# внутри (apt-get, systemctl, mysql ...) может прочитать остаток скрипта из stdin.
# Поэтому сначала он сохраняется во временный файл, а запускается уже с
# закрытым stdin.
BOOT_ROOT = ('f=$(mktemp) || exit 97; cat > "$f"; sh "$f" </dev/null; '
             'rc=$?; rm -f "$f"; exit $rc')

# То же для пользователя без root. Первая строка stdin - пароль для sudo: он
# передаётся в sudo по каналу и не попадает в аргументы процессов.
BOOT_SUDO = ('IFS= read -r LAS_PW; f=$(mktemp) || exit 97; cat > "$f"; '
             'printf "%s\\n" "$LAS_PW" | sudo -S -p "" sh "$f"; rc=$?; rm -f "$f"; exit $rc')


# Удалённой оболочке команда передаётся одной строкой - экранируем её целиком.
def _remote(body: str) -> str:
    """Оборачивает тело в ``sh -c '...'`` для передачи удалённой оболочке."""
    return "sh -c " + shlex.quote(body)


# Запускает процесс и читает его вывод по строкам, пока он работает (живой журнал).
def stream_process(argv: list[str], stdin_text: str = "", env: dict | None = None,
                   timeout: int = 900, on_line: LineCallback | None = None) -> CommandResult:
    """Запускает процесс, подаёт stdin и построчно отдаёт вывод в ``on_line``."""
    kwargs: dict = {}
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, env=env, **kwargs)
    timed_out = threading.Event()

    def _kill() -> None:
        timed_out.set()
        proc.kill()

    # Таймер убивает процесс, если он работает дольше допустимого.
    timer = threading.Timer(timeout, _kill)
    timer.start()

    # Запись stdin - в отдельном потоке, чтобы большой скрипт не блокировал чтение вывода.
    def _feed() -> None:  # отдельный поток: большой скрипт не должен вешать чтение
        try:
            assert proc.stdin is not None
            proc.stdin.write(stdin_text.encode("utf-8"))
            proc.stdin.close()
        except (BrokenPipeError, OSError):
            pass

    threading.Thread(target=_feed, daemon=True).start()
    lines: list[str] = []
    try:
        assert proc.stdout is not None
        for raw in iter(proc.stdout.readline, b""):
            line = raw.decode("utf-8", "replace").rstrip("\r\n").replace("\x00", "")
            lines.append(line)
            if on_line:
                on_line(line)
        proc.wait()
    finally:
        timer.cancel()
        if proc.stdout:
            proc.stdout.close()
    return CommandResult(proc.returncode, "\n".join(lines), timed_out.is_set())


# Базовый интерфейс исполнителя.
class Executor(ABC):
    """Общий интерфейс: выполнить sh-скрипт на целевой машине."""

    label = ""

    @abstractmethod
    def run(self, script: str, *, timeout: int = 900,
            on_line: LineCallback | None = None) -> CommandResult:
        ...


# Локальный исполнитель (для тестов).
class ShellExecutor(Executor):
    """Локальный sh. Используется в тестах (с подменой PATH на заглушки)."""

    label = "локальный shell"

    def __init__(self, env: dict | None = None) -> None:
        self.env = env

    def run(self, script, *, timeout=900, on_line=None):
        return stream_process(["sh", "-c", BOOT_ROOT], script, self.env, timeout, on_line)


# Исполнитель для WSL: через wsl.exe.
class WSLExecutor(Executor):
    """Выполняет скрипты внутри дистрибутива WSL от имени root.

    wsl.exe по-разному обрабатывает кавычки, поэтому используем две простые
    команды без спецсимволов: сначала кладём скрипт в файл, затем запускаем его.
    """

    SCRIPT_PATH = "/tmp/las-run.sh"

    def __init__(self, distro: str) -> None:
        self.distro = distro
        self.label = f"WSL ({distro})"

    # Собирает команду wsl.exe: выбранный дистрибутив, пользователь root.
    def _wsl(self, *command: str) -> list[str]:
        return ["wsl.exe", "-d", self.distro, "-u", "root", "-e", *command]

    def run(self, script, *, timeout=900, on_line=None):
        # umask 077 - скрипт может содержать пароль, другие пользователи WSL его не прочтут;
        # первая строка удаляет файл сразу при старте (shell уже держит его открытым).
        script = f"rm -f {self.SCRIPT_PATH}\n{script}"
        try:
            put = stream_process(self._wsl("sh", "-c", f"umask 077; cat > {self.SCRIPT_PATH}"),
                                 script, None, 60)
            if put.rc != 0:
                return put
            return stream_process(self._wsl("sh", self.SCRIPT_PATH), "", None, timeout, on_line)
        except FileNotFoundError as exc:
            raise ConnectionFailed("wsl.exe не найден: WSL доступен только в Windows 10/11.") from exc


# SSH_ASKPASS требует исполняемый файл: делаем маленькую обёртку над askpass.py.
# В самой обёртке НЕТ путей: пути к Python и к askpass.py передаются через переменные
# окружения LAS_PY и LAS_ASKPASS_SCRIPT. Так обёртка остаётся чистым ASCII и работает,
# даже если в путях есть кириллица или пробелы (например, «C:\\Users\\Админ\\...»):
# cmd.exe читает .cmd-файлы в кодировке консоли и испортил бы такие буквы.
def _make_askpass_wrapper(folder: Path) -> Path:
    if os.name == "nt":
        wrapper = folder / "askpass.cmd"
        wrapper.write_text('@echo off\r\n"%LAS_PY%" "%LAS_ASKPASS_SCRIPT%"\r\n', encoding="ascii")
    else:
        wrapper = folder / "askpass.sh"
        wrapper.write_text('#!/bin/sh\nexec "$LAS_PY" "$LAS_ASKPASS_SCRIPT"\n', encoding="ascii")
        wrapper.chmod(wrapper.stat().st_mode | stat.S_IXUSR)
    return wrapper


# Что запускать в роли askpass: (программа, аргумент).
#   * из .exe - сам LinuxAutoSetup.exe с ключом --askpass;
#   * из исходников - python.exe (у pythonw.exe нет stdout) и скрипт askpass.py.
def _askpass_command() -> tuple[str, str]:
    if getattr(sys, "frozen", False):
        return sys.executable, "--askpass"
    python = Path(sys.executable)
    if python.name.lower() == "pythonw.exe":
        python = python.with_name("python.exe")
    return str(python), str(Path(__file__).with_name("askpass.py"))


# Исполнитель по SSH: использует системный клиент ssh, пароль подставляется через SSH_ASKPASS.
class SSHExecutor(Executor):
    """Выполняет скрипты на удалённом Linux через системный ``ssh``."""

    def __init__(self, creds: SSHCredentials, known_hosts: Path | None = None) -> None:
        self.creds = creds
        self.known_hosts = known_hosts
        self.label = f"{creds.user}@{creds.host}:{creds.port}"
        # None - ещё не проверяли; False - вошли как root; True - нужен sudo.
        self._use_sudo: bool | None = None  # неизвестно, пока не вызван probe()
        self._tmp = tempfile.TemporaryDirectory(prefix="las-askpass-")
        self._askpass: Path | None = None

    # ---------- построение команды ssh ----------
    # Параметры ssh: порт, тайм-ауты, файл known_hosts, ключ; без пароля - режим BatchMode.
    def _argv(self, remote_cmd: str) -> list[str]:
        c = self.creds
        argv = ["ssh", "-p", str(c.port), "-o", "LogLevel=ERROR",
                "-o", "StrictHostKeyChecking=accept-new",
                "-o", "ConnectTimeout=15", "-o", "NumberOfPasswordPrompts=1",
                "-o", "ServerAliveInterval=30"]
        if self.known_hosts:
            argv += ["-o", f"UserKnownHostsFile={self.known_hosts}"]
        if c.key_path:
            argv += ["-i", c.key_path, "-o", "IdentitiesOnly=yes"]
        if not c.password:  # без пароля интерактивный запрос невозможен
            argv += ["-o", "BatchMode=yes"]
        argv += [f"{c.user}@{c.host}", remote_cmd]
        return argv

    # Окружение процесса ssh: пароль передаётся только через переменную, не через аргументы.
    def _env(self) -> dict:
        env = dict(os.environ)
        if self.creds.password:
            if self._askpass is None:
                self._askpass = _make_askpass_wrapper(Path(self._tmp.name))
            askpass_program, askpass_arg = _askpass_command()
            env.update(SSH_ASKPASS=str(self._askpass), SSH_ASKPASS_REQUIRE="force",
                       DISPLAY=env.get("DISPLAY", "las:0"),
                       LAS_PY=askpass_program, LAS_ASKPASS_SCRIPT=askpass_arg,
                       LAS_SSH_PASSWORD=self.creds.password)
        return env

    # Один запуск ssh; если ssh не установлен - понятное сообщение.
    def _raw(self, remote_cmd: str, stdin_text: str, timeout: int,
             on_line: LineCallback | None) -> CommandResult:
        try:
            return stream_process(self._argv(remote_cmd), stdin_text, self._env(), timeout, on_line)
        except FileNotFoundError as exc:
            raise ConnectionFailed(
                "Не найден клиент OpenSSH (команда ssh). Установите его: в Windows - "
                "«Параметры → Приложения → Дополнительные компоненты → Клиент OpenSSH», "
                "в Linux - пакет openssh-client.") from exc

    # Код 255 - ошибка самого ssh; превращаем её в понятное исключение.
    @staticmethod
    def _raise_for_ssh_failure(res: CommandResult) -> None:
        """rc=255 - ошибка самого ssh (до выполнения скрипта): классифицируем её."""
        if res.rc != 255:
            return
        low = res.out.lower()
        if "permission denied" in low:
            raise AuthFailed("Сервер отклонил логин или пароль (либо такого пользователя нет).")
        if "host key verification failed" in low or "remote host identification has changed" in low:
            raise ConnectionFailed("Ключ сервера изменился. Если сервер переустанавливали, "
                                   "удалите его строку из data/ssh/known_hosts.")
        raise ConnectionFailed("Не удалось подключиться по SSH: " + (res.out.strip() or "нет ответа"))

    # ---------- публичный интерфейс ----------
    # Определяет, под кем работаем: root или обычный пользователь с sudo.
    def probe(self) -> None:
        """Проверяет подключение и права: root напрямую либо через sudo."""
        res = self._raw("id -u", "", 40, None)
        self._raise_for_ssh_failure(res)
        if res.timed_out:
            raise ConnectionFailed("Сервер не ответил вовремя.")
        if res.out.strip().splitlines()[-1:] == ["0"]:
            self._use_sudo = False
            return
        self._use_sudo = True
        check = self._raw(_remote(BOOT_SUDO), self.creds.password + "\nid -u\n", 40, None)
        self._raise_for_ssh_failure(check)
        if check.out.strip().splitlines()[-1:] != ["0"]:
            raise NotRoot(f"У пользователя «{self.creds.user}» нет прав root и не работает sudo.")

    # Быстрая проверка входа (используется для проверки входа по ключу).
    def check_login(self) -> bool:
        """Проверяет, что вход с текущими данными (например, только по ключу) работает."""
        res = self._raw("echo las-ok", "", 30, None)
        return res.rc == 0 and "las-ok" in res.out

    def run(self, script, *, timeout=900, on_line=None):
        if self._use_sudo is None:
            self.probe()
        if self._use_sudo:
            res = self._raw(_remote(BOOT_SUDO), self.creds.password + "\n" + script, timeout, on_line)
        else:
            res = self._raw(_remote(BOOT_ROOT), script, timeout, on_line)
        self._raise_for_ssh_failure(res)
        return res

    def close(self) -> None:
        self._tmp.cleanup()
