"""Docker: установка из репозитория ОС, запасной вариант - официальный get.docker.com."""
from __future__ import annotations

import shlex

from .. import svcctl
from ..context import Context
from .base import ManagedService, ServiceDef

# Ограничиваем размер логов контейнеров - частая причина заполнения диска.
CONFIGURE = r"""
set -e
@START@
mkdir -p /etc/docker
if [ ! -s /etc/docker/daemon.json ]; then
  cat > /etc/docker/daemon.json <<'LAS_EOF'
{
  "log-driver": "json-file",
  "log-opts": { "max-size": "10m", "max-file": "3" }
}
LAS_EOF
  @RESTART@
  echo "Создан /etc/docker/daemon.json (ротация логов контейнеров)."
else
  echo "/etc/docker/daemon.json уже есть - не изменяю."
fi
@USER@
docker info >/dev/null 2>&1 && echo "Docker отвечает." || echo "WARN: docker info не отработал."
"""

# Скрипт: добавляет указанного пользователя в группу docker (чтобы работать без sudo).
ADD_USER = r"""
U=@NAME@
if id "$U" >/dev/null 2>&1; then
  getent group docker >/dev/null || groupadd docker 2>/dev/null || addgroup docker
  if las_has usermod; then usermod -aG docker "$U"; else addgroup "$U" docker; fi
  echo "Пользователь $U добавлен в группу docker (нужен перевход в систему)."
else
  echo "WARN: пользователя $U нет - в группу docker не добавлен."
fi
"""

# Скрипт запасной установки: официальный get.docker.com.
FALLBACK = r"""
set -e
if las_has curl; then curl -fsSL https://get.docker.com -o /tmp/las-get-docker.sh
elif las_has wget; then wget -qO /tmp/las-get-docker.sh https://get.docker.com
else echo "Нужен curl или wget для установки Docker."; exit 1; fi
sh /tmp/las-get-docker.sh
rm -f /tmp/las-get-docker.sh
"""


# Docker: из репозитория ОС, если нет - официальным скриптом.
class Docker(ManagedService):
    # Описание сервиса (пакеты перечислены в порядке предпочтения).
    definition = ServiceDef(
        id="docker", title="Docker",
        binaries=("docker",),
        packages={
            "debian": (("docker.io",),),
            "rhel": (("docker-ce",), ("docker",), ("moby-engine",)),
            "arch": (("docker",),),
            "suse": (("docker",),),
            "alpine": (("docker",),),
        },
        units=("docker",),
    )

    # Запасной путь установки, если в репозиториях ОС Docker не нашёлся.
    def install_fallback(self, ctx: Context) -> bool:
        ctx.warn("В репозиториях ОС Docker нет - использую официальный скрипт get.docker.com…")
        if ctx.sh(FALLBACK, check=False).ok:
            ctx.ok("Docker установлен официальным скриптом.")
            return True
        return False

    # Запуск службы, ротация логов, добавление пользователя в группу docker.
    def configure(self, ctx: Context, opts: dict) -> None:
        user = (opts.get("user") or "").strip()
        add_user = ADD_USER.replace("@NAME@", shlex.quote(user)) if user else ""
        script = (CONFIGURE.replace("@START@", svcctl.start(self.definition.units))
                  .replace("@RESTART@", svcctl.restart(self.definition.units))
                  .replace("@USER@", add_user))
        ctx.sh(script)
