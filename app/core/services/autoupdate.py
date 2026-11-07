# Автообновление отдельного сервиса.
#
# На целевой машине создаётся небольшой скрипт, который с заданным пользователем
# интервалом (по умолчанию неделя) обновляет только пакеты этого сервиса,
# а не всю систему. Расписание:
#   * systemd  -> таймер las-autoupdate-<id>.timer (OnUnitActiveSec = интервал);
#   * Alpine   -> строка в /etc/crontabs/root;
#   * иначе    -> файл /etc/cron.d/las-autoupdate-<id>.
# Для cron скрипт запускается каждый час, а сам проверяет по файлу-метке,
# прошёл ли нужный интервал: так работает любой интервал, а не только «раз в N дней».
from __future__ import annotations

from ..context import Context

# Шаблон shell-скрипта; @ИМЯ@ заменяются значениями перед отправкой.
TEMPLATE = r"""
set -e
SCRIPT=/usr/local/sbin/las-autoupdate-@ID@.sh
mkdir -p /usr/local/sbin /var/lib
# --- сам скрипт обновления, который будет запускать расписание ---
cat > "$SCRIPT" <<'LAS_EOF_SCRIPT'
#!/bin/sh
# Создано LinuxAutoSetup: автообновление пакетов @ID@ (интервал: @HOURS@ ч.)
PATH="$PATH:/usr/local/sbin:/usr/sbin:/sbin"; export PATH
INTERVAL=$((@HOURS@ * 3600))
STAMP=/var/lib/las-autoupdate-@ID@.stamp
# При запуске из cron (--cron) пропускаем запуск, если с прошлого обновления прошло мало времени.
if [ "$1" = "--cron" ] && [ -f "$STAMP" ]; then
  now=$(date +%s); last=$(cat "$STAMP" 2>/dev/null || echo 0)
  if [ $((now - last)) -lt $((INTERVAL - 300)) ]; then exit 0; fi
fi
@REFRESH@ || true
@UPGRADE@ && date +%s > "$STAMP"
LAS_EOF_SCRIPT
chmod 755 "$SCRIPT"

# --- расписание ---
if las_systemd; then
  cat > /etc/systemd/system/las-autoupdate-@ID@.service <<'LAS_EOF_SVC'
[Unit]
Description=LinuxAutoSetup: автообновление @ID@
[Service]
Type=oneshot
ExecStart=/usr/local/sbin/las-autoupdate-@ID@.sh
LAS_EOF_SVC
  cat > /etc/systemd/system/las-autoupdate-@ID@.timer <<'LAS_EOF_TIMER'
[Unit]
Description=LinuxAutoSetup: автообновление @ID@ каждые @HOURS@ ч.
[Timer]
OnBootSec=15min
OnUnitActiveSec=@HOURS@h
RandomizedDelaySec=10min
[Install]
WantedBy=timers.target
LAS_EOF_TIMER
  systemctl daemon-reload
  systemctl enable --now las-autoupdate-@ID@.timer
  echo "Автообновление включено (systemd-таймер, каждые @HOURS@ ч.)."
elif [ -d /etc/crontabs ]; then
  touch /etc/crontabs/root
  sed -i "\#las-autoupdate-@ID@#d" /etc/crontabs/root
  echo "0 * * * * $SCRIPT --cron" >> /etc/crontabs/root
  echo "Автообновление включено (crontab root, каждые @HOURS@ ч.)."
elif [ -d /etc/cron.d ]; then
  echo "0 * * * * root $SCRIPT --cron" > /etc/cron.d/las-autoupdate-@ID@
  echo "Автообновление включено (/etc/cron.d, каждые @HOURS@ ч.)."
else
  echo "WARN: нет ни systemd, ни cron - расписание не создано. Скрипт лежит в $SCRIPT."
fi
"""


# Создаёт на целевой машине скрипт и расписание автообновления пакетов сервиса.
# hours - интервал между обновлениями в часах (выбирает пользователь).
def enable_autoupdate(ctx: Context, service_id: str, packages: list[str], hours: int) -> None:
    if not packages:
        ctx.warn("Автообновление пропущено: пакет установлен не из репозитория ОС.")
        return
    ctx.info(f"Включаю автообновление (каждые {hours} ч.)…")
    script = (TEMPLATE.replace("@ID@", service_id)
              .replace("@HOURS@", str(hours))
              .replace("@REFRESH@", ctx.pm.refresh())
              .replace("@UPGRADE@", ctx.pm.upgrade(packages)))
    ctx.sh(script)
    ctx.ok("Автообновление настроено.")
