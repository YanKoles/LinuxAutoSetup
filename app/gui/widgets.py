# Собственные виджеты: подсказка, «?», поле опции, строка функции,
# прокручиваемая область и журнал.
from __future__ import annotations

import sys
import textwrap
import tkinter as tk
from tkinter import ttk

from ..core.registry import BOOL, CHOICE, INTERVAL, MULTI, PASSWORD, Feature, Option
from . import theme

# События, открывающие контекстное меню (на macOS - ещё Ctrl+клик).
CONTEXT_EVENTS = ("<Button-3>", "<Control-Button-1>") if sys.platform == "darwin" else ("<Button-3>",)


# Разрешает копировать текст из поля «только для чтения» (журнал, инструкция, детали ошибки).
# Заблокированное поле Text не получает фокус по щелчку, и Ctrl+C в нём не работает -
# поэтому по щелчку мыши фокус передаётся полю явно.
def enable_copy(text: tk.Text) -> None:
    text.bind("<Button-1>", lambda _e: text.focus_set(), add="+")


# Всплывающая подсказка: появляется, если курсор постоял над виджетом.
class Tooltip:
    def __init__(self, widget: tk.Misc, text: str, delay: int = 350, wrap: int = 420) -> None:
        self.widget, self.text, self.delay, self.wrap = widget, text, delay, wrap
        self._job: str | None = None          # id отложенного показа
        self._tip: tk.Toplevel | None = None  # окно подсказки, пока оно показано
        # add="+" - не затираем другие обработчики этих событий.
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")

    # Планирует показ подсказки через delay миллисекунд.
    def _schedule(self, _event: tk.Event) -> None:
        self._cancel()
        self._job = self.widget.after(self.delay, self._show)

    # Отменяет запланированный показ.
    def _cancel(self) -> None:
        if self._job:
            self.widget.after_cancel(self._job)
            self._job = None

    # Показывает подсказку рядом с курсором (окно без рамки, поверх остальных).
    def _show(self) -> None:
        self._job = None
        if self._tip is not None:
            return
        tip = tk.Toplevel(self.widget)
        tip.wm_overrideredirect(True)
        tip.wm_geometry(f"+{self.widget.winfo_pointerx() + 14}+{self.widget.winfo_pointery() + 18}")
        frame = tk.Frame(tip, bg=theme.ACCENT, padx=1, pady=1)  # тонкая акцентная рамка
        frame.pack()
        tk.Label(frame, text=self.text, justify="left", wraplength=self.wrap, bg=theme.PANEL_HI,
                 fg=theme.FG, padx=12, pady=9, font=theme.FONT).pack()
        self._tip = tip

    # Прячет подсказку (курсор ушёл или нажата кнопка мыши).
    def _hide(self, _event: tk.Event | None = None) -> None:
        self._cancel()
        if self._tip is not None:
            self._tip.destroy()
            self._tip = None


# Кружок с вопросительным знаком; при наведении подсвечивается.
class HelpMark(tk.Label):
    def __init__(self, parent: tk.Misc, bg: str = theme.PANEL) -> None:
        super().__init__(parent, text="?", width=2, bg=bg, fg=theme.ACCENT, cursor="question_arrow",
                         font=theme.FONT_BOLD, highlightthickness=1, highlightbackground=theme.ACCENT,
                         highlightcolor=theme.ACCENT)
        self.bind("<Enter>", lambda _e: self.configure(bg=theme.ACCENT, fg="#ffffff"), add="+")
        self.bind("<Leave>", lambda _e: self.configure(bg=bg, fg=theme.ACCENT), add="+")


