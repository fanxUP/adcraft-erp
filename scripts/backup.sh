#!/bin/bash
# AdCraft ERP Backup Script
# Usage: ./scripts/backup.sh
# Creates separate SQL and verified attachment archives.

set -euo pipefail
# Backups are private to the application account and its service group. The
# group bit is needed when the scheduled backup runs as root while the API
# lists/downloads the resulting archive as adcraft.
umask 007

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="${PROJECT_DIR:-$(cd "$SCRIPT_DIR/.." && pwd)}"

# Configuration
BACKUP_DIR="${PROJECT_DIR}/backups"
TIMESTAMP=$(date +%Y%m%d_%H%M%S)
BACKUP_NAME="backup_${TIMESTAMP}"
BACKUP_FILE="${BACKUP_DIR}/${BACKUP_NAME}.tar.gz"
UPLOAD_BACKUP="$BACKUP_DIR/uploads_${TIMESTAMP}.tar.gz"
LOCK_DIR="${BACKUP_DIR}/.${BACKUP_NAME}.lock"
BACKUP_SQL="$LOCK_DIR/${BACKUP_NAME}.sql"
STAGED_BACKUP="$LOCK_DIR/${BACKUP_FILE##*/}"
STAGED_UPLOAD_BACKUP="$LOCK_DIR/${UPLOAD_BACKUP##*/}"
RETENTION_DAYS=14

mkdir -p "$BACKUP_DIR"
chmod 2770 "$BACKUP_DIR"
if ! mkdir "$LOCK_DIR"; then
  echo "已有备份正在执行，请稍后重试。" >&2
  exit 1
fi
cleanup() {
  rm -f -- "$BACKUP_SQL" "$STAGED_BACKUP" "$STAGED_UPLOAD_BACKUP" \
    "${STAGED_BACKUP}.sha256" "${STAGED_UPLOAD_BACKUP}.sha256"
  rmdir -- "$LOCK_DIR"
}
trap cleanup EXIT
if [ -e "$BACKUP_FILE" ] || [ -e "$UPLOAD_BACKUP" ] || \
   [ -e "${BACKUP_FILE}.sha256" ] || [ -e "${UPLOAD_BACKUP}.sha256" ]; then
  echo "同一时间的备份已存在，请稍后重试，原备份保留。" >&2
  exit 1
fi

# The native service works from backend/. The container scheduler mounts the
# upload store at /uploads. The API passes its absolute runtime path explicitly.
UPLOAD_ROOT=$(PROJECT_DIR="$PROJECT_DIR" python3 - "$SCRIPT_DIR" <<'PY'
import os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from postgres_cli import _read_deployment_env
project = Path(os.environ["PROJECT_DIR"])
workdir = project / "backend" if (project / "backend/app").is_dir() else project
env = _read_deployment_env(project)
configured = os.environ.get("LOCAL_UPLOAD_DIR") or env.get("LOCAL_UPLOAD_DIR") or "uploads"
root = Path(os.path.abspath(workdir / configured))
if not root.is_dir() or root.is_symlink():
    sys.exit(f"附件目录不存在或为符号链接：{root}")
print(root)
PY
)

echo "[$(date '+%Y-%m-%d %H:%M:%S')] Starting backup..."
echo "  -> Dumping PostgreSQL database"
PROJECT_DIR="$PROJECT_DIR" python3 "$SCRIPT_DIR/postgres_cli.py" dump --file "$BACKUP_SQL"
echo "  -> Database dump size: $(du -h "$BACKUP_SQL" | cut -f1)"

tar -czf "$STAGED_BACKUP" -C "$LOCK_DIR" "${BACKUP_NAME}.sql"
chmod 660 "$STAGED_BACKUP"
rm -f "$BACKUP_SQL"

echo "  -> Archiving attachments from $UPLOAD_ROOT"
python3 "$SCRIPT_DIR/uploads_backup.py" create "$STAGED_UPLOAD_BACKUP" --root "$UPLOAD_ROOT"
python3 - "$STAGED_BACKUP" "$STAGED_UPLOAD_BACKUP" <<'PY'
import hashlib, sys
from pathlib import Path
for name in sys.argv[1:]:
    path = Path(name)
    with path.open('rb') as source:
        checksum = hashlib.file_digest(source, 'sha256').hexdigest()
    path.with_name(path.name + '.sha256').write_text(f'{checksum}  {path.name}\n')
PY

# Publish the SQL archive last because it is the entry shown in the backup UI.
mv "$STAGED_UPLOAD_BACKUP" "${STAGED_UPLOAD_BACKUP}.sha256" "${STAGED_BACKUP}.sha256" "$BACKUP_DIR/"
mv "$STAGED_BACKUP" "$BACKUP_FILE"

# Clean up old backups (keep RETENTION_DAYS).
echo "  -> Cleaning backups older than ${RETENTION_DAYS} days..."
find "$BACKUP_DIR" -name "backup_*.tar.gz" -type f -mtime "+${RETENTION_DAYS}" -delete 2>/dev/null || true
find "$BACKUP_DIR" -name "uploads_*.tar.gz" -type f -mtime "+${RETENTION_DAYS}" -delete
find "$BACKUP_DIR" -name "*.sha256" -type f -mtime "+${RETENTION_DAYS}" -delete

# Count remaining backups
BACKUP_COUNT=$(find "$BACKUP_DIR" -name "backup_*.tar.gz" -type f | wc -l | tr -d ' ')
BACKUP_SIZE=$(du -sh "$BACKUP_FILE" | cut -f1)

echo "[$(date '+%Y-%m-%d %H:%M:%S')] Backup complete: ${BACKUP_FILE} (${BACKUP_SIZE})"
echo "[$(date '+%Y-%m-%d %H:%M:%S')] Total backups on disk: ${BACKUP_COUNT}"

SYNC_REMOTE=$(PROJECT_DIR="$PROJECT_DIR" python3 - "$SCRIPT_DIR" <<'PY'
import os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from postgres_cli import _read_deployment_env
env = _read_deployment_env(Path(os.environ["PROJECT_DIR"]))
print(os.environ.get("RCLONE_REMOTE") or env.get("RCLONE_REMOTE", ""))
PY
)
BACKUP_DIR="$BACKUP_DIR" RCLONE_REMOTE="$SYNC_REMOTE" bash "$SCRIPT_DIR/backup_sync.sh"

exit 0
