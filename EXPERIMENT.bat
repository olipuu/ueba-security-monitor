@echo off
setlocal
chcp 65001 >nul
title UEBA Security Monitor v2.0 - Один эксперимент
set "PYTHONUTF8=1"
set "UEBA_EXIT=1"
pushd "%~dp0" || goto directory_error
if not exist ".venv\Scripts\python.exe" goto missing_python

echo UEBA Security Monitor v2.0. Один эксперимент.
".venv\Scripts\python.exe" -u experiment.py --demo
set "UEBA_EXIT=%errorlevel%"
if "%UEBA_EXIT%"=="0" goto restore_directory
echo Эксперимент завершился с ошибкой. Код %UEBA_EXIT%.
echo Проверьте сообщение выше. Подготовка среды описана в README.md.
goto restore_directory

:missing_python
echo Среда Python .venv не найдена. Подготовьте её по инструкции в README.md.
:restore_directory
popd
goto wait

:directory_error
echo Не удалось открыть папку проекта.
:wait
echo.
echo Нажмите любую клавишу, чтобы закрыть это окно.
pause >nul
exit /b %UEBA_EXIT%