# Поле одной опции: флажок, текст, пароль, список или интервал («число + единица»).
class OptionWidget:
    def __init__(self, parent: tk.Misc, option: Option, *, editable_choice: bool = False,
                 width: int = 30) -> None:
        self.option = option
        self.frame = ttk.Frame(parent, style="Card.TFrame")
        self.inputs: list[ttk.Widget] = []   # реальные поля ввода (для блокировки)
        self.var: tk.Variable
        hint_target: tk.Misc

        if option.kind == BOOL:
            # Флажок: подпись - сам текст флажка.
            self.var = tk.BooleanVar(value=bool(option.default))
            check = ttk.Checkbutton(self.frame, text=option.label, variable=self.var,
                                    style="Card.TCheckbutton")
            check.pack(anchor="w")
            self.inputs.append(check)
            hint_target = check
        else:
            # Остальные виды: подпись сверху, поле ввода под ней.
            label = ttk.Label(self.frame, text=option.label, style="Card.TLabel")
            label.pack(anchor="w")
            hint_target = label
            if option.kind == INTERVAL:
                self._build_interval(option)
            elif option.kind == CHOICE:
                self.var = tk.StringVar(value=str(option.default))
                box = ttk.Combobox(self.frame, textvariable=self.var, values=list(option.choices),
                                   state="normal" if editable_choice else "readonly", width=width)
                box.pack(anchor="w", fill="x", pady=(2, 0))
                self.inputs.append(box)
            elif option.kind == MULTI:
                # Несколько галочек: список вариантов приходит динамически (дистрибутивы WSL).
                self.var = tk.StringVar(value="")
                self.multi_vars: dict[str, tk.BooleanVar] = {}
                self._multi_checks: list[ttk.Checkbutton] = []
                self._multi_box = ttk.Frame(self.frame, style="Card.TFrame")
                self._multi_box.pack(anchor="w", fill="x", pady=(2, 0))
                self._multi_empty = ttk.Label(self._multi_box,
                                              text="Установленные дистрибутивы не найдены.",
                                              style="Card.TLabel")
                self._multi_empty.pack(anchor="w")
            else:
                self.var = tk.StringVar(value=str(option.default))
                entry = ttk.Entry(self.frame, textvariable=self.var, width=width,
                                  show="•" if option.kind == PASSWORD else "")
                entry.pack(anchor="w", fill="x", pady=(2, 0))
                self.inputs.append(entry)
        if option.help:
            Tooltip(hint_target, option.help)

    # Интервал состоит из двух полей: число и единица (часы / дни / недели).
    def _build_interval(self, option: Option) -> None:
        number, _, unit = str(option.default).partition(" ")
        self.num_var = tk.StringVar(value=number)
        self.unit_var = tk.StringVar(value=unit)
        self.var = self.num_var  # основная переменная - число
        row = ttk.Frame(self.frame, style="Card.TFrame")
        row.pack(anchor="w", pady=(2, 0))
        entry = ttk.Entry(row, textvariable=self.num_var, width=6)
        entry.pack(side="left")
        box = ttk.Combobox(row, textvariable=self.unit_var, values=list(option.choices),
                           state="readonly", width=10)
        box.pack(side="left", padx=(8, 0))
        self.inputs += [entry, box]

    # Текущее значение: bool для флажка, строка для остальных (интервал - «2 дни»).
    @property
    def value(self) -> bool | str | list[str]:
        if self.option.kind == MULTI:
            return [name for name, var in self.multi_vars.items() if var.get()]
        if self.option.kind == INTERVAL:
            return f"{self.num_var.get().strip()} {self.unit_var.get()}"
        raw = self.var.get()
        if self.option.kind == BOOL:
            return bool(raw)
        return str(raw) if self.option.kind == PASSWORD else str(raw).strip()

    # Задаёт варианты выпадающего списка (например, список дистрибутивов WSL).
    def set_choices(self, values: list[str]) -> None:
        for widget in self.inputs:
            if isinstance(widget, ttk.Combobox):
                widget.configure(values=values)
        if self.option.kind == MULTI:
            self._rebuild_multi(values)

    # Перестраивает галочки MULTI под новый список; уже отмеченные варианты сохраняются.
    def _rebuild_multi(self, values: list[str]) -> None:
        checked = set(self.value)
        old_checks = self._multi_checks
        self.inputs = [w for w in self.inputs if w not in old_checks]
        for check in old_checks:
            check.destroy()
        self._multi_checks = []
        self.multi_vars = {}
        for name in values:
            var = tk.BooleanVar(value=name in checked)
            check = ttk.Checkbutton(self._multi_box, text=name, variable=var,
                                    style="Card.TCheckbutton")
            check.pack(anchor="w")
            self._multi_checks.append(check)
            self.multi_vars[name] = var
            self.inputs.append(check)
        if values:
            self._multi_empty.pack_forget()
        else:
            self._multi_empty.pack(anchor="w")

    # Включает или блокирует поля ввода (для зависимых опций).
    def set_enabled(self, enabled: bool) -> None:
        for widget in self.inputs:
            widget.state(["!disabled"] if enabled else ["disabled"])


