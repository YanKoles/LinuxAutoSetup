"""Работа с WSL (Windows Subsystem for Linux). Доступно только в Windows 10/11.

Управляющие команды ``wsl.exe`` (список дистрибутивов, статус) выводят текст в
UTF-16, а команды внутри дистрибутива - в UTF-8; обе ситуации учтены.
"""
from __future__ import annotations

import os
import re
import shutil
import sqlite3
import subprocess
from shlex import quote

from . import userdb
from .context import Context
from .models import SetupError, StepFailed

# Запасной список дистрибутивов, если получить список из интернета не удалось.
FALLBACK_DISTROS = ["Ubuntu", "Ubuntu-24.04", "Ubuntu-22.04", "Debian",
                    "kali-linux", "openSUSE-Tumbleweed"]
# Допустимое имя пользователя WSL: латинские буквы в любом регистре, кириллица, цифры,
# «_» и «-». Первый символ - буква или «_», длина - до 32 символов.
USER_RE = re.compile(r"^[A-Za-zА-Яа-яЁё_][A-Za-zА-Яа-яЁё0-9_-]{0,31}$")
# Классическое «строчное» имя, которое shadow-utils принимает без --badname.
CLASSIC_USER_RE = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")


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


# Установлен ли дистрибутив. Регистр не учитывается: «ubuntu» и «Ubuntu» для wsl.exe - одно и то же,
# а пользователь может ввести имя вручную.
def is_installed(distro: str) -> bool:
    return distro.lower() in (name.lower() for name in list_installed())


# Разбирает вывод `wsl --list --verbose`: имя дистрибутива -> версия WSL ("1" или "2").
def parse_versions(out: str) -> dict[str, str]:
    """Возвращает {имя: версия} из таблицы `wsl --list --verbose`."""
    versions: dict[str, str] = {}
    for line in out.splitlines():
        parts = line.replace("*", " ", 1).split()
        if len(parts) >= 3 and parts[-1] in ("1", "2"):
            versions[parts[0]] = parts[-1]
    return versions


# Версия WSL выбранного дистрибутива ("1" или "2"); None - если узнать не удалось.
def distro_version(distro: str) -> str | None:
    """Возвращает версию WSL дистрибутива (1 или 2) или None."""
    rc, out = run_wsl(["--list", "--verbose"], 30)
    if rc != 0:
        return None
    for name, version in parse_versions(out).items():
        if name.lower() == distro.lower():
            return version
    return None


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
    "5. Запустите программу (LinuxAutoSetup.exe или run.bat) «От имени администратора» и повторите.\n"
    "Если не помогло: откройте PowerShell от имени администратора и выполните  wsl --install --no-distribution  - "
    "он покажет точную причину."
)


# Почему в WSL 1 не работают systemd и службы и как перевести дистрибутив в WSL 2.
def wsl1_message(distro: str) -> str:
    return (
        f"Дистрибутив «{distro}» работает в WSL 1, а для systemd и служб нужен WSL 2. Версия WSL по умолчанию 2 действует только на новые дистрибутивы.\n\n"
        "Как перевести дистрибутив в WSL 2:\n"
        "1. Включите функцию «Установка WSL и дистрибутива» и выберите «Версия WSL» = 2 - "
        "программа переведёт дистрибутив сама.\n"
        f"2. Либо выполните в PowerShell от имени администратора: wsl --set-version {distro} 2\n"
        "3. Дождитесь окончания преобразования (может занять несколько минут) и повторите настройку.\n\n"
        "Если преобразование не удаётся - включите виртуализацию в BIOS/UEFI "
        "(Intel VT-x / AMD-V / SVM Mode)."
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
                        "Перезапустите программу через «Запуск от имени администратора».")
        rc, out = run_wsl(["--install", "--no-distribution"], 1800)
        for line in out.splitlines():
            log("out", line)
        if rc != 0:
            raise StepFailed(f"Не удалось установить WSL (код {rc}).\n\n" + HOW_TO_FIX_WSL)
        log("warn", "Компонент WSL установлен. Обычно требуется ПЕРЕЗАГРУЗКА Windows - "
                    "после неё запустите настройку ещё раз.")

    # Шаг 2: версия WSL по умолчанию (1 или 2).
    if wsl_version in ("1", "2"):
        rc, out = run_wsl(["--set-default-version", wsl_version], 60)
        if rc == 0:
            log("info", f"Версия WSL по умолчанию для новых дистрибутивов: {wsl_version}.")
        else:
            log("warn", f"Не удалось установить версию WSL по умолчанию {wsl_version} "
                        f"(код {rc}): {out}")

    # Шаг 3: установка дистрибутива, если его ещё нет.
    if is_installed(distro):
        log("ok", f"Дистрибутив {distro} уже установлен.")
    else:
        log("info", f"Устанавливаю дистрибутив {distro} (скачивание может занять несколько минут)…")
        rc, out = run_wsl(["--install", "-d", distro, "--no-launch"], 3600)
        for line in out.splitlines():
            log("out", line)
        if not is_installed(distro):
            raise StepFailed(f"Дистрибутив {distro} не установился (код {rc}). Если WSL только что "
                             "установлен - перезагрузите Windows и повторите.")
        log("ok", f"Дистрибутив {distro} установлен.")

    # Шаг 4: выбранный дистрибутив делаем дистрибутивом WSL по умолчанию, чтобы
    # команда wsl и ярлык запускали именно его, а не ранее установленный Ubuntu.
    rc, out = run_wsl(["--set-default", distro], 60)
    if rc == 0:
        log("ok", f"Дистрибутив {distro} назначен дистрибутивом WSL по умолчанию.")
    else:
        log("warn", f"Не удалось назначить дистрибутив {distro} по умолчанию "
                    f"(код {rc}): {out}")

    # Шаг 5: выбрана версия 2, а дистрибутив остался в WSL 1 - преобразуем его.
    if wsl_version == "2" and distro_version(distro) == "1":
        log("info", f"Дистрибутив {distro} работает в WSL 1, а выбрана версия WSL 2 - "
                    "преобразую в WSL 2 (это может занять несколько минут)…")
        rc, out = run_wsl(["--set-version", distro, "2"], 3600)
        for line in out.splitlines():
            log("out", line)
        if distro_version(distro) != "2":
            raise StepFailed(
                f"Не удалось перевести дистрибутив {distro} в WSL 2 (код {rc}).\n"
                "Проверьте, что виртуализация включена в BIOS/UEFI (Intel VT-x / AMD-V / SVM Mode), "
                f"и выполните в PowerShell: wsl --set-version {distro} 2")
        log("ok", f"Дистрибутив {distro} переведён в WSL 2.")


