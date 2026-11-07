# Разбор текста инструкции (markdown) на части. Не зависит от Tkinter,
# поэтому проверяется обычными автотестами.
from __future__ import annotations


# Разбирает markdown-текст инструкции на части: ("text"|"head"|"code", строки).
# Блоки кода (между ```) отдельно, чтобы к каждому добавить кнопку «Копировать».
def parse_instruction(content: str) -> list[tuple[str, str]]:
    parts: list[tuple[str, str]] = []
    code: list[str] = []
    in_code = False
    for line in content.splitlines():
        if line.strip().startswith("```"):
            if in_code and code:
                parts.append(("code", "\n".join(code)))  # конец блока кода
            code, in_code = [], not in_code
        elif in_code:
            code.append(line)
        elif line.startswith("#"):
            parts.append(("head", line.lstrip("# ").strip()))
        else:
            parts.append(("text", line.replace("**", "").replace("`", "")))
    return parts
