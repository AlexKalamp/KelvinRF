; Inno Setup 6 script for KelvinRF Windows Installer

#ifndef MyAppVersion
  #define MyAppVersion "1.1.1"
#endif

#ifndef MyOutputBaseFilename
  #define MyOutputBaseFilename "KelvinRF-Windows-Setup"
#endif

[Setup]
AppId={{8E9E4C5C-4D6A-4F92-8F0B-9A7F2C3D1E54}
AppName=KelvinRF
AppVersion={#MyAppVersion}
AppVerName=KelvinRF {#MyAppVersion}
AppPublisher=KelvinRF - HMU Satellite Communications Lab
AppPublisherURL=https://github.com/AlexKalamp/KelvinRF
AppSupportURL=https://github.com/AlexKalamp/KelvinRF/issues
AppUpdatesURL=https://github.com/AlexKalamp/KelvinRF/releases
DefaultDirName={autopf}\KelvinRF
DefaultGroupName=KelvinRF
LicenseFile=..\LICENSE
SetupIconFile=..\build\icons\icon.ico
UninstallDisplayIcon={app}\KelvinRF.exe
OutputDir=..\release
OutputBaseFilename={#MyOutputBaseFilename}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "..\dist\KelvinRF\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\KelvinRF"; Filename: "{app}\KelvinRF.exe"
Name: "{group}\Uninstall KelvinRF"; Filename: "{uninstallexe}"
Name: "{autodesktop}\KelvinRF"; Filename: "{app}\KelvinRF.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\KelvinRF.exe"; Description: "{cm:LaunchProgram,KelvinRF}"; Flags: nowait postinstall skipifsilent
