@echo off
setlocal
chcp 65001 >nul
title UEBA Security Monitor v2.0
set "PYTHONUTF8=1"
set "UEBA_EXIT=1"
pushd "%~dp0" || goto directory_error
if not exist ".venv\Scripts\python.exe" goto missing_python

echo Запускаем веб-интерфейс UEBA. Windows откроет его в браузере по умолчанию.
echo Чтобы остановить сервер, нажмите Ctrl+C в этом окне.
".venv\Scripts\python.exe" -m streamlit run app.py --server.address=127.0.0.1 --server.headless=false --server.showEmailPrompt=false
set "UEBA_EXIT=%errorlevel%"
if "%UEBA_EXIT%"=="0" goto restore_directory
echo Веб-интерфейс не запустился или завершился с ошибкой. Код %UEBA_EXIT%.
echo Проверьте зависимости и сообщение выше. Подготовка среды описана в README.md.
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
