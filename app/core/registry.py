# Описание функций программы (данные, а не код).
#
# Интерфейс строится из этих описаний автоматически: добавить новую функцию
# значит добавить сюда запись и обработчик в runner.py. Тексты описаний
# показываются во всплывающей подсказке и в контекстном меню рядом с «?».
from __future__ import annotations

import re
from dataclasses import dataclass

from .security import MAX_HOST, MAX_SECRET, MAX_TEXT, MAX_USER, check_text

# Виды полей ввода для опций.
BOOL, TEXT, PASSWORD, CHOICE, INTERVAL = "bool", "text", "password", "choice", "interval"

# Единицы интервала автообновления -> количество часов в одной единице.
INTERVAL_UNITS = {"часы": 1, "дни": 24, "недели": 168}
DEFAULT_INTERVAL = "1 недели"   # по умолчанию автообновление раз в неделю
MAX_INTERVAL_VALUE = 999        # верхняя граница числа в интервале


# Одна опция функции (флажок, текст, пароль, список или интервал).
@dataclass(frozen=True)
class Option:
    id: str                      # ключ в словаре настроек
    label: str                   # подпись в интерфейсе
    kind: str = BOOL             # вид поля (BOOL, TEXT, ...)
    default: object = False      # значение по умолчанию
    choices: tuple[str, ...] = ()  # варианты для CHOICE
    help: str = ""               # подсказка при наведении на подпись
    depends: str = ""            # id флажка-опции, от которого зависит доступность поля


# Одна функция программы: название, описание и набор опций.
@dataclass(frozen=True)
class Feature:
    id: str
    title: str
    description: str             # показывается в подсказке и контекстном меню
    options: tuple[Option, ...] = ()
    default_on: bool = False


# Вкладка: параметры (адрес сервера, дистрибутив...) и список функций.
@dataclass(frozen=True)
class Tab:
    id: str
    title: str
    params: tuple[Option, ...]
    features: tuple[Feature, ...]


# ---------- общие опции сервисов ----------
CONFIGURE = Option("configure", "Выполнить автонастройку после установки", default=True)
AUTOUPDATE = Option("autoupdate", "Настроить автообновление версий")
# Интервал автообновления выбирает пользователь; доступен, только если включено автообновление.
INTERVAL_OPT = Option("interval", "Как часто обновлять (по умолчанию раз в неделю)", INTERVAL,
                      DEFAULT_INTERVAL, tuple(INTERVAL_UNITS), depends="autoupdate")


# Собирает функцию-сервис: общие опции (автонастройка, автообновление, интервал)
# добавляются автоматически, ``lead`` - опции, которые должны идти первыми.
def _service(fid: str, title: str, description: str, *extra: Option,
             lead: tuple[Option, ...] = ()) -> Feature:
    return Feature(fid, title, description, (*lead, CONFIGURE, *extra, AUTOUPDATE, INTERVAL_OPT))


NGINX = _service(
    "nginx", "Nginx",
    "Проверяет, установлен ли Nginx и нужно ли его обновить; при необходимости устанавливает "
    "или обновляет. Автонастройка: включает автозапуск, скрывает версию сервера "
    "(server_tokens off), проверяет конфигурацию (nginx -t) и перезагружает службу. "
    "Если новая конфигурация некорректна - изменения откатываются.",
    Option("firewall", "Настроить файрвол (откроет порты 80, 443 и порт SSH)",
           help="ufw на Debian/Arch/Alpine, firewalld на RHEL/openSUSE. "
                "Порт SSH разрешается заранее, чтобы не потерять доступ."),
)
DOCKER = _service(
    "docker", "Docker",
    "Проверяет, установлен ли Docker и нужно ли обновление; устанавливает из репозитория ОС "
    "(если там нет - официальным скриптом get.docker.com). Автонастройка: автозапуск службы, "
    "ограничение размера логов контейнеров (10 МБ × 3 файла) и, по желанию, добавление "
    "пользователя в группу docker.",
    Option("user", "Добавить пользователя в группу docker (необязательно)", TEXT, ""),
)
CRONIE = _service(
    "cronie", "Cronie (cron)",
    "Проверяет и при необходимости устанавливает или обновляет планировщик заданий cron "
    "(пакет cron либо cronie - в зависимости от дистрибутива). Автонастройка: включает "
    "автозапуск и запускает службу, проверяет наличие команды crontab.",
)
# Три СУБД на выбор пользователя: в ТЗ «MySQL или PostgreSQL или MariaDB».
DATABASE = _service(
    "database", "База данных (MySQL / MariaDB / PostgreSQL)",
    "Проверяет, установлена ли выбранная СУБД и нужно ли обновление; устанавливает или "
    "обновляет. СУБД выбирается в списке: MySQL, MariaDB или PostgreSQL (в Arch, openSUSE и "
    "Alpine MySQL нет в репозиториях - выберите MariaDB). Автонастройка: инициализация "
    "каталога данных, автозапуск службы, доступ к БД только с самого сервера (localhost) и, "
    "если задан пароль, защита администратора БД.",
    Option("db_password", "Пароль администратора БД: root или postgres (необязательно)", PASSWORD, ""),
    lead=(Option("engine", "СУБД", CHOICE, "MySQL", ("MySQL", "MariaDB", "PostgreSQL")),),
)
CERTBOT = _service(
    "certbot", "Certbot",
    "Проверяет и при необходимости устанавливает или обновляет Certbot (сертификаты "
    "Let's Encrypt). Автонастройка: включает автопродление сертификатов. Если указать домен "
    "и e-mail, сразу запросит сертификат (нужны DNS-запись домена и открытый порт 80).",
    Option("domain", "Домен для сертификата (необязательно)", TEXT, ""),
    Option("email", "E-mail для Let's Encrypt (принимаете условия сервиса)", TEXT, ""),
)
SERVICE_FEATURES = (NGINX, DOCKER, CRONIE, DATABASE, CERTBOT)

