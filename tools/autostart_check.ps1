# Factual check of «Запускать вместе с Windows» on a real Windows machine (GitHub runner).
# Every launch is guarded by a timeout, every step prints what Windows reports and takes a screenshot.
$ErrorActionPreference = "Continue"
$exeSrc = (Resolve-Path "dist\VintedMonitor.exe").Path
$dl = "$env:USERPROFILE\Downloads"
New-Item -ItemType Directory -Force -Path $dl | Out-Null
$exe = "$dl\VintedMonitor.exe"
Copy-Item $exeSrc $exe -Force
$data = "$env:APPDATA\VintedMonitor"
New-Item -ItemType Directory -Force -Path $data | Out-Null
'{"bot_token": "1:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA", "chat_id": "-1", "setup_done": true, "autostart": true, "stats_auto": false, "brands": ["Nike"]}' |
    Set-Content -Path "$data\settings.json" -Encoding utf8
$shots = (New-Item -ItemType Directory -Force -Path "shots").FullName
$runKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"

function Shot($name) { Write-Host "--- visible windows ($name):"; python tools\windows_list.py | Write-Host }
function Procs { @(Get-Process VintedMonitor -ErrorAction SilentlyContinue) }
function KillAll { Procs | Stop-Process -Force -ErrorAction SilentlyContinue; Start-Sleep 3 }
function Motw { if (Get-Item $exe -Stream Zone.Identifier -ErrorAction SilentlyContinue) { "YES" } else { "no" } }
function AddMotw { Set-Content -Path $exe -Stream Zone.Identifier -Value "[ZoneTransfer]`r`nZoneId=3" }
function ShellStart($command, $cwd, $wait) {
    # like Explorer: ShellExecute of the command line, in a job so a blocking prompt cannot hang this script
    $job = Start-Job -ScriptBlock { param($c, $d) Set-Location $d; cmd /c "start `"`" $c" } -ArgumentList $command, $cwd
    $done = Wait-Job $job -Timeout $wait
    if (-not $done) { Write-Host "!!! the start call itself did NOT return within $wait s (something is waiting for a click)" }
    Start-Sleep 5
}

Write-Host "=== A. First start by the user (plain process start), autostart ticked in settings"
$psi = New-Object System.Diagnostics.ProcessStartInfo $exe
$psi.UseShellExecute = $false
$psi.WorkingDirectory = $dl
AddMotw
Write-Host "mark of the web before: $(Motw)"
[System.Diagnostics.Process]::Start($psi) | Out-Null
Start-Sleep 25
Write-Host "processes: $((Procs).Count)"
Shot "A_first_start"
Write-Host "mark of the web after: $(Motw)"
Write-Host "--- HKCU Run:"; (Get-ItemProperty $runKey | Format-List | Out-String) | Write-Host
Write-Host "--- StartupApproved\Run:"
(Get-ItemProperty "HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run" -ErrorAction SilentlyContinue | Format-List | Out-String) | Write-Host
$lnk = "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Startup\Vinted Monitor.lnk"
Write-Host "--- Startup folder shortcut exists: $(Test-Path $lnk)"
if (Test-Path $lnk) { $sc = (New-Object -ComObject WScript.Shell).CreateShortcut($lnk); Write-Host "    target: [$($sc.TargetPath)] args: [$($sc.Arguments)]" }
Write-Host "--- autostart.json: $(Get-Content "$data\autostart.json" -ErrorAction SilentlyContinue)"
Write-Host "--- Windows' own list of startup commands:"
(Get-CimInstance Win32_StartupCommand | Select-Object Name, Command, Location | Format-List | Out-String) | Write-Host
KillAll
$cmd = (Get-ItemProperty $runKey -ErrorAction SilentlyContinue).VintedMonitor
Write-Host "registry command: [$cmd]"
if (-not $cmd) { Write-Host "!!! NO registry entry was written"; exit 0 }

Write-Host "=== B. Logon-style start WITH the internet mark (as if it was never removed)"
AddMotw
ShellStart $cmd "C:\Windows\System32" 20
Write-Host "processes: $((Procs).Count)"
Shot "B_logon_with_mark"
KillAll
Remove-Item -Path $exe -Stream Zone.Identifier -ErrorAction SilentlyContinue

Write-Host "=== C. Logon-style start without the mark, from C:\Windows\System32"
ShellStart $cmd "C:\Windows\System32" 20
Start-Sleep 20
Write-Host "processes: $((Procs).Count)"
Shot "C_logon"

Write-Host "=== D. Second logon-style start while it runs (both ways start it at logon): must quit silently"
ShellStart $cmd "C:\Windows\System32" 20
Start-Sleep 5
Write-Host "processes: $((Procs).Count)"
Shot "D_second_start"
KillAll

Write-Host "=== E. Only the Startup-folder shortcut (registry entry removed)"
Remove-ItemProperty -Path $runKey -Name VintedMonitor -ErrorAction SilentlyContinue
ShellStart "`"$lnk`"" "C:\Windows\System32" 20
Start-Sleep 15
Write-Host "processes: $((Procs).Count)"
Shot "E_shortcut_only"
KillAll

Write-Host "=== F. Windows did not start it at the last logon: the program must say why"
'{"enabled_at": 1, "autostarted_at": 0}' | Set-Content -Path "$data\autostart.json" -Encoding ascii
Remove-Item $lnk -ErrorAction SilentlyContinue
[System.Diagnostics.Process]::Start($psi) | Out-Null
Start-Sleep 20
Shot "F_missed_logon"
Write-Host "--- after F: registry: [$((Get-ItemProperty $runKey -ErrorAction SilentlyContinue).VintedMonitor)] shortcut: $(Test-Path $lnk)"
KillAll

Write-Host "=== G. «Проверить автозапуск» report on this Windows"
$env:PYTHONIOENCODING = "utf-8"
python -c "import sys; from vinted_monitor.autostart_diag import report; print(report(sys.argv[1]).replace('<имя>', '<user>'))" $exe | Write-Host

Write-Host "=== H. Logon task (used when the program runs as administrator)"
KillAll
python -c "import sys; from vinted_monitor.autostart import make_logon_task; print('task created:', make_logon_task(sys.argv[1]))" $exe | Write-Host
schtasks /query /tn "Vinted Monitor" /fo LIST /v | Select-String "Task To Run|Run As User|Logon Mode|Schedule Type|Delay" | Write-Host
schtasks /run /tn "Vinted Monitor" | Write-Host
Start-Sleep 20
Write-Host "processes after running the task: $((Procs).Count)"
KillAll
python -c "from vinted_monitor.autostart import delete_logon_task; delete_logon_task()"
Write-Host "task after delete: $(schtasks /query /tn 'Vinted Monitor' 2>&1 | Select-Object -First 1)"

Write-Host "=== I. Update: the running exe replaces itself and starts the new file"
KillAll
$new = "$exe.new"
Copy-Item $exeSrc $new -Force
Add-Content -Path $new -Value "NEWBUILD" -Encoding ascii -NoNewline
$newSize = (Get-Item $new).Length
Write-Host "size before: $((Get-Item $exe).Length), new file: $newSize"
$psi2 = New-Object System.Diagnostics.ProcessStartInfo $exe, "--apply-update `"$new`""
$psi2.UseShellExecute = $false
[System.Diagnostics.Process]::Start($psi2) | Out-Null
Start-Sleep 30
Write-Host "size after: $((Get-Item $exe).Length), replaced: $((Get-Item $exe).Length -eq $newSize)"
Write-Host "processes: $((Procs).Count); leftovers: $((Get-ChildItem "$exe.*").Name -join ', ')"
Shot "I_updated"
KillAll

Write-Host "=== J. Automatic update for real: an old build finds the public release, installs it, opens again"
KillAll
Remove-Item "$exe.*" -Force -ErrorAction SilentlyContinue
Copy-Item $exeSrc $exe -Force
$before = (Get-FileHash $exe).Hash
$rel = Invoke-RestMethod "https://api.github.com/repos/valentynatrukhanva-design/vinted-monitor-releases/releases/latest"
$want = ($rel.assets | Where-Object name -eq "VintedMonitor.exe").digest -replace "sha256:", ""
Write-Host "public release: $($rel.tag_name)"
$psi3 = New-Object System.Diagnostics.ProcessStartInfo $exe, "--minimized"
$psi3.UseShellExecute = $false
$psi3.EnvironmentVariables["VINTED_MONITOR_BUILD"] = "1"
[System.Diagnostics.Process]::Start($psi3) | Out-Null
for ($i = 0; $i -lt 18; $i++) { Start-Sleep 5; if ((Get-FileHash $exe -ErrorAction SilentlyContinue).Hash -eq $want) { break } }
Start-Sleep 20
$after = (Get-FileHash $exe).Hash
Write-Host "file changed: $($after -ne $before); is exactly the public release: $($after -eq $want)"
Write-Host "processes: $((Procs).Count); leftovers: $((Get-ChildItem "$exe.*").Name -join ', ')"
Shot "J_auto_updated"
KillAll

Write-Host "=== monitor.log:"
if (Test-Path "$data\monitor.log") { Get-Content "$data\monitor.log" | Write-Host } else { Write-Host "(no monitor.log)" }
Get-Job | Remove-Job -Force -ErrorAction SilentlyContinue
exit 0