# Скрипт внутри WSL: создаёт пользователя, задаёт пароль, добавляет в sudo/wheel
# и прописывает его пользователем по умолчанию в /etc/wsl.conf.
# @SUDO@ заменяется на SUDO_BLOCK (выдать права sudo) или NO_SUDO (флажок снят).
CREATE_USER = r"""
set -e
U=@USER@
if ! id "$U" >/dev/null 2>&1; then
  if las_has useradd; then @USERADD@; else adduser -D -s /bin/sh "$U"; fi
fi
printf '%s\n' @CRED@ | chpasswd
@SUDO@
touch /etc/wsl.conf
if grep -q '^\[user\]' /etc/wsl.conf; then
  if grep -q '^default=' /etc/wsl.conf; then sed -i "s/^default=.*/default=$U/" /etc/wsl.conf
  else sed -i "/^\[user\]/a default=$U" /etc/wsl.conf; fi
else
  printf '\n[user]\ndefault=%s\n' "$U" >> /etc/wsl.conf
fi
echo "Пользователь $U создан и назначен пользователем по умолчанию."
"""

# Фрагмент скрипта: добавить пользователя в первую существующую группу
# администраторов - sudo (Debian/Ubuntu) или wheel (AlmaLinux, Fedora, Arch, SUSE).
SUDO_BLOCK = r"""
for g in sudo wheel; do
  if getent group "$g" >/dev/null 2>&1; then
    if las_has usermod; then usermod -aG "$g" "$U"; else addgroup "$U" "$g"; fi
    echo "Пользователь $U добавлен в группу $g (права sudo)."
    break
  fi
done
"""

# Тот же шаг, когда флажок «Выдать права sudo» снят: группа не меняется.
NO_SUDO = 'echo "Права sudo не выданы (флажок снят)."'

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

# Скрипт ожидания загрузки systemd после перезапуска WSL (до @SECONDS@ секунд).
WAIT_SYSTEMD = r"""
i=0
while [ "$i" -lt @SECONDS@ ]; do
  if las_systemd; then
    state=$(systemctl is-system-running 2>/dev/null || true)
    case "$state" in
      running|degraded) echo "systemd запущен ($state)."; exit 0 ;;
    esac
  fi
  sleep 1
  i=$((i + 1))
done
echo "WARN: systemd не запустился за @SECONDS@ секунд."
exit 1
"""


# Работает ли systemd в WSL прямо сейчас (а не только прописан в /etc/wsl.conf).
def systemd_running(ctx: Context) -> bool:
    """True, если systemd уже работает (PID 1) в данный момент."""
    res = ctx.sh("las_systemd && echo LAS_SYSTEMD_OK", check=False, quiet=True)
    return "LAS_SYSTEMD_OK" in res.out


# Ждёт, пока systemd завершит загрузку после перезапуска дистрибутива.
def wait_systemd(ctx: Context, seconds: int = 90) -> bool:
    """Ждёт готовности systemd; False - если он так и не запустился."""
    script = WAIT_SYSTEMD.replace("@SECONDS@", str(seconds))
    if ctx.sh(script, check=False, timeout=seconds + 60).ok:
        return True
    ctx.warn("systemd не запустился. Выполните в PowerShell wsl --shutdown и повторите настройку.")
    return False


