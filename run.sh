#!/bin/sh
# Linux AutoSetup - запуск без установки. Нужен Python 3 с tkinter.
cd "$(dirname "$0")" || exit 1
for py in python3.14 python3 python; do
    if command -v "$py" >/dev/null 2>&1; then
        exec "$py" main.py "$@"
    fi
done
echo "Python 3 не найден. Установите Python 3.14 (https://www.python.org/downloads/) и tkinter." >&2
exit 1
