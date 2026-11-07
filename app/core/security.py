# Общие средства безопасности: ограничения ввода и маскирование секретов.
#
# Модуль не зависит от интерфейса и от сети - его используют проверка ввода
# (registry.py), журнал (gui/tab_view.py) и тесты.
from __future__ import annotations

from collections.abc import Iterable

# ---------- ограничения длины полей (защита от случайной вставки «простыни» текста) ----------
MAX_HOST = 253          # максимальная длина DNS-имени
MAX_USER = 32           # максимальная длина имени пользователя Linux
MAX_SECRET = 256        # пароли
MAX_TEXT = 256          # прочие текстовые поля (домен, e-mail, имя дистрибутива...)

# Символы, которые нельзя пропускать в пароли и другие значения: перевод строки
# и нулевой байт ломают передачу значений в shell (например, пароль для sudo
# передаётся первой строкой - перевод строки внутри него превратил бы остаток в команду).
FORBIDDEN_CHARS = frozenset("\r\n\x00")

# Чем заменяются секреты в журнале.
MASK = "••••••"


# Есть ли в строке управляющие символы (перевод строки, табуляция, \x00 и т.п.).
def has_control_chars(text: str) -> bool:
    return any(ch in FORBIDDEN_CHARS or (ord(ch) < 32 and ch != "\t") or ord(ch) == 127
               for ch in text)


# Проверка «безопасного» текста: не длиннее limit и без управляющих символов.
# Возвращает текст ошибки (без названия поля) или None, если всё в порядке.
def check_text(text: str, limit: int) -> str | None:
    if len(text) > limit:
        return f"не длиннее {limit} символов"
    if has_control_chars(text):
        return "не должно содержать переводов строк и служебных символов"
    return None


# Маскирует секреты (пароли) в строках журнала.
# Даже если удалённая команда случайно выведет пароль, он не попадёт ни на экран,
# ни в файл журнала. Короткие «секреты» (1-2 символа) не маскируем: иначе
# журнал превратился бы в сплошные звёздочки.
class Redactor:
    MIN_SECRET_LEN = 3

    def __init__(self, secrets: Iterable[str] = ()) -> None:
        # Длинные секреты заменяем первыми, чтобы часть одного не испортила другой.
        self._secrets = sorted({s for s in secrets if len(s) >= self.MIN_SECRET_LEN},
                               key=len, reverse=True)

    # Возвращает строку, в которой каждый секрет заменён на MASK.
    def mask(self, text: str) -> str:
        for secret in self._secrets:
            if secret in text:
                text = text.replace(secret, MASK)
        return text

    # Забывает секреты (вызывается, когда задача завершена).
    def clear(self) -> None:
        self._secrets = []
