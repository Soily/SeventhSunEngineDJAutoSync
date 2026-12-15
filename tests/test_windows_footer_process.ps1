$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Drawing
. "$PSScriptRoot\..\src\engine_dj_auto_sync\windows\PlaylistFooter.ps1"
$python=(Get-Command python.exe -ErrorAction Stop).Source
$dir=Join-Path ([IO.Path]::GetTempPath()) ('AutoSync footer test '+[guid]::NewGuid().ToString('N'))
[void][IO.Directory]::CreateDirectory($dir)
try {
    $script=Join-Path $dir 'check console.py'
    $request=Join-Path $dir 'request file.json'
    $reads=Join-Path $dir 'reads file.json'
    @'
import ctypes, json, pathlib, sys
assert not ctypes.windll.kernel32.GetConsoleWindow(), 'Unexpected child console'
assert pathlib.Path(sys.argv[1]).read_text() == 'request'
assert pathlib.Path(sys.argv[2]).read_text() == 'reads'
print(json.dumps('verified'))
'@ | Set-Content -LiteralPath $script -Encoding ASCII
    [IO.File]::WriteAllText($request,'request')
    [IO.File]::WriteAllText($reads,'reads')
    $result=Invoke-FooterVerifierProcess $python $script $request $reads
    if ($result.code -ne 0 -or ($result.detail | ConvertFrom-Json) -ne 'verified') {
        throw "Hidden verifier failed: $($result.detail)"
    }
    'import sys; print("expected diagnostic", file=sys.stderr); sys.exit(7)' | Set-Content -LiteralPath $script -Encoding ASCII
    $result=Invoke-FooterVerifierProcess $python $script $request $reads
    if ($result.code -ne 7 -or $result.detail -notmatch 'expected diagnostic') {
        throw 'Child process error was not forwarded.'
    }
    Write-Host 'PASS: production footer verifier has no console; arguments, output and error propagation verified.'
} finally { Remove-Item -LiteralPath $dir -Recurse -Force }
