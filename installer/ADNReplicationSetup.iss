; ============================================================================
; ADN Replication Control Center - Instalador Windows (Inno Setup 6)
; ============================================================================

#define MyAppName "ADN Replication Control Center"
#define MyAppVersion "1.0.10"
#define MyAppPublisher "ADN Sistemas"
#define MyAppExeName "ADNReplication.exe"
#define MyServiceName "ADNReplicationService"

[Setup]
AppId={{8F5B1B24-6A32-4C6D-9B0D-7F3E2E2B1A01}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\ADN Replication
DefaultGroupName=ADN Replication
DisableProgramGroupPage=yes
OutputDir=..\dist\installer
OutputBaseFilename=ADNReplicationSetup-{#MyAppVersion}
SetupIconFile=..\assets\adn_sync.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "desktopicon"; Description: "Crear acceso directo en el Escritorio"; GroupDescription: "Accesos directos:"; Flags: checkedonce
Name: "installservice"; Description: "Instalar e iniciar el Servicio de Windows ({#MyServiceName})"; GroupDescription: "Servicio en segundo plano:"; Flags: unchecked

[Dirs]
Name: "{app}\data"; Permissions: users-modify
Name: "{app}\logs"; Permissions: users-modify

[Files]
Source: "..\dist\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\.env.example"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\.env.example"; DestName: ".env"; DestDir: "{app}"; Flags: onlyifdoesntexist uninsneveruninstall
Source: "..\assets\adn_sync.ico"; DestDir: "{app}\assets"; Flags: ignoreversion
Source: "..\README.md"; DestDir: "{app}"; Flags: ignoreversion isreadme
Source: "..\docs\*"; DestDir: "{app}\docs"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\assets\adn_sync.ico"
Name: "{group}\Desinstalar {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\assets\adn_sync.ico"; Tasks: desktopicon

[Run]
Filename: "sc.exe"; Parameters: "stop {#MyServiceName}"; Flags: runhidden waituntilterminated skipifdoesntexist; StatusMsg: "Deteniendo servicio anterior (si existe)..."; Tasks: installservice
Filename: "{app}\{#MyAppExeName}"; Parameters: "--install-service"; Flags: runhidden waituntilterminated; StatusMsg: "Registrando servicio de Windows..."; Tasks: installservice
Filename: "{app}\{#MyAppExeName}"; Parameters: "--start-service"; Flags: runhidden waituntilterminated; StatusMsg: "Iniciando servicio de Windows..."; Tasks: installservice
Filename: "{app}\{#MyAppExeName}"; Description: "Abrir {#MyAppName} ahora"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "sc.exe"; Parameters: "stop {#MyServiceName}"; Flags: runhidden waituntilterminated skipifdoesntexist; RunOnceId: "StopADNService"
Filename: "sc.exe"; Parameters: "delete {#MyServiceName}"; Flags: runhidden waituntilterminated skipifdoesntexist; RunOnceId: "DeleteADNService"

[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
begin
  { Detener servicio y proceso si están bloqueando ADNReplication.exe durante actualización }
  Exec('sc.exe', 'stop {#MyServiceName}', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Sleep(1200);
  Exec('taskkill.exe', '/F /IM {#MyAppExeName}', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Sleep(500);
  Result := '';
end;
