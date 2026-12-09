@echo off
rem ============================================================
rem  Остановка локального PostgreSQL
rem
rem  Порталу база нужна постоянно, поэтому останавливать сервер
rem  вручную нужно редко: перед копированием папки data, перед
rem  выключением компьютера на долгое время. Данные закрываются
rem  штатно (режим fast).
rem
rem  Программа сервера та же, что у scripts\start_pg.bat: сначала
rem  переносная сборка в профиле, иначе установленный PostgreSQL 17.
rem ============================================================
chcp 65001 >nul
setlocal enableextensions

set "PGROOT=%LOCALAPPDATA%\PortalPostgreSQL"
set "PGDATA=%PGROOT%\data"
set "PGCTL=%PGROOT%\pgsql\bin\pg_ctl.exe"

if exist "%PGCTL%" goto :cluster
set "PGCTL=C:\Program Files\PostgreSQL\17\bin\pg_ctl.exe"
if not exist "%PGCTL%" (
  echo [БД] PostgreSQL не найден: ни %PGROOT%\pgsql, ни Program Files\PostgreSQL\17
  exit /b 0
)

:cluster
if not exist "%PGDATA%\PG_VERSION" (
  echo [БД] кластер не найден: %PGDATA%
  exit /b 0
)

rem status смотрит на процесс этого кластера: служба на другом порту не мешает
"%PGCTL%" -D "%PGDATA%" status >nul 2>nul
if errorlevel 1 (
  echo [БД] PostgreSQL не запущен
  exit /b 0
)

"%PGCTL%" -D "%PGDATA%" stop -m fast
exit /b 0
