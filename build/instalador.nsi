Unicode true
!include MUI2.nsh
!include x64.nsh
!include WinVer.nsh
!include LogicLib.nsh
!include Sections.nsh
Name "MAG"
OutFile "${SAIDA}"
InstallDir "$PROGRAMFILES64\MAG"
RequestExecutionLevel admin
SetCompressor /SOLID lzma
SetCompressorDictSize 64
VIProductVersion "2.1.1.0"
VIAddVersionKey /LANG=1046 ProductName "MAG"
VIAddVersionKey /LANG=1046 FileDescription "Instalador do MAG"
VIAddVersionKey /LANG=1046 FileVersion "2.1.1"
VIAddVersionKey /LANG=1046 LegalCopyright ""
!define MUI_ICON "${FONTE}\app\mag.ico"
!define MUI_UNICON "${FONTE}\app\mag.ico"
!define MUI_WELCOMEPAGE_TEXT "Este programa mostra temperaturas, fotos, GIFs e outros dados do PC na telinha ESP32-2432S028R.$\r$\n$\r$\nSeu MAG antigo não é alterado, e os layouts dele entram na lista do novo."
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_FUNCTION Abrir
!define MUI_FINISHPAGE_RUN_TEXT "Abrir o MAG"
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "PortugueseBR"
!define DESINSTALAR "Software\Microsoft\Windows\CurrentVersion\Uninstall\MAG"

!macro PARAR
  ${If} ${FileExists} "$INSTDIR\MAG.exe"
    nsExec::Exec '"$INSTDIR\MAG.exe" --sair'
    Pop $0
    Sleep 2500
  ${EndIf}
  nsExec::Exec 'schtasks /End /TN "MAG Sensores"'
  Pop $0
  nsExec::Exec 'taskkill /F /IM MagSensores.exe'
  Pop $0
  nsExec::Exec 'taskkill /F /IM MAG.exe'
  Pop $0
  Sleep 500
!macroend

!macro APAGAR
  RMDir /r "$INSTDIR\app"
  RMDir /r "$INSTDIR\Lib"
  RMDir /r "$INSTDIR\DLLs"
  RMDir /r "$INSTDIR\licencas"
  Delete "$INSTDIR\*.dll"
  Delete "$INSTDIR\MAG.exe"
  Delete "$INSTDIR\desinstalar.exe"
!macroend

; Through Explorer, so the program does not inherit the installer's administrator rights.
Function Abrir
  Exec '"$WINDIR\explorer.exe" "$INSTDIR\MAG.exe"'
FunctionEnd

Section "Programa MAG" S_MAG
  SectionIn RO
  !insertmacro PARAR
  !insertmacro APAGAR
  SetOutPath "$INSTDIR"
  File /r "${FONTE}\*.*"
  WriteUninstaller "$INSTDIR\desinstalar.exe"
  SetShellVarContext all
  CreateShortcut "$SMPROGRAMS\MAG.lnk" "$INSTDIR\MAG.exe"
  WriteRegStr HKLM "${DESINSTALAR}" "DisplayName" "MAG"
  WriteRegStr HKLM "${DESINSTALAR}" "DisplayVersion" "2.1.1"
  WriteRegStr HKLM "${DESINSTALAR}" "DisplayIcon" "$INSTDIR\MAG.exe"
  WriteRegStr HKLM "${DESINSTALAR}" "UninstallString" '"$INSTDIR\desinstalar.exe"'
  WriteRegStr HKLM "${DESINSTALAR}" "InstallLocation" "$INSTDIR"
  WriteRegDWORD HKLM "${DESINSTALAR}" "NoModify" 1
  WriteRegDWORD HKLM "${DESINSTALAR}" "NoRepair" 1
SectionEnd

Section "Atalho na área de trabalho" S_ATALHO
  SetShellVarContext all
  CreateShortcut "$DESKTOP\MAG.lnk" "$INSTDIR\MAG.exe"
SectionEnd

