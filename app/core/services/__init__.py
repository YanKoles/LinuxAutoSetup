# Реестр сервисов: идентификатор функции -> класс-исполнитель.
from __future__ import annotations

from ..models import StepFailed
from .base import ManagedService
from .certbot import Certbot
from .cron import Cronie
from .docker import Docker
from .mysql import MariaDB, MySQL
from .nginx import Nginx
from .postgres import PostgreSQL

# Порядок важен: Certbot идёт после Nginx, чтобы плагин --nginx мог сработать.
# Функция «database» выбирает конкретную СУБД по опции engine (см. DATABASES).
SERVICES: dict[str, type[ManagedService] | None] = {
    "nginx": Nginx,
    "docker": Docker,
    "cronie": Cronie,
    "database": None,   # класс определяется выбором пользователя
    "certbot": Certbot,
}

# СУБД на выбор пользователя: название в списке интерфейса -> класс.
DATABASES: dict[str, type[ManagedService]] = {
    "MySQL": MySQL,
    "MariaDB": MariaDB,
    "PostgreSQL": PostgreSQL,
}


# Возвращает класс сервиса для функции fid с учётом выбранных опций.
def service_class(fid: str, opts: dict) -> type[ManagedService]:
    if fid == "database":
        engine = opts.get("engine", "MySQL")
        if engine not in DATABASES:
            raise StepFailed(f"Неизвестная СУБД «{engine}». Выберите MySQL, MariaDB или PostgreSQL.")
        return DATABASES[engine]
    cls = SERVICES.get(fid)
    if cls is None:
        raise StepFailed(f"Для функции «{fid}» нет обработчика.")
    return cls


__all__ = ["SERVICES", "DATABASES", "ManagedService", "service_class"]
