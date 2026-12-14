# Back up CareEcho: the database (one .dump file) and the audio folder.
# Run from the project folder, any time (it changes nothing in the app):
#   powershell -ExecutionPolicy Bypass -File .\backup_careecho.ps1
# Options:
#   -Label before_step4     added to the backup file name
#   -SkipAudio              database only
#   -BackupDir D:\kgh       where to write (default: BACKUP_DIR in backend\.env,
#                           or C:\kgh when it is not set)
# Writes:
#   <BACKUP_DIR>\db-backups\careecho_<label>_<date>.dump        the database
#   <BACKUP_DIR>\db-backups\careecho_<label>_<date>.dump.json   rows per table, source AUDIO_DIR
#   <BACKUP_DIR>\audio-backup\yyyy\mm\dd\...                    copy of AUDIO_DIR
# Safe to schedule nightly (Task Scheduler). The audio copy only adds new
# files, so after the first run it is quick. Copy the BACKUP_DIR folder to
# another drive or cloud storage now and then: a backup on the same laptop is
# lost with the laptop. restore_careecho.ps1 restores it, on this machine or
# another one.
param(
    [string]$Label = "",
    [switch]$SkipAudio,
    [string]$BackupDir = ""
)
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "backend")
& (Join-Path $PSScriptRoot ".venv\Scripts\Activate.ps1")

$pgdump = (Get-Command pg_dump -ErrorAction SilentlyContinue).Source
if (-not $pgdump) {
    $pgdump = Get-ChildItem "C:\Program Files\PostgreSQL\*\bin\pg_dump.exe" -ErrorAction SilentlyContinue |
        Sort-Object FullName -Descending | Select-Object -First 1 -ExpandProperty FullName
}
if (-not $pgdump) { throw "pg_dump not found. Install PostgreSQL client tools or add its bin folder to PATH." }
$pgrestore = Join-Path (Split-Path $pgdump) "pg_restore.exe"
if (-not (Test-Path $pgrestore)) { $pgrestore = Join-Path (Split-Path $pgdump) "pg_restore" }

$info = python scripts_backup_tools.py info | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or -not $info) { throw "Could not read settings from backend\.env." }
$root = if ($BackupDir) { $BackupDir } else { $info.backup_dir }
$dir = Join-Path $root "db-backups"
New-Item -ItemType Directory -Force $dir | Out-Null
$name = "careecho_" + $(if ($Label) { "$Label`_" } else { "" }) + (Get-Date -Format "yyyyMMdd_HHmm") + ".dump"
$file = Join-Path $dir $name

Write-Host "Backing up the database $($info.db_name)..."
& $pgdump -Fc -f $file $info.pg_url
if ($LASTEXITCODE -ne 0) { throw "Database backup failed." }
$list = & $pgrestore --list $file
if (-not ($list -match "TABLE DATA public notes") -or -not ($list -match "TABLE DATA public sessions")) {
    throw "Backup at $file does not contain notes and sessions. Do not rely on it."
}
$manifest = python scripts_backup_tools.py manifest $file
if ($LASTEXITCODE -ne 0) { throw "Could not write the row counts beside the backup." }
Write-Host ("   Database backup OK: {0} ({1:N0} KB)" -f $file, ((Get-Item $file).Length / 1KB))
Write-Host "   Row counts: $manifest"

if (-not $SkipAudio) {
    $audio = $info.audio_dir
    $dest = Join-Path $root "audio-backup"
    if (Test-Path $audio) {
        Write-Host "Copying audio from $audio to $dest (new files only)..."
        # /E all subfolders, /XO skip files already copied, never /MIR (that deletes).
        robocopy $audio $dest /E /XO /R:2 /W:2 /NP /NFL /NDL | Out-Host
        # robocopy: 0-7 mean success, 8 or more mean some files failed.
        if ($LASTEXITCODE -ge 8) { throw "Audio copy had errors (robocopy code $LASTEXITCODE)." }
        Write-Host "   Audio backup OK: $dest"
    } else {
        Write-Host "   No audio folder at $audio yet; skipped."
    }
}
Write-Host "Backup done: $file"
# Return the dump path for scripts that call this one.
$global:CareEchoBackupFile = $file
$global:LASTEXITCODE = 0
