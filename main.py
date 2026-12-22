"""Linux AutoSetup - точка входа.

Запуск:  python main.py            (или run.bat / run.sh)
Ключи:   --native-frame            использовать системную рамку окна
         --askpass                 служебный: выдать пароль для ssh (вызывает сам ssh)
         --custom-frame            принудительно использовать собственную рамку
"""
from __future__ import annotations

import sys
import traceback

# Минимальная версия Python, на которой программа гарантированно работает.
MIN_PYTHON = (3, 10)


# Последний рубеж: любая непойманная ошибка записывается в журнал Logs/,
# чтобы её можно было разобрать, даже если окно уже закрылось.
def _log_crash(exc_type, exc, tb) -> None:
    try:
        from app.settings import write_log_line
        write_log_line("crash", "".join(traceback.format_exception(exc_type, exc, tb)))
    except Exception:
        pass
    if sys.stderr is not None:  # в .exe без консоли stderr нет
        sys.__excepthook__(exc_type, exc, tb)


# Показывает простое окно с сообщением (до создания главного окна).
def _show_message(title: str, text: str) -> None:
    import tkinter as tk
    from tkinter import messagebox
    root = tk.Tk()
    root.withdraw()
    messagebox.showwarning(title, text, parent=root)
    root.destroy()


# Проверяет окружение (версия Python, наличие tkinter, единственная копия) и запускает окно.
# Возвращает код выхода процесса: 0 - всё хорошо, 1 - нельзя запустить.
def main() -> int:
    # Режим помощника пароля SSH: .exe запущен самим ssh (через SSH_ASKPASS) -
    # печатаем пароль и выходим, окно не создаём (см. app/core/askpass.py).
    if sys.argv[1:2] == ["--askpass"]:
        from app.core.askpass import print_password
        print_password()
        return 0
    if sys.version_info < MIN_PYTHON:
        sys.stderr.write(f"Нужен Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]} или новее "
                         f"(у вас {sys.version.split()[0]}).\n")
        return 1
    # tkinter может отсутствовать (на Linux ставится отдельным пакетом) - тогда объясняем, что делать.
    try:
        import tkinter  # noqa: F401
    except ImportError:
        sys.stderr.write("Не найден модуль tkinter (графический интерфейс).\n"
                         "  Windows: переустановите Python и отметьте «tcl/tk and IDLE».\n"
                         "  Debian/Ubuntu: sudo apt install python3-tk\n"
                         "  Fedora: sudo dnf install python3-tkinter\n"
                         "  Arch: sudo pacman -S tk\n")
        return 1

    # Импорты внутри функции: до проверок выше модули приложения не нужны.
    from app.paths import LOCK_FILE, ensure_data_dirs
    from app.settings import cleanup_old_logs
    from app.single_instance import SingleInstance

    sys.excepthook = _log_crash
    # Создаём папки data (настройки, ключи SSH) и Logs (журналы) рядом с программой
    # и удаляем журналы старше 30 дней. Если папка программы недоступна для записи
    # (диск «только для чтения», Program Files без прав) - объясняем, что делать.
    try:
        ensure_data_dirs()
    except OSError as exc:
        _show_message("Linux AutoSetup", "Не удаётся создать папки data и Logs рядом с программой:\n"
                                         f"{exc}\n\nПеренесите папку программы туда, где у вас есть "
                                         "право записи (например, в «Документы»), и запустите снова.")
        return 1
    cleanup_old_logs()

    # Вторая копия программы не запускается: она мешала бы первой.
    lock = SingleInstance(LOCK_FILE)
    if not lock.acquire():
        _show_message("Linux AutoSetup", "Программа уже запущена. Переключитесь на открытое окно "
                                         "(посмотрите на панели задач).")
        return 1
    try:
        from app.gui.window import MainWindow
        # Остальные аргументы командной строки (--native-frame и др.) разбирает окно.
        MainWindow(sys.argv[1:]).mainloop()
    finally:
        lock.release()
    return 0


# Точка входа: python main.py
if __name__ == "__main__":
    sys.exit(main())
