"""Пути проекта.

Программа переносная: всё, что она создаёт во время работы (ключи SSH и
настройки - в папке ``data``, журналы - в ``Logs``), лежит рядом с кодом, а не
в профиле пользователя. Скопировал папку целиком - перенёс программу с данными.
"""
from __future__ import annotations

import sys
from pathlib import Path

# Программа запущена как собранный LinuxAutoSetup.exe (PyInstaller), а не из исходников?
FROZEN = bool(getattr(sys, "frozen", False))

# Корень программы - папка, рядом с которой создаётся data/:
#   * из исходников - папка, где лежит каталог app (на уровень выше этого файла);
#   * из .exe - папка, где лежит сам .exe (а НЕ временная папка распаковки,
#     иначе настройки и ключи пропадали бы после каждого закрытия программы).
APP_ROOT = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parent.parent
# Где лежат файлы, упакованные внутрь .exe (документация); у исходников - тот же корень.
BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", APP_ROOT))
# Рабочие данные: всё создаётся внутри папки программы - так её можно переносить целиком.
DATA_DIR = APP_ROOT / "data"
SSH_DIR = DATA_DIR / "ssh"
LOG_DIR = APP_ROOT / "Logs"
# Папка с документацией; из неё программа показывает инструкции.
DOCS_DIR = BUNDLE_DIR / "docs"
# Файл настроек (без паролей) и список известных SSH-хостов.
SETTINGS_FILE = DATA_DIR / "settings.json"
# Локальная база пользователей WSL (логины, пароли, флаг sudo).
USERS_DB = DATA_DIR / "users.db"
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
