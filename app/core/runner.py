"""Раннер: выполняет выбранные функции вкладки в правильном порядке.

Он единственное место, которое знает, как связать данные из ``registry``
с кодом сервисов. GUI только собирает ``Job`` и показывает журнал.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ..paths import KNOWN_HOSTS_FILE
from . import wsl
from .context import Context, LogFunc
from .distro import FAMILY_TITLES, detect_os
from .executor import Executor, SSHExecutor, WSLExecutor
from .models import (AuthFailed, ConnectionFailed, NotRoot, SetupError,
                     SSHCredentials, StepFailed)
from .registry import TABS
from .services import SERVICES, service_class
from .ssh_setup import setup_ssh

# Ошибки подключения - дальше идти бессмысленно, пробрасываем их в GUI.
FATAL = (AuthFailed, ConnectionFailed, NotRoot)


# Задача: что и где настраивать (собирается в интерфейсе).
@dataclass
class Job:
    tab: str                                   # "linux" | "wsl"
    params: dict                               # параметры вкладки (host, user, distro...)
    features: dict[str, dict]                  # включённые функции -> их опции


# Итог задачи: список шагов и общий успех.
@dataclass
class JobResult:
    steps: list[tuple[str, bool, str]] = field(default_factory=list)  # (название, успех, сообщение)

    @property
    def ok(self) -> bool:
        return all(ok for _, ok, _ in self.steps)


# Словарь «id функции -> название» для сообщений.
def _titles() -> dict[str, str]:
    return {f.id: f.title for tab in TABS for f in tab.features}


# Выполняет сервисы в порядке из SERVICES; сбой одного не мешает остальным.
def _run_services(ctx: Context, job: Job, result: JobResult, titles: dict[str, str]) -> None:
    """Выполняет сервисы из реестра; сбой одного шага не отменяет остальные."""
    for fid in SERVICES:
        if fid not in job.features:
            continue
        try:
            # для «database» класс зависит от выбранной СУБД (MySQL/MariaDB/PostgreSQL)
            service_class(fid, job.features[fid])().run(ctx, job.features[fid])
            result.steps.append((titles[fid], True, ""))
        except StepFailed as exc:
            ctx.err(f"{titles[fid]}: {exc}")
            result.steps.append((titles[fid], False, str(exc)))


# Точка входа ядра: выбирает сценарий по вкладке.
def run_job(job: Job, log: LogFunc) -> JobResult:
    """Выполняет задачу. Бросает AuthFailed/NotRoot/ConnectionFailed при проблемах с подключением."""
    return _run_linux(job, log) if job.tab == "linux" else _run_wsl(job, log)


# ---------------------------------------------------------------- Linux (SSH)
def _run_linux(job: Job, log: LogFunc) -> JobResult:
    p, titles, result = job.params, _titles(), JobResult()
    # Данные входа из полей вкладки Linux.
    creds = SSHCredentials(p["host"].strip(), p["user"].strip(), p["password"], int(p["port"]))
    executor = SSHExecutor(creds, KNOWN_HOSTS_FILE)
    try:
        log("info", f"Подключаюсь к {executor.label}…")
        # Проверка подключения и прав (root или sudo) - до любых изменений.
        executor.probe()
        os_info = detect_os(executor)
        log("ok", f"ОС: {os_info.name}. ID_LIKE={' '.join(os_info.id_like) or '-'} → "
                  f"семейство: {FAMILY_TITLES[os_info.family]}.")
        # Контекст знает порт SSH, чтобы файрвол его не закрыл.
        ctx = Context(executor, os_info, log, ssh_port=creds.port)

        # Сначала SSH-ключи, потом сервисы: так ключ уже будет на сервере.
        if "ssh" in job.features:
            try:
                creds = setup_ssh(ctx, creds, job.features["ssh"])
                result.steps.append((titles["ssh"], True, ""))
            except SetupError as exc:
                # Ошибки подключения - дальше идти нельзя, передаём наверх.
                if isinstance(exc, FATAL):
                    raise
                ctx.err(f"{titles['ssh']}: {exc}")
                result.steps.append((titles["ssh"], False, str(exc)))
        _run_services(ctx, job, result, titles)
        return result
    finally:
        executor.close()


# ---------------------------------------------------------------- WSL
def _run_wsl(job: Job, log: LogFunc) -> JobResult:
    titles, result = _titles(), JobResult()
    distro = job.params["distro"].strip()
    feats = job.features

    # Шаг установки WSL и дистрибутива (если выбран).
    if "wsl_setup" in feats:
        try:
            wsl.ensure_wsl_and_distro(log, distro, feats["wsl_setup"].get("wsl_version", "2"))
            result.steps.append((titles["wsl_setup"], True, ""))
        except SetupError as exc:
            log("err", f"{titles['wsl_setup']}: {exc}")
            result.steps.append((titles["wsl_setup"], False, str(exc)))
            return result  # без WSL остальное невозможно

    # Нужен ли доступ внутрь Linux (пользователь, systemd или сервисы).
    needs_linux = any(f in feats for f in ("wsl_user", "wsl_systemd", *SERVICES))
    if not needs_linux:
        return result
    if not wsl.is_windows():
        raise ConnectionFailed("WSL доступен только в Windows.")
    if distro not in wsl.list_installed():
        raise ConnectionFailed(f"Дистрибутив «{distro}» не установлен. Включите функцию "
                               "«Установка WSL и дистрибутива» или выберите установленный.")

    # Дальше работаем внутри выбранного дистрибутива от имени root.
    executor: Executor = WSLExecutor(distro)
    os_info = detect_os(executor)
    log("ok", f"ОС: {os_info.name}. ID_LIKE={' '.join(os_info.id_like) or '-'} → "
              f"семейство: {FAMILY_TITLES[os_info.family]}.")
    ctx = Context(executor, os_info, log, is_wsl=True)

    # Настройки wsl.conf применяются только после перезапуска дистрибутива.
    restart_needed = False
    for fid in ("wsl_user", "wsl_systemd"):
        if fid not in feats:
            continue
        try:
            if fid == "wsl_user":
                o = feats[fid]
                wsl.create_user(ctx, o["username"].strip(), o["password"])
            else:
                restart_needed = wsl.enable_systemd(ctx)
            result.steps.append((titles[fid], True, ""))
        except StepFailed as exc:
            ctx.err(f"{titles[fid]}: {exc}")
            result.steps.append((titles[fid], False, str(exc)))

    _run_services(ctx, job, result, titles)
    # Перезапуск - в самом конце, чтобы не прервать установку сервисов.
    if restart_needed:
        wsl.restart_distro(ctx, distro)
    return result
