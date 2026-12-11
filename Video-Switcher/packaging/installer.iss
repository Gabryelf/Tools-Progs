#ifndef AppBinDir
  #error AppBinDir must point to the folder containing VideoSwitcher.exe
#endif
#define AppVersion "0.0.3"
#define AppUserModelId "Gabryelf.VideoSwitcher"

[Setup]
AppId={{67EC5A26-37EB-44D0-9D52-EB7A61C38CCE}
AppName=Video Switcher
AppVersion={#AppVersion}
AppPublisher=Gabryelf
DefaultDirName={autopf}\Video Switcher
DefaultGroupName=Video Switcher
DisableProgramGroupPage=yes
PrivilegesRequired=admin
PrivilegesRequiredOverridesAllowed=commandline
ArchitecturesAllowed=x64os
ArchitecturesInstallIn64BitMode=x64os
SetupIconFile=..\src\assets\VideoSwitcher.ico
UninstallDisplayIcon={app}\VideoSwitcher.exe
OutputBaseFilename=VideoSwitcher-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
VersionInfoCompany=Gabryelf
VersionInfoDescription=Video Switcher Setup
VersionInfoVersion={#AppVersion}
CloseApplications=yes

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Files]
Source: "{#AppBinDir}\VideoSwitcher.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#AppBinDir}\VideoSwitcher-source.zip"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autodesktop}\Video Switcher"; Filename: "{app}\VideoSwitcher.exe"; WorkingDir: "{app}"; AppUserModelID: "{#AppUserModelId}"
Name: "{autoprograms}\Video Switcher"; Filename: "{app}\VideoSwitcher.exe"; WorkingDir: "{app}"; AppUserModelID: "{#AppUserModelId}"

[Run]
Filename: "{app}\VideoSwitcher.exe"; Description: "{cm:LaunchProgram,Video Switcher}"; Flags: nowait postinstall skipifsilent runasoriginaluser
