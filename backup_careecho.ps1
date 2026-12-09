# Back up CareEcho: the database (one .dump file) and the audio folder.
# Run from the project folder, any time (it changes nothing in the app):
#   powershell -ExecutionPolicy Bypass -File .\backup_careecho.ps1
# Options:
#   -Label before_step4     added to the backup file name
#   -SkipAudio              database only
# Safe to schedule nightly (Task Scheduler). The audio copy only adds new
# files, so after the first run it is quick. Copy C:\kgh\db-backups and
# C:\kgh\audio-backup to another drive or cloud storage now and then: a backup
# on the same laptop is lost with the laptop.
param(
    [string]$Label = "",
    [switch]$SkipAudio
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

$url = python -c "from config import DATABASE_URL; print(DATABASE_URL.replace('+psycopg2', ''))"
$dir = "C:\kgh\db-backups"
New-Item -ItemType Directory -Force $dir | Out-Null
$name = "careecho_" + $(if ($Label) { "$Label`_" } else { "" }) + (Get-Date -Format "yyyyMMdd_HHmm") + ".dump"
$file = Join-Path $dir $name

Write-Host "Backing up the database..."
& $pgdump -Fc -f $file $url
if ($LASTEXITCODE -ne 0) { throw "Database backup failed." }
$list = & $pgrestore --list $file
if (-not ($list -match "TABLE DATA public notes") -or -not ($list -match "TABLE DATA public sessions")) {
    throw "Backup at $file does not contain notes and sessions. Do not rely on it."
}
Write-Host ("   Database backup OK: {0} ({1:N0} KB)" -f $file, ((Get-Item $file).Length / 1KB))

if (-not $SkipAudio) {
    $audio = python -c "from config import AUDIO_DIR; print(AUDIO_DIR)"
    $dest = "C:\kgh\audio-backup"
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