Section "Temperatura da CPU e da placa-mãe" S_TEMP
  DetailPrint "Preparando a leitura das temperaturas..."
  InitPluginsDir
  SetOutPath "$PLUGINSDIR"
  File "${PAWNIO}"
  ReadRegStr $1 HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\PawnIO" "DisplayVersion"
  ${If} $1 == ""
    nsExec::ExecToLog '"$PLUGINSDIR\PawnIO_setup.exe" -install -silent'
    Pop $0
    ${If} $0 != 0
      DetailPrint "O driver PawnIO respondeu com o código $0. A temperatura da CPU pode não aparecer."
    ${EndIf}
  ${EndIf}
  FileOpen $2 "$PLUGINSDIR\tarefa.ps1" w
  FileWriteUTF16LE /BOM $2 "$$x = [IO.File]::ReadAllText('$INSTDIR\app\sensores\tarefa.xml').Replace('@PROGRAMA@', '$INSTDIR\app\sensores\MagSensores.exe')$\r$\n"
  FileWriteUTF16LE $2 "Register-ScheduledTask -TaskName 'MAG Sensores' -Xml $$x -Force -ErrorAction Stop | Out-Null$\r$\nStart-ScheduledTask -TaskName 'MAG Sensores'$\r$\n"
  FileClose $2
  nsExec::ExecToLog 'powershell -NoProfile -ExecutionPolicy Bypass -File "$PLUGINSDIR\tarefa.ps1"'
  Pop $0
  ${If} $0 != 0
    DetailPrint "Não consegui criar a tarefa de sensores (código $0)."
  ${EndIf}
  SetOutPath "$INSTDIR"
SectionEnd

Function .onInit
  SetRegView 64
  ${IfNot} ${RunningX64}
  ${OrIfNot} ${AtLeastWin10}
    MessageBox MB_ICONSTOP "O MAG precisa do Windows 10 ou 11 de 64 bits."
    Abort
  ${EndIf}
  ; An update started by the program keeps the choices of the first installation.
  ${If} ${Silent}
    nsExec::Exec 'schtasks /Query /TN "MAG Sensores"'
    Pop $0
    ${If} $0 != 0
      !insertmacro UnselectSection ${S_TEMP}
    ${EndIf}
    SetShellVarContext all
    ${IfNot} ${FileExists} "$DESKTOP\MAG.lnk"
      !insertmacro UnselectSection ${S_ATALHO}
    ${EndIf}
  ${EndIf}
FunctionEnd

Function .onInstSuccess
  ${If} ${Silent}
    Call Abrir
  ${EndIf}
FunctionEnd

LangString D_MAG 1046 "O programa, o firmware da placa e os layouts prontos."
LangString D_ATALHO 1046 "Cria um ícone na área de trabalho."
LangString D_TEMP 1046 "Instala o driver PawnIO, usado pelo LibreHardwareMonitor, e um leitor de sensores que abre com o Windows. Sem isso, a temperatura da CPU não aparece."
!insertmacro MUI_FUNCTION_DESCRIPTION_BEGIN
  !insertmacro MUI_DESCRIPTION_TEXT ${S_MAG} $(D_MAG)
  !insertmacro MUI_DESCRIPTION_TEXT ${S_ATALHO} $(D_ATALHO)
  !insertmacro MUI_DESCRIPTION_TEXT ${S_TEMP} $(D_TEMP)
!insertmacro MUI_FUNCTION_DESCRIPTION_END

Function un.onInit
  SetRegView 64
FunctionEnd

Section "Uninstall"
  !insertmacro PARAR
  ; Names each item: the same folder holds the settings of the old MAG and the backups of the board, which stay.
  SetShellVarContext current
  ${If} ${FileExists} "$LOCALAPPDATA\MAG\mag2.json"
    MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2 "Apagar também as suas configurações, layouts e GIFs preparados do MAG?$\r$\n$\r$\nOs backups da placa e os dados do MAG antigo não são apagados. Eles ficam em $LOCALAPPDATA\MAG." /SD IDNO IDNO manter
    RMDir /r "$LOCALAPPDATA\MAG\midia"
    RMDir /r "$LOCALAPPDATA\MAG\gifs"
    RMDir /r "$LOCALAPPDATA\MAG\atualizacao"
    Delete "$LOCALAPPDATA\MAG\mag2.*"
    Delete "$LOCALAPPDATA\MAG\mag.log*"
    Delete "$LOCALAPPDATA\MAG\falha.log"
    RMDir "$LOCALAPPDATA\MAG"  ; Only when nothing is left.
    manter:
  ${EndIf}
  nsExec::Exec 'schtasks /Delete /F /TN "MAG Sensores"'
  Pop $0
  !insertmacro APAGAR
  RMDir "$INSTDIR"
  SetShellVarContext all
  Delete "$SMPROGRAMS\MAG.lnk"
  Delete "$DESKTOP\MAG.lnk"
  DeleteRegKey HKLM "${DESINSTALAR}"
  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "MAG"
SectionEnd
