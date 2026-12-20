; Установщик «Портал нотариальной конторы» (Inno Setup 6).
; Собирается скриптом desktop/build.py, готовый файл — desktop/output/Portal-Setup-*.exe.
;
; Схема двухэтапная:
;   1. PyInstaller (desktop/portal.spec) упаковывает приложение в portal.exe-папку
;      dist\Portal (режим --onedir, не --onefile);
;   2. Inno Setup упаковывает dist\Portal вместе с портативным PostgreSQL
;      (bin, lib, share из {#PgDir}) и библиотеками Visual C++ для него
;      ({#VcDir}) в один Setup.exe.
;
; Установка идёт в профиль пользователя, права администратора не нужны:
;   программа             {localappdata}\Programs\NotaryPortal   (Portal.exe + _internal)
;   программа сервера БД  {localappdata}\PortalPostgreSQL\pgsql (bin, lib, share)
;   библиотеки VC++       {localappdata}\PortalPostgreSQL\pgsql\bin (vcruntime140, msvcp140)
;   кластер БД            {localappdata}\PortalPostgreSQL\data  (initdb при установке)
;   пароли ролей          {localappdata}\PortalPostgreSQL\credentials.txt
;   строка подключения    {app}\.env (генерируется установщиком: случайные пароли)
;
; Кластер создаётся один раз при установке; если папка data уже есть (обновление
; версии или ранее настроенная база), данные не трогаются, а недостающий .env
; (или файл с заглушкой CHANGE-ME, или файл прошлой версии с базой SQLite)
; пишется по паролю роли portal из
; credentials.txt. Папка backups/, .env и журнал лежат рядом с Portal.exe
; и переживают переустановку.

#define AppName "Портал нотариальной конторы"
#define AppShortName "Portal"
#define AppPublisher "Нотариальная контора"
#define AppExeName "Portal.exe"
; Версию передаёт build.py ключом /DAppVersion=...
#ifndef AppVersion
  #define AppVersion "1.4.3"
#endif
; Папку портативного PostgreSQL передаёт build.py ключом /DPgDir=...
#ifndef PgDir
  #define PgDir "pgsql"
#endif
; Папку с библиотеками Visual C++ (vcruntime140.dll, msvcp140.dll и другие)
; передаёт build.py ключом /DVcDir=...; её собирает desktop/build.py из System32
#ifndef VcDir
  #define VcDir "vcredist"
#endif

[Setup]
; Идентификатор приложения: по нему Windows узнаёт повторную установку
AppId={{7C1F5A24-93D8-4F6B-B7E1-2A0D5C8E4F63}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={localappdata}\Programs\NotaryPortal
DisableDirPage=auto
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
; Установка в профиль пользователя: папка программы остаётся доступной для записи
; (портал хранит резервные копии, настройки и журнал рядом с exe)
PrivilegesRequired=lowest
OutputDir=output
OutputBaseFilename=Portal-Setup-{#AppVersion}
SetupIconFile=portal.ico
UninstallDisplayIcon={app}\{#AppExeName}
UninstallDisplayName={#AppName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; 64-битная сборка Python: на 32-битной Windows портал не запустится
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; Перед установкой закрываем работающий портал (файлы exe и _internal заняты)
CloseApplications=yes
RestartApplications=no
; Значок установщика и окна «Программы и компоненты»
AllowNoIcons=yes

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "autostart"; Description: "Запускать портал при входе в Windows (значок в трее)"; GroupDescription: "Автозапуск:"
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "removedata"; Description: "При удалении программы удалить базу данных PostgreSQL, настройки, журнал и резервные копии"; GroupDescription: "Удаление:"; Flags: unchecked

[Files]
; Приложение, собранное PyInstaller (--onedir): Portal.exe и _internal.
; .env, файл состояния, журнал и резервные копии от прошлой установки не
; перезаписываются: их установщик не кладёт и в архив не включает. Кэш Python
; (__pycache__) тоже не нужен: приложение собрано PyInstaller'ом, а из alembic
; и scripts подхватываются только исходники.
Source: "dist\Portal\*"; DestDir: "{app}"; Excludes: ".env,portal-desktop.json,portal-desktop.log,backups\*,pgsql\*,__pycache__"; Flags: ignoreversion recursesubdirs createallsubdirs
; Портативный PostgreSQL 17: только bin, lib, share — без doc, include,
; pgAdmin 4 и StackBuilder (они занимают ~700 МБ и порталу не нужны).
; Программа сервера кладётся туда же, откуда её ищут launcher.py и
; scripts\start_pg.bat: %LOCALAPPDATA%\PortalPostgreSQL\pgsql
Source: "{#PgDir}\bin\*"; DestDir: "{localappdata}\PortalPostgreSQL\pgsql\bin"; Flags: ignoreversion
Source: "{#PgDir}\lib\*"; DestDir: "{localappdata}\PortalPostgreSQL\pgsql\lib"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#PgDir}\share\*"; DestDir: "{localappdata}\PortalPostgreSQL\pgsql\share"; Flags: ignoreversion recursesubdirs createallsubdirs
; Библиотеки Visual C++ для программ PostgreSQL. В дистрибутиве PostgreSQL их
; нет, а на чистой Windows (без пакета «Visual C++ Redistributable 2015-2022»)
; нет и в System32: initdb.exe падал с кодом 0xC0000135 (STATUS_DLL_NOT_FOUND),
; кластер не создавался, и портал оставался без пароля PostgreSQL. Windows ищет
; DLL сначала рядом с exe, поэтому файлы кладутся в pgsql\bin — их находят
; initdb, postgres, pg_ctl, psql и icuuc67.dll.
Source: "{#VcDir}\*.dll"; DestDir: "{localappdata}\PortalPostgreSQL\pgsql\bin"; Flags: ignoreversion

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"; Comment: "Портал нотариальной конторы"
Name: "{group}\{#AppName} — создать администратора"; Filename: "{app}\{#AppExeName}"; Parameters: "--create-admin"; WorkingDir: "{app}"; Comment: "Создать вход нотариуса в портал"
Name: "{group}\Папка портала (настройки и копии)"; Filename: "{app}"
Name: "{group}\{cm:UninstallProgram,{#AppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"; Tasks: desktopicon

[Registry]
; Автозапуск портала при входе в Windows: значок сразу оказывается в трее
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; \
    ValueName: "NotaryPortal"; ValueData: """{app}\{#AppExeName}"" --autostart"; \
    Flags: uninsdeletevalue; Tasks: autostart

[Run]
; После установки портал запускается сам и остаётся в трее: браузер не открывается
Filename: "{app}\{#AppExeName}"; Parameters: "--no-browser"; Description: "Запустить портал сейчас (значок в трее)"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Программа сервера БД (bin, lib, share) удаляется всегда — при повторной
; установке её кладёт установщик заново. Кластер data, журналы и пароли
; остаются, пока пользователь не отметит пункт removedata.
Type: filesandordirs; Name: "{localappdata}\PortalPostgreSQL\pgsql"
Type: filesandordirs; Name: "{localappdata}\PortalPostgreSQL"; Tasks: removedata
; Настройки, журнал и резервные копии портала — только по отмеченному пункту
Type: filesandordirs; Name: "{app}"; Tasks: removedata

[Code]
{ ============================================================
  Локальный PostgreSQL: установка «под ключ»
  ============================================================
  При установке создаётся кластер в %LOCALAPPDATA%\PortalPostgreSQL\data
  (права администратора не нужны, служба Windows не регистрируется):

    1. initdb.exe — UTF-8, локаль C, аутентификация scram-sha-256;
       пароль суперпользователя postgres случайный, 24 символа;
    2. в postgresql.conf дописываются listen_addresses = '127.0.0.1',
       port = 5432, max_connections = 60, timezone = 'UTC';
    3. pg_ctl.exe start -w — сервер поднимается и остаётся работать
       отдельным процессом (после перезагрузки Windows его поднимет
       сам Portal.exe, см. ensure_local_postgres в desktop/launcher.py);
    4. psql.exe — роль portal (LOGIN CREATEDB) со случайным паролем и
       база portal (UTF-8, локаль C, владелец portal);
    5. в .env рядом с Portal.exe пишутся SECRET_KEY и DATABASE_URL с
       этими паролями, в credentials.txt — пароли обеих ролей
       (строки «portal=…» и «postgres=…», как в .env);

  Если кластер уже существует (data\PG_VERSION), данные не трогаются:
  обновление версии сохраняет базу. Перед копированием файлов и при
  удалении работающий PostgreSQL останавливается pg_ctl stop -m fast.
}

const
  PG_ROOT_NAME = 'PortalPostgreSQL';
  PG_PORT = '5432';
  PWD_CHARS = 'abcdefghijklmnopqrstuvwxyz0123456789';
  HEX_CHARS = '0123456789abcdef';

function PgRoot(): String;
begin
  { %LOCALAPPDATA%\PortalPostgreSQL — та же папка, что у launcher.py и start_pg.bat }
  Result := ExpandConstant('{localappdata}\' + PG_ROOT_NAME);
end;

function PgBin(): String;
begin
  Result := PgRoot() + '\pgsql\bin';
end;

function PgData(): String;
begin
  Result := PgRoot() + '\data';
end;

{ Random в Pascal Script Inno сам получает новое случайное зерно при каждом
  запуске установщика (Randomize не требуется; проверено: два запуска дают
  разные последовательности). Возвращает 0..MaxValue-1. }
function RandomInt(MaxValue: Integer): Integer;
begin
  Result := Random(MaxValue);
end;

{ Случайная строка из строчных латинских букв и цифр: безопасна в URI,
  SQL-литералах и файле --pwfile }
function GeneratePassword(Len: Integer): String;
var
  I: Integer;
begin
  Result := '';
  for I := 1 to Len do
    Result := Result + PWD_CHARS[RandomInt(Length(PWD_CHARS)) + 1];
end;

function GenerateSecretKey(): String;
var
  I: Integer;
begin
  Result := '';
  for I := 1 to 64 do
    Result := Result + HEX_CHARS[RandomInt(Length(HEX_CHARS)) + 1];
end;

{ Запускает программу с перенаправлением вывода в журнал (через cmd /C):
  подробности ошибки initdb, pg_ctl и psql остаются в файле }
function RunLogged(const ExePath, Params, LogFile: String; var ResultCode: Integer): Boolean;
var
  CmdParams: String;
begin
  CmdParams := Format('/C ""%s" %s > "%s" 2>&1"', [ExePath, Params, LogFile]);
  Result := Exec(ExpandConstant('{cmd}'), CmdParams, PgRoot(), SW_HIDE, ewWaitUntilTerminated, ResultCode);
  if not Result then
    ResultCode := -1;
end;

{ Останавливает работающий PostgreSQL этого кластера (перед обновлением
  файлов и при удалении): запущенный postgres.exe держит свои exe и dll }
procedure StopPostgres();
var
  ResultCode: Integer;
begin
  if FileExists(PgBin() + '\pg_ctl.exe') and FileExists(PgData() + '\PG_VERSION') then
    Exec(PgBin() + '\pg_ctl.exe', Format('-D "%s" stop -m fast', [PgData()]),
      PgRoot(), SW_HIDE, ewWaitUntilTerminated, ResultCode);
end;

{ Закрывает работающий портал: иначе установщик не сможет заменить Portal.exe }
procedure StopRunningPortal();
var
  ResultCode: Integer;
begin
  Exec('taskkill.exe', '/F /IM {#AppExeName}', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
end;

{ Пароль роли portal из credentials.txt. Строка роли — «portal=пароль»
  (KEY=VALUE, как в .env; так заведено на вручную настроенных базах) или
  «portal: пароль». Нужен, когда кластер уже есть, а .env рядом с Portal.exe
  ещё не создан: база настроена раньше — вручную по README или прошлой
  версией портала. }
function PortalPasswordFromCredentials(): String;
var
  Text: AnsiString;
  S, Line, Pw: String;
  I: Integer;
begin
  Result := '';
  if not FileExists(PgRoot() + '\credentials.txt') then
    Exit;
  if not LoadStringFromFile(PgRoot() + '\credentials.txt', Text) then
    Exit;
  S := Text;
  Line := '';
  for I := 1 to Length(S) + 1 do
  begin
    if (I <= Length(S)) and (S[I] <> #13) and (S[I] <> #10) then
      Line := Line + S[I]
    else
    begin
      Pw := '';
      if (Copy(Line, 1, 7) = 'portal:') or (Copy(Line, 1, 7) = 'portal=') then
        Pw := Trim(Copy(Line, 8, Length(Line)));
      if Pw <> '' then
      begin
        Result := Pw;
        Exit;
      end;
      Line := '';
    end;
  end;
end;

{ Пишет .env рядом с Portal.exe: строку подключения ролью portal и случайный
  SECRET_KEY. Файл только ASCII (SaveStringToFile пишет ANSI) — pydantic читает
  .env как UTF-8. Существующий .env без заглушки CHANGE-ME (рабочий портал) не
  трогаем. Исключение — .env прошлых версий со строкой SQLite
  (DATABASE_URL=sqlite+aiosqlite:///./portal.db): SQLite из портала удалена
  06.12.2026, драйвера aiosqlite в сборке нет, и Portal.exe с таким файлом
  падает с «No module named 'aiosqlite'» — файл заменяется на настройки
  PostgreSQL. Пустой PortalPw — пароль роли неизвестен, файл не пишем
  (launcher покажет сообщение с путём к .env). }
function WriteEnvFile(PortalPw: String): Boolean;
var
  EnvFile: String;
  { LoadStringFromFile в Inno 6 читает файл в AnsiString }
  EnvText: AnsiString;
  LegacySqlite: Boolean;
begin
  Result := True;
  if PortalPw = '' then
  begin
    Log('Пароль роли portal неизвестен (нет credentials.txt) — .env не пишу');
    Exit;
  end;

  EnvFile := ExpandConstant('{app}\.env');
  EnvText := '';
  if FileExists(EnvFile) then
    LoadStringFromFile(EnvFile, EnvText);
  { Строка подключения SQLite — признак .env от версии портала до 06.12.2026 }
  LegacySqlite := (Pos('sqlite+aiosqlite', Lowercase(EnvText)) > 0) or
    (Pos('sqlite://', Lowercase(EnvText)) > 0);
  if (not FileExists(EnvFile)) or (Pos('CHANGE-ME', EnvText) > 0) or LegacySqlite then
  begin
    if LegacySqlite then
      Log('Файл настроек от прошлой версии (SQLite) — заменяю на PostgreSQL');
    if not SaveStringToFile(EnvFile,
      '# Portal settings (created by installer)' + #13#10 +
      'SECRET_KEY=' + GenerateSecretKey() + #13#10 +
      'DATABASE_URL=postgresql+asyncpg://portal:' + PortalPw + '@127.0.0.1:' + PG_PORT + '/portal' + #13#10 +
      'ACCESS_TOKEN_EXPIRE_MINUTES=480' + #13#10 +
      'BACKUP_DIR=backups' + #13#10 +
      'STORAGE_DIR=config/rosreestr' + #13#10 +
      'PORTAL_PORT=8000' + #13#10, False) then
    begin
      MsgBox('Не удалось записать файл настроек: ' + EnvFile, mbError, MB_OK);
      Result := False;
      Exit;
    end;
    Log('Записан файл настроек ' + EnvFile);
  end
  else
    Log('Файл настроек уже есть: ' + EnvFile + ' — не меняю');
end;

{ Подсказка к коду возврата программ PostgreSQL (initdb, pg_ctl, psql).
  Код 0xC0000135 (1073741515, STATUS_DLL_NOT_FOUND) — не хватает библиотеки
  DLL: у initdb, postgres и psql нет своих vcruntime140.dll и msvcp140.dll
  в pgsql\bin (их кладёт установщик, Source {#VcDir}); при таком сбое
  программа не запускается вовсе, поэтому её журнал (initdb.log) пуст.
  0xC000007B (1073741701, STATUS_INVALID_IMAGE_FORMAT) — файл повреждён,
  удалён антивирусом не полностью или не той разрядности (сборка 64-битная).
  Для остальных кодов подсказки нет — возвращается пустая строка. }
function PgFailureHint(Code: Integer): String;
begin
  Result := '';
  if Code = -1073741515 then
    Result := 'Не найдена библиотека DLL (код 0xC0000135): проверьте, что в ' +
      PgBin() + ' лежат vcruntime140.dll, vcruntime140_1.dll и msvcp140.dll' +
      ' (их ставит установщик; если файлов нет — их удалил антивирус).' + #13#10
  else if Code = -1073741701 then
    Result := 'Файл не запустился (код 0xC000007B): программа повреждена ' +
      'или не той разрядности — переустановите портал.' + #13#10;
end;

{ Создаёт кластер, роль и базу портала, пишет .env со случайными паролями.
  True — база готова (или уже была); False — показано окно с причиной. }
function InitDatabase(): Boolean;
var
  ResultCode: Integer;
  SuperPw, PortalPw, PwFile, SqlFile, Uri, ConfFile, InitParams: String;
begin
  Result := True;

  if FileExists(PgData() + '\PG_VERSION') then
  begin
    Log('Кластер PostgreSQL уже есть: ' + PgData() + ' — данные не трогаю');
    { База настроена раньше (вручную или прошлой версией): берём пароль
      из credentials.txt, чтобы портал запустился без правки .env руками }
    Result := WriteEnvFile(PortalPasswordFromCredentials());
    Exit;
  end;

  SuperPw := GeneratePassword(24);
  PortalPw := GeneratePassword(24);
  PwFile := ExpandConstant('{tmp}\portal-pg-super.pw');
  if not SaveStringToFile(PwFile, SuperPw, False) then
  begin
    MsgBox('Не удалось записать временный файл пароля: ' + PwFile, mbError, MB_OK);
    Result := False;
    Exit;
  end;

  { 1. Кластер: UTF-8 и локаль C (детерминированный порядок сортировки) }
  Log('initdb: ' + PgData());
  { NB: строки [Code] не могут начинаться с «[» — иначе Inno примет их за секцию }
  InitParams := Format('-D "%s" -U postgres -A scram-sha-256 --pwfile="%s" -E UTF8 --locale=C', [PgData(), PwFile]);
  RunLogged(PgBin() + '\initdb.exe', InitParams, PgRoot() + '\initdb.log', ResultCode);
  DeleteFile(PwFile);
  if ResultCode <> 0 then
  begin
    MsgBox('Не удалось создать кластер PostgreSQL (initdb, код ' + IntToStr(ResultCode) + ').' + #13#10 +
      PgFailureHint(ResultCode) +
      'Подробности: ' + PgRoot() + '\initdb.log', mbError, MB_OK);
    Result := False;
    Exit;
  end;

  { 2. Только локальные подключения: порт 5432, как у launcher.py и start_pg.bat }
  ConfFile := PgData() + '\postgresql.conf';
  SaveStringToFile(ConfFile, #13#10 +
    '# portal local cluster' + #13#10 +
    'listen_addresses = ''127.0.0.1''' + #13#10 +
    'port = ' + PG_PORT + #13#10 +
    'max_connections = 60' + #13#10 +
    'timezone = ''UTC''' + #13#10, True);

  { 3. Сервер: pg_ctl -w ждёт готовности, сервер остаётся отдельным процессом }
  Log('pg_ctl start: ' + PgData());
  RunLogged(PgBin() + '\pg_ctl.exe',
    Format('-D "%s" -l "%s" -w -t 60 start', [PgData(), PgRoot() + '\pg.log']),
    PgRoot() + '\pg_ctl.out', ResultCode);
  if ResultCode <> 0 then
  begin
    MsgBox('Не удалось запустить PostgreSQL (pg_ctl, код ' + IntToStr(ResultCode) + ').' + #13#10 +
      PgFailureHint(ResultCode) +
      'Проверьте, что порт ' + PG_PORT + ' свободен.' + #13#10 +
      'Подробности: ' + PgRoot() + '\pg.log', mbError, MB_OK);
    Result := False;
    Exit;
  end;

  { 4. Роль и база портала: подключение суперпользователем по URI с паролем }
  SqlFile := ExpandConstant('{tmp}\portal-pg-init.sql');
  SaveStringToFile(SqlFile,
    'CREATE ROLE portal LOGIN CREATEDB PASSWORD ''' + PortalPw + ''';' + #13#10 +
    'CREATE DATABASE portal OWNER portal ENCODING ''UTF8'' TEMPLATE template0 ' +
    'LC_COLLATE ''C'' LC_CTYPE ''C'';' + #13#10, False);
  Uri := 'postgresql://postgres:' + SuperPw + '@127.0.0.1:' + PG_PORT + '/postgres';
  RunLogged(PgBin() + '\psql.exe',
    Format('-v ON_ERROR_STOP=1 -q -f "%s" "%s"', [SqlFile, Uri]), PgRoot() + '\psql.out', ResultCode);
  DeleteFile(SqlFile);
  if ResultCode <> 0 then
  begin
    MsgBox('Не удалось создать роль и базу портала (psql, код ' + IntToStr(ResultCode) + ').' + #13#10 +
      PgFailureHint(ResultCode) +
      'Подробности: ' + PgRoot() + '\psql.out', mbError, MB_OK);
    Result := False;
    Exit;
  end;

  { Проверка входа ролью portal: пароль и права базы на месте }
  Uri := 'postgresql://portal:' + PortalPw + '@127.0.0.1:' + PG_PORT + '/portal';
  RunLogged(PgBin() + '\psql.exe',
    Format('-v ON_ERROR_STOP=1 -q -t -c "SELECT 1" "%s"', [Uri]), PgRoot() + '\psql.out', ResultCode);
  if ResultCode <> 0 then
  begin
    MsgBox('Роль portal создана, но вход в базу portal не удался (код ' + IntToStr(ResultCode) + ').' + #13#10 +
      PgFailureHint(ResultCode) +
      'Подробности: ' + PgRoot() + '\psql.out', mbError, MB_OK);
    Result := False;
    Exit;
  end;

  { 5. Пароли ролей — рядом с кластером, как при ручной установке по README }
  SaveStringToFile(PgRoot() + '\credentials.txt',
    'portal=' + PortalPw + #13#10 + 'postgres=' + SuperPw + #13#10, False);

  { 6. Настройки портала: строка подключения и SECRET_KEY }
  Result := WriteEnvFile(PortalPw);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssInstall then
  begin
    { До копирования файлов: освобождаем Portal.exe и pgsql\bin }
    StopRunningPortal();
    StopPostgres();
  end;
  if CurStep = ssPostInstall then
    InitDatabase();
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then
  begin
    StopRunningPortal();
    StopPostgres();
  end;
end;
