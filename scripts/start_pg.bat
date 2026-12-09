@echo off
rem ============================================================
rem  Локальный PostgreSQL для портала
rem
rem  Поднимает сервер базы, если он ещё не запущен. Данные кластера
rem  лежат вне проекта, в профиле пользователя:
rem
rem    %LOCALAPPDATA%\PortalPostgreSQL\data   - база данных кластера
rem    %LOCALAPPDATA%\PortalPostgreSQL\pg.log - журнал сервера
rem
rem  Программа сервера берётся из двух мест, в этом порядке:
rem
rem    1. %LOCALAPPDATA%\PortalPostgreSQL\pgsql - переносная сборка EDB,
rem       порт 5432 (инструкция README, раздел PostgreSQL);
rem    2. установленный PostgreSQL 17 (папка Program Files), но со своим
rem       кластером в профиле и портом 5433 — служба postgresql-x64-17
rem       на порту 5432 при этом не трогается.
rem
rem  Скрипт зовут run.bat и start.bat. Если сервера нет или он уже
rem  слушает свой порт, скрипт просто выходит: портал запустится как
rem  обычно (и сам сообщит, что база недоступна).
rem
rem  Остановка: scripts\stop_pg.bat
rem ============================================================
chcp 65001 >nul
setlocal enableextensions

set "PGROOT=%LOCALAPPDATA%\PortalPostgreSQL"
set "PGDATA=%PGROOT%\data"
set "PGCTL=%PGROOT%\pgsql\bin\pg_ctl.exe"
set "PGPORT=5432"

if exist "%PGCTL%" goto :cluster

rem Переносной сборки нет - пробуем установленный PostgreSQL 17
set "PGCTL=C:\Program Files\PostgreSQL\17\bin\pg_ctl.exe"
set "PGPORT=5433"
if not exist "%PGCTL%" (
  echo [БД] PostgreSQL не найден: ни %PGROOT%\pgsql, ни Program Files\PostgreSQL\17
  echo [БД] установите его по инструкции README, раздел PostgreSQL
  exit /b 0
)

:cluster
if not exist "%PGDATA%\PG_VERSION" (
  echo [БД] кластер не найден: %PGDATA%
  echo [БД] создайте его по инструкции README, раздел PostgreSQL
  exit /b 0
)

rem Порт занят - сервер уже работает, второй раз не поднимаем
netstat -ano | findstr /r /c:":%PGPORT% .*LISTENING" >nul 2>nul
if not errorlevel 1 (
  echo [БД] PostgreSQL уже слушает порт %PGPORT%
  exit /b 0
)

echo [БД] запускаю PostgreSQL на порту %PGPORT%...
"%PGCTL%" -D "%PGDATA%" -l "%PGROOT%\pg.log" start
if errorlevel 1 (
  echo [БД] не удалось запустить сервер: подробности в %PGROOT%\pg.log
)
exit /b 0

