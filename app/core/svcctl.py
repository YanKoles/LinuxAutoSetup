"""Управление службами независимо от системы инициализации.

Поддерживаются systemd, OpenRC (Alpine) и SysV ``service`` (в том числе WSL
без systemd). Функции определяются в «прелюдии», которая добавляется в начало
каждого удалённого скрипта, а сервисы просто вызывают ``las_svc_*``.
"""
from __future__ import annotations

import shlex

# Прелюдия - небольшой sh-код, который добавляется в начало КАЖДОГО удалённого скрипта.
# Он определяет единые команды las_svc_do / las_svc_active для любой системы инициализации.
PRELUDE = r"""
PATH="$PATH:/usr/local/sbin:/usr/sbin:/sbin"; export PATH
las_has() { command -v "$1" >/dev/null 2>&1; }
las_systemd() { [ -d /run/systemd/system ]; }

# las_svc_do ДЕЙСТВИЕ имя... - выполняет действие над первой найденной службой
las_svc_do() {
  action="$1"; shift
  for n in "$@"; do
    if las_systemd; then
      if systemctl list-unit-files "$n.service" 2>/dev/null | grep -q "^$n.service"; then
        case "$action" in
          start) systemctl enable --now "$n" && return 0 ;;
          *) systemctl "$action" "$n" && return 0 ;;
        esac
      fi
    elif las_has rc-service && [ -e "/etc/init.d/$n" ]; then
      if [ "$action" = start ]; then rc-update add "$n" default >/dev/null 2>&1; fi
      rc-service "$n" "$action" && return 0
    elif las_has service && [ -e "/etc/init.d/$n" ]; then
      service "$n" "$action" && return 0
    fi
  done
  echo "WARN: не удалось выполнить '$action' для службы: $*"
  return 1
}

# las_svc_active имя... - код 0, если хотя бы одна из служб запущена
las_svc_active() {
  for n in "$@"; do
    if las_systemd; then systemctl is-active --quiet "$n" && return 0
    elif las_has rc-service; then rc-service "$n" status >/dev/null 2>&1 && return 0
    elif las_has service; then service "$n" status >/dev/null 2>&1 && return 0
    fi
  done
  return 1
}
"""


# Склеивает имена служб в безопасную для shell строку.
def _names(names: tuple[str, ...] | list[str]) -> str:
    return " ".join(shlex.quote(n) for n in names)


# Функции ниже возвращают фрагменты sh-кода, обращающиеся к прелюдии.
def start(names) -> str:
    """Включить автозапуск и запустить (первая существующая служба из списка)."""
    return f"las_svc_do start {_names(names)}"


def restart(names) -> str:
    return f"las_svc_do restart {_names(names)}"


def reload(names) -> str:
    return f"las_svc_do reload {_names(names)}"


def is_active(names) -> str:
    return f"las_svc_active {_names(names)}"
