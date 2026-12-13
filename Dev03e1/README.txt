Dev03e.1 - Native OLE FileDrop feasibility probe (v0.3.0)

Run on the DJ laptop in the interactive desktop session with Engine DJ,
not in a VS Code Remote SSH terminal. Wait until the initial import ends.
Create a temporary playlist named SSS Import Test in Engine DJ. Choose one
new, nonempty audio file in a configured music folder that is not already registered.
Run from the extracted directory:
  powershell.exe -NoProfile -STA -ExecutionPolicy Bypass -File .\Test-EngineDrop.ps1
Drag the button onto the test playlist. Check the OLE result, track entry,
analysis and playback. Repeat once to check duplicate behavior. Do not
remove any preexisting track. No SQL writes or source file copies occur.
The script does not claim that OLE Copy means a successful database import.
This is a manual feasibility probe, not the finished automatic importer.
No repository files are modified. Windows execution is not yet validated.
