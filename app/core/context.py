"""Контекст выполнения: «где» и «над какой ОС» работают сервисы."""
from __future__ import annotations

from collections.abc import Callable

from .executor import Executor
from .models import CommandResult, OSInfo, StepFailed
from .pkgmgr import PackageManager, get_package_manager
from .svcctl import PRELUDE

# Уровни сообщений: info - ход работы, ok - успех, warn - предупреждение,
# err - ошибка, out - построчный вывод команд на целевой машине.
# Тип функции журнала: (уровень, текст) -> ничего.
LogFunc = Callable[[str, str], None]


# Контекст объединяет всё, что нужно сервису: исполнитель команд, сведения об ОС,
# пакетный менеджер и функцию журнала.
class Context:
    def __init__(self, executor: Executor, os_info: OSInfo, log: LogFunc, *,
                 ssh_port: int | None = None, is_wsl: bool = False) -> None:
        # Через executor команды выполняются на нужной машине (SSH, WSL или локально).
        self.executor = executor
        self.os = os_info
        # Семейство ОС: debian / rhel / arch / suse / alpine.
        self.family = os_info.family
        # Объект, который выдаёт команды нужного пакетного менеджера.
        self.pm: PackageManager = get_package_manager(os_info.family)
        self.ssh_port = ssh_port      # порт, который нельзя закрывать файрволом
        self.is_wsl = is_wsl
        self._log = log
        # Индекс пакетов обновляем один раз за запуск, чтобы не тратить время.
        self._refreshed = False

    # ---------- журнал ----------
    # Короткие методы журнала: info - ход работы, ok - успех, warn - предупреждение, err - ошибка.
    def info(self, text: str) -> None: self._log("info", text)
    def ok(self, text: str) -> None: self._log("ok", text)
    def warn(self, text: str) -> None: self._log("warn", text)
    def err(self, text: str) -> None: self._log("err", text)

    # ---------- выполнение ----------
    # Выполняет sh-скрипт на целевой машине и пишет его вывод в журнал.
    def sh(self, script: str, *, check: bool = True, quiet: bool = False,
           timeout: int = 1800) -> CommandResult:
        """Выполняет скрипт (с прелюдией) и транслирует вывод в журнал.

        ``check=True`` - при ненулевом коде бросить StepFailed.
        ``quiet=True`` - не показывать вывод (для служебных проверок).
        """
        # Построчный вывод команд сразу попадает в журнал (если не quiet).
        on_line = None if quiet else (lambda line: self._log("out", line))
        # PRELUDE добавляет функции управления службами (systemd/OpenRC/SysV).
        res = self.executor.run(PRELUDE + "\n" + script, timeout=timeout, on_line=on_line)
        if res.timed_out:
            raise StepFailed("Команда выполнялась слишком долго и была прервана.")
        if check and res.rc != 0:
            # В сообщение об ошибке берём последние 5 строк вывода - там обычно причина.
            tail = "\n".join(res.out.strip().splitlines()[-5:])
            raise StepFailed(f"Команда завершилась с кодом {res.rc}.\n{tail}")
        return res

    # Обновляет индекс пакетов (apt update и т.п.) не чаще раза за сеанс.
    def refresh_once(self) -> None:
        """Обновляет индекс пакетов один раз за сеанс."""
        if self._refreshed:
            return
        self.info("Обновляю список пакетов…")
        res = self.sh(self.pm.refresh(), check=False)
        if res.rc != 0:
            self.warn("Не удалось обновить список пакетов - проверьте доступ сервера в интернет.")
        self._refreshed = True
