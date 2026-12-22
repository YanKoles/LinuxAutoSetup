# Макет Tkinter для автотестов интерфейса.
#
# Настоящий Tk требует экран и библиотеки Tcl/Tk, которых нет на серверах сборки.
# Этот макет повторяет только «форму» Tkinter: классы виджетов принимают любые
# аргументы, любые методы существуют и ничего не рисуют. Этого достаточно, чтобы
# выполнить ВЕСЬ код интерфейса и поймать опечатки, неверные имена и ошибки логики.
# Ошибки самого Tk (неверная опция, поведение на экране) макет не находит -
# для них есть ручной чек-лист в docs/TESTING.md.
from __future__ import annotations


class TclError(Exception):
    pass


# Универсальное «значение»: ведёт себя как число 800, его можно вызывать,
# индексировать, распаковывать на пару и спрашивать у него любые атрибуты.
class Flex(int):
    def __new__(cls, value: int = 800):
        return int.__new__(cls, value)

    def __call__(self, *args, **kwargs):
        return Flex()

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return Flex()

    def __getitem__(self, key):
        return Flex()

    def __iter__(self):
        return iter((Flex(), Flex()))


# Имена методов настоящего Tkinter, которые использует программа.
TK_PREFIXES = ("winfo_", "wm_", "pack", "grid", "place", "tag_", "grab_", "add_", "focus", "update",
               "unbind", "selection_", "clipboard_", "option_", "theme_", "wait_", "tk_", "after_")
TK_METHODS = {"title", "protocol", "lift", "columnconfigure", "rowconfigure", "add", "see", "window_create",
              "yview", "yview_scroll", "bbox", "create_window", "itemconfigure", "map", "layout",
              "attributes", "withdraw", "transient", "set", "tk"}

CALLS: list[tuple] = []        # отложенные вызовы after(...): (виджет, функция)
CLIPBOARD: list[str] = [""]    # «буфер обмена»


# Общий предок всех виджетов и окон.
class Misc:
    def __init__(self, *args, **kwargs) -> None:
        self.master = args[0] if args and isinstance(args[0], Misc) else None
        self._opts = dict(kwargs)
        self._bindings: dict[object, list] = {}
        self._override = False
        self._alive = True
        self._state = "normal"
        self.command = kwargs.get("command")

    # Методы Tk, которых нет в макете явно, существуют и возвращают Flex. Но только известные
    # имена: обращение к несуществующему атрибуту НАШЕГО кода (опечатка, поле используется
    # раньше, чем создано) должно, как и в настоящем Tkinter, давать AttributeError.
    def __getattr__(self, name):
        if name.startswith(TK_PREFIXES) or name in TK_METHODS:
            return lambda *args, **kwargs: Flex()
        raise AttributeError(f"{type(self).__name__}: нет атрибута {name!r}")

    def configure(self, **kwargs):
        self._opts.update(kwargs)

    config = configure

    def cget(self, key):
        return self._opts.get(key, "")

    def bind(self, sequence=None, func=None, add=None):
        self._bindings.setdefault(sequence, []).append(func)

    bind_all = bind

    def after(self, ms, func=None, *args):
        if not self._alive:
            raise TclError("окно уничтожено")
        CALLS.append((self, func))
        return f"after#{len(CALLS)}"

    def winfo_exists(self):
        return self._alive

    def winfo_toplevel(self):
        return self

    def destroy(self):
        self._alive = False

    def invoke(self):
        return self.command() if self.command else None

    def clipboard_clear(self):
        CLIPBOARD[0] = ""

    def clipboard_append(self, text):
        CLIPBOARD[0] += text

    # --- методы окна ---
    def state(self, spec=None):
        if spec is None:
            return self._state
        return None

    def overrideredirect(self, flag=None):
        if flag is None:
            return self._override
        self._override = bool(flag)

    wm_overrideredirect = overrideredirect

    def iconify(self):
        self._state = "iconic"

    def deiconify(self):
        self._state = "normal"

    def geometry(self, spec=None):
        return "800x600+10+10" if spec is None else None

    wm_geometry = geometry

    def minsize(self, *args):
        return (Flex(600), Flex(400)) if not args else None

    def wait_window(self, *args):
        return None

    def mainloop(self):
        return None


class Tk(Misc):
    def report_callback_exception(self, exc, val, tb):
        raise val


class Toplevel(Misc):
    pass


class Frame(Misc):
    pass


class Label(Misc):
    pass


class Canvas(Misc):
    pass


class Menu(Misc):
    pass


class Event:
    pass


# Текстовое поле с настоящим содержимым: журнал проверяется по нему.
class Text(Misc):
    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._buf = ""

    def insert(self, index, chars, *tags):
        self._buf += chars

    def get(self, first="1.0", last="end"):
        return self._buf[:-1] if last == "end-1c" and self._buf.endswith("\n") else self._buf

    def delete(self, first, last=None):
        if last == "end":
            self._buf = ""
            return
        count = int(str(last).split(".")[0]) - 1          # удалить первые count строк
        self._buf = "".join(self._buf.splitlines(True)[count:])

    def index(self, spec):
        return f"{self._buf.count(chr(10)) + 1}.0"


# Переменные Tk с настоящими get/set и подпиской на изменения.
class Variable:
    def __init__(self, master=None, value=None, name=None) -> None:
        self._value = value
        self._traces: list = []

    def get(self):
        return self._value

    def set(self, value):
        self._value = value
        for callback in self._traces:
            callback("name", "", "write")

    def trace_add(self, mode, callback):
        self._traces.append(callback)


class StringVar(Variable):
    def __init__(self, master=None, value="", name=None) -> None:
        super().__init__(master, value, name)


class BooleanVar(Variable):
    def get(self):
        return bool(self._value)