# Одна функция: флажок + название + «?», под ней - опции (когда функция включена).
# «?» и название: при наведении - подсказка с описанием, по правой кнопке мыши -
# контекстное меню с описанием и флажком включения/выключения.
class FeatureRow(ttk.Frame):
    def __init__(self, parent: tk.Misc, feature: Feature) -> None:
        super().__init__(parent, style="Card.TFrame")
        theme.bind_padding(self, (16, 12, 16, 12))  # отступы растут вместе с масштабом
        self.feature = feature
        self.enabled = tk.BooleanVar(value=feature.default_on)

        # Заголовок строки: флажок с названием и значок «?».
        head = ttk.Frame(self, style="Card.TFrame")
        head.pack(fill="x")
        self.check = ttk.Checkbutton(head, text=feature.title, variable=self.enabled,
                                     style="Title.Card.TCheckbutton", command=self._toggle)
        self.check.pack(side="left")
        self.help = HelpMark(head)
        self.help.pack(side="left", padx=(10, 0))

        # Тело строки: опции функции (видны, только пока функция включена).
        self.body = ttk.Frame(self, style="Card.TFrame")
        theme.bind_padding(self.body, (28, 8, 0, 0))
        self.option_widgets: dict[str, OptionWidget] = {}
        for opt in feature.options:
            widget = OptionWidget(self.body, opt)
            widget.frame.pack(anchor="w", fill="x", pady=3)
            self.option_widgets[opt.id] = widget
        self._wire_dependencies()

        # Подсказка и контекстное меню на «?» и на названии.
        hint = f"{feature.description}\n\nПравая кнопка мыши - меню с флажком включения."
        for target in (self.help, self.check):
            Tooltip(target, hint)
            for event in CONTEXT_EVENTS:
                target.bind(event, self._popup, add="+")
        self._toggle()

    # Связывает зависимые опции с их флажками: интервал активен, только если
    # включено автообновление (опция depends="autoupdate").
    def _wire_dependencies(self) -> None:
        for opt in self.feature.options:
            if not opt.depends:
                continue
            target, source = self.option_widgets[opt.id], self.option_widgets[opt.depends]
            target.set_enabled(bool(source.value))
            source.var.trace_add("write", lambda *_a, t=target, s=source: t.set_enabled(bool(s.value)))

    # Показывает/скрывает опции в зависимости от флажка функции.
    def _toggle(self) -> None:
        if self.enabled.get() and self.option_widgets:
            self.body.pack(fill="x")
        else:
            self.body.pack_forget()

    # Контекстное меню: название, описание (несколько строк) и флажок включения.
    def _popup(self, event: tk.Event) -> None:
        menu = tk.Menu(self, tearoff=False, bg=theme.PANEL, fg=theme.FG, activebackground=theme.ACCENT,
                       activeforeground="#ffffff", disabledforeground="#c3cbd9", bd=0, font=theme.FONT)
        menu.add_command(label=self.feature.title, state="disabled", font=theme.FONT_BOLD)
        menu.add_separator()
        for line in textwrap.wrap(self.feature.description, 70):
            menu.add_command(label=line, state="disabled")
        menu.add_separator()
        menu.add_checkbutton(label="Включить функцию", variable=self.enabled, command=self._toggle)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    # Значения всех опций функции: {id опции: значение}.
    def values(self) -> dict:
        return {oid: w.value for oid, w in self.option_widgets.items()}