# Проверка имени и пароля пользователя до запуска.
def validate_user(name: str, password: str, confirm: str) -> str | None:
    """Возвращает текст ошибки или None, если данные корректны."""
    if not USER_RE.match(name):
        return ("Имя пользователя: латинские буквы (заглавные и строчные) или кириллица, "
                "цифры, «_» и «-»; первый символ - буква или «_», не длиннее 32 символов.")
    if not password:
        return "Пароль не может быть пустым."
    if any(ch in password for ch in "\r\n\x00"):
        return "Пароль не должен содержать переводы строк."
    if password != confirm:
        return "Пароль и подтверждение не совпадают."
    return None


# Команда useradd: для имён с заглавными буквами или кириллицей нужен --badname,
# иначе shadow-utils ответит «invalid user name».
def useradd_command(name: str) -> str:
    """Возвращает команду useradd для имени (с --badname для нестандартных имён)."""
    flag = "" if CLASSIC_USER_RE.match(name) else "--badname "
    return f'useradd {flag}-m -s /bin/bash "$U"'


# Создаёт пользователя в WSL (значения экранируются через shlex.quote).
# sudo=False - пользователь создаётся, но в группу администраторов не добавляется.
def create_user(ctx: Context, name: str, password: str, sudo: bool = True) -> None:
    ctx.info("━━ Пользователь WSL ━━")
    err = validate_user(name, password, password)
    if err:
        raise StepFailed(err)
    script = (CREATE_USER.replace("@USER@", quote(name))
              .replace("@CRED@", quote(f"{name}:{password}"))
              .replace("@USERADD@", useradd_command(name))
              .replace("@SUDO@", SUDO_BLOCK if sudo else NO_SUDO))
    ctx.sh(script)
    ctx.ok(f"Пользователь {name} создан" + (" и добавлен в группу администраторов." if sudo
                                               else " без прав sudo."))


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


# Удаляет выбранные дистрибутивы WSL по очереди, затем (при remove_wsl=True) саму WSL.
def remove_distributions(log, names: list[str], remove_wsl: bool = False) -> None:
    """Удаляет выбранные дистрибутивы по очереди; remove_wsl - затем wsl --uninstall."""
    installed = list_installed()
    if remove_wsl:
        chosen = list(installed)
        log("info", "Флажок «Удалить WSL полностью»: удаляю все дистрибутивы по очереди: "
                    + (", ".join(chosen) if chosen else "их нет") + ".")
    else:
        by_lower = {name.lower(): name for name in installed}
        chosen = []
        for name in names:
            actual = by_lower.get(str(name).strip().lower())
            if actual is None:
                log("warn", f"Дистрибутив «{name}» не найден - пропускаю.")
            elif actual not in chosen:
                chosen.append(actual)
        if not chosen:
            raise StepFailed("Ни один из выбранных дистрибутивов WSL не найден - удалять нечего.")

    failures: list[str] = []
    for index, name in enumerate(chosen, 1):
        log("info", f"Удаляю дистрибутив {name} ({index} из {len(chosen)})…")
        rc, out = run_wsl(["--unregister", name], 900)
        for line in out.splitlines():
            log("out", line)
        if rc != 0 or is_installed(name):
            failures.append(name)
            log("err", f"Не удалось удалить дистрибутив {name} (код {rc}).")
            continue
        log("ok", f"Дистрибутив {name} удалён.")
        try:
            saved = userdb.delete_distro(name)
        except (sqlite3.Error, OSError) as exc:
            log("warn", f"Сохранённые данные пользователей {name} удалить не удалось: {exc}")
        else:
            if saved:
                log("info", f"Удалены сохранённые данные пользователей {name}: записей {saved}.")

    if failures:
        raise StepFailed("Не удалось удалить дистрибутивы: " + ", ".join(failures) + ".")

    if remove_wsl:
        if not is_admin():
            log("warn", "Для удаления WSL обычно нужны права администратора. Запустите программу "
                        "через «Запуск от имени администратора», если удаление не сработает.")
        log("info", "Останавливаю WSL (wsl --shutdown) и удаляю подсистему (wsl --uninstall)…")
        run_wsl(["--shutdown"], 60)
        rc, out = run_wsl(["--uninstall"], 900)
        for line in out.splitlines():
            log("out", line)
        if rc != 0:
            raise StepFailed(f"Не удалось удалить WSL (код {rc}). Закройте все окна WSL и повторите "
                             "от имени администратора.")
        log("ok", "Подсистема WSL удалена. Компоненты Windows «Подсистема Windows для Linux» и "
                  "«Платформа виртуальной машины» при необходимости отключите вручную в «Компонентах Windows».")
    log("ok", "Удаление завершено.")
