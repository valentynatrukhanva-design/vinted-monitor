"""«Проверить автозапуск»: facts from Windows itself about why the program did (not) start at logon.

Reads, never changes anything: the startup entries, the file's location, Windows event logs
(Explorer's own record of running startup commands, Defender, application crashes) and
the antivirus registered in Windows Security. Personal folder names are masked.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys

NO_WINDOW = 0x08000000

SCRIPT = r"""
$ErrorActionPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8
$exe = $env:VM_EXE
$name = 'VintedMonitor'
function Say($k, $v) { Write-Output ("{0}: {1}" -f $k, $v) }
$os = Get-CimInstance Win32_OperatingSystem
$boot = $os.LastBootUpTime
Say 'Windows' ("{0} {1}" -f $os.Caption, $os.Version)
Say 'last start of Windows' $boot
$hb = (Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Session Manager\Power').HiberbootEnabled
Say 'fast startup' $(if ($hb -eq 1) { 'on' } else { 'off' })
Say 'program file' $exe
Say 'program file exists' (Test-Path -LiteralPath $exe)
$item = Get-Item -LiteralPath $exe
if ($item) {
  Say 'file attributes' $item.Attributes
  Say 'cloud (OneDrive) folder' ($exe -match 'OneDrive' -or ([int]$item.Attributes -band 0x400000) -ne 0 -or ([int]$item.Attributes -band 0x1000) -ne 0)
  Say 'internet mark' ([bool](Get-Item -LiteralPath $exe -Stream Zone.Identifier))
  $drive = [System.IO.Path]::GetPathRoot($exe)
  Say 'drive type' ([System.IO.DriveInfo]::new($drive).DriveType)
}
Say 'registry Run' (Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run').$name
$ap = (Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run').$name
Say 'Task Manager switch (Run)' $(if ($ap) { $ap[0] } else { 'none' })
$lnk = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\Startup\Vinted Monitor.lnk'
Say 'startup shortcut' (Test-Path -LiteralPath $lnk)
if (Test-Path -LiteralPath $lnk) { $s = (New-Object -ComObject WScript.Shell).CreateShortcut($lnk); Say 'shortcut target' ("{0} {1}" -f $s.TargetPath, $s.Arguments) }
$ap2 = (Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\StartupFolder').'Vinted Monitor.lnk'
Say 'Task Manager switch (shortcut)' $(if ($ap2) { $ap2[0] } else { 'none' })
$pol = Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Policies\Explorer'
Say 'policy DisableCurrentUserRun' $pol.DisableCurrentUserRun
$pol2 = Get-ItemProperty 'HKLM:\Software\Microsoft\Windows\CurrentVersion\Policies\Explorer'
Say 'policy DisableCurrentUserRun (machine)' $pol2.DisableCurrentUserRun
$av = Get-CimInstance -Namespace root/SecurityCenter2 -ClassName AntiVirusProduct
Say 'antivirus' (($av | ForEach-Object { $_.displayName }) -join ', ')
$since = (Get-Date).AddDays(-14)
$shell = Get-WinEvent -FilterHashtable @{LogName='Microsoft-Windows-Shell-Core/Operational'; Id=9705,9706,9707,9708; StartTime=$since} -MaxEvents 3000
Say 'Explorer ran startup lists since last start of Windows' (@($shell | Where-Object { $_.TimeCreated -ge $boot -and $_.Id -eq 9705 }).Count)
$mine = @($shell | Where-Object { $_.Message -match $name })
Say 'Explorer started this program (14 days)' $mine.Count
$mine | Select-Object -First 6 | ForEach-Object { Say ('  ' + $_.TimeCreated + ' event ' + $_.Id) (($_.Message -split "`n")[0]) }
$def = Get-WinEvent -FilterHashtable @{LogName='Microsoft-Windows-Windows Defender/Operational'; StartTime=$since} -MaxEvents 3000 | Where-Object { $_.Message -match $name }
Say 'Defender events about this program' @($def).Count
$def | Select-Object -First 4 | ForEach-Object { Say ('  ' + $_.TimeCreated + ' event ' + $_.Id) (($_.Message -split "`n")[0]) }
$app = Get-WinEvent -FilterHashtable @{LogName='Application'; StartTime=$since} -MaxEvents 5000 | Where-Object { $_.Message -match $name }
Say 'Application log events about this program' @($app).Count
$app | Select-Object -First 4 | ForEach-Object { Say ('  ' + $_.TimeCreated + ' ' + $_.ProviderName + ' ' + $_.Id) (($_.Message -split "`n")[0]) }
Say 'program runs as administrator now' $env:VM_ADMIN
$layers = @()
foreach ($root in 'HKCU:', 'HKLM:') {
  $l = (Get-ItemProperty "$root\Software\Microsoft\Windows NT\CurrentVersion\AppCompatFlags\Layers").$exe
  if ($l) { $layers += "$root $l" }
}
Say 'compatibility settings of the file' $(if ($layers) { $layers -join '; ' } else { 'none' })
Say 'UAC (EnableLUA)' (Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System').EnableLUA
$task = schtasks /query /tn 'Vinted Monitor' /fo LIST 2>$null | Select-String 'Status|Task To Run|Run As User|Состояние|Задача для выполнения'
Say 'scheduled task' $(if ($task) { ($task -join ' | ') } else { 'none' })
$others = @($shell | Where-Object { $_.Id -eq 9708 -and $_.Message -notmatch $name } | Select-Object -First 3)
Say 'other startup programs, for comparison' ''
$others | ForEach-Object { Say ('  ' + $_.TimeCreated + ' event ' + $_.Id) (($_.Message -split "`n")[0]) }
$sac = (Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\CI\Policy').VerifiedAndReputablePolicyState
Say 'Smart App Control' $(switch ($sac) { 0 {'off'} 1 {'ON'} 2 {'evaluation'} default {'unknown'} })
"""


def is_admin() -> bool:
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def mask(text: str) -> str:
    """Hide the Windows user name in paths."""
    return re.sub(r"(?i)(\\Users\\)[^\\\r\n]+", r"\1<имя>", text)


def report(exe: str, run=subprocess.run) -> str:
    if sys.platform != "win32":
        return "Проверка автозапуска работает только в Windows."
    try:
        r = run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", SCRIPT],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, creationflags=NO_WINDOW,
                env={**os.environ, "VM_EXE": exe, "VM_ADMIN": "yes" if is_admin() else "no"})
        out = (r.stdout or "") + (("\n" + r.stderr) if r.stderr.strip() else "")
    except Exception as exc:
        out = f"не удалось выполнить проверку: {exc}"
    return mask(out.strip())
