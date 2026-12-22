# Проверка логики интерфейса без экрана: tests/gui_smoke.py выполняется в отдельном
# процессе, где вместо настоящего Tkinter подставлен макет tests/fake_tk.
# Проверяется: создание окна в трёх режимах рамки, масштаб, растягивание и сворачивание,
# запуск настройки и все варианты её завершения, маскирование паролей, диалоги.
import os
import subprocess
import sys
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent


class GuiSmoke(unittest.TestCase):
    def test_gui_logic_on_fake_tkinter(self):
        env = {**os.environ, "PYTHONPATH": str(TESTS / "fake_tk"), "PYTHONIOENCODING": "utf-8"}
        res = subprocess.run([sys.executable, str(TESTS / "gui_smoke.py")], capture_output=True,
                             text=True, encoding="utf-8", env=env)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("GUI_SMOKE_OK", res.stdout)


if __name__ == "__main__":
    unittest.main()
