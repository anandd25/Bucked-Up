# Runs the suite and writes a compact report to test_report.txt (summary + failures only).
param([string]$Args2 = "")
$here = Split-Path -Parent $PSScriptRoot
Set-Location $here
Remove-Item test_report.txt, test_done.txt -ErrorAction SilentlyContinue
$py = Join-Path $here ".venv\Scripts\python.exe"
$out = & $py -m pytest -rfE --tb=short $Args2 2>&1 | Out-String
$out | Out-File test_report.txt -Encoding utf8
"done" | Out-File test_done.txt
