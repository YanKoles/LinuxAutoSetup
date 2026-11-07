"""Автонастройка файрвола (используется при настройке Nginx).

* Debian / Arch / Alpine -> ufw;  * RHEL / openSUSE -> firewalld.

Главное правило безопасности: порт SSH разрешается ДО включения файрвола,
иначе можно потерять доступ к серверу.
"""
from __future__ import annotations

from ..context import Context

# Скрипт для ufw (Debian, Arch, Alpine): установить при необходимости, добавить правила, включить.
UFW = r"""
set -e
if ! las_has ufw; then @INSTALL@; fi
@RULES@
ufw --force enable
ufw status
"""

# Скрипт для firewalld (RHEL, openSUSE): то же самое.
FIREWALLD = r"""
set -e
if ! las_has firewall-cmd; then @INSTALL@; fi
las_svc_do start firewalld
@RULES@
firewall-cmd --reload
firewall-cmd --list-ports
"""


# Открывает порты; порт SSH добавляется всегда и ДО включения файрвола.
def configure_firewall(ctx: Context, tcp_ports: list[int]) -> None:
    """Открывает нужные TCP-порты (и порт SSH, если он известен)."""
    # Убираем дубликаты, сохраняя порядок: сначала SSH.
    ports = list(dict.fromkeys(([ctx.ssh_port] if ctx.ssh_port else []) + tcp_ports))
    ctx.info(f"Настраиваю файрвол, открываю порты: {', '.join(map(str, ports))}…")
    # Выбор файрвола по семейству ОС.
    if ctx.family in ("rhel", "suse"):
        rules = "\n".join(f"firewall-cmd --permanent --add-port={p}/tcp" for p in ports)
        script = FIREWALLD.replace("@INSTALL@", ctx.pm.install(["firewalld"]))
    else:
        rules = "\n".join(f"ufw allow {p}/tcp" for p in ports)
        script = UFW.replace("@INSTALL@", ctx.pm.install(["ufw"]))
    ctx.sh(script.replace("@RULES@", rules))
    ctx.ok("Файрвол настроен.")
