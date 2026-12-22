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
  #define AppVersion "1.4.5"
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
  Пароль роли portal берётся из credentials.txt — реестра параметров доступа:
  при повторных установках этот файл не перезаписывается, а .env рядом с
  Portal.exe, если он рабочий (нет заглушки CHANGE-ME), не меняется вовсе.
  Если кластер создан вручную по README и credentials.txt нет, установщик
  задаёт роли portal новый пароль сам (AdoptExistingCluster): на время смены
  разрешает вход с этого компьютера без пароля (trust в pg_hba.conf), меняет
  пароль, возвращает pg_hba.conf как был и перечитывает конфигурацию.
  Порт кластера читается из postgresql.auto.conf / postgresql.conf: у
  кластера по README («из установленного сервера») это 5433, и .env пишется
  именно с ним.

  Каталог архивов ответов Росреестра (STORAGE_DIR в .env). Если в базе уже
  есть записи notary_probate.rosreestr_responses и файлы из stored_path лежат
  на диске, установщик пишет абсолютный путь этой папки (StorageDirFromDb):
  у базы, заведённой в папке репозитория или на другом компьютере, stored_path
  абсолютные, и с относительным config/rosreestr файлы не находятся — в
  разделе «Ответы из Росреестра» пропадает кнопка «Просмотр документа».
  Рабочий .env с относительным STORAGE_DIR правится построчно
  (UpdateStorageDirInEnv), остальные строки не меняются. Свежая база получает
  обычное значение config/rosreestr; абсолютный путь, заданный руками, не
  трогается, как и .env с базой на другом компьютере.
}

const
  PG_ROOT_NAME = 'PortalPostgreSQL';
  PG_PORT = '5432';
  PWD_CHARS = 'abcdefghijklmnopqrstuvwxyz0123456789';
  HEX_CHARS = '0123456789abcdef';
  { Метка временных trust-правил, которые установщик добавляет в pg_hba.conf на
    время смены пароля роли portal: по ней они и удаляются (в т.ч. после
    прерванной установки) }
  TRUST_MARK = 'portal-installer';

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

{ Порт локального кластера из файла настроек сервера (postgresql.auto.conf,
  postgresql.conf): строка «port = 5433». Кластер, созданный вручную по README
  («кластер из установленного сервера»), слушает 5433, и установщик обязан
  писать в .env именно этот порт — иначе портал не найдёт базу. Пустая
  строка — значения в файле нет. }
function PortFromConfFile(const ConfFile: String): String;
var
  Text: AnsiString;
  S, Line, Value: String;
  I, P: Integer;
