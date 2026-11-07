"""Общие модели данных и исключения ядра."""
from __future__ import annotations

from dataclasses import dataclass


# Результат выполнения скрипта.
@dataclass(frozen=True)
class CommandResult:
    """Итог выполнения скрипта: код возврата и весь вывод (stdout + stderr)."""

    rc: int
    out: str
    timed_out: bool = False

    @property
    def ok(self) -> bool:
        return self.rc == 0


# Данные для входа по SSH.
@dataclass
class SSHCredentials:
    """Параметры подключения к удалённому Linux."""

    host: str
    user: str
    password: str = ""
    port: int = 22
    key_path: str | None = None


# Сведения об ОС, определённые по os-release.
@dataclass(frozen=True)
class OSInfo:
    """Результат определения ОС по /etc/os-release."""

    os_id: str
    id_like: tuple[str, ...]
    name: str
    version: str
    family: str  # debian | rhel | arch | suse | alpine


# Иерархия ошибок: все наследуются от SetupError, их текст можно показывать пользователю.
class SetupError(Exception):
    """Базовая ошибка настройки; текст показывается пользователю."""


class ConnectionFailed(SetupError):
    """Нет сети, хост недоступен, не найден клиент ssh и т.п."""


class AuthFailed(SetupError):
    """Неверный логин/пароль либо такого пользователя нет на сервере."""


class NotRoot(SetupError):
    """У пользователя нет прав root (и не работает sudo)."""


class UnsupportedOS(SetupError):
    """Семейство ОС не удалось определить или оно не поддерживается."""


class StepFailed(SetupError):
    """Шаг настройки завершился с ошибкой."""
