<#
.SYNOPSIS
  Interim nightly backup: pulls one region's database dump onto a Windows PC.

.DESCRIPTION
  Stands in for the backup machine (host/kamilora-backup-pull.sh) until that machine
  exists. Same arrangement on the VM side: an SSH key that can only run
  vm/kamilora-db-dump.sh, so this PC pulls backups and the VM can't reach this PC.
  Same layout and retention as the backup machine:

    <Dest>\db\<region>\daily\<region>-<stamp>.{dump,meta,sha256}
    <Dest>\db\<region>\monthly\<region>-<YYYY-MM>.{dump,meta,sha256}

  Every run leaves one file at the top of <Dest>\db\<region> whose NAME says how
  the last run went, so it can be checked in Explorer without opening anything:

    _STATUS - OK - 2026-11-03.txt
    _STATUS - FAILED - 2026-11-03.txt

  and adds one line to backup-log.txt next to it.

  Setup and the scheduled task: infra/backup/README.md, "Interim: a Windows PC
  as the backup machine". Written for Windows PowerShell 5.1 (built into Windows).

.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File kamilora-backup-pull.ps1 -Region us -Target kamilorabackup@10.0.0.6 -Dest D:\Kamilora-Backups
#>
[CmdletBinding()]
param(
  [Parameter(Mandatory = $true)] [ValidatePattern('^[a-z]{2,8}$')] [string] $Region,
  [Parameter(Mandatory = $true)] [ValidatePattern('^[A-Za-z0-9._-]+@[A-Za-z0-9.-]+$')] [string] $Target,
  [Parameter(Mandatory = $true)] [string] $Dest,
  [string] $Key = 'C:\ProgramData\Kamilora-Backup\id_ed25519',
  [string] $KnownHosts = 'C:\ProgramData\Kamilora-Backup\known_hosts',
  [ValidateRange(1, 3650)] [int] $RetentionDays = 35,
  [ValidateRange(1, 120)] [int] $RetentionMonths = 12,
  # Testing only: run this program instead of ssh.exe (it gets the same arguments).
  [string] $Ssh = ''
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 3

# Path.Combine, not Join-Path: Join-Path fails on a drive letter that isn't there,
# before the friendly "is the backup drive plugged in?" check can run.
$dir = [System.IO.Path]::Combine($Dest, 'db', $Region)
$daily = [System.IO.Path]::Combine($dir, 'daily')
$monthly = [System.IO.Path]::Combine($dir, 'monthly')
$started = Get-Date
$base = $null

function Format-Size([long] $bytes) {
  if ($bytes -ge 1GB) { return '{0:N1} GB' -f ($bytes / 1GB) }
  if ($bytes -ge 1MB) { return '{0:N0} MB' -f ($bytes / 1MB) }
  return '{0:N0} KB' -f ($bytes / 1KB)
}

# Runs a program and copies its stdout byte-for-byte to $OutFile (or discards it).
# Windows PowerShell's own redirection (>) re-encodes output as text, which
# corrupts a binary dump, so this goes through System.Diagnostics.Process.
function Invoke-Program([string] $Exe, [string] $Arguments, [string] $OutFile) {
  $psi = New-Object System.Diagnostics.ProcessStartInfo
  $psi.FileName = $Exe
  $psi.Arguments = $Arguments
  $psi.UseShellExecute = $false
  $psi.RedirectStandardOutput = $true
  $psi.RedirectStandardError = $true
  $p = [System.Diagnostics.Process]::Start($psi)
  # Read stderr in the background so neither pipe fills up and stalls the program.
  $stderr = $p.StandardError.ReadToEndAsync()
  if ($OutFile) { $out = [System.IO.File]::Create($OutFile) } else { $out = [System.IO.Stream]::Null }
  try { $p.StandardOutput.BaseStream.CopyTo($out) } finally { $out.Dispose() }
  $p.WaitForExit()
  return [pscustomobject]@{ ExitCode = $p.ExitCode; StdErr = $stderr.Result.Trim() }
}

function Invoke-VmScript([string] $Action, [string] $OutFile) {
  $sshArgs = ('-i "{0}" -o BatchMode=yes -o ConnectTimeout=20 -o ServerAliveInterval=30 -o ServerAliveCountMax=4 ' +
    '-o StrictHostKeyChecking=yes -o UserKnownHostsFile="{1}" {2} "{3} {4}"') -f $Key, $KnownHosts, $Target, $Region, $Action
  $r = Invoke-Program $sshExe $sshArgs $OutFile
  if ($r.ExitCode -ne 0) {
    throw ("could not get the '{0}' from {1} (ssh exit code {2}): {3}" -f $Action, $Target, $r.ExitCode, $r.StdErr)
  }
}

function Write-Status([string] $Result, [string[]] $Lines) {
  Get-ChildItem -LiteralPath $dir -Filter '_STATUS - *.txt' -ErrorAction SilentlyContinue | Remove-Item -Force
  $name = '_STATUS - {0} - {1:yyyy-MM-dd}.txt' -f $Result, (Get-Date)
  Set-Content -LiteralPath (Join-Path $dir $name) -Value $Lines -Encoding UTF8
}

function Write-LogLine([string] $Text) {
  Add-Content -LiteralPath (Join-Path $dir 'backup-log.txt') -Value ('{0:yyyy-MM-dd HH:mm}  {1}' -f (Get-Date), $Text) -Encoding UTF8
}

try {
  if (-not (Test-Path -LiteralPath $Dest)) { throw "$Dest not found: is the backup drive plugged in?" }
  foreach ($d in $daily, $monthly) { New-Item -ItemType Directory -Path $d -Force | Out-Null }

  if ($Ssh) { $sshExe = $Ssh } else { $sshExe = (Get-Command ssh.exe).Source }
  if (-not $Ssh -and -not (Test-Path -LiteralPath $Key)) { throw "SSH key $Key not found (README, step W2)" }

  $stamp = (Get-Date).ToUniversalTime().ToString("yyyyMMdd'T'HHmmss'Z'")
  $base = Join-Path $daily "$Region-$stamp"

  # 1. Facts about the database first: they size the space check and go in the status file.
  Invoke-VmScript 'meta' "$base.meta.partial"
  $meta = @{}
  foreach ($line in [System.IO.File]::ReadAllLines("$base.meta.partial")) {
    $kv = $line -split "`t", 2
    if ($kv.Count -eq 2) { $meta[$kv[0]] = $kv[1] }
  }
  $dbBytes = 0L
  [void][long]::TryParse([string]$meta['db_size_bytes'], [ref]$dbBytes)
  try {
    $root = [System.IO.Path]::GetPathRoot((Resolve-Path -LiteralPath $Dest).ProviderPath)
    $free = (New-Object System.IO.DriveInfo $root).AvailableFreeSpace
  } catch { $free = $null }  # a network share: no drive to measure, so skip the check
  # A compressed dump is far smaller than the live database; requiring free space of
  # at least the database's size leaves a wide margin (same rule as the VM script).
  if ($null -ne $free -and $dbBytes -gt 0 -and $free -lt $dbBytes) {
    throw ("only {0} free on {1}; the database is {2}" -f (Format-Size $free), $root, (Format-Size $dbBytes))
  }

  # 2. The dump itself.
  Invoke-VmScript 'dump' "$base.dump.partial"

  # 3. Check it before keeping it. A custom-format dump starts with "PGDMP".
  $fs = [System.IO.File]::OpenRead("$base.dump.partial")
  try { $head = New-Object byte[] 5; $n = $fs.Read($head, 0, 5) } finally { $fs.Dispose() }
  if ($n -ne 5 -or [System.Text.Encoding]::ASCII.GetString($head) -ne 'PGDMP') {
    throw "what came back from $Target is not a PostgreSQL dump"
  }
  $pgRestore = Get-Command pg_restore.exe -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty Source
  if (-not $pgRestore) {
    $pgRestore = Get-ChildItem 'C:\Program Files\PostgreSQL\*\bin\pg_restore.exe' -ErrorAction SilentlyContinue |
      Sort-Object { [int]($_.Directory.Parent.Name -replace '\D', '') } -Descending |
      Select-Object -First 1 -ExpandProperty FullName
  }
  if ($pgRestore) {
    $r = Invoke-Program $pgRestore ('--list "{0}"' -f "$base.dump.partial") $null
    if ($r.ExitCode -ne 0) { throw "pg_restore could not read the new dump: $($r.StdErr)" }
    $checked = 'read back in full with pg_restore'
  } else {
    $checked = 'header only. Install the PostgreSQL command line tools on this PC so pg_restore can read each dump back'
  }

  Move-Item -LiteralPath "$base.meta.partial" -Destination "$base.meta"
  Move-Item -LiteralPath "$base.dump.partial" -Destination "$base.dump"
  $hash = (Get-FileHash -LiteralPath "$base.dump" -Algorithm SHA256).Hash.ToLower()
  # sha256sum's format, so `sha256sum -c` works on the file once it's copied to Linux.
  [System.IO.File]::WriteAllText("$base.sha256", "$hash  $Region-$stamp.dump`n")

  # 4. The first good dump of each month is also the monthly archive. A copy, not a
  #    hard link as on the backup machine: exFAT/FAT32 USB drives can't hard-link.
  $month = (Get-Date).ToUniversalTime().ToString('yyyy-MM')
  $mBase = Join-Path $monthly "$Region-$month"
  if (-not (Test-Path -LiteralPath "$mBase.dump")) {
    Copy-Item -LiteralPath "$base.dump" -Destination "$mBase.dump"
    Copy-Item -LiteralPath "$base.meta" -Destination "$mBase.meta"
    [System.IO.File]::WriteAllText("$mBase.sha256", "$hash  $Region-$month.dump`n")
  }

  # 5. Retention, only after a good dump: daily by age, monthly by count (oldest first).
  $cutoff = (Get-Date).AddDays(-$RetentionDays)
  Get-ChildItem -LiteralPath $daily -File -Filter "$Region-*" |
    Where-Object { $_.LastWriteTime -lt $cutoff } | Remove-Item -Force
  $months = @(Get-ChildItem -LiteralPath $monthly -File -Filter "$Region-*.dump" | Sort-Object Name)
  if ($months.Count -gt $RetentionMonths) {
    foreach ($f in ($months | Select-Object -First ($months.Count - $RetentionMonths))) {
      $stem = $f.FullName.Substring(0, $f.FullName.Length - '.dump'.Length)
      Remove-Item -LiteralPath "$stem.dump", "$stem.meta", "$stem.sha256" -Force -ErrorAction SilentlyContinue
    }
  }

  $size = Format-Size (Get-Item -LiteralPath "$base.dump").Length
  $took = [int][math]::Ceiling(((Get-Date) - $started).TotalMinutes)
  $nDaily = @(Get-ChildItem -LiteralPath $daily -File -Filter "$Region-*.dump").Count
  $nMonthly = @(Get-ChildItem -LiteralPath $monthly -File -Filter "$Region-*.dump").Count
  Write-Status 'OK' @(
    "Kamilora $($Region.ToUpper()) database backup: OK",
    '',
    "Backup file : daily\$Region-$stamp.dump",
    "Size        : $size (database: $(Format-Size $dbBytes))",
    "Checked     : $checked",
    "Finished    : $('{0:yyyy-MM-dd HH:mm}' -f (Get-Date)) (took $took min)",
    "App version : $($meta['git_sha']), database revision $($meta['alembic_version'])",
    "Kept now    : $nDaily daily (last $RetentionDays days), $nMonthly monthly (last $RetentionMonths months)",
    '',
    "Nothing to do. If this file's name does not show today's date, last night's",
    'backup did not run: tell the dev team.'
  )
  Write-LogLine "OK      $Region-$stamp.dump  $size  $took min"
  exit 0
}
catch {
  $err = $_.Exception.Message
  if ($base) { Remove-Item -Path "$base.*.partial" -Force -ErrorAction SilentlyContinue }
  try {
    Write-Status 'FAILED' @(
      "Kamilora $($Region.ToUpper()) database backup: FAILED",
      '',
      "When  : $('{0:yyyy-MM-dd HH:mm}' -f (Get-Date))",
      "Error : $err",
      '',
      'Earlier backups in daily\ and monthly\ were not touched.',
      'Tell the dev team and send them this file.'
    )
    Write-LogLine ('FAILED  ' + ($err -replace '\s*\r?\n\s*', ' | '))
  } catch {
    # The folder itself is unreachable (drive unplugged): nothing to write to. The
    # stale date on yesterday's _STATUS file and the task's "Last Run Result" show it.
  }
  Write-Error $err -ErrorAction Continue
  exit 1
}
