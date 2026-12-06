@echo off
rem ============================================================
rem  Остановка локального PostgreSQL (переносная сборка)
rem
rem  Порталу база нужна постоянно, поэтому останавливать сервер
rem  вручную нужно редко: перед копированием папки data, перед
rem  выключением компьютера на долгое время или чтобы освободить
rem  порт 5432. Данные закрываются штатно (режим fast).
rem ============================================================
chcp 65001 >nul
setlocal enableextensions

set "PGROOT=%LOCALAPPDATA%\PortalPostgreSQL"
set "PGCTL=%PGROOT%\pgsql\bin\pg_ctl.exe"
set "PGDATA=%PGROOT%\data"

if not exist "%PGCTL%" (
  echo [БД] переносной PostgreSQL не найден: %PGROOT%
  exit /b 0
)

netstat -ano | findstr /r /c:":5432 .*LISTENING" >nul 2>nul
if errorlevel 1 (
  echo [БД] PostgreSQL не запущен
  exit /b 0
)

"%PGCTL%" -D "%PGDATA%" stop -m fast
exit /b 0
