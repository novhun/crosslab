; Unpacks to a temporary folder, runs the setup window from there and cleans up. Built by build.py.
Unicode true
SetCompressor /SOLID lzma
!include "FileFunc.nsh"
Name "CrossLab Agent"
OutFile "${OUT}"
Icon "${ICON}"
RequestExecutionLevel admin
AutoCloseWindow true
ShowInstDetails nevershow
VIProductVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "CrossLab Agent"
VIAddVersionKey "FileDescription" "CrossLab Agent Setup"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "ProductVersion" "${VERSION}"
VIAddVersionKey "LegalCopyright" "CrossLab"
Page instfiles

Section
  InitPluginsDir
  SetOutPath "$PLUGINSDIR\setup"
  File /r "${PAYLOAD}/*"
  ${GetParameters} $R0
  System::Call 'kernel32::SetEnvironmentVariable(t "PYTHONDONTWRITEBYTECODE", t "1")'
  HideWindow
  ExecWait '"$PLUGINSDIR\setup\python\pythonw.exe" -E -s -B "$PLUGINSDIR\setup\setup_app.py" $R0' $0
  SetErrorLevel $0
  SetOutPath "$TEMP" ; or the folder could not be removed
SectionEnd
