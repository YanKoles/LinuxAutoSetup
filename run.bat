@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

rem Linux AutoSetup - запуск без установки. Нужен Python 3 с tkinter (входит в стандартный установщик).
where py >nul 2>nul
if %errorlevel%==0 (
    py -3 main.py %*
    goto :finish
)
where python >nul 2>nul
if %errorlevel%==0 (
    python main.py %*
    goto :finish
)
echo Python 3 не найден. Установите Python 3.14 с https://www.python.org/downloads/
echo (при установке отметьте "tcl/tk and IDLE") и запустите файл снова.
pause
exit /b 1

:finish
if errorlevel 1 pause
endlocal
