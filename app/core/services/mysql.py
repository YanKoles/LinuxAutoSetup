# MySQL и MariaDB.
#
# Обе СУБД совместимы по протоколу и командам, поэтому настройка у них общая
# (класс MySQL), а MariaDB отличается только пакетами и именами служб.
# В Arch, openSUSE и Alpine MySQL в штатных репозиториях нет - там нужна MariaDB.
from __future__ import annotations

from .. import svcctl
from ..context import Context
from .base import ManagedService, ServiceDef

# Шаблон автонастройки: инициализация каталога данных, запуск, ожидание готовности.
CONFIGURE = r"""
set -e
# Клиент и утилита администрирования называются по-разному в MySQL и MariaDB.
CLI=$(command -v mariadb || command -v mysql || true)
ADMIN=$(command -v mariadb-admin || command -v mysqladmin || true)

# Arch / Alpine / openSUSE: каталог данных нужно инициализировать вручную.
if [ ! -d /var/lib/mysql/mysql ]; then
  mkdir -p /var/lib/mysql; chown -R mysql:mysql /var/lib/mysql 2>/dev/null || true
  if las_has mariadb-install-db; then mariadb-install-db --user=mysql --basedir=/usr --datadir=/var/lib/mysql
  elif las_has mysql_install_db; then mysql_install_db --user=mysql --datadir=/var/lib/mysql
  elif las_has mysqld; then mysqld --initialize-insecure --user=mysql; fi
fi

# Безопасность: сервер БД принимает подключения только с этого компьютера (127.0.0.1).
# Если bind-address уже где-то задан (например, администратором или пакетом) - не трогаем.
LAS_BIND_CHANGED=0
LAS_BIND_FILE=""
for d in /etc/mysql/mariadb.conf.d /etc/mysql/mysql.conf.d /etc/my.cnf.d /etc/mysql/conf.d; do
  if [ -d "$d" ]; then LAS_BIND_FILE="$d/99-las-localhost.cnf"; break; fi
done
if [ -z "$LAS_BIND_FILE" ]; then
  echo "WARN: не найден каталог дополнительных настроек MySQL - bind-address не изменён."
elif [ -f "$LAS_BIND_FILE" ]; then
  echo "Ограничение «только localhost» уже настроено ($LAS_BIND_FILE)."
elif grep -rqsE '^[[:space:]]*bind[-_]address' /etc/my.cnf /etc/mysql /etc/my.cnf.d 2>/dev/null; then
  echo "bind-address уже задан в конфигурации - не изменяю."
else
  printf '# Создано LinuxAutoSetup: доступ к БД только с этого компьютера\n[mysqld]\nbind-address = 127.0.0.1\n' > "$LAS_BIND_FILE"
  LAS_BIND_CHANGED=1
  echo "Сервер БД будет принимать подключения только с localhost ($LAS_BIND_FILE)."
fi

@START@
# Если служба уже работала, новое ограничение вступит в силу только после перезапуска.
if [ "$LAS_BIND_CHANGED" = 1 ]; then @RESTART@ || true; fi

# Ждём, пока сервер начнёт принимать подключения (до 30 секунд).
ready=0
for i in $(seq 1 30); do
  if [ -n "$ADMIN" ] && "$ADMIN" ping --silent >/dev/null 2>&1; then ready=1; break; fi
  sleep 1
done
[ "$ready" = 1 ] && echo "Сервер БД принимает подключения." || echo "WARN: сервер БД не ответил за 30 секунд."
@HARDEN@
"""

# Защита администратора: пароль root, удаление анонимных пользователей и тестовой БД.
# Пароль передаётся внутри скрипта, который лежит во временном файле (права 0600)
# и удаляется сразу после выполнения; в списке процессов его нет.
HARDEN = r"""
if [ -n "$CLI" ] && [ "$ready" = 1 ]; then
  "$CLI" -uroot <<'LAS_EOF_SQL'
ALTER USER 'root'@'localhost' IDENTIFIED BY '@PASSWORD@';
DELETE FROM mysql.user WHERE User='';
DROP DATABASE IF EXISTS test;
FLUSH PRIVILEGES;
LAS_EOF_SQL
  echo "Пароль root задан, анонимные пользователи и тестовая БД удалены."
fi
"""


# Экранирует строку для SQL-литерала в одинарных кавычках (MySQL: \ и ').
def sql_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("'", "''")


# MySQL: в Debian/Ubuntu и семействе RHEL есть в репозитории.
class MySQL(ManagedService):
    definition = ServiceDef(
        id="mysql", title="MySQL",
        binaries=("mysqld",),
        # () - в этих семействах MySQL нет в репозиториях, будет подсказка про MariaDB.
        packages={"debian": (("mysql-server",),), "rhel": (("mysql-server",),),
                  "arch": (), "suse": (), "alpine": ()},
        units=("mysql", "mysqld"),
        missing_hint="Выберите в списке СУБД «MariaDB» - она совместима с MySQL.",
    )

    # Запускает сервер и, если задан пароль, защищает администратора БД.
    def configure(self, ctx: Context, opts: dict) -> None:
        password = opts.get("db_password") or ""
        harden = HARDEN.replace("@PASSWORD@", sql_escape(password)) if password else ""
        ctx.sh(CONFIGURE.replace("@START@", svcctl.start(self.definition.units))
               .replace("@RESTART@", svcctl.restart(self.definition.units))
               .replace("@HARDEN@", harden))
        if not password:
            ctx.info("Пароль администратора БД не задавался: root может входить только с самого сервера "
                     "(через сокет или без пароля - зависит от дистрибутива). Рекомендуется задать пароль.")


# MariaDB: есть в репозиториях всех поддерживаемых семейств.
class MariaDB(MySQL):
    definition = ServiceDef(
        id="mariadb", title="MariaDB",
        binaries=("mariadbd",),
        packages={
            "debian": (("mariadb-server",),),
            "rhel": (("mariadb-server",),),
            "arch": (("mariadb",),),
            "suse": (("mariadb",),),
            "alpine": (("mariadb", "mariadb-client"),),
        },
        units=("mariadb", "mysql", "mysqld"),
    )
