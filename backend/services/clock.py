"""The hospital's clock. Visit dates follow India time, not the server's: the
Docker container runs in UTC, so date.today() there gave consultations before
05:30 IST the previous day's date."""
import os
from datetime import date, datetime
from zoneinfo import ZoneInfo

# On Windows, zoneinfo needs the `tzdata` package (in requirements.txt).
HOSPITAL_TZ = ZoneInfo(os.getenv("APP_TIMEZONE", "Asia/Kolkata"))


def now() -> datetime:
    return datetime.now(HOSPITAL_TZ)


def today() -> date:
    return now().date()
