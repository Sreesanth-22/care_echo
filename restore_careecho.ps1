# Restore CareEcho from a backup made by backup_careecho.ps1: the database
# (.dump) and the audio files. Works on the same machine or on another one.
# Run from the project folder, with the backend STOPPED:
#   powershell -ExecutionPolicy Bypass -File .\restore_careecho.ps1
# Options:
#   -File <path>.dump       which backup (default: the newest in <BACKUP_DIR>\db-backups)
#   -BackupDir E:\kgh       where the backup folder is (default: BACKUP_DIR in
#                           backend\.env, or C:\kgh when it is not set)
#   -SkipAudio              database only
#   -Yes                    do not ask for confirmation
#
# What it does, in order:
#   1. Copies <BACKUP_DIR>\audio-backup into AUDIO_DIR (from backend\.env).
#      Only adds missing files: nothing in AUDIO_DIR is overwritten or deleted.
#   2. Restores the .dump into a NEW database <db>_restore_tmp and checks that
#      every table has the same number of rows as when the backup was made.
#   3. Points the recordings' audio paths at this machine's AUDIO_DIR.
#   4. Renames the current database to <db>_before_restore_<date> and the
#      restored one to <db>. The previous database is kept, never dropped.
#   5. Runs alembic upgrade head, in case the backup is older than this code.
# If anything fails before step 4, the current database was not touched.
param(
    [string]$File = "",
    [string]$BackupDir = "",
    [switch]$SkipAudio,
    [switch]$Yes
)
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "backend")
& (Join-Path $PSScriptRoot ".venv\Scripts\Activate.ps1")

$pgdump = (Get-Command pg_dump -ErrorAction SilentlyContinue).Source
if (-not $pgdump) {
    $pgdump = Get-ChildItem "C:\Program Files\PostgreSQL\*\bin\pg_dump.exe" -ErrorAction SilentlyContinue |
        Sort-Object FullName -Descending | Select-Object -First 1 -ExpandProperty FullName
}
if (-not $pgdump) { throw "PostgreSQL client tools not found. Install them or add their bin folder to PATH." }
$pgrestore = Join-Path (Split-Path $pgdump) "pg_restore.exe"
if (-not (Test-Path $pgrestore)) { $pgrestore = Join-Path (Split-Path $pgdump) "pg_restore" }

Write-Host "1/7 Reading settings from backend\.env..."
$info = python scripts_backup_tools.py info | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or -not $info) { throw "Could not read settings from backend\.env. Nothing was changed." }
$root = if ($BackupDir) { $BackupDir } else { $info.backup_dir }
if (-not $File) {
    $File = Get-ChildItem (Join-Path $root "db-backups") -Filter "careecho_*.dump" -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending | Select-Object -First 1 -ExpandProperty FullName
    if (-not $File) { throw "No careecho_*.dump in $root\db-backups. Pass -File or -BackupDir. Nothing was changed." }
}
if (-not (Test-Path $File)) { throw "Backup file $File not found. Nothing was changed." }
$File = (Resolve-Path $File).Path
$manifest = "$File.json"
$audioSrc = Join-Path $root "audio-backup"

Write-Host "2/7 Checking the backup file..."
$list = & $pgrestore --list $File
if ($LASTEXITCODE -ne 0) { throw "$File is not a readable backup (pg_restore --list failed). A newer PostgreSQL may have made it: install the same or newer client tools. Nothing was changed." }
if (-not ($list -match "TABLE DATA public notes") -or -not ($list -match "TABLE DATA public sessions")) {
    throw "$File does not contain notes and sessions. Nothing was changed."
}

# The backend holds connections open and would write to the old database.
$listening = Get-NetTCPConnection -LocalPort $info.app_port -State Listen -ErrorAction SilentlyContinue
if ($listening) { throw "Something is listening on port $($info.app_port): stop the backend first. Nothing was changed." }
python scripts_backup_tools.py busy
if ($LASTEXITCODE -ne 0) { throw "Close the connections above first. Nothing was changed." }

