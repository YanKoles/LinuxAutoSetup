"""Пути проекта.

Программа переносная: всё, что она создаёт во время работы (ключи SSH,
настройки, логи), лежит в папке ``data`` рядом с кодом, а не в профиле
пользователя. Скопировал папку целиком - перенёс программу вместе с данными.
"""
from __future__ import annotations

from pathlib import Path

# Корень программы: папка, где лежит каталог app (на уровень выше этого файла).
APP_ROOT = Path(__file__).resolve().parent.parent
# Рабочие данные: всё создаётся внутри папки программы - так её можно переносить целиком.
DATA_DIR = APP_ROOT / "data"
SSH_DIR = DATA_DIR / "ssh"
LOG_DIR = DATA_DIR / "logs"
# Папка с документацией; из неё программа показывает инструкции.
DOCS_DIR = APP_ROOT / "docs"
# Файл настроек (без паролей) и список известных SSH-хостов.
SETTINGS_FILE = DATA_DIR / "settings.json"
KNOWN_HOSTS_FILE = SSH_DIR / "known_hosts"
# Файл-замок: не даёт запустить вторую копию программы одновременно.
LOCK_FILE = DATA_DIR / "app.lock"


# Создаёт рабочие папки, если их ещё нет.
def ensure_data_dirs() -> None:
    for folder in (DATA_DIR, SSH_DIR, LOG_DIR):
        folder.mkdir(parents=True, exist_ok=True)
    # Рабочие данные (ключи SSH, журналы с адресами серверов) доступны только владельцу.
    for folder in (DATA_DIR, SSH_DIR, LOG_DIR):
        try:
            folder.chmod(0o700)
        except OSError:  # например, файловая система без прав POSIX
            pass
