"""Certbot (бесплатные сертификаты Let's Encrypt)."""
from __future__ import annotations

import shlex

from ..context import Context
from .base import ManagedService, ServiceDef

# Автопродление: штатный systemd-таймер пакета; если его нет - запись в cron.
RENEWAL = r"""
if las_systemd && systemctl list-unit-files 'certbot*.timer' 2>/dev/null | grep -q timer; then
  T=$(systemctl list-unit-files 'certbot*.timer' | awk '/timer/ {print $1; exit}')
  systemctl enable --now "$T"
  echo "Автопродление сертификатов включено ($T)."
elif [ -d /etc/crontabs ]; then
  touch /etc/crontabs/root
  grep -q "certbot renew" /etc/crontabs/root || echo "0 3 * * * certbot renew -q" >> /etc/crontabs/root
  echo "Автопродление сертификатов добавлено в crontab root."
elif [ -d /etc/cron.d ]; then
  echo "0 3 * * * root certbot renew -q" > /etc/cron.d/las-certbot-renew
  echo "Автопродление сертификатов добавлено в /etc/cron.d."
else
  echo "WARN: нет ни systemd-таймера, ни cron - автопродление не настроено."
fi
"""

# Скрипт выпуска сертификата: плагин nginx, если nginx установлен, иначе standalone.
ISSUE = r"""
if las_has nginx; then MODE=--nginx; else MODE=--standalone; fi
certbot $MODE -d @DOMAIN@ -m @EMAIL@ --agree-tos --no-eff-email --non-interactive
"""


# Certbot: установка, автопродление и (по желанию) выпуск сертификата.
class Certbot(ManagedService):
    # Описание сервиса (сначала пробуем пакет с плагином nginx, затем без него).
    definition = ServiceDef(
        id="certbot", title="Certbot",
        binaries=("certbot",),
        packages={
            "debian": (("certbot", "python3-certbot-nginx"), ("certbot",)),
            "rhel": (("certbot", "python3-certbot-nginx"), ("certbot",)),
            "arch": (("certbot", "certbot-nginx"), ("certbot",)),
            "suse": (("certbot", "python3-certbot-nginx"), ("certbot",)),
            "alpine": (("certbot", "certbot-nginx"), ("certbot",)),
        },
    )

    # В RHEL-клонах certbot находится в репозитории EPEL - подключаем его заранее.
    def pre_install(self, ctx: Context) -> None:
        # В RHEL-клонах certbot лежит в репозитории EPEL (в Fedora - уже в основном).
        if ctx.family == "rhel" and ctx.os.os_id != "fedora":
            ctx.info("Подключаю репозиторий EPEL (если ещё не подключён)…")
            if ctx.sh(ctx.pm.install(["epel-release"]), check=False).ok:
                ctx.sh(ctx.pm.refresh(), check=False, quiet=True)

    # Автопродление - всегда; сертификат - только если указаны домен и e-mail.
    def configure(self, ctx: Context, opts: dict) -> None:
        ctx.sh(RENEWAL)
        domain, email = (opts.get("domain") or "").strip(), (opts.get("email") or "").strip()
        if domain and email:
            ctx.info(f"Запрашиваю сертификат для {domain} (нужны открытый порт 80 и DNS-запись)…")
            ctx.sh(ISSUE.replace("@DOMAIN@", shlex.quote(domain)).replace("@EMAIL@", shlex.quote(email)))
            ctx.ok(f"Сертификат для {domain} получен.")
        else:
            ctx.info("Домен и e-mail не указаны - сертификат не запрашивался, настроено только автопродление.")
