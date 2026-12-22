# type: ignore
# (строка выше: файл работает с макетом Tkinter, проверка типов по настоящему Tkinter здесь не имеет смысла)
# Прогон всей логики интерфейса на макете Tkinter (tests/fake_tk).
# Запускается отдельным процессом из test_gui_smoke.py с PYTHONPATH на макет,
# поэтому не мешает настоящему Tkinter. Любая ошибка -> исключение и ненулевой код выхода.
from __future__ import annotations

import sys
import threading
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import tkinter as tk  # noqa: E402  (это макет)

assert hasattr(tk, "Flex"), "должен быть загружен макет tests/fake_tk, а не настоящий tkinter"

from app import settings  # noqa: E402
from app.core import runner, wsl  # noqa: E402
from app.core.models import AuthFailed, StepFailed  # noqa: E402
from app.gui import dialogs, tab_view, theme, widgets, window  # noqa: E402


# Событие мыши/клавиатуры с нужными полями.
def event(**fields) -> types.SimpleNamespace:
    base = dict(x_root=500, y_root=400, num=0, delta=120, state=0, width=640, widget=None)
    return types.SimpleNamespace(**{**base, **fields})


# Поток, который выполняет работу сразу (чтобы тест был предсказуемым).
class InstantThread:
    def __init__(self, target=None, args=(), daemon=None) -> None:
        self._target, self._args = target, args

    def start(self) -> None:
        self._target(*self._args)


def check_window(argv: list[str], custom: bool) -> window.MainWindow:
    win = window.MainWindow(argv)
    assert win.custom_frame is custom, (argv, win.custom_frame)
    # Кнопки окна есть только у собственной рамки; масштаб - всегда.
    assert hasattr(win, "max_btn") is custom
    assert str(win.zoom_label.cget("text")).endswith("%")

    # --- масштаб: границы, шаг, сброс ---
    win.set_zoom(1.5)
    assert theme.get_zoom() == 1.5 and win.zoom_label.cget("text") == "150%"
    win.set_zoom(99)
    assert theme.get_zoom() == theme.ZOOM_MAX
    win.set_zoom(0.01)
    assert theme.get_zoom() == theme.ZOOM_MIN
    win.change_zoom(+theme.ZOOM_STEP)
    assert theme.get_zoom() == round(theme.ZOOM_MIN + theme.ZOOM_STEP, 2)
    for handlers in win._bindings.values():        # горячие клавиши и колесо с Ctrl
        for handler in handlers:
            if handler is not None:
                handler(event(num=4, widget=win))
    win.set_zoom(1.0)
    assert win.zoom_label.cget("text") == "100%"

    # --- окно: развернуть/восстановить, свернуть/вернуть, растянуть, перетащить ---
    win.toggle_maximize()
    win.toggle_maximize()
    if custom:
        assert win._maximized is False and len(win.grips) == 8
        win.toggle_maximize()
        assert win._maximized is True
        win._resize_to(event(), "se")              # в развёрнутом виде не растягивается
        win._drag_move(event())
        win.toggle_maximize()
        assert len(win.grips) == 8
        win._resize_start_at(event())
        for side in window.GRIPS:
            win._resize_to(event(x_root=530, y_root=380), side)
        win._drag_start(event())
        win._drag_move(event(x_root=600))
        win.minimize()
        assert win.overrideredirect() is False and win.state() == "iconic"
        win._restore_frameless()                   # окно ещё свёрнуто - рамку не трогаем
        assert win.overrideredirect() is False
        win.deiconify()
        win._on_map(event(widget=win))
        win._restore_frameless()
        assert win.overrideredirect() is True
        win._on_map(event(widget=win))             # рамки уже нет - повторно ничего не планируется
    win._show_in_taskbar()
    win._center(800, 600)
    return win


