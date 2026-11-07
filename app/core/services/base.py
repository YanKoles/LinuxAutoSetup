# Базовый сценарий для всех устанавливаемых сервисов.
#
# Каждый сервис (Nginx, Docker, ...) описывается данными (ServiceDef) и
# добавляет только то, что у него особенное: configure и, при необходимости,
# pre_install / install_fallback. Общий порядок действий одинаков:
#
#     проверить: установлен ли -> нужно ли обновление
#         -> установить (или обновить)
#         -> настроить (если выбрано)
#         -> включить автообновление с выбранным интервалом (если выбрано)
#         -> проверить, что служба запущена
from __future__ import annotations

import shlex
from dataclasses import dataclass, field

from .. import svcctl
from ..context import Context
from ..models import StepFailed
from ..registry import DEFAULT_INTERVAL, parse_interval_hours
from .autoupdate import enable_autoupdate


# Подставляет @ИМЯ@ в шаблон shell-скрипта.
# Не str.format, потому что в shell-коде много фигурных скобок (${x}).
def render(template: str, **values: str) -> str:
    for key, value in values.items():
        template = template.replace(f"@{key}@", value)
    return template


# Описание сервиса данными: как его найти и какие пакеты ставить.
@dataclass(frozen=True)
class ServiceDef:
    id: str
    title: str
    binaries: tuple[str, ...]                          # по каким командам узнаём, что утилита есть
    packages: dict[str, tuple[tuple[str, ...], ...]]   # семейство ОС -> варианты наборов пакетов
    units: tuple[str, ...] = ()                        # возможные имена службы
    missing_hint: str = ""                             # совет, если пакета нет в репозиториях


# Результат проверки: что установлено и что можно обновить.
@dataclass
class PackageState:
    installed: list[str] = field(default_factory=list)   # пакеты из репозитория ОС
    has_binary: bool = False                              # команда найдена в системе
    updates: list[str] = field(default_factory=list)     # пакеты, для которых есть обновление

    # Утилита считается присутствующей, если есть пакет или хотя бы команда.
    @property
    def is_present(self) -> bool:
        return bool(self.installed) or self.has_binary


# Общий сценарий установки/обновления/настройки сервиса (шаблонный метод).
class ManagedService:
    definition: ServiceDef

    # ---------- точки расширения (переопределяются в конкретных сервисах) ----------
    # Подготовка перед установкой (например, подключить репозиторий).
    def pre_install(self, ctx: Context) -> None:
        pass

    # Запасной способ установки; True - получилось.
    def install_fallback(self, ctx: Context) -> bool:
        return False

    # Автонастройка после установки.
    def configure(self, ctx: Context, opts: dict) -> None:
        pass

    # ---------- общий сценарий ----------
    # Выполняет все шаги для одного сервиса; opts - опции из интерфейса.
    def run(self, ctx: Context, opts: dict) -> None:
        d = self.definition
        ctx.info(f"━━ {d.title} ━━")
        if ctx.family not in d.packages:
            raise StepFailed(f"{d.title}: семейство «{ctx.family}» не поддерживается.")
        ctx.refresh_once()

        # Шаг 1: установлен ли сервис и нужно ли обновление.
        state = self.probe(ctx)
        if state.is_present:
            self._handle_existing(ctx, state)
        else:
            self._install(ctx)
            state = self.probe(ctx, with_updates=False)

        # Шаг 2: автонастройка и автообновление - только если выбраны флажками.
        if opts.get("configure"):
            ctx.info(f"Настраиваю {d.title}…")
            self.configure(ctx, opts)
        if opts.get("autoupdate"):
            hours = parse_interval_hours(opts.get("interval") or DEFAULT_INTERVAL) or 168
            enable_autoupdate(ctx, d.id, state.installed, hours)
        self._verify(ctx)

    # Одним удалённым вызовом выясняет: что установлено и что можно обновить.
    def probe(self, ctx: Context, *, with_updates: bool = True) -> PackageState:
        d, pm = self.definition, ctx.pm
        # Все возможные имена пакетов без повторов.
        names = list(dict.fromkeys(p for group in d.packages[ctx.family] for p in group))
        # Скрипт печатает метки LAS_BIN / LAS_PKG / LAS_UPD, Python их разбирает ниже.
        lines = [f"las_has {shlex.quote(b)} && echo 'LAS_BIN {b}'" for b in d.binaries]
        for pkg in names:
            update = f"if {pm.has_update(pkg)}; then echo 'LAS_UPD {pkg}'; fi; " if with_updates else ""
            lines.append(f"if {pm.is_installed(pkg)}; then echo 'LAS_PKG {pkg}'; {update}fi")
        res = ctx.sh("\n".join(lines), check=False, quiet=True)

        state = PackageState()
        for line in res.out.splitlines():
            tag, _, value = line.strip().partition(" ")
            if tag == "LAS_BIN":
                state.has_binary = True
            elif tag == "LAS_PKG":
                state.installed.append(value)
            elif tag == "LAS_UPD":
                state.updates.append(value)
        return state

    # Сервис уже стоит: при наличии обновления обновляем, иначе ничего не меняем.
    def _handle_existing(self, ctx: Context, state: PackageState) -> None:
        title = self.definition.title
        if state.installed:
            ctx.info(f"{title} уже установлен ({', '.join(state.installed)}).")
        else:
            ctx.warn(f"{title} найден в системе, но не из репозитория ОС - проверку обновлений пропускаю.")
        if state.updates:
            ctx.info(f"Доступно обновление: {', '.join(state.updates)}. Обновляю…")
            ctx.sh(ctx.pm.upgrade(state.updates))
            ctx.ok(f"{title} обновлён.")
        elif state.installed:
            ctx.ok("Установлена актуальная версия, обновление не требуется.")

    # Устанавливает сервис: перебирает варианты пакетов, затем запасной способ.
    def _install(self, ctx: Context) -> None:
        d = self.definition
        ctx.info(f"{d.title} не установлен - устанавливаю…")
        self.pre_install(ctx)
        for group in d.packages[ctx.family]:
            if not ctx.sh(ctx.pm.available(group[0]), check=False, quiet=True).ok:
                continue  # такого пакета в репозиториях нет - пробуем следующий вариант
            if ctx.sh(ctx.pm.install(list(group)), check=False).ok:
                ctx.ok(f"Установлено: {' '.join(group)}.")
                return
            ctx.warn(f"Не удалось установить {' '.join(group)}, пробую другой вариант…")
        if self.install_fallback(ctx):
            return
        raise StepFailed(f"Не удалось установить {d.title}: пакет недоступен в репозиториях этой ОС. "
                         + d.missing_hint)

    # Проверяет, что служба запущена, и сообщает результат в журнал.
    def _verify(self, ctx: Context) -> None:
        units = self.definition.units
        if not units:
            return
        if ctx.sh(svcctl.is_active(units), check=False, quiet=True).ok:
            ctx.ok(f"Служба {units[0]} запущена.")
        else:
            ctx.warn(f"Служба {units[0]} сейчас не запущена"
                     + (" (в WSL без systemd службы запускаются вручную)." if ctx.is_wsl else "."))
