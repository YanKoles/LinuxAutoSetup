"""Определение семейства Linux по /etc/os-release (поля ID_LIKE и ID).

Семейство определяет, какой пакетный менеджер, имена пакетов и менеджер
служб использовать. Любой дистрибутив, у которого ID_LIKE указывает на
известную «родительскую» ОС (Ubuntu -> debian, Rocky -> rhel fedora и т.д.),
попадает в нужное семейство автоматически.
"""
from __future__ import annotations

import shlex

from .executor import Executor
from .models import OSInfo, UnsupportedOS

# Идентификатор (из ID или ID_LIKE) -> семейство.
# Идентификатор (из ID или ID_LIKE) -> семейство.
FAMILY_BY_TOKEN: dict[str, str] = {
    "debian": "debian", "ubuntu": "debian",
    "rhel": "rhel", "fedora": "rhel", "centos": "rhel",
    "arch": "arch",
    "suse": "suse", "opensuse": "suse", "sles": "suse",
    "alpine": "alpine",
}

# Запасной вариант, если os-release нет или он необычный: по пакетным менеджерам.
# Запасной вариант: определяем по наличию пакетного менеджера.
FAMILY_BY_BINARY: tuple[tuple[str, str], ...] = (
    ("apt-get", "debian"), ("dnf", "rhel"), ("yum", "rhel"),
    ("pacman", "arch"), ("zypper", "suse"), ("apk", "alpine"),
)

# Человекочитаемые названия семейств для журнала.
FAMILY_TITLES = {
    "debian": "Debian / Ubuntu и производные", "rhel": "RHEL / Fedora / CentOS и производные",
    "arch": "Arch Linux и производные", "suse": "openSUSE / SLES",
    "alpine": "Alpine Linux",
}


# Разбор файла os-release: строки вида KEY="value" -> словарь.
def parse_os_release(text: str) -> dict[str, str]:
    """Разбирает содержимое os-release в словарь (кавычки снимаются)."""
    data: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        # Пропускаем пустые строки, комментарии и строки без '='.
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        try:
            # shlex снимает кавычки и экранирование, как это делает shell.
            parts = shlex.split(value)
            data[key] = parts[0] if parts else ""
        except ValueError:
            data[key] = value.strip("\"'")
    return data


# Подбор семейства по ID_LIKE, затем по ID.
def family_from_tokens(os_id: str, id_like: list[str]) -> str | None:
    """Сначала смотрим ID_LIKE (по условию задачи), затем сам ID."""
    for token in [*id_like, os_id]:
        token = token.lower()
        if token in FAMILY_BY_TOKEN:
            return FAMILY_BY_TOKEN[token]
        # У openSUSE много вариантов (opensuse-leap, opensuse-tumbleweed).
        if token.startswith("opensuse"):
            return "suse"
    return None


# Запасной способ: ищем первый найденный пакетный менеджер.
def family_from_binaries(present: set[str]) -> str | None:
    for binary, family in FAMILY_BY_BINARY:
        if binary in present:
            return family
    return None


# Читает /etc/os-release на целевой машине и возвращает OSInfo.
def detect_os(executor: Executor) -> OSInfo:
    """Определяет ОС на целевой машине; бросает UnsupportedOS, если не вышло."""
    # Один вызов: содержимое os-release, разделитель и список найденных менеджеров пакетов.
    probe = ("cat /etc/os-release 2>/dev/null || cat /usr/lib/os-release 2>/dev/null; "
             "echo '--LAS-BIN--'; "
             "for b in apt-get dnf yum pacman zypper apk; do command -v $b >/dev/null 2>&1 && echo $b; done")
    res = executor.run(probe, timeout=60)
    text, _, binaries = res.out.partition("--LAS-BIN--")
    info = parse_os_release(text)
    os_id = info.get("ID", "")
    id_like = info.get("ID_LIKE", "").split()
    # Порядок: ID_LIKE/ID, затем запасной способ по менеджерам пакетов.
    family = family_from_tokens(os_id, id_like) or family_from_binaries(set(binaries.split()))
    if family is None:
        raise UnsupportedOS("Не удалось определить семейство Linux "
                            f"(ID={os_id or '?'}, ID_LIKE={' '.join(id_like) or '?'}).")
    return OSInfo(os_id=os_id or "linux", id_like=tuple(id_like),
                  name=info.get("PRETTY_NAME") or info.get("NAME") or os_id or "Linux",
                  version=info.get("VERSION_ID", ""), family=family)
