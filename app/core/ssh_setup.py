"""Автонастройка подключения по SSH с этого ПК к удалённому Linux.

Что делает функция:
 1. создаёт пару ключей ed25519 в папке ``data/ssh`` (если ещё нет);
 2. кладёт публичный ключ в ``~/.ssh/authorized_keys`` пользователя на сервере;
 3. проверяет вход по ключу (без пароля);
 4. по желанию - запрещает вход по паролю на сервере (только после успешной проверки);
 5. по желанию - добавляет удобный псевдоним в ``~/.ssh/config`` на этом ПК.

Пароль при этом нигде не сохраняется.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from shlex import quote

from ..paths import SSH_DIR
from .context import Context
from .executor import SSHExecutor
from .models import ConnectionFailed, SSHCredentials, StepFailed

# Допустимое имя пользователя Linux (защита от подстановки команд).
USER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9._-]*\$?$")

# Скрипт на сервере: кладёт публичный ключ в authorized_keys с правильными правами.
INSTALL_KEY = r"""
set -e
U=@USER@
H=$(getent passwd "$U" 2>/dev/null | cut -d: -f6)
[ -n "$H" ] || H=$(eval echo "~$U")
[ -d "$H" ] || { echo "Не найден домашний каталог пользователя $U"; exit 1; }
mkdir -p "$H/.ssh"; chmod 700 "$H/.ssh"
touch "$H/.ssh/authorized_keys"
grep -qxF -- @KEY@ "$H/.ssh/authorized_keys" || echo @KEY@ >> "$H/.ssh/authorized_keys"
chmod 600 "$H/.ssh/authorized_keys"
chown -R "$U":"$(id -gn "$U")" "$H/.ssh"
echo "Публичный ключ установлен в $H/.ssh/authorized_keys"
"""

# Скрипт на сервере: отключает вход по паролю отдельным файлом в sshd_config.d
# и откатывает изменение, если sshd -t находит ошибку.
DISABLE_PASSWORD = r"""
CFG=/etc/ssh/sshd_config
DROP=/etc/ssh/sshd_config.d/00-las-no-password.conf
if [ -d /etc/ssh/sshd_config.d ] && grep -Eq '^[[:space:]]*Include[[:space:]]+/etc/ssh/sshd_config\.d/' "$CFG"; then
  printf 'PasswordAuthentication no\n' > "$DROP"
  if sshd -t; then
    las_svc_do reload ssh sshd
    echo "Вход по паролю на сервере отключён."
  else
    rm -f "$DROP"
    echo "WARN: sshd -t нашёл ошибку, изменение откатил."
  fi
else
  echo "WARN: в sshd_config нет Include для sshd_config.d - автоматическое отключение пароля пропущено."
fi
"""


# Имя файла ключа зависит от пользователя, хоста и порта, чтобы ключи разных серверов не путались.
def key_path_for(creds: SSHCredentials) -> Path:
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", f"{creds.user}_{creds.host}_{creds.port}")
    return SSH_DIR / f"id_ed25519_{safe}"


# Создаёт пару ключей ed25519 на этом ПК, если её ещё нет (без парольной фразы).
def _ensure_local_key(ctx: Context, key: Path) -> None:
    if key.exists() and key.with_suffix(key.suffix + ".pub").exists():
        ctx.info(f"Использую существующий ключ {key.name}.")
        return
    if not shutil.which("ssh-keygen"):
        raise ConnectionFailed("Не найден ssh-keygen (входит в клиент OpenSSH).")
    key.parent.mkdir(parents=True, exist_ok=True)
    # В Windows скрываем чёрное окно консоли; на других системах флага нет.
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # флаг есть только в Windows
    res = subprocess.run(["ssh-keygen", "-t", "ed25519", "-N", "", "-C", "LinuxAutoSetup", "-f", str(key)],
                         capture_output=True, text=True, creationflags=flags, stdin=subprocess.DEVNULL)
    if res.returncode != 0:
        raise StepFailed("Не удалось создать ключ: " + (res.stderr or res.stdout).strip())
    ctx.ok(f"Создан ключ ed25519: {key.name}")


# Добавляет в ~/.ssh/config этого ПК удобный псевдоним сервера (один раз).
def _write_ssh_config(ctx: Context, creds: SSHCredentials, key: Path) -> None:
    config = Path.home() / ".ssh" / "config"
    alias = f"las-{creds.host}"
    config.parent.mkdir(parents=True, exist_ok=True)
    existing = config.read_text(encoding="utf-8", errors="replace") if config.exists() else ""
    if re.search(rf"^Host\s+{re.escape(alias)}\s*$", existing, re.MULTILINE):
        ctx.info(f"В {config} уже есть запись «{alias}».")
        return
    # Путь к ключу - с прямыми слэшами: в кавычках ssh_config обратный слэш - знак экранирования,
    # и сетевой путь, начинающийся с двух обратных слэшей, испортился бы; OpenSSH в Windows понимает «/».
    block = (f"\n# Создано LinuxAutoSetup\nHost {alias}\n    HostName {creds.host}\n"
             f"    User {creds.user}\n    Port {creds.port}\n"
             f'    IdentityFile "{key.as_posix()}"\n    IdentitiesOnly yes\n')
    with config.open("a", encoding="utf-8") as fh:
        fh.write(block)
    ctx.ok(f"Добавлен псевдоним: теперь можно подключаться командой «ssh {alias}».")


# Главная функция: ключ -> установка на сервер -> проверка входа -> (по желанию) отключение пароля.
def setup_ssh(ctx: Context, creds: SSHCredentials, opts: dict) -> SSHCredentials:
    """Выполняет настройку; возвращает параметры подключения уже с путём к ключу."""
    ctx.info("━━ Подключение по SSH ━━")
    if not USER_RE.match(creds.user):
        raise StepFailed("Недопустимое имя пользователя для автонастройки SSH.")

    key = key_path_for(creds)
    _ensure_local_key(ctx, key)
    pub = key.with_suffix(key.suffix + ".pub").read_text(encoding="utf-8").strip()

    # Подставляем имя и ключ через shlex.quote - так в скрипт не попадёт ничего лишнего.
    ctx.sh(INSTALL_KEY.replace("@USER@", quote(creds.user)).replace("@KEY@", quote(pub)))

    # Проверяем вход строго по ключу: без пароля и без запасных вариантов.
    test = SSHExecutor(SSHCredentials(creds.host, creds.user, "", creds.port, str(key)),
                       ctx.executor.known_hosts if isinstance(ctx.executor, SSHExecutor) else None)
    try:
        key_ok = test.check_login()
    finally:
        test.close()
    if not key_ok:
        raise StepFailed("Ключ установлен, но вход по ключу не сработал. Проверьте права на "
                         "~/.ssh и параметр PubkeyAuthentication на сервере.")
    ctx.ok("Вход по ключу работает.")

    # Пароль отключаем ТОЛЬКО после успешной проверки входа по ключу - чтобы не потерять доступ.
    if opts.get("disable_password"):
        ctx.sh(DISABLE_PASSWORD, check=False)
    if opts.get("write_config"):
        _write_ssh_config(ctx, creds, key)

    return SSHCredentials(creds.host, creds.user, creds.password, creds.port, str(key))
