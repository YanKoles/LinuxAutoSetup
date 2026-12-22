# Главное окно: строка заголовка в стиле Windows (кнопки справа), масштабирование
# интерфейса и вкладки Linux / WSL.
#
# Системная рамка отключается (overrideredirect), вместо неё рисуется своя:
#   * строка заголовка: название слева, справа - масштаб (A− 100% A+) и три кнопки
#     «свернуть», «развернуть», «закрыть» - в том же порядке и виде, что в окнах Windows;
#   * восемь тонких «захватов» по краям и углам окна - за них окно растягивается мышью;
#   * перетаскивание окна за заголовок, двойной щелчок по заголовку - развернуть/вернуть.
# Своя рамка по умолчанию включается только в Windows. В Linux и macOS используется обычная
# рамка ОС (кнопки рисует сама система, а в нашей строке остаются название и масштаб):
# там окно без рамки у многих оконных менеджеров не получает ввод с клавиатуры, а в Wayland
# его нельзя двигать. Принудительно: ключ --native-frame или --custom-frame при запуске.
#
# Масштаб интерфейса меняется: кнопками A−/A+, клавишами Ctrl + «+» / «−» / «0»
# и Ctrl + колесо мыши. Выбранный масштаб запоминается между запусками.
from __future__ import annotations

import sys
import traceback
import tkinter as tk
from tkinter import ttk

from ..core.registry import TABS
from ..settings import load_zoom, save_zoom, write_log_line
from . import dialogs, theme
from .tab_view import TabView

TITLE = "Linux AutoSetup"
BASE_SIZE = (1040, 760)   # размер окна при масштабе 100%
MIN_SIZE = (960, 680)     # минимальный размер при масштабе 100%
BAR_HEIGHT = 38           # высота строки заголовка при масштабе 100% (пикселей)
EDGE = 4                  # толщина захвата на сторонах окна (пикселей)
CORNER = 10               # размер захвата в углах окна (пикселей)

# Символы кнопок управления окном (как в Windows).
GLYPH_MIN, GLYPH_MAX, GLYPH_RESTORE, GLYPH_CLOSE = "—", "☐", "❐", "✕"

# Захваты для растягивания: имя -> (курсор X11/Tk, где сидит захват по горизонтали и вертикали).
# -1 = левый/верхний край, 0 = середина (растягивается вдоль стороны), +1 = правый/нижний.
GRIPS = {
    "n": ("top_side", 0, -1), "s": ("bottom_side", 0, 1),
    "w": ("left_side", -1, 0), "e": ("right_side", 1, 0),
    "nw": ("top_left_corner", -1, -1), "ne": ("top_right_corner", 1, -1),
    "sw": ("bottom_left_corner", -1, 1), "se": ("bottom_right_corner", 1, 1),
}


# Нужна ли собственная рамка: по ключам запуска, иначе - по операционной системе.
def use_custom_frame(argv: list[str]) -> bool:
    if "--native-frame" in argv:
        return False
    if "--custom-frame" in argv:
        return True
    # Своя рамка проверена и надёжно работает в Windows. В Linux окно без рамки у многих
    # оконных менеджеров не получает фокус клавиатуры (в поля нельзя печатать), в Wayland
    # его нельзя двигать, в macOS кнопки окна по правилам системы слева - там рамка системная.
    return sys.platform == "win32"


# Плоская кнопка в строке заголовка: подсвечивается при наведении, как в Windows.
class BarButton(tk.Label):
    def __init__(self, parent: tk.Misc, text: str, command, *, hover: str = theme.PANEL_HI,
                 hover_fg: str = theme.FG, width: int = 5, font: str = theme.FONT_BOLD) -> None:
        super().__init__(parent, text=text, width=width, bg=theme.PANEL, fg=theme.FG,
                         font=font, cursor="hand2")
        self._hover, self._hover_fg = hover, hover_fg
        self.bind("<Enter>", lambda _e: self.configure(bg=self._hover, fg=self._hover_fg))
        self.bind("<Leave>", lambda _e: self.configure(bg=theme.PANEL, fg=theme.FG))
        self.bind("<Button-1>", lambda _e: command())


