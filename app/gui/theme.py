# Цвета, шрифты и стили ttk (тёмная тема на базе встроенной темы clam).
#
# Шрифты - именованные (Tk "named fonts"): изменив размер такого шрифта,
# мы мгновенно меняем размер текста во ВСЕХ окнах программы. Так работает
# масштабирование интерфейса пользователем (Ctrl+колесо, Ctrl+«+»/«-», кнопки A-/A+).
from __future__ import annotations

import sys
from typing import Literal
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

# ---------- цвета ----------
BG = "#1b1f27"          # фон окна
PANEL = "#242a35"       # фон карточек и заголовка
PANEL_HI = "#2d3441"    # поля ввода, наведение
BORDER = "#394152"      # рамки
FG = "#e8ebf0"          # основной текст
MUTED = "#9aa4b5"       # второстепенный текст
ACCENT = "#4f8cff"      # акцент (кнопки, выделение)
ACCENT_HI = "#6aa0ff"
OK = "#42d392"
WARN = "#f6b93b"
ERR = "#ff6b6b"
CLOSE_RED = "#e81123"   # цвет кнопки «закрыть» при наведении (как в Windows)
TAB_IDLE = "#3a404c"      # фон неактивной вкладки (серый)
TAB_IDLE_HOVER = "#474e5c"  # неактивная вкладка под курсором

# ---------- шрифты по платформам ----------
if sys.platform == "win32":
    UI_FAMILY, MONO_FAMILY = "Segoe UI", "Consolas"
elif sys.platform == "darwin":
    UI_FAMILY, MONO_FAMILY = "Helvetica Neue", "Menlo"
else:
    UI_FAMILY, MONO_FAMILY = "DejaVu Sans", "DejaVu Sans Mono"

# Имена именованных шрифтов; их используют все виджеты (font=theme.FONT и т.д.).
FONT = "LAS.Font"
FONT_BOLD = "LAS.Bold"
FONT_TITLE = "LAS.Title"
FONT_MONO = "LAS.Mono"
FONT_TAB = "LAS.Tab"        # крупный шрифт активной вкладки

# имя шрифта -> (семейство, базовый размер, начертание)
_FONT_SPECS: dict[str, tuple[str, int, Literal["normal", "bold"]]] = {
    FONT: (UI_FAMILY, 10, "normal"),
    FONT_BOLD: (UI_FAMILY, 10, "bold"),
    FONT_TITLE: (UI_FAMILY, 11, "bold"),
    FONT_MONO: (MONO_FAMILY, 9, "normal"),
    FONT_TAB: (UI_FAMILY, 12, "bold"),
}

# Допустимые границы масштаба интерфейса и шаг изменения.
ZOOM_MIN, ZOOM_MAX, ZOOM_STEP = 0.7, 2.0, 0.1
_zoom = 1.0


# Текущий масштаб интерфейса (1.0 = 100%).
def get_zoom() -> float:
    return _zoom


# Виджеты с внутренними отступами (ttk-рамки): при смене масштаба их padding пересчитывается.
# Элемент списка: (виджет, базовый padding при масштабе 100%).
_padded: list[tuple[ttk.Frame, tuple[int, int, int, int]]] = []


