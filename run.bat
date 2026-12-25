@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist .venv (
  echo Первый запуск: создаю окружение Python...
  py -3 -m venv .venv 2>nul || python -m venv .venv
  if errorlevel 1 (
    echo Не найден Python. Установите его с https://www.python.org/downloads/ и отметьте "Add python.exe to PATH".
    pause
    exit /b 1
  )
)
call .venv\Scripts\activate.bat
pip install -q -e . || (pause & exit /b 1)

if not exist config.yaml copy config.example.yaml config.yaml >nul
if not exist .env (
  copy .env.example .env >nul
  echo Заполните файл .env ^(токен бота, id группы, ключ DeepL^), сохраните и запустите run.bat снова.
  notepad .env
  pause
  exit /b 0
)

python -m vinted_monitor
pause