def fill_valid(view: tab_view.TabView) -> None:
    values = {"host": "192.168.1.10", "port": "22", "user": "root", "password": "S3cret!pw",
              "distro": "Ubuntu"}
    for oid, widget in view.param_widgets.items():
        widget.var.set(values[oid])
    for row in view.rows.values():
        row.enabled.set(True)
        row._toggle()
    if "wsl_remove" in view.rows:
        # Удаление несовместимо с остальными функциями - в общем сценарии его не включаем.
        view.rows["wsl_remove"].enabled.set(False)
        view.rows["wsl_remove"]._toggle()
    if "wsl_user" in view.rows:
        opts = view.rows["wsl_user"].option_widgets
        opts["username"].var.set("ivan")
        opts["password"].var.set("WslPass123")
        opts["confirm"].var.set("WslPass123")


def check_view(view: tab_view.TabView) -> None:
    shown: list[tuple[str, str, str]] = []        # какие окна показывались
    answers = {"ask": True}
    dialogs.info = lambda parent, title, message, details="": shown.append(("info", title, details))
    dialogs.error = lambda parent, title, message, details="": shown.append(("error", title, message + details))
    dialogs.ask = lambda parent, title, message, **kw: (shown.append(("ask", title, kw.get("details", ""))),
                                                        answers["ask"])[1]

    # 1. Ничего не выбрано.
    for row in view.rows.values():
        row.enabled.set(False)
    view.start_btn.invoke()
    assert shown[-1][1] == "Ничего не выбрано", shown

    # 2. Некорректные данные - список ошибок, запуск не происходит.
    fill_valid(view)
    first = next(iter(view.param_widgets.values()))
    first.var.set("")
    view._on_start()
    assert shown[-1][1] == "Проверьте данные" and not view.is_running(), shown[-1]

    # 3. Отказ в окне подтверждения.
    fill_valid(view)
    answers["ask"] = False
    view._on_start()
    assert shown[-1][0] == "ask" and not view.is_running()
    confirm_text = shown[-1][2]
    assert "S3cret!pw" not in confirm_text and "WslPass123" not in confirm_text, "пароль в подтверждении!"
    assert "✔" in confirm_text

    # 4. Успешный запуск: журнал, маскирование пароля, итог.
    answers["ask"] = True
    seen_jobs: list = []
    # Пароли именно этой вкладки: пароль сервера (Linux) или пароль пользователя (WSL).
    secrets = [s for s in ("S3cret!pw", "WslPass123") if s in str(view._collect())]
    assert secrets, "на вкладке должен быть хотя бы один пароль"

    def fake_run(job, log):
        seen_jobs.append(job)
        log("info", "подключаюсь")
        log("out", "утечка " + " и ".join(secrets) + " в выводе команды")
        return runner.JobResult([("Шаг 1", True, ""), ("Шаг 2", False, f"ошибка с {secrets[0]}\nвторая строка")])

    tab_view.run_job = fake_run
    view._on_start()
    assert view.is_running() and tab_view.TabView._active is view
    view._on_start()                               # повторное нажатие игнорируется
    assert len(seen_jobs) == 1
    view._process_queue()
    assert not view.is_running() and tab_view.TabView._active is None
    log_text = view.log.get_text()
    assert "утечка" in log_text and not any(s in log_text for s in secrets), "пароль попал в журнал!"
    assert "подключаюсь" in log_text and "успешно 1 из 2" in log_text
    assert shown[-1][1] == "Завершено с ошибками" and "вторая строка" in shown[-1][2]
    assert not any(s in shown[-1][2] for s in secrets), "пароль в окне итога!"
    job = seen_jobs[0]
    expected_features = set(view.rows) - {"wsl_remove"}
    assert job.tab == view.tab.id and set(job.features) == expected_features
    for fid in ("nginx", "docker", "cronie", "database", "certbot"):
        assert job.features[fid]["interval"] == "1 недели", job.features[fid]
    assert job.features["database"]["engine"] == "MySQL"

    # 5. Все варианты завершения.
    def run_with(outcome) -> None:
        def fake(job, log):
            if isinstance(outcome, BaseException):
                raise outcome
            return outcome
        tab_view.run_job = fake
        view._on_start()
        view._process_queue()
        assert not view.is_running(), outcome

    run_with(runner.JobResult([("Шаг", True, "")]))
    assert shown[-1][1] == "Готово"
    run_with(AuthFailed("нет такого пользователя"))
    assert shown[-1][1] == "Не удалось войти на сервер"      # и открылась инструкция (ask -> True)
    assert view._instruction is not None
    run_with(StepFailed("что-то сломалось"))
    assert shown[-1][1] == "Не удалось выполнить настройку"
    run_with(RuntimeError("непредвиденное"))
    assert "Непредвиденная ошибка" in shown[-1][2]

    # 6. Вторая вкладка не запускается, пока работает первая.
    other = types.SimpleNamespace(tab=types.SimpleNamespace(title="Другая"))
    tab_view.TabView._active = other  # type: ignore[assignment]
    view._on_start()
    assert shown[-1][1] == "Настройка уже идёт"
    tab_view.TabView._active = None

    # 7. Журнал: копирование, очистка, ограничение размера.
    view._copy_log()
    assert tk.CLIPBOARD[0] == view.log.get_text() and "скопирован" in view.status.cget("text")
    view.log.clear()
    assert view.log.get_text() == ""
    view.log.append_many([("out", f"строка {i}") for i in range(widgets.LogView.MAX_LINES + 50)])
    kept = view.log.get_text().count("\n") + 1
    assert widgets.LogView.MAX_LINES - 1 <= kept <= widgets.LogView.MAX_LINES, kept
    assert view.log.get_text().endswith(f"строка {widgets.LogView.MAX_LINES + 49}")

    # 8. Инструкция: одно окно на вкладку.
    view._instruction = None
    view._show_instruction()
    opened = view._instruction
    view._show_instruction()
    assert view._instruction is opened
    opened._copy_block("ls -la", opened.text)      # type: ignore[union-attr, arg-type]
    assert tk.CLIPBOARD[0] == "ls -la"

    # 8а. Кнопка «Сохранённые пользователи» (только вкладка WSL) показывает данные из базы.
    if view.tab.id == "wsl":
        old_userdb = tab_view.userdb
        tab_view.userdb = types.SimpleNamespace(
            list_users=lambda: [],
            format_users=lambda users: "Сохранённых пользователей пока нет.")
        try:
            view._show_users()
            assert shown[-1][1] == "Сохранённые пользователи", shown[-1]
        finally:
            tab_view.userdb = old_userdb

    # 9. Опрос очереди переживает ошибку внутри обработки.
    view._queue.put(("done", None))                # некорректное событие -> ошибка в _finish
    before = len(tk.CALLS)
    try:
        view._drain()
    except Exception:
        pass
    else:
        raise AssertionError("ожидалась ошибка обработки события")
    assert len(tk.CALLS) == before + 1, "после ошибки опрос очереди должен продолжаться"
    view._set_running(False)

    # 10. Виджеты: зависимые поля, меню, подсказка, колесо мыши.
    row = view.rows["nginx"]
    interval, auto = row.option_widgets["interval"], row.option_widgets["autoupdate"]
    auto.var.set(True)
    auto.var.set(False)
    interval.set_enabled(True)
    interval.num_var.set(" 3 ")
    interval.unit_var.set("дни")
    assert interval.value == "3 дни"
    row._popup(event())
    tip = widgets.Tooltip(row, "текст подсказки")
    tip._schedule(event())
    tip._show()
    tip._show()
    tip._hide()
    scroll = row.master.master.master             # inner -> canvas -> ScrollableFrame
    assert isinstance(scroll, widgets.ScrollableFrame), type(scroll)
    scroll._bind_wheel(event())
    for ev in (event(num=4), event(num=5), event(delta=-120), event(state=4)):
        scroll._on_wheel(ev)
    scroll._unbind_wheel(event())
    view._apply_distros(["Ubuntu", "Debian"], ["Ubuntu", "Debian"])
    if "wsl_remove" in view.rows:
        multi = view.rows["wsl_remove"].option_widgets["distros"]
        assert set(multi.multi_vars) == {"Ubuntu", "Debian"}, multi.multi_vars
        multi.multi_vars["Ubuntu"].set(True)
        assert multi.value == ["Ubuntu"]
        multi.multi_vars["Debian"].set(True)
        assert multi.value == ["Ubuntu", "Debian"]
        multi.set_choices(["Ubuntu", "Debian"])
        assert multi.value == ["Ubuntu", "Debian"], "выбор должен сохраняться при обновлении списка"
    view._apply_distros([])


