# Модальные диалоги: сообщения, подтверждение, просмотр инструкции с копированием команд.
from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import ttk

from . import theme
from .instruction_parser import parse_instruction
from .widgets import enable_copy

# Значок и цвет для каждого вида сообщения.
ICONS = {"info": ("ℹ", theme.ACCENT), "warn": ("⚠", theme.WARN), "error": ("✖", theme.ERR),
         "ask": ("?", theme.ACCENT)}


# Помещает окно win по центру (чуть выше середины) относительно окна parent.
def _center_over(win: tk.Toplevel, parent: tk.Misc) -> None:
    win.update_idletasks()
    w, h = win.winfo_reqwidth(), win.winfo_reqheight()
    x = parent.winfo_rootx() + (parent.winfo_width() - w) // 2
    y = parent.winfo_rooty() + (parent.winfo_height() - h) // 3
    win.geometry(f"+{max(x, 0)}+{max(y, 0)}")


# Универсальное модальное окно: сообщение, необязательные детали и кнопки.
# После закрытия результат лежит в self.result (значение нажатой кнопки,
# а при закрытии крестиком/Esc - cancel_value). Размер окна можно менять мышью.
class Modal(tk.Toplevel):
    def __init__(self, parent: tk.Misc, title: str, message: str, *, details: str = "",
                 buttons: tuple[tuple[str, object], ...] = (("OK", True),),
                 kind: str = "info", cancel_value: object = None) -> None:
        super().__init__(parent)
        self.withdraw()  # скрыто, пока не построено содержимое (чтобы не мигало)
        self.title(title)
        self.configure(bg=theme.BG, padx=22, pady=18)
        self.result: object = cancel_value
        self._cancel = cancel_value
        try:
            self.transient(parent.winfo_toplevel())  # окно «принадлежит» главному
        except tk.TclError:
            pass

        # Шапка: значок вида сообщения и текст.
        icon, color = ICONS.get(kind, ICONS["info"])
        head = ttk.Frame(self)
        head.pack(fill="x")
        tk.Label(head, text=icon, fg=color, bg=theme.BG, font=(theme.UI_FAMILY, 24, "bold")).pack(
            side="left", anchor="n", padx=(0, 14))
        # Ширина переноса растёт вместе с масштабом: крупный текст не сжимается в узкую колонку.
        ttk.Label(head, text=message, wraplength=round(460 * theme.get_zoom()),
                  justify="left").pack(side="left", fill="x")

        # Детали (например, список выбранных функций) - в прокручиваемом поле.
        if details:
            box = ttk.Frame(self)
            box.pack(fill="both", expand=True, pady=(14, 0))
            text = tk.Text(box, width=70, height=min(16, details.count("\n") + 2), bg=theme.PANEL,
                           fg=theme.FG, relief="flat", padx=10, pady=8, wrap="word",
                           font=theme.FONT_MONO, highlightthickness=1, highlightbackground=theme.BORDER)
            bar = ttk.Scrollbar(box, orient="vertical", command=text.yview)
            text.configure(yscrollcommand=bar.set)
            text.insert("1.0", details)
            text.configure(state="disabled")
            enable_copy(text)  # текст ошибки можно выделить и скопировать (Ctrl+C)
            bar.pack(side="right", fill="y")
            text.pack(side="left", fill="both", expand=True)

        # Кнопки справа; последняя в списке - основная (акцентная).
        row = ttk.Frame(self)
        row.pack(fill="x", pady=(18, 0))
        for label, value in reversed(buttons):  # pack(side="right") - значит, порядок обратный
            primary = (label, value) == buttons[-1]
            btn = ttk.Button(row, text=label, style="Accent.TButton" if primary else "TButton",
                             command=lambda v=value: self._close(v))
            btn.pack(side="right", padx=(8, 0))
            if primary:
                btn.focus_set()
        self.protocol("WM_DELETE_WINDOW", lambda: self._close(self._cancel))
        self.bind("<Escape>", lambda _e: self._close(self._cancel))

        # Показываем окно, делаем его модальным и ждём закрытия.
        _center_over(self, parent.winfo_toplevel())
        self.minsize(self.winfo_reqwidth(), self.winfo_reqheight())
        self.deiconify()
        try:
            self.wait_visibility()
            self.grab_set()
        except tk.TclError:
            pass
        self.focus_force()
        self.wait_window()

    # Запоминает результат и закрывает окно.
    def _close(self, value: object) -> None:
        self.result = value
        self.destroy()


