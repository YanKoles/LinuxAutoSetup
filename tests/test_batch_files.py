# Проверка .bat-файлов: cmd.exe неверно читает файлы с переводами строк LF
# (команды «режутся» на куски: 'cho', 'ndowed'...), поэтому все .bat обязаны быть с CRLF,
# а build_exe.bat - ещё и только ASCII (он выполняется до смены кодовой страницы).
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class BatchFiles(unittest.TestCase):
    def test_all_batch_files_use_crlf(self):
        for bat in ROOT.glob("*.bat"):
            with self.subTest(file=bat.name):
                data = bat.read_bytes()
                self.assertEqual(data.count(b"\n"), data.count(b"\r\n"), "найдены переводы строк LF")

    def test_build_script_is_ascii(self):
        self.assertTrue((ROOT / "build_exe.bat").read_bytes().isascii())


if __name__ == "__main__":
    unittest.main()
