# Защита от одновременного запуска двух копий программы.
#
# Две копии одновременно писали бы в одни и те же настройки и журналы и могли бы
# параллельно настраивать один и тот же сервер. Используется блокировка файла
# средствами ОС (msvcrt в Windows, fcntl в Linux/macOS): если программа аварийно
# завершится, ОС сама снимет блокировку - «зависших» замков не бывает.
from __future__ import annotations

import os
from pathlib import Path
from typing import IO


class SingleInstance:
    def __init__(self, lock_path: Path) -> None:
        self.lock_path = lock_path
        self._fh: IO[str] | None = None

    # Пытается захватить блокировку. True - мы единственная копия.
    def acquire(self) -> bool:
        try:
            self.lock_path.parent.mkdir(parents=True, exist_ok=True)
            fh = self.lock_path.open("a+", encoding="utf-8")
        except OSError:
            return True  # не можем создать файл (например, папка только для чтения) - не мешаем работе
        try:
            if os.name == "nt":
                import msvcrt
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)  # type: ignore[attr-defined]
            else:
                import fcntl
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            fh.close()
            return False  # блокировку держит другая копия программы
        self._fh = fh
        return True

    # Освобождает блокировку (при обычном выходе; при аварии это сделает ОС).
    def release(self) -> None:
        if self._fh is None:
            return
        try:
            if os.name == "nt":
                import msvcrt
                self._fh.seek(0)
                msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)  # type: ignore[attr-defined]
            else:
                import fcntl
                fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            self._fh.close()
            self._fh = None