begin
  Result := '';
  if not FileExists(ConfFile) then
    Exit;
  if not LoadStringFromFile(ConfFile, Text) then
    Exit;
  S := Text;
  Line := '';
  for I := 1 to Length(S) + 1 do
  begin
    if (I <= Length(S)) and (S[I] <> #13) and (S[I] <> #10) then
      Line := Line + S[I]
    else
    begin
      Line := Trim(Line);
      { Закомментированные строки («#port = 5432») отсекаются: первый символ
        у них «#», а не «port» }
      if (Copy(Line, 1, 4) = 'port') and (Pos('=', Line) > 0) then
      begin
        Value := Trim(Copy(Line, Pos('=', Line) + 1, Length(Line)));
        P := Pos('#', Value);
        if P > 0 then
          Value := Trim(Copy(Value, 1, P - 1));
        { Значение может быть в кавычках: port = '5433' }
        if (Length(Value) >= 2) and (Value[1] = '''') and
          (Value[Length(Value)] = '''') then
          Value := Copy(Value, 2, Length(Value) - 2);
        { В порте только цифры — остальное не значение настройки }
        if (Length(Value) > 0) and (Length(Value) <= 5) then
        begin
          Result := Value;
          for P := 1 to Length(Value) do
            if (Value[P] < '0') or (Value[P] > '9') then
              Result := '';
          if Result <> '' then
            Exit;
        end;
      end;
      Line := '';
    end;
  end;
end;

{ Порт кластера: postgresql.auto.conf (ALTER SYSTEM) важнее postgresql.conf,
  значение по умолчанию — 5432 }
function ClusterPort(): String;
begin
  Result := PortFromConfFile(PgData() + '\postgresql.auto.conf');
  if Result = '' then
    Result := PortFromConfFile(PgData() + '\postgresql.conf');
  if Result = '' then
    Result := PG_PORT;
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

{ Меняет пароль в строке DATABASE_URL существующего .env, не трогая остальные
  строки: SECRET_KEY, PORTAL_PORT и правки руками сохраняются. Нужен, когда
  роли portal задан новый пароль (AdoptExistingCluster), а .env рабочий и
  WriteEnvFile его не перезаписывает. Файл с не-ASCII текстом (русские
  комментарии пишет launcher в UTF-8) не трогаем: построчная пересборка через
  кодировку локали их испортила бы — такой .env пишется заново.
  Строка подключения к другому компьютеру (не 127.0.0.1/localhost) — тоже не
  трогаем: смена пароля локального кластера её не касается, и переписывать
  такой .env установщик не должен. True — файл в согласии с новым паролем или
  не относится к этому компьютеру; False — файл нужно писать заново (его нет,
  он не ASCII или в нём нет строки DATABASE_URL с паролем). }
function ReplacePasswordInEnv(const EnvFile, NewPw: String): Boolean;
var
  Text: AnsiString;
  S, Line, ResultText, Host: String;
  I, P, Q: Integer;
  Changed: Boolean;
begin
  Result := False;
  if not FileExists(EnvFile) then
    Exit;
  if not LoadStringFromFile(EnvFile, Text) then
    Exit;
  S := Text;
  { Байты > 127 (UTF-8 комментарии) пережили бы пересборку не всегда }
  for I := 1 to Length(S) do
    if Ord(S[I]) > 127 then
    begin
      Log(EnvFile + ': есть не-ASCII текст — правлю не построчно, а файлом');
      Exit;
    end;
  ResultText := '';
  Line := '';
  Changed := False;
  for I := 1 to Length(S) + 1 do
  begin
    if (I <= Length(S)) and (S[I] <> #10) then
    begin
      if S[I] <> #13 then
        Line := Line + S[I];
    end
    else
    begin
      if (not Changed) and (Copy(Line, 1, 13) = 'DATABASE_URL=') then
      begin
        P := Pos('://', Line);
        if P > 0 then
        begin
          { Конец имени роли — «:» (а у строки без пароля — «@») }
          Q := P + 3;
          while (Q <= Length(Line)) and (Line[Q] <> ':') do
            Q := Q + 1;
          if (Q <= Length(Line)) and (Line[Q] = ':') then
          begin
            P := Q + 1;
            { Пароль — до «@»; в пароле установщика «@» не бывает }
            while (Q <= Length(Line)) and (Line[Q] <> '@') do
              Q := Q + 1;
            if (Q <= Length(Line)) and (Line[Q] = '@') then
            begin
              { Хост после «@»: локальный кластер — 127.0.0.1 или localhost }
              Host := Copy(Line, Q + 1, Length(Line));
              if (Pos('127.0.0.1', Host) = 0) and (Pos('localhost', Host) = 0) then
              begin
                Log(EnvFile + ': база на другом компьютере — пароль в .env не меняю');
                Result := True;
                Exit;
              end;
              Line := Copy(Line, 1, P - 1) + NewPw + Copy(Line, Q, Length(Line));
              Changed := True;
            end;
          end;
        end;
      end;
      if (I <= Length(S)) or (Line <> '') then
        { Синтетический последний проход не добавляет пустую строку в конец }
        ResultText := ResultText + Line + #13#10;
      Line := '';
    end;
  end;
  if Changed then
    Result := SaveStringToFile(EnvFile, ResultText, False);
  if Result then
    Log('В ' + EnvFile + ' заменён пароль в строке DATABASE_URL');
end;

{ Годный SECRET_KEY из существующего .env (не короче 32 символов, только
  0-9a-f) — чтобы при починке .env ключ сохранился и сотрудникам не пришлось
  входить заново. '' — строки нет или она заглушка. }
function SecretKeyFromEnv(const EnvFile: String): String;
var
  Text: AnsiString;
  S, Line, Value: String;
  I, P: Integer;
  Ok: Boolean;
begin
  Result := '';
  if not FileExists(EnvFile) then
    Exit;
  if not LoadStringFromFile(EnvFile, Text) then
    Exit;
  S := Text;
  Line := '';
  for I := 1 to Length(S) + 1 do
  begin
    if (I <= Length(S)) and (S[I] <> #10) then
    begin
      if S[I] <> #13 then
        Line := Line + S[I];
    end
    else
    begin
      if Copy(Line, 1, 11) = 'SECRET_KEY=' then
      begin
        Value := Trim(Copy(Line, 12, Length(Line)));
        Ok := Length(Value) >= 32;
        if Ok then
          for P := 1 to Length(Value) do
            if Pos(Copy(Value, P, 1), '0123456789abcdefABCDEF') = 0 then
              Ok := False;
        if Ok then
        begin
          Result := Value;
          Exit;
        end;
      end;
      Line := '';
    end;
  end;
end;

{ Записывает текст (строки через #13#10) в файл как UTF-8 без BOM.
  pydantic читает .env как UTF-8, а SaveStringToFile пишет в кодировке локали:
  русское имя пользователя в пути STORAGE_DIR (C:\Users\Иван\...) сломало бы
  файл настроек. Для ASCII-текста результат тот же, что у SaveStringToFile. }
function SaveTextUtf8(const FileName, Text: String): Boolean;
var
  Lines: TArrayOfString;
  Line: String;
  I, Count: Integer;
begin
  Count := 0;
  SetLength(Lines, 0);
  Line := '';
  for I := 1 to Length(Text) + 1 do
  begin
    if (I <= Length(Text)) and (Text[I] <> #10) then
    begin
      if Text[I] <> #13 then
        Line := Line + Text[I];
    end
    else
    begin
      { Синтетический последний проход пустую строку не добавляет }
      if (I <= Length(Text)) or (Line <> '') then
      begin
        SetLength(Lines, Count + 1);
        Lines[Count] := Line;
        Count := Count + 1;
      end;
      Line := '';
    end;
  end;
  Result := SaveStringsToUTF8FileWithoutBOM(FileName, Lines, False);
end;

{ Пишет .env рядом с Portal.exe: строку подключения ролью portal и SECRET_KEY
  (годный ключ существующего .env сохраняется, иначе случайный). Файл пишется
  в UTF-8 без BOM (SaveTextUtf8): pydantic читает .env как UTF-8, а в
  STORAGE_DIR бывает русское имя пользователя. Существующий .env без заглушки
  CHANGE-ME (рабочий портал) не трогаем. Исключение — .env прошлых версий со
  строкой SQLite (DATABASE_URL=sqlite+aiosqlite:///./portal.db): SQLite из
  портала удалена 06.12.2026, драйвера aiosqlite в сборке нет, и Portal.exe с
  таким файлом падает с «No module named 'aiosqlite'» — файл заменяется на
  настройки PostgreSQL. Пустой PortalPw — пароль роли неизвестен, файл не
  пишем (launcher покажет сообщение с путём к .env). Force — переписать, даже
  если файл выглядит рабочим (пароль роли только что изменён, а заменить его в
  строке DATABASE_URL не удалось). StorageDir — каталог архивов ответов
  Росреестра по записям базы (StorageDirFromDb): у базы, перенесённой из
  другой папки, пути к файлам абсолютные, и с относительным config/rosreestr
  кнопка «Просмотр документа» не работает; '' — обычное значение. }
function WriteEnvFile(PortalPw: String; Force: Boolean; StorageDir: String): Boolean;
var
  EnvFile, SecretKey, DirValue: String;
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
  if Force or (not FileExists(EnvFile)) or (Pos('CHANGE-ME', EnvText) > 0) or LegacySqlite then
  begin
    if LegacySqlite then
      Log('Файл настроек от прошлой версии (SQLite) — заменяю на PostgreSQL');
    { SECRET_KEY: годный ключ существующего .env сохраняется — вход сотрудников
      не сбрасывается }
    SecretKey := SecretKeyFromEnv(EnvFile);
    if SecretKey = '' then
      SecretKey := GenerateSecretKey()
    else
      Log('SECRET_KEY из ' + EnvFile + ' сохранён');
    if StorageDir <> '' then
      DirValue := StorageDir
    else
      DirValue := 'config/rosreestr';
    if not SaveTextUtf8(EnvFile,
      '# Portal settings (created by installer)' + #13#10 +
      'SECRET_KEY=' + SecretKey + #13#10 +
      'DATABASE_URL=postgresql+asyncpg://portal:' + PortalPw + '@127.0.0.1:' + ClusterPort() + '/portal' + #13#10 +
      'ACCESS_TOKEN_EXPIRE_MINUTES=480' + #13#10 +
      'BACKUP_DIR=backups' + #13#10 +
      'STORAGE_DIR=' + DirValue + #13#10 +
      'PORTAL_PORT=8000' + #13#10) then
    begin
      MsgBox('Не удалось записать файл настроек: ' + EnvFile, mbError, MB_OK);
      Result := False;
      Exit;
    end;
    Log('Записан файл настроек ' + EnvFile + ' (STORAGE_DIR=' + DirValue + ')');
  end
  else
    Log('Файл настроек уже есть: ' + EnvFile + ' — не меняю');
end;

{ Каталог архивов ответов Росреестра по записям базы: папка, в которой реально
  лежат ZIP-файлы из notary_probate.rosreestr_responses. Нужен, когда база
  заведена в другой папке (портал ставится поверх базы из репозитория или
  перенесён с другого компьютера): в stored_path записан абсолютный путь того
  места, и с относительным STORAGE_DIR=config/rosreestr файлы не находятся —
  в списке ответов пропадает кнопка «Просмотр документа». Пути читает psql:
  вывод в UTF-8 (SET client_encoding) и раскодируется Utf8Decode — в путях
  бывает кириллица (имя пользователя). Берётся самый свежий по id ответ, файл
  которого есть на диске. '' — таблицы или записей нет либо файлов на диске
  не найти (тогда остаётся обычное значение config/rosreestr). }
function StorageDirFromDb(const Port, PortalPw: String): String;
var
  SqlFile, OutFile, Uri, S, Line, Path, Dir: String;
  Raw: AnsiString;
  ResultCode, I: Integer;
  Found: Boolean;
begin
  Result := '';
  SqlFile := ExpandConstant('{tmp}\portal-pg-storage.sql');
  OutFile := ExpandConstant('{tmp}\portal-pg-storage.out');
  { Кодировка вывода — UTF-8: тогда Utf8Decode ниже даёт верные символы }
  if not SaveStringToFile(SqlFile,
    'SET client_encoding TO ''UTF8'';' + #13#10 +
    'SELECT stored_path FROM notary_probate.rosreestr_responses' + #13#10 +
    'WHERE stored_path IS NOT NULL AND stored_path <> '''' ' + #13#10 +
    'ORDER BY id DESC LIMIT 200;' + #13#10, False) then
  begin
    Log('Не записан временный SQL: ' + SqlFile);
    Exit;
  end;
  DeleteFile(OutFile);
  Uri := 'postgresql://portal:' + PortalPw + '@127.0.0.1:' + Port + '/portal';
  { -t -A: только значения, по строке на путь; -f: SQL из файла, чтобы кавычки
    не ломали командную строку (как у PsqlRun) }
  RunLogged(PgBin() + '\psql.exe',
    Format('-X -w -q -t -A -f "%s" "%s"', [SqlFile, Uri]), OutFile, ResultCode);
  DeleteFile(SqlFile);
  if not LoadStringFromFile(OutFile, Raw) then
  begin
    Log('Каталог архивов по базе не прочитан: ' + OutFile + ' (psql, код ' +
      IntToStr(ResultCode) + ')');
    Exit;
  end;
  DeleteFile(OutFile);
  S := Utf8Decode(Raw);
  Line := '';
  Found := False;
  for I := 1 to Length(S) + 1 do
  begin
    if (I <= Length(S)) and (S[I] <> #10) then
    begin
      if S[I] <> #13 then
        Line := Line + S[I];
    end
    else
    begin
      Path := Trim(Line);
      Line := '';
      { Только абсолютный путь вида C:\...: относительные записи и сообщения
        psql об ошибке пропускаются }
      if (Length(Path) > 3) and (Path[2] = ':') and (Path[3] = '\') then
      begin
        Dir := ExtractFileDir(Path);
        if (Dir <> '') and FileExists(Path) then
        begin
          Result := Dir;
          Found := True;
        end;
      end;
    end;
    if Found then
      Break;
  end;
  if Result <> '' then
    Log('Каталог архивов ответов по базе: ' + Result)
  else
    Log('Архивов ответов на диске по базе не найдено (psql, код ' +
      IntToStr(ResultCode) + ') — STORAGE_DIR остаётся обычным');
end;

{ Правит строку STORAGE_DIR= в существующем .env: относительное значение
  (config/rosreestr — так писал установщик 1.4.4) заменяется каталогом,
  найденным в базе (StorageDirFromDb). Абсолютный путь, заданный руками, не
  трогается; .env с DATABASE_URL не на этот компьютер — тоже (то же правило,
  что у ReplacePasswordInEnv). Файл без строки STORAGE_DIR= получает её в
  конец: без строки действует значение по умолчанию config/rosreestr.
  True — файл в порядке (изменён или менять не нужно); False — файл нужно
  писать заново: он не ASCII, и построчная пересборка испортила бы русские
  комментарии лаунчера (UTF-8) — его перепишет WriteEnvFile. }
function UpdateStorageDirInEnv(const EnvFile, StorageDir: String): Boolean;
var
  Text: AnsiString;
  S, Line, ResultText, Value, Host: String;
  I, P, Q: Integer;
  Changed, LineFound: Boolean;
begin
  Result := True;
  if (StorageDir = '') or (not FileExists(EnvFile)) then
    Exit;
  if not LoadStringFromFile(EnvFile, Text) then
    Exit;
  S := Text;
  { Байты > 127 (UTF-8 комментарии) пережили бы пересборку не всегда }
  for I := 1 to Length(S) do
    if Ord(S[I]) > 127 then
    begin
      Log(EnvFile + ': есть не-ASCII текст — STORAGE_DIR правлю перезаписью файла');
      Result := False;
      Exit;
    end;
  ResultText := '';
  Line := '';
  Changed := False;
  LineFound := False;
  for I := 1 to Length(S) + 1 do
  begin
    if (I <= Length(S)) and (S[I] <> #10) then
    begin
      if S[I] <> #13 then
        Line := Line + S[I];
    end
    else
    begin
      if Copy(Line, 1, 12) = 'STORAGE_DIR=' then
      begin
        LineFound := True;
        Value := Trim(Copy(Line, 13, Length(Line)));
        { Абсолютный путь (диск «C:» или сетевая папка «\\сервер») задан
          руками — не трогаем }
        if (Pos(':', Value) = 0) and (Copy(Value, 1, 2) <> '\\') then
        begin
          Line := 'STORAGE_DIR=' + StorageDir;
          Changed := True;
        end;
      end
      else if Copy(Line, 1, 13) = 'DATABASE_URL=' then
      begin
        P := Pos('://', Line);
        if P > 0 then
        begin
          Q := P + 3;
          while (Q <= Length(Line)) and (Line[Q] <> '@') do
            Q := Q + 1;
          if Q <= Length(Line) then
          begin
            Host := Copy(Line, Q + 1, Length(Line));
            if (Pos('127.0.0.1', Host) = 0) and (Pos('localhost', Host) = 0) then
            begin
              Log(EnvFile + ': база на другом компьютере — STORAGE_DIR не меняю');
              Exit;
            end;
          end;
        end;
      end;
      if (I <= Length(S)) or (Line <> '') then
        { Синтетический последний проход не добавляет пустую строку в конец }
        ResultText := ResultText + Line + #13#10;
      Line := '';
    end;
  end;
  if not LineFound then
  begin
    ResultText := ResultText + 'STORAGE_DIR=' + StorageDir + #13#10;
    Changed := True;
  end;
  if Changed then
  begin
    Result := SaveTextUtf8(EnvFile, ResultText);
    if Result then
      Log('В ' + EnvFile + ' прописан каталог архивов: ' + StorageDir);
  end;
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

{ ---- Приём существующего кластера ------------------------------------- }

{ Убирает из текста pg_hba.conf временный блок установщика: строку с меткой
  TRUST_MARK и две следующие за ней строки (trust-правила для 127.0.0.1 и
  ::1). Нужен и до записи — прерванная прошлая установка не должна оставить
  кластер с входом без пароля, — и при восстановлении файла: он возвращается
  таким, каким был до установщика. }
function StripInstallerTrust(const Text: String): String;
var
  S, Line: String;
  I, Skip: Integer;
begin
  Result := '';
  S := Text;
  Line := '';
  Skip := 0;
  for I := 1 to Length(S) + 1 do
  begin
    { Конец строки — только #10; #13 из CRLF в строку не попадает (иначе
      каждая строка удваивалась бы пустой) }
    if (I <= Length(S)) and (S[I] <> #10) then
    begin
      if S[I] <> #13 then
        Line := Line + S[I];
    end
    else
    begin
      if Pos(TRUST_MARK, Line) > 0 then
        { Метка установщика: две следующие строки — наши trust-правила }
        Skip := 2
      else if (Skip > 0) and (Trim(Line) <> '') then
        Skip := Skip - 1
      else if (I <= Length(S)) or (Line <> '') then
        { Последний, синтетический проход (I = Length(S)+1) пустую строку не
          добавляет: иначе в конце файла появлялась бы лишняя пустая строка }
        Result := Result + Line + #13#10;
      Line := '';
    end;
  end;
end;

{ Перечитывает pg_hba.conf запущенного сервера; если сервер не запущен —
  поднимает кластер. True — сервер работает и принял новые правила входа. }
function PgReloadOrStart(): Boolean;
var
  ResultCode: Integer;
begin
  { reload остановленный сервер не поднимает: ненулевой код — он не запущен }
  RunLogged(PgBin() + '\pg_ctl.exe', Format('-D "%s" reload', [PgData()]),
    PgRoot() + '\pg_ctl.out', ResultCode);
  if ResultCode <> 0 then
  begin
    Log('pg_ctl start: ' + PgData());
    RunLogged(PgBin() + '\pg_ctl.exe',
      Format('-D "%s" -l "%s" -w -t 60 start', [PgData(), PgRoot() + '\pg.log']),
      PgRoot() + '\pg_ctl.out', ResultCode);
  end;
  Result := ResultCode = 0;
end;

{ Одна SQL-команда через psql: -X — без psqlrc, -w — пароль не спрашивать
  (вход по временному trust). Команда пишется во временный файл и передаётся
  через -f: так в командной строке нет кавычек SQL. True — psql вернул 0. }
function PsqlRun(const Port, RoleName, Database, Sql: String): Boolean;
var
  ResultCode: Integer;
  SqlFile, Params: String;
begin
  SqlFile := ExpandConstant('{tmp}\portal-pg-adopt.sql');
  if not SaveStringToFile(SqlFile, Sql + ';' + #13#10, False) then
  begin
    Log('Не записан временный SQL: ' + SqlFile);
    Result := False;
    Exit;
  end;
  { NB: строка [Code] не может начинаться с «[» — список параметров Format на той же строке }
  Params := Format('-X -w -q -v ON_ERROR_STOP=1 -h 127.0.0.1 -p %s -U %s -d %s -f "%s"', [Port, RoleName, Database, SqlFile]);
  RunLogged(PgBin() + '\psql.exe', Params, PgRoot() + '\psql.out', ResultCode);
  DeleteFile(SqlFile);
  Result := ResultCode = 0;
end;

{ Запоминает пароль роли portal в credentials.txt — реестре параметров доступа
  (его читают установщик и Portal.exe). Для следующих установок файл —
  источник правды: если строка «portal=…» в нём уже есть, файл не трогаем
  (пароль действует); если файла нет — создаём; если файл есть, но без этой
  строки — дописываем её в конец, сохраняя «postgres=…» и комментарии. }
procedure SavePortalPassword(const PortalPw: String);
var
  FileName, S: String;
  Text: AnsiString;
begin
  if PortalPw = '' then
    Exit;
  FileName := PgRoot() + '\credentials.txt';
  if FileExists(FileName) then
  begin
    if PortalPasswordFromCredentials() <> '' then
    begin
      Log('credentials.txt уже содержит пароль роли portal — не меняю');
      Exit;
    end;
    if LoadStringFromFile(FileName, Text) then
      S := Text
    else
      S := '';
    if (Length(S) > 0) and (S[Length(S)] <> #10) then
      S := S + #13#10;
    SaveStringToFile(FileName, S + 'portal=' + PortalPw + #13#10, False);
    Log('В credentials.txt дописан пароль роли portal: ' + FileName);
    Exit;
  end;
  SaveStringToFile(FileName, 'portal=' + PortalPw + #13#10, False);
  Log('Записан ' + FileName + ' с паролем роли portal');
end;

{ Кластер уже есть, а пароль роли portal неизвестен: кластер создавали вручную
  по README и credentials.txt не вели. Старый пароль не нужен: временно
  разрешаем вход с этого компьютера без пароля (trust первыми строками
  pg_hba.conf), перечитываем конфигурацию, подключаемся ролью-суперпользователем
  кластера (postgres у кластера установщика, portal у кластера по README),
  задаём роли portal новый случайный пароль, возвращаем pg_hba.conf как был и
  перечитываем конфигурацию снова. Новый пароль сохраняется в credentials.txt.
  '' — не удалось (pg_hba.conf всё равно возвращён на место). }
function AdoptExistingCluster(): String;
var
  HbaFile, Port, NewPw, RoleName, CleanHba, Sql: String;
  OriginalHba: AnsiString;
  ResultCode, Index: Integer;
  PasswordSet: Boolean;
begin
  Result := '';
  NewPw := GeneratePassword(24);
  Port := ClusterPort();
  HbaFile := PgData() + '\pg_hba.conf';

  if not LoadStringFromFile(HbaFile, OriginalHba) then
  begin
    Log('pg_hba.conf не прочитан: ' + HbaFile);
    Exit;
  end;
  { Исходный файл без следов прошлой прерванной установки }
  CleanHba := StripInstallerTrust(OriginalHba);

  { Временный вход без пароля: строки идут первыми и выигрывают у scram-правил }
  if not SaveStringToFile(HbaFile,
    '# ' + TRUST_MARK + ' temporary local trust (removed after password reset)' + #13#10 +
    'host    all             all             127.0.0.1/32            trust' + #13#10 +
    'host    all             all             ::1/128                 trust' + #13#10 +
    CleanHba, False) then
  begin
    Log('pg_hba.conf не записан: ' + HbaFile);
    Exit;
  end;

  PasswordSet := False;
  if PgReloadOrStart() then
  begin
    { Сначала меняем пароль существующей роли portal; если роли ещё не было —
      создаём её. Логин — суперпользователь кластера, пароль не спрашивается }
    for Index := 1 to 2 do
    begin
      if Index = 1 then
        RoleName := 'postgres'
      else
        RoleName := 'portal';
      Sql := Format('ALTER ROLE portal LOGIN CREATEDB PASSWORD ''%s''', [NewPw]);
      if (not PasswordSet) and PsqlRun(Port, RoleName, 'postgres', Sql) then
        PasswordSet := True;
    end;
    for Index := 1 to 2 do
    begin
      if Index = 1 then
        RoleName := 'postgres'
      else
        RoleName := 'portal';
      Sql := Format('CREATE ROLE portal LOGIN CREATEDB PASSWORD ''%s''', [NewPw]);
      if (not PasswordSet) and PsqlRun(Port, RoleName, 'postgres', Sql) then
        PasswordSet := True;
    end;
    { База портала: ошибка «уже существует» допустима — проверка ниже }
    if PasswordSet then
      PsqlRun(Port, 'portal', 'postgres',
        'CREATE DATABASE portal OWNER portal ENCODING ''UTF8'' TEMPLATE template0');
    { Проверка: роль portal входит в базу portal (вход ещё по trust) }
    if PasswordSet then
      PasswordSet := PsqlRun(Port, 'portal', 'portal', 'SELECT 1');
  end
  else
    Log('Сервер PostgreSQL не запущен — см. ' + PgRoot() + '\pg_ctl.out');

  { pg_hba.conf возвращаем как был: trust не должен остаться в кластере }
  SaveStringToFile(HbaFile, CleanHba, False);
  RunLogged(PgBin() + '\pg_ctl.exe', Format('-D "%s" reload', [PgData()]),
    PgRoot() + '\pg_ctl.out', ResultCode);

  if not PasswordSet then
  begin
    Log('Пароль роли portal не изменён: см. ' + PgRoot() + '\pg_ctl.out и psql.out');
    Exit;
  end;

  SavePortalPassword(NewPw);
  Log('Кластер принят: ' + PgData() + ', роли portal задан новый пароль, порт ' + Port);
  Result := NewPw;
end;

{ Создаёт кластер, роль и базу портала, пишет .env со случайными паролями.
  Кластер уже есть — данные не трогаются: пароль роли portal берётся из
  credentials.txt, а если его там нет (кластер создан вручную по README) —
  роли задаётся новый пароль (AdoptExistingCluster).
  True — база готова (или уже была); False — показано окно с причиной. }
function InitDatabase(): Boolean;
var
  ResultCode: Integer;
  SuperPw, PortalPw, PwFile, SqlFile, Uri, ConfFile, InitParams, EnvFile: String;
  ForceEnv: Boolean;
  StorageDir: String;
begin
  Result := True;
  EnvFile := ExpandConstant('{app}\.env');

  if FileExists(PgData() + '\PG_VERSION') then
  begin
    Log('Кластер PostgreSQL уже есть: ' + PgData() + ' — данные не трогаю, порт ' +
      ClusterPort());
    { База настроена раньше (вручную или прошлой версией): берём пароль
      из credentials.txt, чтобы портал запустился без правки .env руками }
    PortalPw := PortalPasswordFromCredentials();
    ForceEnv := False;
    if PortalPw = '' then
    begin
      { credentials.txt не вели (кластер создан вручную по README): задаём
        роли portal новый пароль и записываем его в credentials.txt }
      PortalPw := AdoptExistingCluster();
      if PortalPw <> '' then
        { Пароль роли изменён — в .env должен попасть новый. ASCII-файл (его
          писал установщик) правим построчно, сохраняя SECRET_KEY и настройки;
          файл с русскими комментариями (launcher, UTF-8) пишется заново, но
          SECRET_KEY в нём сохраняется (SecretKeyFromEnv) }
        ForceEnv := FileExists(EnvFile) and (not ReplacePasswordInEnv(EnvFile, PortalPw));
    end;
    if PortalPw = '' then
      { Молча не пропускаем: иначе Portal.exe покажет лишь «Не указан пароль» }
      MsgBox('Кластер PostgreSQL уже есть: ' + PgData() + #13#10 +
        'Пароль роли portal неизвестен (credentials.txt нет), а сменить его ' +
        'автоматически не удалось.' + #13#10 + #13#10 +
        'Подробности: ' + PgRoot() + '\pg_ctl.out и ' + PgRoot() + '\psql.out' + #13#10 + #13#10 +
        'Впишите в ' + ExpandConstant('{app}\.env') + ' строку' + #13#10 +
        'DATABASE_URL=postgresql+asyncpg://portal:ПАРОЛЬ@127.0.0.1:' +
        ClusterPort() + '/portal', mbError, MB_OK);
    { Каталог архивов ответов Росреестра по записям базы: у базы, заведённой в
      другой папке (репозиторий, другой компьютер), stored_path абсолютные, и с
      относительным STORAGE_DIR=config/rosreestr кнопка «Просмотр документа»
      не работает. Сервер после StopPostgres в ssInstall может быть остановлен —
      PgReloadOrStart его поднимет (Portal.exe потом видит уже запущенный) }
    StorageDir := '';
    if PortalPw <> '' then
    begin
      if PgReloadOrStart() then
        StorageDir := StorageDirFromDb(ClusterPort(), PortalPw)
      else
        Log('Сервер PostgreSQL не запущен — каталог архивов по базе не определить');
    end;
    { Рабочий .env с относительным STORAGE_DIR правится построчно: остальные
      строки (SECRET_KEY, порт, правки руками) сохраняются }
    if (StorageDir <> '') and (not ForceEnv) and FileExists(EnvFile) then
      if not UpdateStorageDirInEnv(EnvFile, StorageDir) then
        ForceEnv := True;
    Result := WriteEnvFile(PortalPw, ForceEnv, StorageDir);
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

  { 6. Настройки портала: строка подключения и SECRET_KEY (каталог архивов
    ответов — обычный: база только что создана, ответов в ней нет) }
  Result := WriteEnvFile(PortalPw, False, '');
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
