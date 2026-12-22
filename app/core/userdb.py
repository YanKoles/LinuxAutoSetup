"""Локальная база пользователей WSL (SQLite).

Логины, пароли и признак sudo созданных пользователей WSL сохраняются в
``data/users.db`` рядом с программой - по просьбе пользователя, чтобы пароль
для sudo можно было посмотреть в разделе «Сохранённые пользователи».
База локальная: никуда не передаётся, для неё не нужен отдельный сервер БД.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime

from ..paths import USERS_DB

# Один пользователь на пару «дистрибутив + имя»: повторное сохранение обновляет
# его пароль и признак sudo, а не создаёт дубль.
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    distro TEXT NOT NULL,
    username TEXT NOT NULL,
    password TEXT NOT NULL,
    sudo INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (distro, username)
)
"""


# Запись о сохранённом пользователе (только чтение).
@dataclass(frozen=True)
class SavedUser:
    id: int
    distro: str
    username: str
    password: str
    sudo: bool
    created_at: str
    updated_at: str


# Подключение к базе: sqlite3 создаёт файл сам при первом обращении.
def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(USERS_DB)
    conn.row_factory = sqlite3.Row
    return conn


# Создаёт таблицу (если её ещё нет) и ограничивает доступ к файлу базы.
def init_db() -> None:
    """Создаёт базу данных и таблицу пользователей, если их ещё нет."""
    USERS_DB.parent.mkdir(parents=True, exist_ok=True)
    conn = _connect()
    try:
        with conn:
            conn.execute(SCHEMA)
    finally:
        conn.close()
    try:
        USERS_DB.chmod(0o600)  # только владелец; в Windows chmod действует ограниченно
    except OSError:
        pass


# Сохраняет пользователя или обновляет пароль и sudo уже сохранённого.
def save_user(distro: str, username: str, password: str, sudo: bool = False) -> None:
    """Добавляет пользователя в базу или обновляет его пароль и флажок sudo."""
    init_db()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = _connect()
    try:
        with conn:
            conn.execute(
                "INSERT INTO users (distro, username, password, sudo, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(distro, username) DO UPDATE SET "
                "password=excluded.password, sudo=excluded.sudo, updated_at=excluded.updated_at",
                (distro, username, password, int(sudo), now, now))
    finally:
        conn.close()


# Все сохранённые пользователи: сначала самые новые записи.
def list_users() -> list[SavedUser]:
    """Возвращает все сохранённые записи (новые первыми)."""
    init_db()
    conn = _connect()
    try:
        rows = conn.execute(
            "SELECT id, distro, username, password, sudo, created_at, updated_at "
            "FROM users ORDER BY id DESC").fetchall()
    finally:
        conn.close()
    return [SavedUser(row["id"], row["distro"], row["username"], row["password"],
                      bool(row["sudo"]), row["created_at"], row["updated_at"]) for row in rows]


# Удаляет записи пользователей удалённого дистрибутива из локальной базы.
def delete_distro(distro: str) -> int:
    """Удаляет записи пользователей дистрибутива; возвращает, сколько удалено."""
    if not USERS_DB.exists():
        return 0
    init_db()
    conn = _connect()
    try:
        with conn:
            cur = conn.execute("DELETE FROM users WHERE distro = ?", (distro,))
            return cur.rowcount
    finally:
        conn.close()


# Текст для окна «Сохранённые пользователи».
def format_users(users: list[SavedUser]) -> str:
    """Форматирует записи в читаемый текст для диалога."""
    if not users:
        return ("Сохранённых пользователей пока нет.\n"
                "Создайте пользователя WSL - он появится здесь вместе с паролем.")
    lines: list[str] = []
    for u in users:
        lines.append(f"Дистрибутив: {u.distro}")
        lines.append(f"  Пользователь: {u.username}")
        lines.append(f"  Пароль: {u.password}")
        lines.append(f"  sudo: {'да' if u.sudo else 'нет'}")
        lines.append(f"  Обновлено: {u.updated_at}")
        lines.append("")
    return "\n".join(lines).rstrip()
