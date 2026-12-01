; Installateur de Zéphyr — Inno Setup 6
; Compilé automatiquement par GitHub Actions (ou à la main : iscc /DMyAppVersion=1.0.0 installer.iss)

#ifndef MyAppVersion
  #define MyAppVersion "1.0.0"
#endif
#define MyAppName "Zéphyr"
#define MyAppExe "Zephyr.exe"
#define MyPublisher "Windy Project"

[Setup]
AppId={{6B1F4C2E-8D3A-4F7B-9C5E-2A7D1E0F9B34}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyPublisher}
AppPublisherURL=https://github.com/TheDevWind/Zephyr
; Installation dans le profil de l'utilisateur : pas besoin des droits administrateur,
; et les mises à jour s'installent sans fenêtre de contrôle de compte.
PrivilegesRequired=lowest
DefaultDirName={localappdata}\Programs\Zephyr
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
OutputDir=dist
OutputBaseFilename=Zephyr-Setup-{#MyAppVersion}
SetupIconFile=assets\zephyr.ico
UninstallDisplayIcon={app}\{#MyAppExe}
UninstallDisplayName={#MyAppName}
WizardStyle=modern
WizardImageFile=assets\wizard.bmp,assets\wizard@2x.bmp
WizardSmallImageFile=assets\wizard_small.bmp,assets\wizard_small@2x.bmp
Compression=lzma2/max
SolidCompression=yes
CloseApplications=yes
RestartApplications=no
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"

[Tasks]
Name: "desktopicon"; Description: "Créer un raccourci sur le Bureau"; GroupDescription: "Raccourcis :"

[Files]
Source: "dist\Zephyr\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; nettoie les fichiers d'une ancienne version avant de copier la nouvelle
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExe}"
Name: "{group}\Désinstaller {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{userdesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExe}"; Tasks: desktopicon

[Run]
; relance Zéphyr après l'installation (y compris après une mise à jour silencieuse)
Filename: "{app}\{#MyAppExe}"; Description: "Lancer {#MyAppName}"; Flags: nowait postinstall

[UninstallDelete]
Type: filesandordirs; Name: "{app}"
