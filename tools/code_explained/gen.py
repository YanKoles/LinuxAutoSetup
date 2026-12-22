# Сборка docs/CODE_EXPLAINED.md - построчного описания кода.
#
# Пояснения хранятся в data/*.py: для каждого файла программы - список блоков
# (первая строка, последняя строка, текст). Скрипт вставляет в документ сами
# строки кода с номерами и пояснения под ними и ПРОВЕРЯЕТ, что каждая строка
# кода (кроме пустых и комментариев) покрыта пояснением.
#
# Запуск:   python tools/code_explained/gen.py           - пересобрать документ
#           python tools/code_explained/gen.py --check   - только проверить (для тестов)
# После изменения кода номера строк сдвигаются: поправьте диапазоны в data/
# (сообщения скрипта подскажут, какие строки не описаны) и пересоберите документ.
from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path
from types import ModuleType

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]                      # корень проекта
DATA = HERE / "data"
OUTPUT = ROOT / "docs" / "CODE_EXPLAINED.md"

# Порядок файлов в документе: точка входа, инфраструктура, ядро, сервисы, интерфейс, скрипты.
ORDER = ["main.py", "app/paths.py", "app/settings.py", "app/core/userdb.py", "app/single_instance.py",
         "app/core/models.py", "app/core/security.py", "app/core/registry.py",
         "app/core/distro.py", "app/core/pkgmgr.py", "app/core/svcctl.py",
         "app/core/executor.py", "app/core/askpass.py", "app/core/context.py",
         "app/core/runner.py", "app/core/ssh_setup.py", "app/core/wsl.py",
         "app/core/services/base.py", "app/core/services/autoupdate.py",
         "app/core/services/nginx.py", "app/core/services/firewall.py",
         "app/core/services/docker.py", "app/core/services/cron.py",
         "app/core/services/mysql.py", "app/core/services/postgres.py",
         "app/core/services/certbot.py", "app/core/services/__init__.py",
         "app/gui/theme.py", "app/gui/widgets.py", "app/gui/dialogs.py",
         "app/gui/instruction_parser.py", "app/gui/tab_view.py", "app/gui/window.py",
         "run.bat", "run.sh", "build_exe.bat"]
LANG = {".py": "python", ".sh": "bash", ".bat": "bat"}
# Ссылка на строки внутри пояснения: «**44:**», «**44-47:**», «**44-47, 50:**», «**61 (docstring):**».
LINE_REF = re.compile(r"\*\*(\d+(?:-\d+)?(?:, \d+(?:-\d+)?)*)(?: \([^)]*\))?:\*\*")


# Строка не требует пояснения: пустая или комментарий (# в Python/sh, rem в .bat).
def is_comment(line: str, suffix: str) -> bool:
    s = line.strip()
    if not s:
        return True
    if suffix == ".bat":
        low = s.lower()
        return low == "rem" or low.startswith("rem ") or s.startswith("::")
    return s.startswith("#") and not s.startswith("#!")


# Загружает файл пояснений data/<путь через __>.py как модуль.
def load(rel: str) -> ModuleType | None:
    path = DATA / (rel.replace("/", "__") + ".py")
    if not path.exists():
        return None
    spec = importlib.util.spec_from_file_location("explained_" + path.stem.replace(".", "_"), path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# Собирает текст документа; возвращает (текст, список проблем).
def build() -> tuple[str, list[str]]:
    out, problems, toc, total = [], [], [], 0
    for rel in ORDER:
        src = (ROOT / rel).read_text(encoding="utf-8").replace("\r\n", "\n").split("\n")
        if src and src[-1] == "":
            src = src[:-1]
        suffix = Path(rel).suffix
        module = load(rel)
        if module is None:
            problems.append(f"{rel}: нет файла пояснений")
            continue
        anchor = rel.replace("/", "").replace(".", "").replace("_", "")
        toc.append(f"- [`{rel}`](#{anchor}) - {module.SHORT}")
        out.append(f'\n<a id="{anchor}"></a>\n\n## `{rel}`\n\n{module.INTRO.strip()}\n')
        covered: set[int] = set()
        prev = 0
        for first, last, text in module.BLOCKS:
            if not 1 <= first <= last <= len(src):
                problems.append(f"{rel}: диапазон {first}-{last} вне файла ({len(src)} строк)")
                continue
            if first <= prev:
                problems.append(f"{rel}: диапазон {first}-{last} пересекается с предыдущим")
            prev = last
            covered.update(range(first, last + 1))
            # Ссылки вида «**44-47:**» внутри пояснения должны указывать на строки своего блока.
            for ref in LINE_REF.finditer(text):
                numbers = [int(n) for n in re.findall(r"\d+", ref.group(1))]
                if any(not first <= n <= last for n in numbers):
                    problems.append(f"{rel}: в блоке {first}-{last} ссылка «{ref.group(0)}» вне блока")
            width = len(str(last))
            code = "\n".join(f"{i:>{width}} │ {src[i - 1]}" for i in range(first, last + 1))
            title = f"Строка {first}" if first == last else f"Строки {first}–{last}"
            out.append(f"#### {title}\n\n```{LANG[suffix]}\n{code}\n```\n\n{text.strip()}\n")
        missing = [i for i, line in enumerate(src, 1) if not is_comment(line, suffix) and i not in covered]
        total += sum(1 for line in src if not is_comment(line, suffix))
        if missing:
            problems.append(f"{rel}: не описаны строки {missing}")
    head = (HERE / "head.md").read_text(encoding="utf-8")
    doc = head.replace("@TOC@", "\n".join(toc)).replace("@TOTAL@", str(total)) + "\n".join(out)
    return doc, problems


def main(argv: list[str]) -> int:
    doc, problems = build()
    for problem in problems:
        print(problem)
    if "--check" in argv:
        current = OUTPUT.read_text(encoding="utf-8") if OUTPUT.exists() else ""
        if current != doc:
            print("docs/CODE_EXPLAINED.md устарел - выполните: python tools/code_explained/gen.py")
            return 1
        return 1 if problems else 0
    if problems:
        print("Документ не собран: сначала опишите все строки.")
        return 1
    OUTPUT.write_text(doc, encoding="utf-8")
    print(f"Готово: {OUTPUT} ({len(doc)} символов)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