# Масштабирует четыре отступа (слева, сверху, справа, снизу).
def _scaled_padding(base: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    return (round(base[0] * _zoom), round(base[1] * _zoom), round(base[2] * _zoom), round(base[3] * _zoom))


# Регистрирует виджет: его padding будет расти и уменьшаться вместе с масштабом.
def bind_padding(widget: ttk.Frame, base: tuple[int, int, int, int]) -> None:
    _padded.append((widget, base))
    widget.configure(padding=_scaled_padding(base))


# Создаёт именованные шрифты (один раз, после создания главного окна).
# Объекты шрифтов нужно хранить: когда объект tkinter.font.Font уничтожается,
# он удаляет и сам именованный шрифт в Tk (так устроен модуль tkinter.font).
_font_objects: dict[str, tkfont.Font] = {}


def _create_fonts(root: tk.Misc) -> None:
    for name, (family, size, weight) in _FONT_SPECS.items():
        _font_objects[name] = tkfont.Font(root=root, name=name, family=family, size=size,
                                          weight=weight, exists=False)


# Меняет масштаб интерфейса: пересчитывает размеры шрифтов и отступы стилей.
# Возвращает фактически применённый масштаб (с учётом границ).
def set_zoom(root: tk.Misc, zoom: float) -> float:
    global _zoom
    _zoom = round(min(max(zoom, ZOOM_MIN), ZOOM_MAX), 2)
    for name, (_family, size, _weight) in _FONT_SPECS.items():
        _font_objects[name].configure(size=max(round(size * _zoom), 6))
    _apply_paddings(ttk.Style(root))
    for widget, base in list(_padded):
        try:
            widget.configure(padding=_scaled_padding(base))
        except tk.TclError:  # виджет уже уничтожен
            _padded.remove((widget, base))
    return _zoom


# Отступы в ttk задаются в пикселях и сами не растут вместе со шрифтом -
# поэтому пересчитываем их при каждом изменении масштаба.
def _apply_paddings(s: ttk.Style) -> None:
    z = _zoom
    # Вкладки: активная - крупнее (больше отступы и шрифт, выступает вверх),
    # неактивная - компактная. Отступы зависят от масштаба, поэтому задаются здесь.
    s.configure("TNotebook.Tab", padding=(round(16 * z), round(5 * z)))
    s.map("TNotebook.Tab",
          padding=[("selected", (round(28 * z), round(10 * z)))],
          expand=[("selected", (round(2 * z), round(4 * z), round(2 * z), 0))],
          font=[("selected", FONT_TAB)],
          background=[("selected", ACCENT), ("active", TAB_IDLE_HOVER)],
          foreground=[("selected", "#ffffff"), ("active", FG)],
          lightcolor=[("selected", ACCENT)], bordercolor=[("selected", ACCENT)])
    s.configure("TButton", padding=(round(12 * z), round(6 * z)))
    s.configure("Accent.TButton", padding=(round(26 * z), round(10 * z)))
    s.configure("TEntry", padding=round(5 * z))
    s.configure("TCombobox", padding=round(5 * z))
    # Элементы, размер которых задан в пикселях, тоже растут вместе с масштабом.
    s.configure("Vertical.TScrollbar", arrowsize=round(15 * z))
    s.configure("Sash", sashthickness=round(8 * z))
    try:
        s.configure("TCheckbutton", indicatorsize=round(14 * z))
        s.configure("Card.TCheckbutton", indicatorsize=round(14 * z))
        s.configure("Title.Card.TCheckbutton", indicatorsize=round(16 * z))
    except tk.TclError:  # в некоторых сборках Tk такой опции нет - это не критично
        pass


# Применяет тёмную тему ко всему приложению: цвета, шрифты, стили виджетов ttk.
def apply_theme(root: tk.Tk) -> None:
    _create_fonts(root)
    root.configure(bg=BG)
    root.option_add("*Font", FONT)
    # Выпадающий список Combobox - это обычный tk.Listbox, красим через option_add.
    root.option_add("*TCombobox*Listbox.background", PANEL_HI)
    root.option_add("*TCombobox*Listbox.foreground", FG)
    root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
    root.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")
    root.option_add("*TCombobox*Listbox.font", FONT)
    # Колесо мыши над выпадающим списком по умолчанию МЕНЯЕТ выбранное значение. При прокрутке
    # списка функций курсор проходит над полями «СУБД» и «интервал» - и выбор незаметно сбился бы.
    # Отключаем: значение меняется только щелчком, а колесо продолжает прокручивать список.
    for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
        root.unbind_class("TCombobox", sequence)

    s = ttk.Style(root)
    s.theme_use("clam")
    # Базовые значения для всех виджетов ("." - корневой стиль).
    s.configure(".", background=BG, foreground=FG, fieldbackground=PANEL_HI, bordercolor=BORDER,
                lightcolor=BG, darkcolor=BG, troughcolor=BG, font=FONT, focuscolor=BG)

    # Рамки (фон окна и фон «карточек»).
    s.configure("TFrame", background=BG)
    s.configure("Card.TFrame", background=PANEL)
    # Подписи разных видов.
    s.configure("TLabel", background=BG, foreground=FG)
    s.configure("Card.TLabel", background=PANEL, foreground=FG)
    s.configure("Muted.TLabel", background=BG, foreground=MUTED)
    s.configure("Section.TLabel", background=BG, foreground=MUTED, font=FONT_BOLD)

    # Вкладки: выбранная подсвечивается акцентным цветом.
    s.configure("TNotebook", background=BG, borderwidth=0, tabmargins=(4, 6, 4, 0))
    # Неактивная вкладка - маленькая и серая, активная - большая и синяя (см. _apply_paddings).
    s.configure("TNotebook.Tab", background=TAB_IDLE, foreground=MUTED, borderwidth=0, font=FONT,
                lightcolor=TAB_IDLE, bordercolor=BG)

    # Флажки (обычные и на карточках).
    for name, bg in (("TCheckbutton", BG), ("Card.TCheckbutton", PANEL)):
        s.configure(name, background=bg, foreground=FG, focuscolor=bg, font=FONT)
        s.map(name, background=[("active", bg)], foreground=[("disabled", MUTED)],
              indicatorcolor=[("selected", ACCENT), ("!selected", PANEL_HI)])
    s.configure("Title.Card.TCheckbutton", font=FONT_TITLE)

    # Поля ввода и выпадающие списки.
    # Шрифт у полей и кнопок задаём явно: иначе ttk берёт системный и они не масштабируются.
    s.configure("TEntry", fieldbackground=PANEL_HI, foreground=FG, insertcolor=FG, bordercolor=BORDER,
                font=FONT)
    s.map("TEntry", bordercolor=[("focus", ACCENT)], foreground=[("disabled", MUTED)],
          fieldbackground=[("disabled", PANEL)])
    s.configure("TCombobox", fieldbackground=PANEL_HI, background=PANEL_HI, foreground=FG,
                arrowcolor=FG, bordercolor=BORDER, font=FONT)
    s.map("TCombobox", fieldbackground=[("readonly", PANEL_HI), ("disabled", PANEL)],
          foreground=[("readonly", FG), ("disabled", MUTED)], bordercolor=[("focus", ACCENT)])

    # Кнопки: обычная и акцентная (главное действие).
    s.configure("TButton", background=PANEL_HI, foreground=FG, borderwidth=0, font=FONT)
    s.map("TButton", background=[("active", BORDER)], foreground=[("disabled", MUTED)])
    s.configure("Accent.TButton", background=ACCENT, foreground="#ffffff", font=FONT_BOLD, borderwidth=0)
    s.map("Accent.TButton", background=[("disabled", BORDER), ("active", ACCENT_HI)],
          foreground=[("disabled", MUTED)])

    # Полоса прокрутки и разделители панелей (их пользователь перетаскивает мышью).
    # Полоса прокрутки без «рифления» на бегунке (иначе он выглядит разорванным пополам).
    scrollbar_layout = [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
        ("Vertical.Scrollbar.uparrow", {"side": "top", "sticky": ""}),
        ("Vertical.Scrollbar.downarrow", {"side": "bottom", "sticky": ""}),
        ("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})]
    s.layout("Vertical.TScrollbar", scrollbar_layout)  # type: ignore[call-overload]
    s.configure("Vertical.TScrollbar", background=PANEL_HI, troughcolor=BG, arrowcolor=MUTED,
                bordercolor=BG, lightcolor=PANEL_HI, darkcolor=PANEL_HI)
    s.map("Vertical.TScrollbar", background=[("active", BORDER)])
    s.configure("TPanedwindow", background=BG)
    s.configure("Sash", background=BORDER, lightcolor=BORDER, darkcolor=BORDER, bordercolor=BG)

    _apply_paddings(s)
