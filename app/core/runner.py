"""Раннер: выполняет выбранные функции вкладки в правильном порядке.

Он единственное место, которое знает, как связать данные из ``registry``
с кодом сервисов. GUI только собирает ``Job`` и показывает журнал.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field

from ..paths import KNOWN_HOSTS_FILE
from . import userdb, wsl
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
    if job.tab == "linux":
        return _run_linux(job, log)
    if "wsl_remove" in job.features:
        return _run_wsl_remove(job, log)
    return _run_wsl(job, log)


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
# Сохраняет данные созданного WSL-пользователя в локальную базу (data/users.db).
# Ошибка базы не отменяет создание пользователя: в журнал пишется предупреждение.
def _remember_wsl_user(ctx: Context, distro: str, opts: dict) -> None:
    """Запоминает логин, пароль и sudo созданного пользователя WSL."""
    name = opts["username"].strip()
    try:
        userdb.save_user(distro, name, opts["password"], bool(opts.get("sudo", True)))
    except (sqlite3.Error, OSError) as exc:
        ctx.warn(f"Пользователь {name} создан, но не сохранён в локальной базе: {exc}")
        return
    ctx.ok(f"Пользователь {name} сохранён в локальной базе данных (data/users.db).")


# Удаление выбранных пользователем дистрибутивов WSL (и, по флажку, самой WSL).
def _run_wsl_remove(job: Job, log: LogFunc) -> JobResult:
    """Удаляет выбранные дистрибутивы по очереди; итог - отдельным шагом."""
    titles, result = _titles(), JobResult()
    opts = job.features["wsl_remove"]
    try:
        wsl.remove_distributions(log, list(opts.get("distros") or []),
                                 bool(opts.get("remove_wsl")))
        result.steps.append((titles["wsl_remove"], True, ""))
    except StepFailed as exc:
        log("err", f"{titles['wsl_remove']}: {exc}")
        result.steps.append((titles["wsl_remove"], False, str(exc)))
    return result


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
    if not wsl.is_installed(distro):
        raise ConnectionFailed(f"Дистрибутив «{distro}» не установлен. Включите функцию "
                               "«Установка WSL и дистрибутива» или выберите установленный.")

    # В WSL 1 нет systemd - ни включить его, ни запускать службы там нельзя.
    needs_systemd = any(f in feats for f in ("wsl_systemd", *SERVICES))
    if needs_systemd and wsl.distro_version(distro) == "1":
        raise SetupError(wsl.wsl1_message(distro))

    # Дальше работаем внутри выбранного дистрибутива от имени root.
    executor: Executor = WSLExecutor(distro)
    os_info = detect_os(executor)
    log("ok", f"ОС: {os_info.name}. ID_LIKE={' '.join(os_info.id_like) or '-'} → "
              f"семейство: {FAMILY_TITLES[os_info.family]}.")
    ctx = Context(executor, os_info, log, is_wsl=True)

    # Настройки wsl.conf применяются только после перезапуска дистрибутива.
    systemd_feature = "wsl_systemd" in feats
    systemd_failed = False
    for fid in ("wsl_user", "wsl_systemd"):
        if fid not in feats:
            continue
        try:
            if fid == "wsl_user":
                o = feats[fid]
                wsl.create_user(ctx, o["username"].strip(), o["password"],
                                sudo=bool(o.get("sudo", True)))
                _remember_wsl_user(ctx, distro, o)
            else:
                wsl.enable_systemd(ctx)
            result.steps.append((titles[fid], True, ""))
        except StepFailed as exc:
            ctx.err(f"{titles[fid]}: {exc}")
            result.steps.append((titles[fid], False, str(exc)))
            if fid == "wsl_systemd":
                systemd_failed = True

    # Службам в WSL нужен работающий systemd. Если его не включили флажком - включаем сами,
    # перезапускаем дистрибутив и ждём, пока systemd закончит загрузку, ДО установки служб.
    if needs_systemd and not systemd_failed and not wsl.systemd_running(ctx):
        if not systemd_feature:
            ctx.warn("Для работы служб в WSL нужен systemd - включаю его автоматически…")
            wsl.enable_systemd(ctx)
        wsl.restart_distro(ctx, distro)
        if not wsl.wait_systemd(ctx):
            raise StepFailed("systemd не запустился в WSL. Выполните в PowerShell wsl --shutdown, "
                             "запустите дистрибутив и повторите настройку.")

    _run_services(ctx, job, result, titles)
    return result
