; mDesk NSIS installer hooks (Tauri `bundle.windows.nsis.installerHooks`).
; The installer is per-machine (Program Files, needs admin), so a standard user can't remove it.
; Autostart for every user: a value under HKLM\...\Run, which standard users can't delete.
; A SYSTEM service that restarts a killed agent is P3 (see agent/README.md).

!macro NSIS_HOOK_POSTINSTALL
  SetRegView 64
  WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Run" "mDesk" '"$INSTDIR\${MAINBINARYNAME}.exe"'
  SetRegView lastused
!macroend

!macro NSIS_HOOK_POSTUNINSTALL
  SetRegView 64
  DeleteRegValue HKLM "Software\Microsoft\Windows\CurrentVersion\Run" "mDesk"
  SetRegView lastused
!macroend
