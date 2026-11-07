"""Работа с WSL (Windows Subsystem for Linux). Доступно только в Windows 10/11.

Управляющие команды ``wsl.exe`` (список дистрибутивов, статус) выводят текст в
UTF-16, а команды внутри дистрибутива - в UTF-8; обе ситуации учтены.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from shlex import quote

from .context import Context
from .models import SetupError, StepFailed

# Показываем, если список из интернета получить не удалось.
# Запасной список дистрибутивов, если получить список из интернета не удалось.
FALLBACK_DISTROS = ["Ubuntu", "Ubuntu-24.04", "Ubuntu-22.04", "Debian",
                    "kali-linux", "openSUSE-Tumbleweed"]
# Допустимое имя пользователя Linux (строчные буквы, цифры, _ и -).
USER_RE = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")


# Мы в Windows?
def is_windows() -> bool:
    return os.name == "nt"


# Запущена ли программа от имени администратора (нужно для установки WSL).
def is_admin() -> bool:
    if not is_windows():
        return False
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())  # type: ignore[attr-defined]
    except Exception:
        return False


# wsl.exe выводит UTF-16 (в нём много нулевых байтов), внутри дистрибутива - UTF-8.
def _decode(raw: bytes) -> str:
    """Вывод wsl.exe бывает в UTF-16LE (содержит нулевые байты) или UTF-8."""
    if b"\x00" in raw:
        return raw.decode("utf-16-le", "replace").replace("﻿", "")
    return raw.decode("utf-8", "replace")


# Запускает wsl.exe и возвращает (код, текст); без консольного окна.
def run_wsl(args: list[str], timeout: int = 120) -> tuple[int, str]:
    """Запускает ``wsl.exe`` с аргументами и возвращает (код, текст)."""
    exe = shutil.which("wsl")
    if not exe:
        return 127, "wsl.exe не найден"
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # флаг есть только в Windows
    try:
        proc = subprocess.run([exe, *args], capture_output=True, timeout=timeout,
                              creationflags=flags, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return 124, "Время ожидания истекло"
    return proc.returncode, _decode(proc.stdout + proc.stderr).strip()


# WSL реально работает (а не просто лежит файл-заглушка).
def wsl_available() -> bool:
    """WSL установлен и работает (а не просто лежит заглушка wsl.exe)."""
    return is_windows() and run_wsl(["--status"], 30)[0] == 0


# Установленные дистрибутивы.
def list_installed() -> list[str]:
    rc, out = run_wsl(["--list", "--quiet"], 30)
    return [] if rc != 0 else [ln.strip() for ln in out.splitlines() if ln.strip()]


# Дистрибутивы, доступные для установки; при ошибке - запасной список.
def list_online() -> list[str]:
    """Дистрибутивы, доступные для установки (формат: NAME  FRIENDLY NAME)."""
    rc, out = run_wsl(["--list", "--online"], 60)
    names: list[str] = []
    seen_header = False
    for line in out.splitlines():
        parts = line.split()
        if not parts:
            continue
        if parts[0].upper() == "NAME":
            seen_header = True
            continue
        if seen_header:
            names.append(parts[0])
    return names if rc == 0 and names else list(FALLBACK_DISTROS)


# Инструкция для пользователя, если WSL установить не удалось (показывается в окне ошибки).
HOW_TO_FIX_WSL = (
    "Что сделать, чтобы исправить:\n"
    "1. Нажмите Win+R, введите  optionalfeatures  и нажмите Enter.\n"
    "2. В окне «Компоненты Windows» отметьте флажками «Платформа виртуальной машины» и "
    "«Подсистема Windows для Linux», нажмите OK и дождитесь окончания.\n"
    "3. Перезагрузите компьютер.\n"
    "4. Включите виртуализацию в BIOS/UEFI (Intel VT-x / AMD-V / SVM Mode), если она выключена: "
    "проверьте в Диспетчере задач → Производительность → ЦП → «Виртуализация: включено».\n"
    "5. Запустите программу (run.bat) «От имени администратора» и повторите настройку.\n"
    "Если не помогло: откройте PowerShell от имени администратора и выполните  wsl --install --no-distribution  - "
    "он покажет точную причину."
)


# Проверяет WSL и дистрибутив; при отсутствии - устанавливает.
# ctx_log - функция журнала (уровень, текст). Контекст ОС ещё не нужен:
# Linux внутри может быть не установлен.
def ensure_wsl_and_distro(ctx_log, distro: str, wsl_version: str) -> None:
    log = ctx_log
    log("info", "━━ Установка WSL ━━")
    if not is_windows():
        raise SetupError("WSL существует только в Windows. Эта вкладка недоступна на вашей системе.")

    # Шаг 1: WSL уже работает или его нужно установить.
    if wsl_available():
        log("ok", "WSL установлен.")
    else:
        log("info", "WSL не установлен - устанавливаю компонент WSL…")
        if not is_admin():
            log("warn", "Программа запущена не от имени администратора - установка WSL может не пройти. "
                        "Перезапустите run.bat через «Запуск от имени администратора».")
        rc, out = run_wsl(["--install", "--no-distribution"], 1800)
        for line in out.splitlines():
            log("out", line)
        if rc != 0:
            raise StepFailed(f"Не удалось установить WSL (код {rc}).\n\n" + HOW_TO_FIX_WSL)
        log("warn", "Компонент WSL установлен. Обычно требуется ПЕРЕЗАГРУЗКА Windows - "
                    "после неё запустите настройку ещё раз.")

    # Шаг 2: версия WSL по умолчанию (1 или 2).
    if wsl_version in ("1", "2"):
        run_wsl(["--set-default-version", wsl_version], 60)
        log("info", f"Версия WSL по умолчанию: {wsl_version}.")

    # Шаг 3: установка дистрибутива, если его ещё нет.
    if distro in list_installed():
        log("ok", f"Дистрибутив {distro} уже установлен.")
        return
    log("info", f"Устанавливаю дистрибутив {distro} (скачивание может занять несколько минут)…")
    rc, out = run_wsl(["--install", "-d", distro, "--no-launch"], 3600)
    for line in out.splitlines():
        log("out", line)
    if distro not in list_installed():
        raise StepFailed(f"Дистрибутив {distro} не установился (код {rc}). Если WSL только что "
                         "установлен - перезагрузите Windows и повторите.")
    log("ok", f"Дистрибутив {distro} установлен.")


# Скрипт внутри WSL: создаёт пользователя, задаёт пароль, добавляет в sudo/wheel
# и прописывает его пользователем по умолчанию в /etc/wsl.conf.
CREATE_USER = r"""
set -e
U=@USER@
if ! id "$U" >/dev/null 2>&1; then
  if las_has useradd; then useradd -m -s /bin/bash "$U"; else adduser -D -s /bin/sh "$U"; fi
