# Макет tkinter.ttk (см. __init__.py).
from . import Flex, Misc


class Widget(Misc):
    pass


class Frame(Widget):
    pass


class Label(Widget):
    pass


class Button(Widget):
    pass


class Checkbutton(Widget):
    pass


class Entry(Widget):
    pass


class Combobox(Widget):
    pass


class Scrollbar(Widget):
    pass


class Notebook(Widget):
    pass


class PanedWindow(Widget):
    pass


# У стилей первый аргумент - имя стиля.
class Style(Misc):
    def configure(self, style, **kwargs):  # type: ignore[override]
        return Flex()
