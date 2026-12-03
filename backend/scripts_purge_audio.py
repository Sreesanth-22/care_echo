"""Delete archived audio past the retention window.

Run from Task Scheduler or cron -- deliberately not inside the API process,
where a silent failure would look like nothing happening. Exits non-zero on
error so a scheduler can alert.

    python scripts_purge_audio.py            # uses AUDIO_RETENTION_DAYS
    python scripts_purge_audio.py --days 7
    python scripts_purge_audio.py --dry-run
"""
import argparse
import logging
import sys
from pathlib import Path

from config import AUDIO_DIR, AUDIO_RETENTION_DAYS
from database import SessionLocal
from services import audio_archive

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("purge-audio")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=AUDIO_RETENTION_DAYS)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    log.info("archive=%s retention=%d days", AUDIO_DIR, args.days)
    if args.dry_run:
        from datetime import date, timedelta
        cutoff = date.today() - timedelta(days=args.days)
        for day in sorted(AUDIO_DIR.glob("[0-9][0-9][0-9][0-9]/[0-9][0-9]/[0-9][0-9]")):
            y, m, d = day.parts[-3:]
            if date(int(y), int(m), int(d)) < cutoff:
                log.info("would remove %s", day)
        return 0

    removed = audio_archive.purge_expired(args.days)
    for day in removed:
        log.info("removed %s", day)

    # A row pointing at a deleted file should 404 honestly, not error.
    if removed:
        db = SessionLocal()
        try:
            from models.session import Session
            stale = [s for s in db.query(Session).filter(Session.audio_path.isnot(None))
                     if not Path(s.audio_path).is_file()]
            for s in stale:
                s.audio_path = None
            db.commit()
            log.info("cleared audio_path on %d sessions", len(stale))
        finally:
            db.close()

    log.info("done: %d day folder(s) removed", len(removed))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        log.exception("purge failed")
        sys.exit(1)
