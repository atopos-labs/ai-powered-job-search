#ifndef Version
#define Version "0.8.7"
#endif

[Setup]
AppId=JobSearchWorkspace
AppName=Job Search
AppVersion={#Version}
DefaultDirName={localappdata}\Programs\Job Search
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64os
ArchitecturesInstallIn64BitMode=x64os
MinVersion=10.0.19045
AppMutex=Local\JobSearchWorkspace
OutputBaseFilename=Job-Search-Setup-{#Version}-x64
UninstallDisplayIcon={app}\Job Search.exe
SetupIconFile={#Payload}\JobSearch.ico
Compression=lzma2
SolidCompression=yes

[Files]
Source: "{#Payload}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{userprograms}\Job Search"; Filename: "{app}\Job Search.exe"; WorkingDir: "{app}"

[Run]
Filename: "{app}\Job Search.exe"; Description: "Open Job Search"; Flags: nowait postinstall skipifsilent
