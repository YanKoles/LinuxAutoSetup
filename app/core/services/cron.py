"""Cronie (планировщик заданий cron)."""
from __future__ import annotations

from .. import svcctl
from ..context import Context
from .base import ManagedService, ServiceDef

# Скрипт: запускает службу cron и проверяет, что команда crontab доступна.
CONFIGURE = r"""
@START@
if las_has crontab; then
  echo "crontab доступен: $(command -v crontab)"
else
  echo "WARN: команда crontab не найдена."
fi
"""


# Cronie: пакет называется по-разному (cron / cronie), поэтому для SUSE указано два варианта.
class Cronie(ManagedService):
    # Описание: имя, исполняемые файлы для проверки, пакеты по семействам ОС, имена служб.
    definition = ServiceDef(
        id="cronie", title="Cronie (cron)",
        binaries=("crond", "cron"),
        packages={
            "debian": (("cron",),),
            "rhel": (("cronie",),),
            "arch": (("cronie",),),
            "suse": (("cron",), ("cronie",)),
            "alpine": (("cronie",),),
        },
        units=("cron", "crond", "cronie"),
    )

    # Настройка после установки: включить и запустить службу.
    def configure(self, ctx: Context, opts: dict) -> None:
        ctx.sh(CONFIGURE.replace("@START@", svcctl.start(self.definition.units)))