def main() -> None:
    # Ничего не пишем в настоящую папку data и не запускаем настоящие потоки.
    saved: dict = {}
    settings.save_zoom = lambda zoom: saved.__setitem__("zoom", zoom)
    window.save_zoom = settings.save_zoom
    tab_view.save_settings = lambda tab_id, params: saved.__setitem__(tab_id, dict(params))
    tab_view.remembered_params = lambda tab_id: {"host": "10.0.0.5"} if tab_id == "linux" else {}
    tab_view.write_log_line = lambda level, text: saved.setdefault("log", []).append(text)
    window.write_log_line = tab_view.write_log_line
    window.load_zoom = lambda: 1.25
    tab_view.threading = types.SimpleNamespace(Thread=InstantThread)  # type: ignore[attr-defined]
    wsl.is_windows = lambda: True
    wsl.list_installed = lambda: ["Ubuntu"]
    wsl.list_online = lambda: ["Ubuntu", "Debian"]

    on_windows = sys.platform == "win32"
    check_window(["--native-frame"], custom=False)
    check_window([], custom=on_windows)
    win = check_window(["--custom-frame"], custom=True)
    assert saved["zoom"] == 1.0

    for view in win.views:
        check_view(view)
    assert win.views[0].param_widgets["host"].var.get() == "192.168.1.10"
    assert not any(s in line for line in saved["log"] for s in ("S3cret!pw", "WslPass123")), \
        "пароль в файле журнала!"

    # Диалоги (настоящие классы, не подмены из check_view).
    import importlib
    real = importlib.reload(dialogs)
    real.info(win, "Заголовок", "Сообщение", "детали\nв две строки")
    real.error(win, "Ошибка", "Сообщение")
    assert real.ask(win, "Вопрос", "Да или нет?") is False   # окно «закрыли» - это отмена
    viewer = real.TextViewer(win, "Нет файла", ROOT / "нет-такого-файла.md")
    assert "Не удалось открыть" in viewer.content
    viewer = real.TextViewer(win, "Инструкция", ROOT / "docs" / "ssh_root_user.md")
    assert "useradd" in viewer.text.get() or "adduser" in viewer.text.get()

    # Ошибка в обработчике не роняет программу; закрытие во время настройки - с вопросом.
    window.dialogs.error = lambda *a, **k: saved.__setitem__("crash_dialog", a[1])
    win.report_callback_exception(ValueError, ValueError("пример"), None)
    assert saved["crash_dialog"] == "Внутренняя ошибка" and any("ValueError" in t for t in saved["log"])
    win.views[0]._running = True
    window.dialogs.ask = lambda *a, **k: False
    win.close()
    assert win.winfo_exists()                      # «Продолжить» - окно не закрылось
    window.dialogs.ask = lambda *a, **k: True
    win.close()
    assert not win.winfo_exists()
    win.views[0]._drain()                          # после закрытия окна опрос тихо прекращается
    print("GUI_SMOKE_OK")


if __name__ == "__main__":
    main()
