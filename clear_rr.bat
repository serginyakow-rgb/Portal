@echo off
rem ============================================================
rem  Очистка раздела «Ответы из Росреестра»
rem
rem  Удаляет все ответы Росреестра (таблица
rem  notary_probate.rosreestr_responses), их отпечатки содержимого,
rem  сохранённые ZIP-архивы в config\rosreestr и историю проверки
rem  почты (recent_links.json, recent_files.json).
rem
rem  Наследственные дела, сотрудники, задачи, контакты, тарифы,
rem  шаблоны карточек и база знаний не трогаются. Объекты
rem  недвижимости в делах остаются: у созданных ответами
rem  очищается только ссылка на ответ.
rem
rem  Перед удалением все записи сохраняются в файл
rem  backups\rosreestr-all-<дата>-<время>.json: по копии видно, какие
rem  ответы были в разделе. Сами архивы в копию не входят; чтобы
rem  оставить их на диске, запустите скрипт вручную:
rem    python scripts\clear_rosreestr.py --delete --keep-files
rem
rem  clear_rr.bat             - спросить подтверждение и очистить
rem  clear_rr.bat /yes        - очистить без вопроса
rem  clear_rr.bat hashes      - очистить только список уникальности:
rem                             отпечатки содержимого (rosreestr_response_hashes)
rem                             и историю проверки почты (recent_links.json,
rem                             recent_files.json); ответы и архивы остаются
rem  clear_rr.bat hashes /yes - то же без вопроса
rem
rem  То же самое из консоли:
rem    python scripts\clear_rosreestr.py --delete
rem    python scripts\clear_rosreestr.py --delete --hashes-only
rem ============================================================
chcp 65001 >nul
setlocal enableextensions
set "MODE=all"
if /i "%~1"=="hashes" set "MODE=hashes"
set "YES="
if /i "%~1"=="/yes" set "YES=1"
if /i "%~1"=="-y" set "YES=1"
if /i "%~2"=="/yes" set "YES=1"
if /i "%~2"=="-y" set "YES=1"


cd /d "%~dp0"

set "PY=%~dp0venv\Scripts\python.exe"
if not exist "%PY%" (
  echo [ОШИБКА] Виртуального окружения нет: сначала запустите run.bat.
  echo          Он создаст venv, установит зависимости и настроит .env.
  goto :fail
)

echo ============================================================
echo   Очистка раздела «Ответы из Росреестра»
echo ============================================================
echo.
if /i "%MODE%"=="hashes" goto :text_hashes
echo Будут удалены ВСЕ ответы Росреестра, их архивы и история проверки почты.
echo Наследственные дела и остальные данные портала сохранятся.
echo Копия удаляемых записей останется в папке backups.
goto :ask

:text_hashes
echo Будут удалены ТОЛЬКО отпечатки содержимого и история проверки почты.
echo Ответы, их архивы, наследственные дела и задачи останутся на месте.
echo Копия удаляемых отпечатков останется в папке backups.

:ask
echo.

if defined YES goto :clear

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
set "ARGS=--delete"
if /i "%MODE%"=="hashes" set "ARGS=--delete --hashes-only"
"%PY%" scripts\clear_rosreestr.py %ARGS%
if errorlevel 1 goto :fail

echo.
if /i "%MODE%"=="hashes" goto :done_hashes
echo Готово. Чтобы принять ответы заново, откройте портал, раздел
echo «Ответы из Росреестра», и нажмите «Проверить почту» или «Загрузить ZIP».
goto :end

:done_hashes
echo Готово. Список уникальности очищен: ответы, архивы и дела остались на месте.
goto :end

:fail
echo.
echo [ОШИБКА] Очистка не выполнена: подробности выше.
pause
exit /b 1

:end
echo.
pause
