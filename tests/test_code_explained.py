# Документ docs/CODE_EXPLAINED.md должен описывать каждую строку кода и
# соответствовать текущей версии файлов (иначе номера строк в нём неверны).
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class CodeExplained(unittest.TestCase):
    def test_every_line_is_explained_and_document_is_current(self):
        res = subprocess.run([sys.executable, str(ROOT / "tools" / "code_explained" / "gen.py"), "--check"],
                             capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)


if __name__ == "__main__":
    unittest.main()
