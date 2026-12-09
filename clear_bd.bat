@echo off
rem ============================================================
rem  Очистка реестра наследственных дел
rem
rem  Удаляет только дела раздела «Наследственные дела» (таблица
rem  notary_probate.cases). Сотрудники, региональные тарифы,
rem  шаблоны карточек, задачи, контакты, база знаний и резервные
rem  копии не трогаются.
rem
rem  Перед удалением все дела сохраняются в файл
rem  backups\cases-all-<дата>-<время>.json: ошибочную очистку
rem  можно отменить вручную.
rem
rem  clear_bd.bat       - спросить подтверждение и очистить
rem  clear_bd.bat /yes  - очистить без вопроса
rem
rem  То же самое из консоли:
rem    python scripts\clear_cases.py --delete
rem ============================================================
chcp 65001 >nul
setlocal enableextensions
cd /d "%~dp0"

set "PY=%~dp0venv\Scripts\python.exe"
if not exist "%PY%" (
  echo [ОШИБКА] Виртуального окружения нет: сначала запустите run.bat.
  echo          Он создаст venv, установит зависимости и настроит .env.
  goto :fail
)

echo ============================================================
echo   Очистка реестра наследственных дел
echo ============================================================
echo.
echo Будут удалены ВСЕ дела раздела «Наследственные дела».
echo Остальные данные портала сохранятся.
echo Копия удаляемых дел останется в папке backups.
echo.

if /i "%~1"=="/yes" goto :clear
if /i "%~1"=="-y" goto :clear

set "ANSWER="
set /p "ANSWER=Продолжить? Введите Y и нажмите Enter: "
if /i not "%ANSWER%"=="Y" (
  echo.
  echo Отменено: ничего не удалено.
  goto :end
)

:clear
rem Сервер базы должен быть запущен: скрипт подключается по DATABASE_URL
call "%~dp0scripts\start_pg.bat"

echo.
"%PY%" scripts\clear_cases.py --delete
if errorlevel 1 goto :fail

echo.
echo Готово. Чтобы вернуть дела в реестр, откройте портал и нажмите
echo «Экспорт» за нужный год.
goto :end

:fail
echo.
echo [ОШИБКА] Очистка не выполнена: подробности выше.
pause
exit /b 1

:end
echo.
pause
