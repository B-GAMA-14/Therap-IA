"""
text_to_speech.py — Neuro-Therap
Convierte texto a audio usando ElevenLabs eleven_multilingual_v2.
Devuelve bytes MP3 que se sirven directamente al frontend.
"""

import os
import logging
from elevenlabs import ElevenLabs

logger = logging.getLogger(__name__)

# ── Credenciales ──────────────────────────────────────────────────────────────
ELEVENLABS_API_KEY = os.getenv("ELEVENLABS_API_KEY", "")

# ── Voz de Therap-IA (cálida, femenina, multilingual) ────────────────────────
# JBFqnCBsd6RMkjVDRZzb = "Rachel" — puedes cambiarla por cualquier voice_id
VOICE_ID   = os.getenv("ELEVENLABS_VOICE_ID", "kcQkGnn0HAT2JRDQ4Ljp")
MODEL_ID   = "eleven_multilingual_v2"
OUTPUT_FMT = "mp3_44100_128"

# ── Cliente (singleton) ───────────────────────────────────────────────────────
_client: ElevenLabs | None = None

def _get_client() -> ElevenLabs:
    global _client
    if _client is None:
        if not ELEVENLABS_API_KEY:
            raise RuntimeError(
                "Falta ELEVENLABS_API_KEY en el entorno. "
                "Agrégala al .env: ELEVENLABS_API_KEY=tu_clave"
            )
        _client = ElevenLabs(api_key=ELEVENLABS_API_KEY)
    return _client


def synthesize(text: str) -> bytes:
    """
    Convierte `text` a audio MP3 y devuelve los bytes crudos.
    Lanza excepción si la API falla.
    """
    if not text or not text.strip():
        raise ValueError("El texto para síntesis está vacío.")

    client = _get_client()

    # La SDK devuelve un generador de chunks
    audio_stream = client.text_to_speech.convert(
        voice_id=VOICE_ID,
        text=text.strip(),
        model_id=MODEL_ID,
        output_format=OUTPUT_FMT,
    )

    # Unir todos los chunks en un solo bytes object
    audio_bytes = b"".join(audio_stream)
    logger.info("[TTS] Sintetizados %d bytes para %d chars", len(audio_bytes), len(text))
    return audio_bytes
