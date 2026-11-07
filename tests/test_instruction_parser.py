# Тесты разбора инструкции: блоки команд должны выделяться отдельно (для кнопок «Копировать»).
import unittest

from app.gui.instruction_parser import parse_instruction

SAMPLE = """# Заголовок
Обычный **текст** с `кодом`.
```bash
adduser admin
usermod -aG sudo admin
```
Конец.
"""


class ParseInstruction(unittest.TestCase):
    def test_kinds_and_order(self):
        kinds = [k for k, _ in parse_instruction(SAMPLE)]
        self.assertEqual(kinds, ["head", "text", "code", "text"])

    def test_code_block_is_copied_without_fences(self):
        code = [v for k, v in parse_instruction(SAMPLE) if k == "code"]
        self.assertEqual(code, ["adduser admin\nusermod -aG sudo admin"])

    def test_markup_removed_from_text(self):
        text = [v for k, v in parse_instruction(SAMPLE) if k == "text"][0]
        self.assertEqual(text, "Обычный текст с кодом.")

    def test_real_instruction_has_copyable_commands(self):
        from app.paths import DOCS_DIR
        parts = parse_instruction((DOCS_DIR / "ssh_root_user.md").read_text(encoding="utf-8"))
        self.assertTrue(any(k == "code" and v.strip() for k, v in parts))


if __name__ == "__main__":
    unittest.main()
