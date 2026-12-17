; Script opcional Inno Setup 6 para o Editor de PDF do Diego
#define MyAppName "Editor de PDF do Diego"
#define MyAppVersion "1.0.0"
#define MyAppPublisher "Diego"
#define MyAppExeName "Editor de PDF do Diego.exe"

[Setup]
AppId={{8F6D34B1-73E2-4A9D-B5C1-9E42C11D1E60}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\dist
OutputBaseFilename=Instalador_Editor_de_PDF_do_Diego_v{#MyAppVersion}
SetupIconFile=..\assets\app_icon.ico
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
ChangesAssociations=yes

[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "assocpdf"; Description: "Associar arquivos .pdf ao {#MyAppName}"; GroupDescription: "Integração com o Windows:"

[Files]
Source: "..\dist\Editor de PDF do Diego\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Registry]
Root: HKA; Subkey: "Software\Classes\EditorPDFDiego.PDF"; ValueType: string; ValueName: ""; ValueData: "Documento PDF — {#MyAppName}"; Flags: uninsdeletekey; Tasks: assocpdf
Root: HKA; Subkey: "Software\Classes\EditorPDFDiego.PDF\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\{#MyAppExeName},0"; Tasks: assocpdf
Root: HKA; Subkey: "Software\Classes\EditorPDFDiego.PDF\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""; Tasks: assocpdf
Root: HKA; Subkey: "Software\Classes\.pdf\OpenWithProgids"; ValueType: string; ValueName: "EditorPDFDiego.PDF"; ValueData: ""; Flags: uninsdeletevalue; Tasks: assocpdf

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent
