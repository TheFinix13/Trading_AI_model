# start_squad.ps1 — the ONE way to start the Squad runner on the PC.
#
# It asks for the four full logins and the approver key id at the keyboard (Read-Host), sets them for THIS process only, runs the
# read-only preflight, and only on an all-PASS starts the runner. Nothing is written to a file, a profile or the command history;
# closing the window forgets everything. The runner itself refuses to start if any of the five values is missing (that is the
# design: the code cannot run without the owner's ten minutes).
#
#   Dry run (default):   powershell -ExecutionPolicy Bypass -File start_squad.ps1
#   Single cycle (G4):   powershell -ExecutionPolicy Bypass -File start_squad.ps1 -Once
#   Real demo orders:    powershell -ExecutionPolicy Bypass -File start_squad.ps1 -SendOrders
#
# To stop a running loop: create the file C:\MT5-SQUAD\squad_run\KILL (the runner flattens the Squad's own positions, verifies the
# book is empty, and exits). Remove the file yourself before the next start.

param(
    [string]$Config = "C:\MT5-SQUAD\squad_run\squad.json",
    [switch]$SendOrders,
    [switch]$Once
)

$ErrorActionPreference = "Stop"
Set-Location (Resolve-Path "$PSScriptRoot\..\..")       # the repo root, so deploy.squad_vm imports

Write-Host "Squad VM runner — demo account only. The four FULL logins are typed each run and never stored." -ForegroundColor Cyan
$env:SQUAD_EXPECTED_LOGIN = Read-Host "Squad demo login (the account this runner trades)"
$env:SQUAD_V1_LOGIN       = Read-Host "v1 live-agent login (refused if ever seen)"
$env:SQUAD_EXPLORE_LOGIN  = Read-Host "Explorer login (refused if ever seen)"
$env:SQUAD_REAL_LOGIN     = Read-Host "REAL account login (refused if ever seen)"
$env:SQUAD_APPROVER_KEY_ID = Read-Host "Approver key id (16 hex, same as approver_key_id in squad.json)"

if ($SendOrders) {
    Write-Host ""
    Write-Host "Orders run. Two confirmations, typed exactly:" -ForegroundColor Yellow
    Write-Host "  arm phrase:   I_AM_SURE_SEND_SQUAD_DEMO_ORDERS"
    Write-Host "  attestation:  ONE_SAVED_LOGIN_NO_MANUAL_POSITIONS  (this terminal keeps one saved login; nobody trades it by hand)"
    $env:SQUAD_ALLOW_ORDERS = Read-Host "Arm phrase"
    $env:SQUAD_ATTEST_DEDICATED_TERMINAL = Read-Host "Attestation"
}

Write-Host ""
Write-Host "Preflight (read-only) ..." -ForegroundColor Cyan
python -m deploy.squad_vm.preflight --config $Config
if ($LASTEXITCODE -ne 0) {
    Write-Host "Preflight did not pass. Nothing was started." -ForegroundColor Red
    exit $LASTEXITCODE
}

$runnerArgs = @("scripts\run_squad_vm.py", "--config", $Config)
if ($SendOrders) { $runnerArgs += "--send-orders" }
if ($Once)       { $runnerArgs += "--once" }

Write-Host ""
Write-Host ("Starting the runner (" + $(if ($SendOrders) { "ORDERS" } else { "dry run" }) + "). KILL file stops it.") -ForegroundColor Cyan
python @runnerArgs
exit $LASTEXITCODE