# Информационное сообщение с кнопкой OK.
def info(parent: tk.Misc, title: str, message: str, details: str = "") -> None:
    Modal(parent, title, message, details=details, kind="info")


# Сообщение об ошибке с кнопкой OK.
def error(parent: tk.Misc, title: str, message: str, details: str = "") -> None:
    Modal(parent, title, message, details=details, kind="error")


# Вопрос «да/нет»; возвращает True, если нажата основная кнопка.
def ask(parent: tk.Misc, title: str, message: str, *, yes: str = "Да", no: str = "Нет",
        details: str = "", kind: str = "ask") -> bool:
    modal = Modal(parent, title, message, details=details, kind=kind,
                  buttons=((no, False), (yes, True)), cancel_value=False)
    return bool(modal.result)


# Просмотр инструкции: заголовки и блоки кода подсвечиваются, у каждого блока
# команд есть кнопка «Копировать» (в буфер обмена попадают только команды).
# Окно можно растягивать; текст масштабируется вместе с интерфейсом.
class TextViewer(tk.Toplevel):
    def __init__(self, parent: tk.Misc, title: str, path: Path) -> None:
        super().__init__(parent)
        self.title(title)
        self.configure(bg=theme.BG, padx=14, pady=14)
        self.geometry("860x640")
        self.minsize(520, 360)
        try:
            self.content = path.read_text(encoding="utf-8")
        except OSError:
            self.content = f"Не удалось открыть файл инструкции:\n{path}"

        # Текстовое поле с полосой прокрутки.
        box = ttk.Frame(self)
        box.pack(fill="both", expand=True)
        self.text = tk.Text(box, bg=theme.PANEL, fg=theme.FG, relief="flat", padx=16, pady=12,
                            wrap="word", font=theme.FONT, highlightthickness=1,
                            highlightbackground=theme.BORDER, spacing3=3)
        bar = ttk.Scrollbar(box, orient="vertical", command=self.text.yview)
        self.text.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        # Теги оформления: заголовок и блок кода.
        self.text.tag_configure("h", font=theme.FONT_TITLE, foreground=theme.ACCENT_HI, spacing1=12)
        self.text.tag_configure("code", font=theme.FONT_MONO, background=theme.PANEL_HI,
                                lmargin1=14, lmargin2=14, spacing1=1, spacing3=1)
        self._render()
        self.text.configure(state="disabled")
        enable_copy(self.text)

        # Нижняя панель: копирование всей инструкции и закрытие.
        row = ttk.Frame(self)
        row.pack(fill="x", pady=(12, 0))
        ttk.Button(row, text="Закрыть", style="Accent.TButton", command=self.destroy).pack(side="right")
        ttk.Button(row, text="Копировать всю инструкцию",
                   command=lambda: self._copy(self.content)).pack(side="right", padx=8)
        self.bind("<Escape>", lambda _e: self.destroy())

    # Выводит инструкцию в текстовое поле; после каждого блока кода - кнопка копирования.
    def _render(self) -> None:
        for kind, value in parse_instruction(self.content):
            if kind == "head":
                self.text.insert("end", value + "\n", "h")
            elif kind == "code":
                self.text.insert("end", value + "\n", "code")
                button = ttk.Button(self.text, text="⧉  Копировать команды")
                button.configure(command=lambda v=value, b=button: self._copy_block(v, b))
                self.text.window_create("end", window=button, pady=4)
                self.text.insert("end", "\n")
            else:
                self.text.insert("end", value + "\n")

    # Копирует текст в буфер обмена.
    def _copy(self, value: str) -> None:
        self.clipboard_clear()
        self.clipboard_append(value)

    # Копирует блок команд и на секунду меняет подпись кнопки («Скопировано»).
    def _copy_block(self, value: str, button: ttk.Button) -> None:
        self._copy(value)
        button.configure(text="✔  Скопировано")
        self.after(1500, lambda: button.winfo_exists() and button.configure(text="⧉  Копировать команды"))
