# Вкладка: параметры подключения, список функций, кнопка запуска и журнал.
#
# Одна и та же реализация используется для вкладок Linux и WSL - различаются
# только данные из core.registry. Три блока (параметры, функции, журнал) лежат
# в панелях с перетаскиваемыми разделителями: пользователь сам выбирает, сколько
# места отдать каждому блоку. Настройка выполняется в фоновом потоке, сообщения
# передаются в интерфейс через очередь, поэтому окно не «зависает».
from __future__ import annotations

import queue
import sqlite3
import threading
import traceback
import tkinter as tk
from tkinter import ttk

from ..core import userdb, wsl
from ..core.models import AuthFailed, NotRoot, SetupError
from ..core.registry import (BOOL, PASSWORD, Feature, Tab, validate_feature, validate_params,
                             validate_selection)
from ..core.runner import Job, JobResult, run_job
from ..core.security import Redactor
from ..paths import DOCS_DIR
from ..settings import remembered_params, save_settings, write_log_line
from . import dialogs, theme
from .widgets import FeatureRow, LogView, OptionWidget, ScrollableFrame

# Как часто (мс) главный поток забирает сообщения из очереди фонового потока.
POLL_MS = 100


class TabView(ttk.Frame):
    # Вкладка, на которой сейчас идёт настройка (общая для всех вкладок).
    # Одновременно разрешена только одна настройка: две параллельные задачи
    # спорили бы за пакетный менеджер и мешали друг другу в журнале.
    _active: TabView | None = None

    def __init__(self, parent: tk.Misc, tab: Tab) -> None:
        super().__init__(parent)
        theme.bind_padding(self, (18, 14, 18, 14))  # отступы растут вместе с масштабом
        self.tab = tab
        self._queue: queue.Queue[tuple] = queue.Queue()  # сообщения из фонового потока
        self._running = False                            # идёт ли сейчас настройка
        self._redactor = Redactor()                      # маскирует пароли в журнале
        self._instruction: dialogs.TextViewer | None = None  # открытое окно инструкции (если есть)
        self._supported = tab.id != "wsl" or wsl.is_windows()

        # Нижняя панель с кнопками - вне блоков, поэтому всегда на виду при любом размере окна.
        self._build_actions()

        # Три модуля («Параметры», «Функции», «Журнал») с перетаскиваемыми границами.
        # Каждый модуль - карточка с заголовком; при изменении размера окна растягиваются
        # только «Функции» и «Журнал», а «Параметры» сохраняют свою высоту.
        self.paned = ttk.PanedWindow(self, orient="vertical")
        self.paned.pack(fill="both", expand=True)
        self._build_params(self._module("ПАРАМЕТРЫ", weight=0))
        self._build_features(self._module("ФУНКЦИИ", weight=3))
        self._build_log(self._module("ЖУРНАЛ", weight=2))

        self.after(POLL_MS, self._drain)
        if not self._supported:
            self.start_btn.state(["disabled"])
            self.status.configure(text="WSL доступен только в Windows 10/11 - эта вкладка здесь неактивна.")

    # ---------------------------------------------------------------- построение блоков
    # Создаёт модуль-карточку: рамка, полоса заголовка и тело для содержимого.
    # Возвращает тело (в него добавляют виджеты) и сразу кладёт модуль в разделяемую область.
    def _module(self, title: str, weight: int) -> ttk.Frame:
        card = tk.Frame(self.paned, bg=theme.BG, highlightthickness=1,
                        highlightbackground=theme.BORDER, highlightcolor=theme.BORDER)
        tk.Label(card, text=title, bg=theme.PANEL, fg=theme.MUTED, font=theme.FONT_BOLD,
                 anchor="w", padx=14, pady=6).pack(fill="x")
        body = ttk.Frame(card)
        theme.bind_padding(body, (12, 10, 12, 10))
        body.pack(fill="both", expand=True)
        self.paned.add(card, weight=weight)
        return body

    # Нижняя панель действий: запуск настройки, очистка журнала, инструкция.
    def _build_actions(self) -> None:
        controls = ttk.Frame(self)
        controls.pack(side="bottom", fill="x", pady=(10, 0))
        self.start_btn = ttk.Button(controls, text="▶  Начать настройку", style="Accent.TButton",
                                    command=self._on_start)
        self.start_btn.pack(side="left")
        ttk.Button(controls, text="Очистить журнал", command=lambda: self.log.clear()).pack(side="left", padx=(10, 0))
        # Журнал целиком - в буфер обмена: удобно отправить текст ошибки, а не снимок экрана.
        ttk.Button(controls, text="Копировать журнал", command=self._copy_log).pack(side="left", padx=10)
        if self.tab.id == "linux":
            ttk.Button(controls, text="Инструкция: пользователь root",
                       command=self._show_instruction).pack(side="left")
        if self.tab.id == "wsl":
            ttk.Button(controls, text="Сохранённые пользователи",
                       command=self._show_users).pack(side="left")
        self.status = ttk.Label(controls, text="", style="Muted.TLabel")
        self.status.pack(side="left", padx=10)

    # Модуль «Параметры»: поля вкладки (адрес сервера или дистрибутив WSL).
    # Колонки одинаково растягиваются (uniform), поэтому поля не вылезают за край окна.
    def _build_params(self, body: ttk.Frame) -> None:
        self.param_widgets: dict[str, OptionWidget] = {}
        remembered = remembered_params(self.tab.id)  # последние введённые значения (проверенные)
        for col, opt in enumerate(self.tab.params):
            widget = OptionWidget(body, opt, editable_choice=(opt.id == "distro"), width=10)
            if remembered.get(opt.id):
                widget.var.set(remembered[opt.id])
            widget.frame.grid(row=0, column=col, sticky="ew", padx=(0 if col == 0 else 14, 0))
            body.columnconfigure(col, weight=1, uniform="params")
            self.param_widgets[opt.id] = widget
        if self.tab.id == "wsl":
            self._build_wsl_extras(body, len(self.tab.params))

    # Модуль «Функции»: прокручиваемый список функций (строки растягиваются на всю ширину).
    def _build_features(self, body: ttk.Frame) -> None:
        scroll = ScrollableFrame(body)
        scroll.pack(fill="both", expand=True)
        self.rows: dict[str, FeatureRow] = {}
        for feature in self.tab.features:
            row = FeatureRow(scroll.inner, feature)
            row.pack(fill="x", pady=(0, 8), padx=(0, 8))
            self.rows[feature.id] = row

    # Модуль «Журнал».
    def _build_log(self, body: ttk.Frame) -> None:
        self.log = LogView(body)
        self.log.pack(fill="both", expand=True)

    # ---------------------------------------------------------------- WSL: список дистрибутивов
    # Кнопка «Обновить список» рядом со списком дистрибутивов (только вкладка WSL).
    def _build_wsl_extras(self, card: ttk.Frame, column: int) -> None:
        ttk.Button(card, text="Обновить список", command=self._load_distros).grid(
            row=0, column=column, sticky="sw", padx=(14, 0))
        if self._supported:
            self._load_distros()

    # Список дистрибутивов получаем в потоке: wsl.exe может отвечать медленно.
    def _load_distros(self) -> None:
        if not self._supported:
            return

        def work() -> None:
            installed, online = wsl.list_installed(), wsl.list_online()
            names = installed + [n for n in online if n not in installed]  # установленные - первыми
            self._queue.put(("distros", names, installed))

        threading.Thread(target=work, daemon=True).start()

    # ---------------------------------------------------------------- запуск
    # Идёт ли сейчас настройка (нужно главному окну при закрытии).
    def is_running(self) -> bool:
        return self._running

    # Собирает введённые значения: параметры вкладки и опции включённых функций.
    def _collect(self) -> tuple[dict, dict[str, dict]]:
        params = {oid: w.value for oid, w in self.param_widgets.items()}
        selected = {fid: row.values() for fid, row in self.rows.items() if row.enabled.get()}
        return params, selected

    # Текст для окна подтверждения: что именно будет сделано (пароли не показываются).
    def _describe(self, params: dict, selected: dict[str, dict]) -> str:
        if self.tab.id == "linux":
            lines = [f"Сервер: {params['user']}@{params['host']}:{params['port']}"]
        else:
            lines = [f"Дистрибутив WSL: {params['distro']}"]
        lines.append("")
        by_id: dict[str, Feature] = {f.id: f for f in self.tab.features}
        for fid, values in selected.items():
            feature = by_id[fid]
            lines.append(f"✔ {feature.title}")
            for opt in feature.options:
                # Интервал не имеет смысла, пока автообновление выключено.
                if opt.depends and not values.get(opt.depends):
                    continue
                value = values.get(opt.id)
                if opt.kind == BOOL:
                    shown = "да" if value else "нет"
                elif opt.kind == PASSWORD:
                    shown = "задан" if value else "—"
                elif isinstance(value, (list, tuple)):
                    shown = ", ".join(str(name) for name in value) if value else "—"
                else:
                    shown = str(value) if value else "—"
                lines.append(f"     • {opt.label}: {shown}")
            lines.append("")
        return "\n".join(lines).rstrip()

    # Нажата «Начать настройку»: проверка данных -> подтверждение -> запуск потока.
    def _on_start(self) -> None:
        if self._running:
            return  # повторное нажатие во время работы игнорируется
        other = TabView._active
        if other is not None and other is not self:
            dialogs.info(self, "Настройка уже идёт",
                         f"Сейчас выполняется настройка на вкладке «{other.tab.title}». "
                         "Дождитесь её окончания и запустите эту.")
            return
        params, selected = self._collect()
        if not selected:
            dialogs.info(self, "Ничего не выбрано", "Включите хотя бы одну функцию флажком слева от названия.")
            return

        # Проверяем введённые данные и показываем все ошибки сразу.
        by_id = {f.id: f for f in self.tab.features}
        errors = validate_params(self.tab, params)
        for fid, values in selected.items():
            errors += validate_feature(by_id[fid], values)
        errors += validate_selection(self.tab, selected)
        if errors:
            dialogs.error(self, "Проверьте данные", "Исправьте, пожалуйста:\n\n• " + "\n• ".join(errors))
            return

        # Окно подтверждения со списком выбранного.
        question = "Будут выполнены следующие действия. Начать настройку?"
        if "wsl_remove" in selected:
            question = ("Внимание: выбранные дистрибутивы WSL будут удалены безвозвратно. "
                        "Продолжить?")
        if not dialogs.ask(self, "Подтверждение", question,
                           yes="Начать", no="Отмена", details=self._describe(params, selected)):
            return

        save_settings(self.tab.id, params)
        self._redactor = Redactor(self._secrets(params, selected))
        self._set_running(True)
        self.log.append("info", "─" * 40)
        write_log_line("info", f"Запуск настройки: вкладка «{self.tab.title}».")
        job = Job(self.tab.id, params, selected)
        threading.Thread(target=self._worker, args=(job,), daemon=True).start()

    # Все пароли, введённые для этой задачи: их нельзя показывать в журнале.
    def _secrets(self, params: dict, selected: dict[str, dict]) -> list[str]:
        secrets = [str(params.get(o.id) or "") for o in self.tab.params if o.kind == PASSWORD]
        by_id = {f.id: f for f in self.tab.features}
        for fid, values in selected.items():
            secrets += [str(values.get(o.id) or "") for o in by_id[fid].options if o.kind == PASSWORD]
        return secrets

    # Блокирует кнопку запуска на время работы и показывает статус.
    def _set_running(self, running: bool) -> None:
        self._running = running
        TabView._active = self if running else None
        if not running:
            self._redactor.clear()  # задача закончилась - пароли больше не храним
        self.start_btn.state(["disabled"] if running else ["!disabled"])
        self.status.configure(text="Выполняется настройка… не закрывайте программу." if running else "")

    # ---------------------------------------------------------------- фоновый поток
    # Выполняет задачу в отдельном потоке; результат и сообщения кладёт в очередь.
    def _worker(self, job: Job) -> None:
        mask = self._redactor.mask  # каждая строка проходит через маскирование паролей

        def log(level: str, text: str) -> None:
            text = mask(text)
            write_log_line(level, text)               # дублируем в файл журнала
            self._queue.put(("log", level, text))     # и отправляем в окно

        try:
            result = run_job(job, log)
            result.steps = [(title, ok, mask(msg)) for title, ok, msg in result.steps]
            self._queue.put(("done", result))
        except (AuthFailed, NotRoot) as exc:
            write_log_line("err", mask(str(exc)))
            self._queue.put(("auth", mask(str(exc))))
        except SetupError as exc:
            write_log_line("err", mask(str(exc)))
            self._queue.put(("fail", mask(str(exc))))
        except Exception as exc:  # непредвиденная ошибка: полный след - в журнал-файл
            write_log_line("crash", mask(traceback.format_exc()))
            self._queue.put(("fail", mask(f"Непредвиденная ошибка: {exc}")))

    # Забирает сообщения из очереди в главном потоке и обновляет интерфейс.
    # Tkinter нельзя трогать из других потоков, поэтому всё идёт через очередь.
    def _drain(self) -> None:
        try:
            self._process_queue()
        finally:
            # Следующий опрос планируется в любом случае: ошибка при обработке одного события
            # не должна навсегда остановить журнал и оставить кнопку запуска заблокированной.
            try:
                self.after(POLL_MS, self._drain)
            except tk.TclError:
                pass  # окно уже закрыто - опрашивать больше нечего

    # Разбирает всё, что накопилось в очереди: строки журнала и события.
    def _process_queue(self) -> None:
        lines: list[tuple[str, str]] = []  # строки журнала копим и выводим разом - так быстрее
        events: list[tuple] = []
        try:
            while True:
                kind, *payload = self._queue.get_nowait()
                if kind == "log":
                    lines.append((payload[0], payload[1]))
                else:
                    events.append((kind, *payload))
        except queue.Empty:
            pass
        if lines:
            self.log.append_many(lines)
        for kind, *payload in events:  # события после журнала: окно итога видит все строки
            if kind == "distros":
                self._apply_distros(payload[0], payload[1] if len(payload) > 1 else None)
            elif kind == "done":
                self._finish(payload[0])
            elif kind == "auth":
                self._on_auth_error(payload[0])
            elif kind == "fail":
                self._set_running(False)
                self.log.append("err", payload[0])
                dialogs.error(self, "Не удалось выполнить настройку", payload[0])

    # Подставляет найденные дистрибутивы в выпадающий список и в галочки удаления.
    def _apply_distros(self, names: list[str], installed: list[str] | None = None) -> None:
        widget = self.param_widgets.get("distro")
        if widget and names:
            widget.set_choices(names)
        row = self.rows.get("wsl_remove")
        if row is not None and installed is not None:
            target = row.option_widgets.get("distros")
            if target is not None:
                target.set_choices(list(installed))

    # Настройка завершена: итог в журнал и в окно (успех или список ошибок).
    def _finish(self, result: JobResult) -> None:
        self._set_running(False)
        done = sum(1 for _, ok, _ in result.steps if ok)
        total = len(result.steps)
        self.log.append("ok" if result.ok else "warn", f"Готово: успешно {done} из {total}.")
        write_log_line("ok" if result.ok else "warn", f"Готово: успешно {done} из {total}.")
        # В окне показываем сообщение целиком: в нём может быть пошаговая инструкция.
        failed = [f"• {title}: {msg or 'ошибка'}" for title, ok, msg in result.steps if not ok]
        if result.ok:
            dialogs.info(self, "Готово", f"Настройка завершена успешно ({done} из {total}).")
        else:
            dialogs.error(self, "Завершено с ошибками",
                          f"Успешно: {done} из {total}. Подробности - в журнале.", "\n\n".join(failed))

    # Копирует весь журнал в буфер обмена (пароли в нём уже замаскированы).
    def _copy_log(self) -> None:
        self.clipboard_clear()
        self.clipboard_append(self.log.get_text())
        # Короткое подтверждение в строке состояния; через 2,5 секунды возвращаем прежний текст,
        # если за это время его не сменило что-то другое (например, начало настройки).
        notice, previous = "Журнал скопирован в буфер обмена.", str(self.status.cget("text"))
        self.status.configure(text=notice)
        self.after(2500, lambda: str(self.status.cget("text")) == notice
                   and self.status.configure(text=previous))

    # Открывает инструкцию по созданию пользователя с правами root (с кнопками копирования).
    # Повторное нажатие не плодит окна: уже открытое окно просто выводится на передний план.
    def _show_instruction(self) -> None:
        viewer = self._instruction
        if viewer is not None and viewer.winfo_exists():
            viewer.deiconify()
            viewer.lift()
            viewer.focus_force()
            return
        self._instruction = dialogs.TextViewer(self, "Как создать пользователя с правами root",
                                               DOCS_DIR / "ssh_root_user.md")

    # Показывает пользователей WSL, сохранённых в локальной базе data/users.db.
    def _show_users(self) -> None:
        try:
            users = userdb.list_users()
        except (sqlite3.Error, OSError) as exc:
            dialogs.error(self, "Сохранённые пользователи", f"Не удалось прочитать базу данных: {exc}")
            return
        write_log_line("info", f"Открыт список сохранённых пользователей WSL: записей {len(users)}.")
        dialogs.info(self, "Сохранённые пользователи",
                     "Данные взяты из локальной базы data/users.db. Пароли хранятся в открытом "
                     "виде - не передавайте эту папку посторонним.\n\n"
                     "Выделите нужные строки и нажмите Ctrl+C, чтобы скопировать.",
                     userdb.format_users(users))

    # Не удалось войти: предлагаем открыть инструкцию по созданию пользователя.
    def _on_auth_error(self, message: str) -> None:
        self._set_running(False)
        self.log.append("err", message)
        if dialogs.ask(self, "Не удалось войти на сервер",
                       f"{message}\n\nЕсли такого пользователя ещё нет, создайте его по инструкции "
                       "и повторите настройку. Открыть инструкцию?",
                       yes="Открыть инструкцию", no="Закрыть", kind="warn"):
            self._show_instruction()
