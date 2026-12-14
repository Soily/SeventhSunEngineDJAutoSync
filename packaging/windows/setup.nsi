Unicode true
RequestExecutionLevel user
SetCompressor zlib
!include "MUI2.nsh"
!include "x64.nsh"
!include "Sections.nsh"

!define NAME "Seventh Sun Engine DJ AutoSync"
!define MENU "Seventh Sun Engine DJ AutoSync.lnk"
!define UNINSTALL_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\SeventhSunEngineDJAutoSync"
!define PROFILE "$LOCALAPPDATA\SeventhSunStudio\EngineDJAutoSync\profile"
!define RUNTIME "$INSTDIR\runtime\${VERSION}"

Name "${NAME} ${VERSION}"
OutFile "${OUTPUT}"
InstallDir "$LOCALAPPDATA\Programs\Seventh Sun Studio\Engine DJ AutoSync"
VIProductVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "${NAME}"
VIAddVersionKey "CompanyName" "Seventh Sun Studio"
VIAddVersionKey "FileDescription" "Engine DJ AutoSync Setup"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "ProductVersion" "${VERSION}"

!define MUI_ABORTWARNING
!define MUI_ICON "${PAYLOAD}\AutoSync.ico"
!define MUI_UNICON "${PAYLOAD}\AutoSync.ico"
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_TEXT "Open Engine DJ AutoSync"
!define MUI_FINISHPAGE_RUN_FUNCTION OpenApp
!define MUI_FINISHPAGE_SHOWREADME "${RUNTIME}\engine_dj_auto_sync\User-Guide.txt"
!define MUI_FINISHPAGE_SHOWREADME_TEXT "Open User Guide"
!define MUI_FINISHPAGE_SHOWREADME_NOTCHECKED
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_LICENSE "${PAYLOAD}\Installer-notice.txt"
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

Section "Engine DJ AutoSync (required)"
    SectionIn RO
    SetOutPath "${RUNTIME}"
    File /r "${PAYLOAD}\*"
    WriteUninstaller "$INSTDIR\Uninstall.exe"

    SetOutPath "${PROFILE}"
    CreateShortCut "$SMPROGRAMS\${MENU}" "${RUNTIME}\pythonw.exe" "-m engine_dj_auto_sync gui" "${RUNTIME}\AutoSync.ico"
    Delete "$SMSTARTUP\${MENU}"

    WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayName" "${NAME}"
    WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayVersion" "${VERSION}"
    WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayIcon" "${RUNTIME}\AutoSync.ico"
    WriteRegStr HKCU "${UNINSTALL_KEY}" "Publisher" "Seventh Sun Studio"
    WriteRegStr HKCU "${UNINSTALL_KEY}" "InstallLocation" "$INSTDIR"
    WriteRegStr HKCU "${UNINSTALL_KEY}" "UninstallString" '$\"$INSTDIR\Uninstall.exe$\"'
    WriteRegStr HKCU "${UNINSTALL_KEY}" "QuietUninstallString" '$\"$INSTDIR\Uninstall.exe$\" /S'
    WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoModify" 1
    WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoRepair" 1
SectionEnd

Section /o "Start AutoSync at Windows sign-in" Startup
    SetOutPath "${PROFILE}"
    CreateShortCut "$SMSTARTUP\${MENU}" "${RUNTIME}\pythonw.exe" "-m engine_dj_auto_sync tray" "${RUNTIME}\AutoSync.ico"
SectionEnd

Function .onInit
    ${IfNot} ${IsNativeAMD64}
        MessageBox MB_ICONSTOP "This installer requires Windows on an x64 PC." /SD IDOK
        SetErrorLevel 1
        Abort
    ${EndIf}
    IfFileExists "$SMSTARTUP\${MENU}" 0 done
    !insertmacro SelectSection ${Startup}
    done:
FunctionEnd

Function OpenApp
    SetOutPath "${PROFILE}"
    Exec '"${RUNTIME}\pythonw.exe" -m engine_dj_auto_sync gui'
FunctionEnd

Section "Uninstall"
    SetOutPath "$TEMP"
    RMDir /r "$INSTDIR\runtime"
    IfErrors running
    Delete "$INSTDIR\Uninstall.exe"
    RMDir "$INSTDIR"
    Delete "$SMPROGRAMS\${MENU}"
    Delete "$SMSTARTUP\${MENU}"
    DeleteRegKey HKCU "${UNINSTALL_KEY}"
    Goto done
    running:
        MessageBox MB_ICONEXCLAMATION "Some program files could not be removed. Close AutoSync and run Uninstall again." /SD IDOK
        SetErrorLevel 1
    done:
SectionEnd
