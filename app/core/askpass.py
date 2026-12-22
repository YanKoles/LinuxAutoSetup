# Вспомогательная программа для OpenSSH (переменная SSH_ASKPASS).
#
# OpenSSH вызывает её, когда нужно ввести пароль, и читает пароль из stdout.
# Пароль передаётся через переменную окружения дочернего процесса и никогда
# не записывается на диск и не попадает в командную строку.
#
# Запускается двумя способами:
#   * из исходников:  python app/core/askpass.py
#   * из .exe:        LinuxAutoSetup.exe --askpass   (см. main.py)
from __future__ import annotations

import os
import sys

# Переменная окружения, в которой родительский процесс передаёт пароль.
PASSWORD_ENV = "LAS_SSH_PASSWORD"


# Пишет байты в стандартный вывод самым надёжным доступным способом.
# В .exe без консоли sys.stdout может быть None, хотя ssh всё равно ждёт пароль
# из канала - тогда пишем прямо в системный дескриптор вывода.
def _emit(data: bytes) -> None:
    stream = getattr(sys.stdout, "buffer", None)
    if stream is not None:
        stream.write(data)
        stream.flush()
        return
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        # Дескриптор (HANDLE) - размером с указатель; без явных типов ctypes обрезал бы его до 32 бит.
        kernel32.GetStdHandle.restype = wintypes.HANDLE
        kernel32.WriteFile.argtypes = [wintypes.HANDLE, ctypes.c_char_p, wintypes.DWORD,
                                       ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
        handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        written = wintypes.DWORD()
        kernel32.WriteFile(handle, data, len(data), ctypes.byref(written), None)
    else:
        os.write(1, data)


# Печатает пароль из окружения. Байты UTF-8 - напрямую: в Windows кодировка
# stdout по умолчанию cp1251, и пароль с русскими буквами дошёл бы искажённым.
def print_password() -> None:
    _emit((os.environ.get(PASSWORD_ENV, "") + "\n").encode("utf-8"))


if __name__ == "__main__":
    print_password()
