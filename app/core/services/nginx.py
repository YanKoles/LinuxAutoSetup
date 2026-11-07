"""Nginx: установка, базовая настройка, файрвол."""
from __future__ import annotations

from .. import svcctl
from ..context import Context
from ..models import StepFailed
from .base import ManagedService, ServiceDef
from .firewall import configure_firewall

# Файл кладём в каталог, который действительно подключён в nginx.conf
# (conf.d на большинстве систем, http.d на Alpine). Если nginx -t не проходит,
# изменения откатываются - рабочий сервер не ломаем.
HARDEN = r"""
CONF=""
for d in /etc/nginx/conf.d /etc/nginx/http.d; do
  if [ -d "$d" ] && grep -Eq "include[[:space:]]+$d/\*\.conf" /etc/nginx/nginx.conf; then
    CONF="$d/las-hardening.conf"; break
  fi
done
if [ -n "$CONF" ]; then
  cat > "$CONF" <<'LAS_EOF'
# Создано LinuxAutoSetup
server_tokens off;
LAS_EOF
  if nginx -t; then
    echo "Базовые настройки применены ($CONF)."
  else
    rm -f "$CONF"
    echo "WARN: конфигурация не прошла проверку nginx -t, изменения откатил."
  fi
else
  echo "WARN: в nginx.conf не подключён каталог conf.d/http.d - базовые настройки пропущены."
fi
@START@
nginx -t
@RELOAD@ || true
"""


# Nginx: установка, базовая безопасная настройка и (по желанию) файрвол.
class Nginx(ManagedService):
    # Описание сервиса: пакет nginx есть во всех семействах.
    definition = ServiceDef(
        id="nginx", title="Nginx",
        binaries=("nginx",),
        packages={f: (("nginx",),) for f in ("debian", "rhel", "arch", "suse", "alpine")},
        units=("nginx",),
    )

    # Применяем настройки, затем при включённом флажке открываем порты 80 и 443.
    def configure(self, ctx: Context, opts: dict) -> None:
        script = (HARDEN.replace("@START@", svcctl.start(self.definition.units))
                  .replace("@RELOAD@", svcctl.reload(self.definition.units)))
        ctx.sh(script)
        if opts.get("firewall"):
            try:
                configure_firewall(ctx, [80, 443])
            except StepFailed as exc:  # файрвол - дополнение, не повод прерывать всю настройку
                ctx.warn(f"Файрвол настроить не удалось: {exc}")