# ---------- вкладка Linux ----------
SSH = Feature(
    "ssh", "Подключение по SSH",
    "Автонастройка подключения с этого ПК к удалённому Linux по ключу: создаёт ключ ed25519, "
    "устанавливает его на сервер, проверяет вход без пароля. Нужны IP, логин с правами root "
    "(или sudo) и пароль. Если такого пользователя ещё нет - программа предложит инструкцию "
    "по его созданию (с кнопками копирования команд). Пароль нигде не сохраняется.",
    (Option("write_config", "Добавить псевдоним в ~/.ssh/config на этом ПК", default=True),
     Option("disable_password", "Отключить вход по паролю на сервере (только после проверки ключа)")),
)

LINUX_TAB = Tab(
    "linux", "Linux",
    params=(Option("host", "IP-адрес / имя сервера", TEXT, ""),
            Option("port", "Порт SSH", TEXT, "22"),
            Option("user", "Логин (root или с sudo)", TEXT, "root"),
            Option("password", "Пароль", PASSWORD, "")),
    features=(SSH, *SERVICE_FEATURES),
)

# ---------- вкладка WSL ----------
WSL_SETUP = Feature(
    "wsl_setup", "Установка WSL и дистрибутива",
    "Проверяет, установлен ли WSL, и устанавливает его при необходимости, затем ставит "
    "выбранный дистрибутив и версию Linux (список выше). Нужны Windows 10/11 и запуск от имени "
    "администратора. Если установка не удалась, программа покажет, какие компоненты Windows "
    "(«Платформа виртуальной машины», «Подсистема Windows для Linux») нужно включить вручную.",
    (Option("wsl_version", "Версия WSL", CHOICE, "2", ("2", "1")),),
)
WSL_USER = Feature(
    "wsl_user", "Пользователь WSL",
    "Создаёт в дистрибутиве пользователя с паролем, добавляет его в группу sudo/wheel и "
    "назначает пользователем по умолчанию (через /etc/wsl.conf). Пароль не сохраняется.",
    (Option("username", "Имя пользователя", TEXT, ""),
     Option("password", "Пароль пользователя", PASSWORD, ""),
     Option("confirm", "Подтверждение пароля", PASSWORD, "")),
)
WSL_SYSTEMD = Feature(
    "wsl_systemd", "Включить systemd",
    "Включает systemd в /etc/wsl.conf, чтобы службы (nginx, docker, БД…) запускались как "
    "в обычном Linux. Вступает в силу после перезапуска дистрибутива - программа сделает это сама.",
)
# В WSL те же сервисы; у Nginx оставляем только флажок файрвола (extra-опции без «firewall» не нужны).
WSL_SERVICES = (
    _service(NGINX.id, NGINX.title, NGINX.description + " Внимание: в WSL файрвол Linux не "
             "управляет сетью Windows, поэтому его настройка здесь почти бесполезна.",
             *(o for o in NGINX.options if o.id == "firewall")),
    *SERVICE_FEATURES[1:],
)

WSL_TAB = Tab(
    "wsl", "WSL",
    params=(Option("distro", "Дистрибутив и версия Linux", CHOICE, "Ubuntu"),),
    features=(WSL_SETUP, WSL_USER, WSL_SYSTEMD, *WSL_SERVICES),
)

TABS = (LINUX_TAB, WSL_TAB)

