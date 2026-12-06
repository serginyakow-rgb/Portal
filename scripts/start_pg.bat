@echo off
rem ============================================================
rem  Локальный PostgreSQL для портала (переносная сборка)
rem
rem  Поднимает сервер базы, если он ещё не запущен. Файлы сервера
rem  лежат вне проекта, в Ваш профиль их не путает:
rem
rem    %LOCALAPPDATA%\PortalPostgreSQL\pgsql  - программа (bin, lib, share)
rem    %LOCALAPPDATA%\PortalPostgreSQL\data   - база данных кластера
rem    %LOCALAPPDATA%\PortalPostgreSQL\pg.log - журнал сервера
rem    %LOCALAPPDATA%\PortalPostgreSQL\credentials.txt - пароли ролей
rem
rem  Скрипт зовут run.bat и start.bat, когда .env указывает на
rem  PostgreSQL. Если сборки нет или сервер уже слушает порт 5432,
rem  он просто выходит: портал запустится как обычно.
rem
rem  Остановка: scripts\stop_pg.bat
rem ============================================================
chcp 65001 >nul
setlocal enableextensions

set "PGROOT=%LOCALAPPDATA%\PortalPostgreSQL"
set "PGCTL=%PGROOT%\pgsql\bin\pg_ctl.exe"
set "PGDATA=%PGROOT%\data"

if not exist "%PGCTL%" (
  echo [БД] переносной PostgreSQL не найден: %PGROOT%
  echo [БД] установите его по инструкции README, раздел PostgreSQL
  exit /b 0
)

rem Порт занят - сервер уже работает, второй раз не поднимаем
netstat -ano | findstr /r /c:":5432 .*LISTENING" >nul 2>nul
if not errorlevel 1 (
  echo [БД] PostgreSQL уже слушает порт 5432
  exit /b 0
)

echo [БД] запускаю PostgreSQL...
"%PGCTL%" -D "%PGDATA%" -l "%PGROOT%\pg.log" start
if errorlevel 1 (
  echo [БД] не удалось запустить сервер: подробности в %PGROOT%\pg.log
)
exit /b 0
