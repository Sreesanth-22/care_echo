import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")
load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")

# Consultation audio lives outside the repo: a redeploy, a git clean or a
# container rebuild must not be able to delete patient recordings.
AUDIO_DIR = Path(os.getenv("AUDIO_DIR", "C:/kgh/audio"))
FFMPEG_BIN = os.getenv("FFMPEG_BIN", "ffmpeg")

# Clinician signature images. Demo default sits beside the app; point it at the
# hospital signature share when the real e-signature-service is wired in.
SIGNATURE_DIR = Path(os.getenv("SIGNATURE_DIR", str(Path(__file__).parent / "data" / "signatures")))

# PIN the senior doctor types to sign. Demo value; checked on the server, since
# a dialog the browser can skip is not a control. Replace with a per-clinician
# credential when real identity arrives.
APPROVAL_PIN = os.getenv("APPROVAL_PIN", "1234")
SIGNING_ROLES = {"SENIOR_DOCTOR"}
APP_PORT = int(os.getenv("APP_PORT", "8001"))

HMS_BASE_URL = os.getenv("HMS_BASE_URL")

SONIOX_API_KEY = os.getenv("SONIOX_API_KEY")
GROQ_API_KEY = os.getenv("GROQ_API_KEY")

GROQ_MODEL = os.getenv("GROQ_MODEL")

ASR_REALTIME_PROVIDER = os.getenv("ASR_REALTIME_PROVIDER", "soniox")
ASR_BATCH_PROVIDER = os.getenv("ASR_BATCH_PROVIDER", "soniox")
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "groq")
# Local MedGemma (or any OpenAI-compatible server). Select it with
# LLM_PROVIDER=medgemma. LiteRT-LM's server listens on 9379 by default.
MEDGEMMA_BASE_URL = os.getenv("MEDGEMMA_BASE_URL", "http://localhost:9379/v1")
MEDGEMMA_MODEL = os.getenv("MEDGEMMA_MODEL", "medgemma")
MEDGEMMA_API_KEY = os.getenv("MEDGEMMA_API_KEY", "")
MEDGEMMA_JSON_MODE = os.getenv("MEDGEMMA_JSON_MODE", "false").lower() in ("1", "true", "yes")
MEDGEMMA_TIMEOUT_SEC = float(os.getenv("MEDGEMMA_TIMEOUT_SEC", "300"))
