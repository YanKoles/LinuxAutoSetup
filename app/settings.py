# Сохранение последних введённых параметров (без паролей) в data/settings.json
# и ведение дневного журнала работы в data/logs/.
#
# Устойчивость к сбоям:
#   * файл настроек пишется атомарно (сначала во временный файл, потом замена) -
#     если компьютер выключится посреди записи, старые настройки не испортятся;
#   * повреждённый или «чужой» файл настроек не роняет программу - он просто игнорируется;
#   * старые журналы удаляются автоматически, а размер одного журнала ограничен.
from __future__ import annotations

import json
import math
import os
import tempfile
import time
from datetime import datetime
from pathlib import Path

from .paths import LOG_DIR, SETTINGS_FILE, ensure_data_dirs

# Эти поля запоминаются между запусками. Пароли - никогда.
REMEMBERED = {"linux": ("host", "port", "user"), "wsl": ("distro",)}
MAX_REMEMBERED_LEN = 256           # слишком длинные значения из файла не подставляем в поля
LOG_KEEP_DAYS = 30                 # журналы старше этого срока удаляются при запуске
MAX_LOG_BYTES = 5 * 1024 * 1024    # дневной журнал больше 5 МБ дальше не растёт


# Читает настройки; если файла нет, он повреждён или в нём не словарь - возвращает {}.
def load_settings() -> dict:
    try:
        data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


# Запомненные параметры вкладки: только известные поля и только короткие строки.
# Защищает от ручной правки settings.json «чем попало».
def remembered_params(tab_id: str) -> dict[str, str]:
    section = load_settings().get(tab_id)
    if not isinstance(section, dict):
        return {}
    return {key: value for key in REMEMBERED.get(tab_id, ())
            if isinstance(value := section.get(key), str) and len(value) <= MAX_REMEMBERED_LEN}


# Атомарная запись текста в файл: временный файл в той же папке + os.replace.
def _atomic_write(path: Path, text: str) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# Записывает словарь настроек целиком (ошибки записи не критичны - молча игнорируем).
def _write(data: dict) -> None:
    try:
        ensure_data_dirs()
        _atomic_write(SETTINGS_FILE, json.dumps(data, ensure_ascii=False, indent=2))
    except OSError:
        pass  # настройки - удобство, их потеря не должна ломать работу


# Запоминает параметры вкладки (адрес, логин, дистрибутив) без паролей.
def save_settings(tab_id: str, params: dict) -> None:
    data = load_settings()
    data[tab_id] = {k: str(params.get(k, "")) for k in REMEMBERED.get(tab_id, ())}
    _write(data)


# Масштаб интерфейса, выбранный пользователем (1.0 = 100%).
# Любое «странное» значение (текст, NaN, бесконечность) превращается в 100%.
def load_zoom() -> float:
    ui = load_settings().get("ui")
    try:
        zoom = float(ui.get("zoom", 1.0)) if isinstance(ui, dict) else 1.0
    except (TypeError, ValueError):
        return 1.0
    return zoom if math.isfinite(zoom) else 1.0


# Запоминает масштаб интерфейса, чтобы при следующем запуске он сохранился.
def save_zoom(zoom: float) -> None:
    data = load_settings()
    data["ui"] = {"zoom": zoom}
    _write(data)


# Дописывает строку в дневной журнал data/logs/ГГГГ-ММ-ДД.log.
# Строка уже должна быть очищена от секретов (см. core/security.Redactor).
def write_log_line(level: str, text: str) -> None:
    try:
        ensure_data_dirs()
        now = datetime.now()
        path = LOG_DIR / f"{now:%Y-%m-%d}.log"
        if path.exists() and path.stat().st_size > MAX_LOG_BYTES:
            return  # защита диска: «бесконечный» вывод не заполнит его журналом
        with path.open("a", encoding="utf-8") as fh:
            fh.write(f"{now:%H:%M:%S} [{level}] {text}\n")
    except OSError:
        pass


# Удаляет журналы старше LOG_KEEP_DAYS дней (вызывается при запуске программы).
def cleanup_old_logs(now: float | None = None) -> int:
    limit = (now if now is not None else time.time()) - LOG_KEEP_DAYS * 86400
    removed = 0
    try:
        for path in LOG_DIR.glob("*.log"):
            if path.stat().st_mtime < limit:
                path.unlink()
                removed += 1
    except OSError:
        pass
    return removed