Write-Host ""
Write-Host "   Backup:        $File"
if (Test-Path $manifest) {
    $m = Get-Content $manifest -Raw | ConvertFrom-Json
    Write-Host "   Made:          $($m.created_at) on $($m.machine)"
    Write-Host "   Notes:         $($m.rows.notes)    Sessions: $($m.rows.sessions)"
} else {
    Write-Host "   (no .json beside it: row counts can't be checked after the restore)"
}
Write-Host "   Restore into:  database $($info.db_name) on $($info.db_host)"
if ($SkipAudio) {
    Write-Host "   Audio:         skipped"
} else {
    Write-Host "   Audio:         $audioSrc  ->  $($info.audio_dir)"
}
Write-Host "   The current database is kept as $($info.db_name)_before_restore_<date>."
Write-Host ""
if (-not $Yes) {
    $answer = Read-Host "Type RESTORE to continue"
    if ($answer -cne "RESTORE") { Write-Host "Cancelled. Nothing was changed."; exit 1 }
}

if ($SkipAudio) {
    Write-Host "3/7 Audio skipped."
} elseif (Test-Path $audioSrc) {
    Write-Host "3/7 Copying audio into $($info.audio_dir) (missing files only)..."
    New-Item -ItemType Directory -Force $info.audio_dir | Out-Null
    # /E all subfolders; /XC /XN /XO never overwrite a file already there; no /MIR (that deletes).
    robocopy $audioSrc $info.audio_dir /E /XC /XN /XO /R:2 /W:2 /NP /NFL /NDL | Out-Host
    if ($LASTEXITCODE -ge 8) { throw "Audio copy had errors (robocopy code $LASTEXITCODE). The database was not changed." }
} else {
    Write-Host "3/7 No audio backup at $audioSrc; skipped. Recordings won't play until their files are in $($info.audio_dir)."
}

Write-Host "4/7 Restoring into a new database ($($info.db_name)_restore_tmp)..."
$tmp = python scripts_backup_tools.py prepare-temp | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or -not $tmp) { throw "Could not create $($info.db_name)_restore_tmp (does the database user have CREATEDB?). Nothing was changed." }
# --no-owner/--no-privileges: the other machine may use a different database user.
# --single-transaction: all of it or none of it.
& $pgrestore --no-owner --no-privileges --single-transaction -d $tmp.pg_url $File
if ($LASTEXITCODE -ne 0) {
    python scripts_backup_tools.py drop-temp | Out-Host
    throw "pg_restore failed. The current database was not changed."
}

Write-Host "5/7 Checking row counts and relinking audio..."
if (Test-Path $manifest) {
    python scripts_backup_tools.py --db $tmp.name verify $manifest
    if ($LASTEXITCODE -ne 0) {
        python scripts_backup_tools.py drop-temp | Out-Host
        throw "Restored rows do not match the backup. The current database was not changed."
    }
}
python scripts_backup_tools.py --db $tmp.name relink-audio
if ($LASTEXITCODE -ne 0) {
    python scripts_backup_tools.py drop-temp | Out-Host
    throw "Could not update the audio paths. The current database was not changed."
}

Write-Host "6/7 Switching to the restored database..."
python scripts_backup_tools.py swap
if ($LASTEXITCODE -ne 0) { throw "Switch failed. The current database was not changed; $($tmp.name) holds the restored copy." }

Write-Host "7/7 Bringing the schema up to this code's version..."
alembic upgrade head
if ($LASTEXITCODE -ne 0) {
    Write-Host "   alembic upgrade failed. If the backup came from a newer CareEcho, update this code first, then run: alembic upgrade head" -ForegroundColor Yellow
}
alembic current

Write-Host ""
Write-Host "Restore done from $File. Start the backend and open a few notes and recordings to check."
Write-Host "The previous database (if there was one) is kept as $($info.db_name)_before_restore_<date>."
Write-Host "When you are happy with the restore, you can drop it in pgAdmin or psql to free the space."
$global:LASTEXITCODE = 0
