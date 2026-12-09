"""Resolves a clinician's e-signature for the note being approved.

Demo stand-in for the hospital's e-signature-service: same shape of answer, a
local folder instead of the `clinicians` table and the signature file share.
Swapping to the real thing means replacing `resolve()` with an HTTP call —
callers, the PDF and the stored record all stay as they are.

Two rules carried over from that service, because they are the ones that matter:

  * A lookup failure never blocks signing. No clinician, no signature file, or
    the store being unreadable all fall through to signing without a picture.
    What makes the signature meaningful is the record — who, when, what — not
    the image.
  * An ambiguous name is never guessed. Two clinicians matching would put one
    doctor's signature on another doctor's document, so it resolves to nothing
    and says why.
"""

import json
import logging
from pathlib import Path

from config import SIGNATURE_DIR

logger = logging.getLogger(__name__)

REGISTRY = Path(__file__).parent.parent / "data" / "clinicians.json"
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg"}

# Why there is no image, in the same vocabulary the real service uses. Stored on
# the note so a document without a signature can always be explained.
APPLIED = "applied"
NO_CLINICIAN = "no_clinician"
NO_SIGNATURE = "no_signature"
AMBIGUOUS = "ambiguous"
UNREACHABLE = "image_unreachable"

_registry = None
_registry_stamp = None


def _load_registry() -> list:
    """Cached, but keyed on the file's mtime: adding a clinician is a JSON edit,
    and uvicorn's reloader only watches .py, so a plain once-per-process cache
    keeps answering `not in the registry` until someone restarts the server.
    """
    global _registry, _registry_stamp

    try:
        stamp = REGISTRY.stat().st_mtime
    except OSError as e:
        logger.error("Clinician registry unreadable (%s): %s", REGISTRY, e)
        return _registry or []

    if _registry is None or stamp != _registry_stamp:
        try:
            _registry = json.loads(REGISTRY.read_text(encoding="utf-8"))
            _registry_stamp = stamp
        except Exception as e:
            logger.error("Clinician registry unreadable (%s): %s", REGISTRY, e)
            _registry = _registry or []

    return _registry


def _norm(name: str) -> str:
    return " ".join((name or "").split()).casefold()


def _matches(name: str) -> list:
    """Exact match on the registry name or one of its listed aliases, case- and
    whitespace-insensitive. Never fuzzy: an alias is written into the registry
    on purpose (e.g. the "Dr. Sumathi" login used for UAT)."""
    wanted = _norm(name)
    if not wanted:
        return []
    return [c for c in _load_registry()
            if wanted in {_norm(n) for n in [c.get("name"), *(c.get("aliases") or [])]}]


def resolve(name: str) -> dict:
    """The signature block for `name`: who they are, and the image if there is one.

    Always returns a usable dict — `image_path` is None whenever there is no
    picture to draw, and `image_status` says which of the reasons applied.
    """
    found = _matches(name)

    if not found:
        logger.info("[e-sign] %r not in the clinician registry", name)
        return {"name": name, "designation": None, "image_path": None,
                "image_status": NO_CLINICIAN}

    if len(found) > 1:
        # Loud on purpose: this is the failure that could sign the wrong name.
        logger.warning("[e-sign] %r matches %d clinicians — refusing to guess: %s",
                       name, len(found), [c.get("clinician_id") for c in found])
        return {"name": name, "designation": None, "image_path": None,
                "image_status": AMBIGUOUS}

    clinician = found[0]
    record = {
        "name": clinician.get("display_name") or clinician.get("name") or name,
        "clinician_id": clinician.get("clinician_id"),
        "designation": clinician.get("designation"),
        "image_path": None,
        "image_status": NO_SIGNATURE,
    }

    filename = (clinician.get("signature_file") or "").strip()
    if not filename:
        return record

    path = SIGNATURE_DIR / filename
    if path.suffix.lower() not in IMAGE_SUFFIXES:
        logger.warning("[e-sign] %s is not an image reportlab can draw", path.name)
        record["image_status"] = UNREACHABLE
    elif not path.is_file():
        # Recorded but missing is different from never recorded — name the path.
        logger.warning("[e-sign] signature file missing: %s", path)
        record["image_status"] = UNREACHABLE
    else:
        record["image_path"] = str(path)
        record["image_status"] = APPLIED

    return record