fi
printf '%s\n' @CRED@ | chpasswd
for g in sudo wheel; do
  if getent group "$g" >/dev/null 2>&1; then
    if las_has usermod; then usermod -aG "$g" "$U"; else addgroup "$U" "$g"; fi
    break
  fi
done
touch /etc/wsl.conf
if grep -q '^\[user\]' /etc/wsl.conf; then
  if grep -q '^default=' /etc/wsl.conf; then sed -i "s/^default=.*/default=$U/" /etc/wsl.conf
  else sed -i "/^\[user\]/a default=$U" /etc/wsl.conf; fi
else
  printf '\n[user]\ndefault=%s\n' "$U" >> /etc/wsl.conf
fi
echo "Пользователь $U создан и назначен пользователем по умолчанию."
"""

# Скрипт внутри WSL: включает systemd в /etc/wsl.conf (после перезапуска WSL).
ENABLE_SYSTEMD = r"""
touch /etc/wsl.conf
if grep -Eq '^systemd[[:space:]]*=[[:space:]]*true' /etc/wsl.conf; then
  echo "systemd уже включён в /etc/wsl.conf."
else
  if grep -q '^\[boot\]' /etc/wsl.conf; then sed -i '/^\[boot\]/a systemd=true' /etc/wsl.conf
  else printf '\n[boot]\nsystemd=true\n' >> /etc/wsl.conf; fi
  echo "systemd включён в /etc/wsl.conf (вступит в силу после перезапуска WSL)."
fi
"""


# Проверка имени и пароля пользователя до запуска.
def validate_user(name: str, password: str, confirm: str) -> str | None:
    """Возвращает текст ошибки или None, если данные корректны."""
    if not USER_RE.match(name):
        return ("Имя пользователя: строчные латинские буквы, цифры, «_» и «-», "
                "первый символ - буква или «_», не длиннее 32 символов.")
    if not password:
        return "Пароль не может быть пустым."
    if any(ch in password for ch in "\r\n\x00"):
        return "Пароль не должен содержать переводы строк."
    if password != confirm:
        return "Пароль и подтверждение не совпадают."
    return None


# Создаёт пользователя в WSL (значения экранируются через shlex.quote).
def create_user(ctx: Context, name: str, password: str) -> None:
    ctx.info("━━ Пользователь WSL ━━")
    err = validate_user(name, password, password)
    if err:
        raise StepFailed(err)
    ctx.sh(CREATE_USER.replace("@USER@", quote(name)).replace("@CRED@", quote(f"{name}:{password}")))
    ctx.ok(f"Пользователь {name} создан.")


# Включает systemd; True - если нужен перезапуск.
def enable_systemd(ctx: Context) -> bool:
    """Включает systemd; возвращает True, если нужен перезапуск WSL."""
    ctx.info("━━ systemd в WSL ━━")
    res = ctx.sh(ENABLE_SYSTEMD)
    return "вступит в силу" in res.out


# Останавливает дистрибутив, чтобы wsl.conf применился при следующем запуске.
def restart_distro(ctx: Context, distro: str) -> None:
    """Останавливает дистрибутив, чтобы следующий запуск применил wsl.conf."""
    rc, _ = run_wsl(["--terminate", distro], 60)
    if rc == 0:
        ctx.ok(f"Дистрибутив {distro} остановлен - systemd заработает при следующем запуске.")
    else:
        ctx.warn("Перезапустите WSL вручную командой: wsl --shutdown")
