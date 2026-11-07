# Как создать пользователя с правами root для подключения по SSH

Программе нужен логин, под которым можно выполнять административные команды: либо сам `root`, либо обычный пользователь с правом `sudo`. Если при подключении вы увидели «неверный логин или пароль», скорее всего, такого пользователя на сервере ещё нет. Создайте его по этой инструкции и запустите настройку снова.

Все команды выполняются на сервере: в консоли хостинга (VNC / «Веб-консоль» в панели провайдера), на самом компьютере или под уже имеющимся пользователем.

## Вариант A (рекомендуется): обычный пользователь с sudo

Замените `deploy` на нужное имя.

### Debian, Ubuntu и производные

```
sudo adduser deploy
sudo usermod -aG sudo deploy
```

### RHEL, Fedora, CentOS, Rocky, AlmaLinux

```
sudo useradd -m deploy
sudo passwd deploy
sudo usermod -aG wheel deploy
```

### Arch Linux и производные

```
sudo pacman -S sudo
sudo useradd -m -G wheel deploy
sudo passwd deploy
sudo EDITOR=nano visudo
```

В открывшемся файле уберите `#` в начале строки `%wheel ALL=(ALL:ALL) ALL`, сохраните (Ctrl+O, Enter) и выйдите (Ctrl+X).

### openSUSE / SLES

```
sudo zypper install sudo
sudo useradd -m deploy
sudo passwd deploy
sudo groupadd -f wheel
sudo usermod -aG wheel deploy
sudo EDITOR=nano visudo
```

В файле уберите `#` в начале строки `%wheel ALL=(ALL:ALL) ALL`.

### Alpine Linux

```
apk add sudo
adduser deploy
addgroup deploy wheel
visudo
```

В файле уберите `#` в начале строки `%wheel ALL=(ALL:ALL) ALL`.

## Вариант B: вход напрямую под root

Менее безопасный способ: используйте его, только если вариант A недоступен, и после настройки ключей отключите вход root по паролю.

1. Задайте пароль root:

```
sudo passwd root
```

2. Разрешите вход root по SSH. Откройте файл настроек:

```
sudo nano /etc/ssh/sshd_config
```

Найдите строку `PermitRootLogin` и приведите её к виду `PermitRootLogin yes` (если её нет, добавьте в конец файла). Если в системе есть каталог `/etc/ssh/sshd_config.d/`, значение в нём может переопределять основной файл: проверьте его содержимое командой `grep -r PermitRootLogin /etc/ssh/`.

3. Перезапустите SSH-сервер:

```
sudo systemctl restart ssh      # Debian / Ubuntu
sudo systemctl restart sshd     # RHEL / Arch / openSUSE
sudo rc-service sshd restart    # Alpine
```

## Если на сервере не установлен SSH-сервер

```
sudo apt install openssh-server        # Debian / Ubuntu
sudo dnf install openssh-server        # RHEL / Fedora
sudo pacman -S openssh                 # Arch
sudo zypper install openssh            # openSUSE
sudo apk add openssh                   # Alpine
```

Затем включите службу: `sudo systemctl enable --now ssh` (или `sshd`; на Alpine - `rc-update add sshd` и `rc-service sshd start`).

## Проверка

С вашего компьютера выполните (подставьте свои данные):

```
ssh deploy@IP_СЕРВЕРА
```

Войдя на сервер, проверьте права:

```
sudo -v
```

Если команда попросила пароль и завершилась без ошибки, пользователь подходит. Теперь введите этот IP, логин и пароль в программе.

## Частые проблемы

- **Connection refused / timed out.** SSH-сервер не запущен, указан не тот порт либо соединение блокирует файрвол или правила провайдера. Проверьте порт 22 (или свой) в панели хостинга.
- **Permission denied.** Неверный пароль либо на сервере выключен вход по паролю (`PasswordAuthentication no`). Включите его на время первой настройки.
- **Host key verification failed.** Сервер переустанавливали, и его ключ изменился. Удалите строку с его адресом из файла `data/ssh/known_hosts` рядом с программой.
- **«user is not in the sudoers file».** Пользователь не добавлен в группу `sudo` / `wheel`: повторите шаги варианта A.
