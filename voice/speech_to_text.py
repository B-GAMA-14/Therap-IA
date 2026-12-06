"""
speech_to_text.py — Neuro-Therap
Convierte audio a texto usando OpenAI Whisper (whisper-1).
Recibe bytes de audio (WAV/MP3/WebM) y devuelve el texto transcrito.
"""

import os
import logging
import tempfile
from openai import OpenAI

logger = logging.getLogger(__name__)

# ── Credenciales ──────────────────────────────────────────────────────────────
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")

# ── Cliente (singleton) ───────────────────────────────────────────────────────
_client: OpenAI | None = None

def _get_client() -> OpenAI:
    global _client
    if _client is None:
        if not OPENAI_API_KEY:
            raise RuntimeError(
                "Falta OPENAI_API_KEY en el entorno. "
                "Agrégala al .env: OPENAI_API_KEY=tu_clave"
            )
        _client = OpenAI(api_key=OPENAI_API_KEY)
    return _client


def transcribe(audio_bytes: bytes, filename: str = "audio.webm", language: str = "es") -> str:
    """
    Transcribe `audio_bytes` a texto usando Whisper.
    Soporta formatos: webm, mp3, wav, ogg, m4a, mp4.
    Devuelve el texto transcrito o lanza excepción si la API falla.
    """
    if not audio_bytes:
        raise ValueError("Los bytes de audio están vacíos.")

    client = _get_client()

    # Whisper necesita un archivo con extensión correcta
    suffix = "." + filename.split(".")[-1] if "." in filename else ".webm"

    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(audio_bytes)
        tmp_path = tmp.name

    try:
        with open(tmp_path, "rb") as f:
            result = client.audio.transcriptions.create(
                model="whisper-1",
                file=f,
                language=language,
                response_format="text",
            )
        text = result.strip() if isinstance(result, str) else result.text.strip()
        logger.info("[STT] Transcripción: %d chars", len(text))
        return text
    finally:
        try:
            os.unlink(tmp_path)
        except Exception:
            pass