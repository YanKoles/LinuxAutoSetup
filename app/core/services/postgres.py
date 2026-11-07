# PostgreSQL.
#
# В разных семействах Linux кластер данных создаётся по-разному:
#   * Debian/Ubuntu - автоматически при установке пакета;
#   * RHEL          - командой postgresql-setup --initdb;
#   * Arch          - командой initdb от имени пользователя postgres;
#   * Alpine        - командой rc-service postgresql setup;
#   * openSUSE      - при первом запуске службы.
from __future__ import annotations

from .. import svcctl
from ..context import Context
from .base import ManagedService, ServiceDef

# Шаблон автонастройки: инициализация кластера, запуск, ожидание готовности.
CONFIGURE = r"""
set -e
# --- инициализация кластера, если его ещё нет ---
if [ -d /var/lib/pgsql ] && [ ! -s /var/lib/pgsql/data/PG_VERSION ] && las_has postgresql-setup; then
  postgresql-setup --initdb || postgresql-setup initdb
elif [ -d /var/lib/postgres ] && [ ! -s /var/lib/postgres/data/PG_VERSION ]; then
  mkdir -p /var/lib/postgres/data; chown -R postgres:postgres /var/lib/postgres
  su -s /bin/sh postgres -c "initdb --locale=C.UTF-8 --encoding=UTF8 -D /var/lib/postgres/data"
elif las_has rc-service && [ -x /etc/init.d/postgresql ] && ! ls /var/lib/postgresql/*/data/PG_VERSION >/dev/null 2>&1; then
  rc-service postgresql setup
fi

@START@

# Ждём, пока сервер начнёт принимать подключения (до 30 секунд).
ready=0
for i in $(seq 1 30); do
  if las_has pg_isready && pg_isready -q; then ready=1; break; fi
  if su -s /bin/sh postgres -c "psql -qtAc 'select 1'" >/dev/null 2>&1; then ready=1; break; fi
  sleep 1
done
[ "$ready" = 1 ] && echo "Сервер PostgreSQL принимает подключения." || echo "WARN: PostgreSQL не ответил за 30 секунд."
@HARDEN@
"""

# Задаёт пароль пользователя postgres. SQL передаётся через stdin (не через аргументы команды).
HARDEN = r"""
if [ "$ready" = 1 ]; then
  su -s /bin/sh postgres -c "psql -v ON_ERROR_STOP=1 -q" <<'LAS_EOF_SQL'
ALTER USER postgres PASSWORD '@PASSWORD@';
LAS_EOF_SQL
  echo "Пароль пользователя postgres задан."
fi
"""


# В PostgreSQL (standard_conforming_strings=on) в строке нужно удваивать только апостроф.
def pg_escape(value: str) -> str:
    return value.replace("'", "''")


# PostgreSQL: пакеты и службы по семействам ОС.
class PostgreSQL(ManagedService):
    definition = ServiceDef(
        id="postgresql", title="PostgreSQL",
        binaries=("psql",),
        packages={
            "debian": (("postgresql",),),
            "rhel": (("postgresql-server",),),
            "arch": (("postgresql",),),
            "suse": (("postgresql-server",),),
            "alpine": (("postgresql",),),
        },
        units=("postgresql",),
    )

    # Создаёт кластер данных, запускает сервер и (по желанию) задаёт пароль postgres.
    def configure(self, ctx: Context, opts: dict) -> None:
        password = opts.get("db_password") or ""
        harden = HARDEN.replace("@PASSWORD@", pg_escape(password)) if password else ""
        ctx.sh(CONFIGURE.replace("@START@", svcctl.start(self.definition.units))
               .replace("@HARDEN@", harden))
        if not password:
            ctx.info("Пароль пользователя postgres не задавался (вход - через локальный сокет "
                     "от имени системного пользователя postgres).")