# ---------- проверка введённых значений ----------
# Принцип: программа НИЧЕГО не отправляет на сервер, пока все поля не прошли проверку.
# Сначала общие правила для любого поля (длина, служебные символы, допустимые варианты),
# затем правила конкретного поля (формат IP, домена, e-mail...).
HOST_RE = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.\-:]*[A-Za-z0-9])?$")
USER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9._-]*\$?$")
DOMAIN_RE = re.compile(r"^(?=.{1,253}$)([A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
# Имя дистрибутива WSL (его можно ввести вручную): буквы, цифры, «.», «_», «-».
DISTRO_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


# Общие правила для одного поля: длина, служебные символы, вариант из списка.
# Возвращает текст ошибки или None.
def _check_option(opt: Option, value: object) -> str | None:
    if opt.kind in (TEXT, PASSWORD):
        limit = MAX_SECRET if opt.kind == PASSWORD else MAX_TEXT
        problem = check_text(str(value or ""), limit)
        if problem:
            return f"«{opt.label}»: значение {problem}."
    if opt.kind == CHOICE and opt.choices and opt.id != "distro" and value not in opt.choices:
        return f"«{opt.label}»: выберите значение из списка."
    return None


# Переводит строку вида «2 дни» в количество часов; None - если строка некорректна.
def parse_interval_hours(text: str) -> int | None:
    parts = (text or "").split()
    if len(parts) != 2 or parts[1] not in INTERVAL_UNITS or not parts[0].isdigit():
        return None
    value = int(parts[0])
    if not 1 <= value <= MAX_INTERVAL_VALUE:
        return None
    return value * INTERVAL_UNITS[parts[1]]


# Проверяет параметры вкладки (адрес, порт, логин...). Пустой список = всё хорошо.
def validate_params(tab: Tab, values: dict) -> list[str]:
    errors = [e for opt in tab.params if (e := _check_option(opt, values.get(opt.id))) is not None]
    if errors:
        return errors  # формат дальше проверять бессмысленно
    if tab.id == "linux":
        host = values.get("host", "").strip()
        if not host or len(host) > MAX_HOST or not HOST_RE.match(host):
            errors.append("Укажите корректный IP-адрес или имя сервера.")
        port = values.get("port", "").strip()
        if not (port.isdigit() and 1 <= int(port) <= 65535):
            errors.append("Порт SSH должен быть числом от 1 до 65535.")
        user = values.get("user", "").strip()
        if len(user) > MAX_USER or not USER_RE.match(user):
            errors.append(f"Укажите корректный логин (латиница, цифры, «.», «_», «-», "
                          f"не длиннее {MAX_USER} символов).")
        if not values.get("password"):
            errors.append("Введите пароль пользователя (он нужен для входа и sudo).")
    elif tab.id == "wsl":
        distro = values.get("distro", "").strip()
        if not distro:
            errors.append("Выберите дистрибутив.")
        elif not DISTRO_RE.match(distro):
            errors.append("Имя дистрибутива: латинские буквы, цифры, «.», «_», «-» (как в списке).")
    return errors


# Проверяет опции включённой функции (интервал, домен, e-mail, пользователь...).
def validate_feature(feature: Feature, opts: dict) -> list[str]:
    title = feature.title
    # Общие правила для всех полей функции.
    errors = [f"{title}: {e}" for opt in feature.options
              if (e := _check_option(opt, opts.get(opt.id))) is not None]
    if errors:
        return errors
    # Интервал проверяем только если автообновление действительно включено.
    if opts.get("autoupdate") and parse_interval_hours(opts.get("interval", "")) is None:
        errors.append(f"{title}: интервал автообновления - целое число от 1 до "
                      f"{MAX_INTERVAL_VALUE} и единица (часы, дни или недели).")
    if feature.id == "docker" and opts.get("user") and not USER_RE.match(opts["user"].strip()):
        errors.append(f"{title}: некорректное имя пользователя.")
    if feature.id == "certbot":
        domain, email = (opts.get("domain") or "").strip(), (opts.get("email") or "").strip()
        if bool(domain) != bool(email):
            errors.append(f"{title}: укажите и домен, и e-mail - либо оставьте оба поля пустыми.")
        if domain and not DOMAIN_RE.match(domain):
            errors.append(f"{title}: некорректный домен.")
        if email and not EMAIL_RE.match(email):
            errors.append(f"{title}: некорректный e-mail.")
    if feature.id == "wsl_user":
        from .wsl import validate_user  # импорт здесь, чтобы не создавать цикл модулей
        err = validate_user(opts.get("username", ""), opts.get("password", ""), opts.get("confirm", ""))
        if err:
            errors.append(f"{title}: {err}")
    return errors