# Прокручиваемая область: Canvas + внутренний Frame + полоса прокрутки + колесо мыши.
class ScrollableFrame(ttk.Frame):
    def __init__(self, parent: tk.Misc) -> None:
        super().__init__(parent)
        self.canvas = tk.Canvas(self, bg=theme.BG, highlightthickness=0, bd=0)
        bar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        # Внутренний Frame вставлен в Canvas как «окно»: его содержимое прокручивается.
        self.inner = ttk.Frame(self.canvas)
        self._window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        # Область прокрутки следует за размером содержимого, ширина - за размером Canvas.
        self.inner.bind("<Configure>", lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self._window, width=e.width))
        # Колесо мыши работает, только пока курсор над областью.
        self.canvas.bind("<Enter>", self._bind_wheel)
        self.canvas.bind("<Leave>", self._unbind_wheel)
        self.inner.bind("<Enter>", self._bind_wheel)

    # Включает прокрутку колесом (Windows/macOS: MouseWheel, Linux: Button-4/5).
    def _bind_wheel(self, _e: tk.Event) -> None:
        self.canvas.bind_all("<MouseWheel>", self._on_wheel)
        self.canvas.bind_all("<Button-4>", self._on_wheel)
        self.canvas.bind_all("<Button-5>", self._on_wheel)

    # Выключает прокрутку, когда курсор ушёл с области.
    def _unbind_wheel(self, _e: tk.Event) -> None:
        # Leave приходит и при входе в дочерний виджет - проверяем, где курсор на самом деле.
        x, y = self.winfo_pointerxy()
        under = self.winfo_containing(x, y)
        if under is not None and str(under).startswith(str(self)):
            return
        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.canvas.unbind_all(seq)

    # Прокручивает область на шаг колеса. Ctrl+колесо - это масштаб, его не трогаем.
    def _on_wheel(self, event: tk.Event) -> None:
        if int(event.state) & 0x0004:
            return
        if event.num == 4:
            step = -1
        elif event.num == 5:
            step = 1
        else:
            step = -1 if event.delta > 0 else 1
        self.canvas.yview_scroll(step * 2, "units")


# Журнал работы: цветные строки, прокрутка, ограничение размера.
class LogView(ttk.Frame):
    MAX_LINES = 5000  # старые строки удаляются, чтобы журнал не рос бесконечно
    COLORS = {"info": theme.FG, "ok": theme.OK, "warn": theme.WARN, "err": theme.ERR, "out": theme.MUTED}

    def __init__(self, parent: tk.Misc) -> None:
        super().__init__(parent)
        self.text = tk.Text(self, height=6, bg=theme.PANEL, fg=theme.FG, insertbackground=theme.FG,
                            relief="flat", bd=0, padx=10, pady=8, wrap="word", font=theme.FONT_MONO,
                            state="disabled", highlightthickness=1, highlightbackground=theme.BORDER)
        bar = ttk.Scrollbar(self, orient="vertical", command=self.text.yview)
        self.text.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        for level, color in self.COLORS.items():
            self.text.tag_configure(level, foreground=color)
        enable_copy(self.text)

    # Добавляет строку заданного уровня (info, ok, warn, err, out) и прокручивает вниз.
    def append(self, level: str, line: str) -> None:
        self.append_many([(level, line)])

    # Добавляет сразу много строк: одно переключение состояния и одна прокрутка
    # вместо сотен - журнал не тормозит при быстром выводе (например, apt install).
    def append_many(self, lines: list[tuple[str, str]]) -> None:
        self.text.configure(state="normal")
        for level, line in lines:
            prefix = {"ok": "✔ ", "warn": "⚠ ", "err": "✖ "}.get(level, "")
            self.text.insert("end", prefix + line + "\n", level if level in self.COLORS else "info")
        extra = int(self.text.index("end-1c").split(".")[0]) - self.MAX_LINES
        if extra > 0:
            self.text.delete("1.0", f"{extra + 1}.0")
        self.text.configure(state="disabled")
        self.text.see("end")

    # Весь текст журнала (для кнопки «Копировать журнал»).
    def get_text(self) -> str:
        return self.text.get("1.0", "end-1c")

    # Очищает журнал.
    def clear(self) -> None:
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.configure(state="disabled")
