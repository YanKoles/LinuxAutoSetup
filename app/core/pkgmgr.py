"""Пакетные менеджеры: по одному классу-«переводчику» на семейство Linux.

Класс не выполняет команды сам, а возвращает фрагменты sh-кода. Так их легко
проверять тестами без реального сервера и собирать в один удалённый вызов.

Соглашение: фрагменты ``is_installed``, ``has_update`` и ``available``
завершаются кодом 0, если ответ «да».
"""
from __future__ import annotations

import shlex


# Склеивает имена пакетов в безопасную для shell строку.
def _join(pkgs: list[str]) -> str:
    return " ".join(shlex.quote(p) for p in pkgs)


# Интерфейс: каждый метод возвращает фрагмент sh-кода (сам ничего не запускает).
class PackageManager:
    family = ""

    def refresh(self) -> str: raise NotImplementedError
    def is_installed(self, pkg: str) -> str: raise NotImplementedError
    def has_update(self, pkg: str) -> str: raise NotImplementedError
    def available(self, pkg: str) -> str: raise NotImplementedError
    def install(self, pkgs: list[str]) -> str: raise NotImplementedError
    def upgrade(self, pkgs: list[str]) -> str: raise NotImplementedError


# Debian / Ubuntu: apt-get и dpkg.
class Apt(PackageManager):
    family = "debian"
    _env = "DEBIAN_FRONTEND=noninteractive"

    def refresh(self): return f"{self._env} apt-get update -y"
    def is_installed(self, pkg): return f"dpkg-query -W -f='${{Status}}' {shlex.quote(pkg)} 2>/dev/null | grep -q 'install ok installed'"
    def has_update(self, pkg): return f"apt-get -s install --only-upgrade {shlex.quote(pkg)} 2>/dev/null | grep -q '^Inst '"
    def available(self, pkg): return f"apt-cache show {shlex.quote(pkg)} >/dev/null 2>&1"
    def install(self, pkgs): return f"{self._env} apt-get install -y {_join(pkgs)}"
    def upgrade(self, pkgs): return f"{self._env} apt-get install -y --only-upgrade {_join(pkgs)}"


# RHEL / Fedora: dnf или yum; код 100 у check-update означает «есть обновления».
class Dnf(PackageManager):
    """RHEL-семейство: dnf, а на старых системах (CentOS 7) yum."""
    family = "rhel"
    _pm = "$(command -v dnf || command -v yum)"

    def refresh(self): return f"{self._pm} makecache -y"
    def is_installed(self, pkg): return f"rpm -q {shlex.quote(pkg)} >/dev/null 2>&1"
    def has_update(self, pkg): return f"{self._pm} -q check-update {shlex.quote(pkg)} >/dev/null 2>&1; [ $? -eq 100 ]"
    def available(self, pkg): return f"{self._pm} info {shlex.quote(pkg)} >/dev/null 2>&1"
    def install(self, pkgs): return f"{self._pm} install -y {_join(pkgs)}"
    def upgrade(self, pkgs): return f"{self._pm} upgrade -y {_join(pkgs)}"


# Arch: pacman.
class Pacman(PackageManager):
    """Arch не поддерживает частичные обновления, поэтому ставим через -Syu."""
    family = "arch"

    def refresh(self): return "pacman -Sy --noconfirm"
    def is_installed(self, pkg): return f"pacman -Q {shlex.quote(pkg)} >/dev/null 2>&1"
    def has_update(self, pkg): return f"pacman -Qu {shlex.quote(pkg)} 2>/dev/null | grep -q ."
    def available(self, pkg): return f"pacman -Si {shlex.quote(pkg)} >/dev/null 2>&1"
    def install(self, pkgs): return f"pacman -Syu --noconfirm --needed {_join(pkgs)}"
    def upgrade(self, pkgs): return f"pacman -Syu --noconfirm --needed {_join(pkgs)}"


# openSUSE / SLES: zypper.
class Zypper(PackageManager):
    family = "suse"
    _z = "zypper --non-interactive"

    def refresh(self): return f"{self._z} refresh"
    def is_installed(self, pkg): return f"rpm -q {shlex.quote(pkg)} >/dev/null 2>&1"
    def has_update(self, pkg): return f"{self._z} list-updates 2>/dev/null | grep -qE '\\| {pkg} +\\|'"
    def available(self, pkg): return f"{self._z} info {shlex.quote(pkg)} >/dev/null 2>&1"
    def install(self, pkgs): return f"{self._z} install {_join(pkgs)}"
    def upgrade(self, pkgs): return f"{self._z} update {_join(pkgs)}"


# Alpine: apk.
class Apk(PackageManager):
    family = "alpine"

    def refresh(self): return "apk update"
    def is_installed(self, pkg): return f"apk info -e {shlex.quote(pkg)} >/dev/null 2>&1"
    def has_update(self, pkg): return f"apk version {shlex.quote(pkg)} 2>/dev/null | grep -q '<'"
    def available(self, pkg): return f"apk search -e {shlex.quote(pkg)} 2>/dev/null | grep -q ."
    def install(self, pkgs): return f"apk add {_join(pkgs)}"
    def upgrade(self, pkgs): return f"apk add -u {_join(pkgs)}"


# Таблица «семейство -> менеджер пакетов».
_MANAGERS = {m.family: m for m in (Apt(), Dnf(), Pacman(), Zypper(), Apk())}


# Возвращает менеджер пакетов для семейства ОС.
def get_package_manager(family: str) -> PackageManager:
    return _MANAGERS[family]