class MainWindow(tk.Tk):
    def __init__(self, argv: list[str] | None = None) -> None:
        super().__init__()
        self.argv = argv or []
        self.custom_frame = use_custom_frame(self.argv)
        self._maximized = False        # развёрнуто ли окно (для собственной рамки)
        self._normal_geometry = ""     # размер и место до разворачивания
        self._drag = (0, 0)            # смещение курсора при перетаскивании окна
        self._resize_start = (0, 0, 0, 0, 0, 0)  # x, y, ширина, высота окна и позиция курсора
        self.grips: list[tk.Frame] = []

        self.title(TITLE)
        theme.apply_theme(self)
        theme.set_zoom(self, load_zoom())   # восстанавливаем сохранённый масштаб
        self._center(*self._scaled(BASE_SIZE))
        self._build()
        self._apply_zoom_to_window()
        self._bind_zoom_shortcuts()

        self.protocol("WM_DELETE_WINDOW", self.close)
        if self.custom_frame:
            self.overrideredirect(True)
            self.bind("<Map>", self._on_map)
            self.after(60, self._show_in_taskbar)
        self.after(150, self.focus_force)

    # ---------------------------------------------------------------- построение
    def _build(self) -> None:
        # Строка заголовка. Высота пересчитывается при смене масштаба.
        self.bar = tk.Frame(self, bg=theme.PANEL, height=BAR_HEIGHT)
        self.bar.pack(fill="x")
        self.bar.pack_propagate(False)

        # Кнопки управления окном - СПРАВА, порядок слева направо: свернуть, развернуть, закрыть.
        # В pack(side="right") элементы добавляются от правого края, поэтому создаём в обратном порядке.
        if self.custom_frame:
            BarButton(self.bar, GLYPH_CLOSE, self.close, hover=theme.CLOSE_RED,
                      hover_fg="#ffffff").pack(side="right", fill="y")
            self.max_btn = BarButton(self.bar, GLYPH_MAX, self.toggle_maximize)
            self.max_btn.pack(side="right", fill="y")
            BarButton(self.bar, GLYPH_MIN, self.minimize).pack(side="right", fill="y")
            tk.Frame(self.bar, bg=theme.BORDER, width=1).pack(side="right", fill="y", pady=8)

        # Управление масштабом: A− 100% A+ (A+ правее, процент по центру).
        BarButton(self.bar, "A+", lambda: self.change_zoom(+theme.ZOOM_STEP), width=4).pack(side="right", fill="y")
        self.zoom_label = BarButton(self.bar, "100%", lambda: self.set_zoom(1.0), width=6,
                                    font=theme.FONT)
        self.zoom_label.pack(side="right", fill="y")
        BarButton(self.bar, "A−", lambda: self.change_zoom(-theme.ZOOM_STEP), width=4).pack(side="right", fill="y")

        # Название слева; за него (и за пустое место строки) окно можно перетаскивать.
        title = tk.Label(self.bar, text=TITLE, bg=theme.PANEL, fg=theme.MUTED, font=theme.FONT_BOLD)
        title.pack(side="left", padx=14)
        if self.custom_frame:
            for widget in (self.bar, title):
                widget.bind("<ButtonPress-1>", self._drag_start)
                widget.bind("<B1-Motion>", self._drag_move)
                widget.bind("<Double-Button-1>", lambda _e: self.toggle_maximize())

        # Вкладки Linux / WSL.
        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True)
        self.views: list[TabView] = []
        for tab in TABS:
            view = TabView(self.notebook, tab)
            self.notebook.add(view, text=f"  {tab.title}  ")
            self.views.append(view)

        if self.custom_frame:
            self._build_grips()

    # ---------------------------------------------------------------- масштабирование
    # Размер (ширина, высота) с учётом масштаба, но не больше экрана.
    def _scaled(self, size: tuple[int, int]) -> tuple[int, int]:
        z = theme.get_zoom()
        return (min(round(size[0] * z), self.winfo_screenwidth()),
                min(round(size[1] * z), self.winfo_screenheight()))

    # Применяет текущий масштаб к самому окну: высота заголовка, минимальный размер, подпись %.
    def _apply_zoom_to_window(self) -> None:
        z = theme.get_zoom()
        self.bar.configure(height=round(BAR_HEIGHT * z))
        self.minsize(*self._scaled(MIN_SIZE))
        self.zoom_label.configure(text=f"{round(z * 100)}%")

    # Устанавливает масштаб (1.0 = 100%) и запоминает его для следующих запусков.
    def set_zoom(self, zoom: float) -> None:
        old = theme.get_zoom()
        new = theme.set_zoom(self, zoom)
        if new == old:
            return
        self._apply_zoom_to_window()
        # Окно растёт/уменьшается вместе с интерфейсом (если не развёрнуто).
        if not self._maximized and self.state() != "zoomed":
            ratio = new / old
            # ...но не больше экрана: иначе при 200% кнопки окна уехали бы за его край.
            w = min(round(self.winfo_width() * ratio), self.winfo_screenwidth())
            h = min(round(self.winfo_height() * ratio), self.winfo_screenheight())
            self.geometry(f"{max(w, 1)}x{max(h, 1)}")
        save_zoom(new)

    # Меняет масштаб на delta (например, +0.1 = на 10 процентных пунктов).
    def change_zoom(self, delta: float) -> None:
        self.set_zoom(theme.get_zoom() + delta)

    # Горячие клавиши и колесо мыши с Ctrl - как в браузерах и многих окнах Windows.
    def _bind_zoom_shortcuts(self) -> None:
        def zoom_by(delta: float):
            def handler(_e: tk.Event) -> str:
                self.change_zoom(delta)
                return "break"
            return handler

        def reset(_e: tk.Event) -> str:
            self.set_zoom(1.0)
            return "break"

        for seq in ("<Control-equal>", "<Control-plus>", "<Control-KP_Add>"):
            self.bind_all(seq, zoom_by(+theme.ZOOM_STEP))
        for seq in ("<Control-minus>", "<Control-KP_Subtract>"):
            self.bind_all(seq, zoom_by(-theme.ZOOM_STEP))
        self.bind_all("<Control-Key-0>", reset)
        self.bind_all("<Control-KP_0>", reset)

        # Колесо с Ctrl: Windows/macOS присылают MouseWheel (delta), Linux - Button-4/5.
        def wheel(event: tk.Event) -> str:
            up = event.num == 4 or getattr(event, "delta", 0) > 0
            self.change_zoom(theme.ZOOM_STEP if up else -theme.ZOOM_STEP)
            return "break"

        self.bind_all("<Control-MouseWheel>", wheel)
        self.bind_all("<Control-Button-4>", wheel)
        self.bind_all("<Control-Button-5>", wheel)

    # ---------------------------------------------------------------- растягивание окна мышью
    # Создаёт восемь захватов по краям и углам (только для собственной рамки).
    def _build_grips(self) -> None:
        for name, (cursor, hx, hy) in GRIPS.items():
            grip = tk.Frame(self, bg=theme.BORDER, cursor=cursor)
            corner = hx != 0 and hy != 0
            # Ширина/высота: углы - квадраты, стороны - тонкие полосы вдоль края.
            width = CORNER if corner else (EDGE if hx else 0)
            height = CORNER if corner else (EDGE if hy else 0)
            opts: dict = {"x": 0 if hx <= 0 else -width, "y": 0 if hy <= 0 else -height,
                          "relx": 1 if hx > 0 else 0, "rely": 1 if hy > 0 else 0}
            if width:
                opts["width"] = width
            else:
                opts["relwidth"] = 1
            if height:
                opts["height"] = height
            else:
                opts["relheight"] = 1
            grip.place(**opts)
            grip.bind("<ButtonPress-1>", lambda e: self._resize_start_at(e))
            grip.bind("<B1-Motion>", lambda e, n=name: self._resize_to(e, n))
            self.grips.append(grip)
        self._raise_grips()

    # Захваты должны лежать поверх остального содержимого окна.
    def _raise_grips(self) -> None:
        for grip in self.grips:
            grip.lift()

    # Запоминает исходные размеры окна и положение курсора в начале растягивания.
    def _resize_start_at(self, event: tk.Event) -> None:
        self._resize_start = (self.winfo_x(), self.winfo_y(), self.winfo_width(),
                              self.winfo_height(), event.x_root, event.y_root)

    # Пересчитывает размер окна при движении мыши; name говорит, за какую сторону тянем.
    def _resize_to(self, event: tk.Event, name: str) -> None:
        if self._maximized:
            return
        x0, y0, w0, h0, px, py = self._resize_start
        dx, dy = event.x_root - px, event.y_root - py
        min_w, min_h = self.minsize()
        x, y, w, h = x0, y0, w0, h0
        if "e" in name:
            w = max(w0 + dx, min_w)
        if "s" in name:
            h = max(h0 + dy, min_h)
        if "w" in name:       # левый край: меняем ширину и сдвигаем окно
            w = max(w0 - dx, min_w)
            x = x0 + (w0 - w)
        if "n" in name:       # верхний край: меняем высоту и сдвигаем окно
            h = max(h0 - dy, min_h)
            y = y0 + (h0 - h)
        self.geometry(f"{w}x{h}+{x}+{y}")

    # ---------------------------------------------------------------- геометрия и действия
    # Помещает окно на экран: по центру по горизонтали и чуть выше середины.
    def _center(self, width: int, height: int) -> None:
        x = max((self.winfo_screenwidth() - width) // 2, 0)
        y = max((self.winfo_screenheight() - height) // 3, 0)
        self.geometry(f"{width}x{height}+{x}+{y}")

    # Начало перетаскивания окна за заголовок: запоминаем, где схватили.
    def _drag_start(self, event: tk.Event) -> None:
        self._drag = (event.x_root - self.winfo_x(), event.y_root - self.winfo_y())

    # Перетаскивание: двигаем окно вслед за курсором (в развёрнутом виде не двигаем).
    def _drag_move(self, event: tk.Event) -> None:
        if not self._maximized:
            self.geometry(f"+{event.x_root - self._drag[0]}+{event.y_root - self._drag[1]}")

    # Рабочая область экрана без панели задач (Windows); в других системах - весь экран.
    def _work_area(self) -> tuple[int, int, int, int]:
        if sys.platform == "win32":
            try:
                import ctypes
                from ctypes import wintypes
                rect = wintypes.RECT()
                # SPI_GETWORKAREA = 0x0030
                ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0)  # type: ignore[attr-defined]
                return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top
            except Exception:
                pass
        return 0, 0, self.winfo_screenwidth(), self.winfo_screenheight()

    # «Развернуть» / «Восстановить». В собственной рамке окно растягивается на рабочую область.
    def toggle_maximize(self) -> None:
        if not self.custom_frame:
            try:
                self.state("normal" if self.state() == "zoomed" else "zoomed")
            except tk.TclError:           # некоторые Linux-оконные менеджеры не знают 'zoomed'
                self.attributes("-zoomed", not self.attributes("-zoomed"))
            return
        if self._maximized:
            self.geometry(self._normal_geometry)
        else:
            self._normal_geometry = self.geometry()
            x, y, w, h = self._work_area()
            self.geometry(f"{w}x{h}+{x}+{y}")
        self._maximized = not self._maximized
        self.max_btn.configure(text=GLYPH_RESTORE if self._maximized else GLYPH_MAX)
        # В развёрнутом виде края растягивать нельзя - прячем захваты.
        for grip in self.grips:
            if self._maximized:
                grip.place_forget()
        if not self._maximized:
            self._build_grips_again()

    # Возвращает захваты на место после «Восстановить».
    def _build_grips_again(self) -> None:
        for grip in self.grips:
            grip.destroy()
        self.grips = []
        self._build_grips()

    # «Свернуть». Окно без рамки нельзя свернуть напрямую - на время включаем рамку ОС.
    def minimize(self) -> None:
        if self.custom_frame:
            self.update_idletasks()
            self.overrideredirect(False)
        self.iconify()

    # Окно снова показано (развернули из панели задач): пора вернуть вид без системной рамки.
    # Если рамки и так нет (первый показ, наш собственный перепоказ) - делать нечего.
    def _on_map(self, event: tk.Event) -> None:
        if event.widget is self and self.custom_frame and not self.overrideredirect():
            self.after(10, self._restore_frameless)

    # Убирает системную рамку после разворачивания и возвращает окно на панель задач.
    # Состояние проверяется ещё раз: за 10 мс окно могли снова свернуть.
    def _restore_frameless(self) -> None:
        if self.state() != "normal" or self.overrideredirect():
            return
        self.overrideredirect(True)
        self._show_in_taskbar()  # при смене рамки Windows сбрасывает стиль «окно приложения»

    # Windows: окно без рамки по умолчанию не попадает в панель задач - исправляем стилем окна.
    def _show_in_taskbar(self) -> None:
        if sys.platform != "win32":
            return
        try:
            import ctypes
            hwnd = ctypes.windll.user32.GetParent(self.winfo_id())  # type: ignore[attr-defined]
            style = ctypes.windll.user32.GetWindowLongW(hwnd, -20)  # type: ignore[attr-defined]  # GWL_EXSTYLE
            # убрать WS_EX_TOOLWINDOW (0x80), добавить WS_EX_APPWINDOW (0x40000)
            style = (style & ~0x00000080) | 0x00040000
            ctypes.windll.user32.SetWindowLongW(hwnd, -20, style)  # type: ignore[attr-defined]
            self.withdraw()                 # перерисовываем окно, чтобы стиль применился
            self.after(10, self.deiconify)
        except Exception:
            pass  # панель задач - удобство, без неё программа работает

    # Любая ошибка в обработчике кнопки/события не должна «молча» ломать окно:
    # полный след пишем в журнал Logs/, пользователю - понятное сообщение.
    # (Tkinter вызывает этот метод вместо печати ошибки в консоль.)
    def report_callback_exception(self, exc, val, tb) -> None:  # type: ignore[override]
        write_log_line("crash", "".join(traceback.format_exception(exc, val, tb)))
        try:
            dialogs.error(self, "Внутренняя ошибка",
                          "Что-то пошло не так. Программа продолжит работу; подробности записаны "
                          "в журнал в папке Logs.", f"{exc.__name__}: {val}")
        except Exception:
            pass  # если не удаётся даже показать окно - ошибка уже в журнале

    # Закрытие окна; если идёт настройка, сначала спрашиваем подтверждение.
    def close(self) -> None:
        if any(view.is_running() for view in self.views):
            if not dialogs.ask(self, "Настройка выполняется",
                               "Сейчас идёт настройка. Если закрыть программу, она прервётся на "
                               "середине - сервер может остаться в промежуточном состоянии.\n\nВсё равно закрыть?",
                               yes="Закрыть", no="Продолжить", kind="warn"):
                return
        self.destroy()
