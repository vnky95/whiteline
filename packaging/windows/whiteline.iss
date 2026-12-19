#define AppName "Whiteline Desktop"
#define AppExe "Whiteline Desktop.exe"

[Setup]
AppId={{D9370132-C961-4B88-837F-F87E6070EF8E}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=Whiteline
AppPublisherURL=https://github.com/vnky95/whiteline
DefaultDirName={localappdata}\Programs\Whiteline Desktop
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\{#AppExe}
OutputDir={#OutputPath}
OutputBaseFilename=Whiteline-Desktop-{#AppVersion}-Windows-x64-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
SetupIconFile={#AppIcon}
InfoBeforeFile=setup-info.txt
SetupMutex=WhitelineDesktopSetup

[Tasks]
Name: desktopicon; Description: "{cm:CreateDesktopIcon}"; Flags: unchecked

[Files]
Source: "{#AppIcon}"; DestDir: "{app}"; DestName: "whiteline.ico"; Flags: ignoreversion
Source: "{#BundlePath}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{userprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; IconFilename: "{app}\whiteline.ico"; AppUserModelID: "Whiteline.Desktop"
Name: "{userdesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; IconFilename: "{app}\whiteline.ico"; AppUserModelID: "Whiteline.Desktop"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "Launch Whiteline Desktop"; Flags: nowait postinstall skipifsilent
