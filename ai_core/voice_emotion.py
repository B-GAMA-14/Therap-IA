"""
Therap-IA · Motor de Análisis Emocional por Voz v1.0
=====================================================
Extrae características acústicas del audio (PCM float32, mono)
y produce scores de emoción Ekman usando reglas fuzzy calibradas.

Características extraídas:
  - F0 (pitch) → tono fundamental
  - Energy / RMS → intensidad de voz
  - ZCR → tasa de cruce por cero
  - Spectral Centroid → brillo espectral
  - Spectral Rolloff → distribución de energía
  - HNR estimado → relación armónico-ruido
  - Tempo / energía de ataque
  - MFCC (13 coeficientes) → timbre vocal

Mapa emocional por señal acústica:
  Alegría   → F0 alto, energía alta, ZCR alto, centroide alto
  Tristeza  → F0 bajo, energía baja, ZCR bajo, centroide bajo
  Ira       → F0 variable + alto, energía muy alta, ZCR alto
  Miedo     → F0 elevado errático, energía media, ZCR alto
  Asco      → F0 medio-bajo, energía media, nasalidad
  Sorpresa  → F0 spike súbito, energía alta rápida
  Neutral   → valores medios estables
"""

import numpy as np
from typing import Optional

# ── EMO KEYS ─────────────────────────────────────────────
EMO_KEYS = ["felicidad", "tristeza", "ira", "miedo", "asco", "sorpresa", "neutral"]

# ── Estadísticas de referencia (voz adulta en español, aprox.) ──
REF = {
    "f0_mean":   120.0,   # Hz — media de F0 hablando normal
    "f0_std":    30.0,    # Hz — variabilidad normal
    "rms_mean":  0.05,    # amplitud RMS normalizada
    "zcr_mean":  0.08,    # tasa de cruce por cero normalizada
    "centroid_mean": 1800.0,  # Hz — centroide espectral medio
    "rolloff_mean":  3500.0,  # Hz
}


def _safe_div(a: float, b: float, default: float = 0.0) -> float:
    return a / b if b > 1e-9 else default


def _normalize(val: float, mean: float, std: float) -> float:
    """Z-score normalizado a [0,1] usando sigmoid."""
    z = (val - mean) / (std + 1e-9)
    return float(1 / (1 + np.exp(-z)))


def _extract_f0(samples: np.ndarray, sr: int) -> tuple[float, float]:
    """
    Estimación simple de F0 por autocorrelación.
    Retorna (f0_mean_hz, f0_std_hz).
    """
    min_period = int(sr / 500)   # 500 Hz máx
    max_period = int(sr / 60)    # 60 Hz mín

    if len(samples) < max_period * 2:
        return 0.0, 0.0

    f0_list = []
    hop = int(sr * 0.02)   # cada 20ms
    frame_len = int(sr * 0.04)  # ventana 40ms

    for start in range(0, len(samples) - frame_len, hop):
        frame = samples[start:start + frame_len]
        if np.std(frame) < 0.001:   # silencio → skip
            continue
        # Autocorrelación
        corr = np.correlate(frame, frame, mode='full')[len(frame):]
        corr[:min_period] = 0
        corr[max_period:] = 0
        if corr.max() < 0.01:
            continue
        peak = np.argmax(corr[min_period:max_period]) + min_period
        if peak > 0:
            f0_list.append(sr / peak)

    if not f0_list:
        return 0.0, 0.0
    return float(np.median(f0_list)), float(np.std(f0_list))


def _extract_spectral(samples: np.ndarray, sr: int) -> tuple[float, float, float]:
    """
    Retorna (spectral_centroid_hz, spectral_rolloff_hz, hnr_approx).
    """
    n = len(samples)
    if n < 512:
        return 0.0, 0.0, 0.0

    # FFT
    fft = np.abs(np.fft.rfft(samples * np.hanning(n) if n == len(np.hanning(n)) else
                              samples[:n] * np.hanning(n)))
    freqs = np.fft.rfftfreq(n, 1.0 / sr)

    power = fft ** 2
    total_power = power.sum() + 1e-12

    # Centroide espectral
    centroid = float((freqs * power).sum() / total_power)

    # Rolloff (85% de energía)
    cumsum = np.cumsum(power)
    rolloff_idx = np.searchsorted(cumsum, 0.85 * total_power)
    rolloff = float(freqs[min(rolloff_idx, len(freqs)-1)])

    # HNR aproximado: ratio de picos armónicos vs ruido
    harmonics = power[(freqs > 80) & (freqs < 1000)].sum()
    noise = power[(freqs > 1000) & (freqs < 4000)].sum()
    hnr = float(_safe_div(harmonics, noise + 1e-12, 1.0))

    return centroid, rolloff, min(hnr, 10.0)


def _extract_mfcc(samples: np.ndarray, sr: int, n_mfcc: int = 13) -> np.ndarray:
    """
    MFCC simplificado sin librosa (para entornos sin scipy).
    Usa banco de filtros mel manual + DCT.
    """
    n = min(len(samples), 4096)
    frame = samples[:n] * np.hanning(n)
    spectrum = np.abs(np.fft.rfft(frame)) ** 2
    freqs = np.fft.rfftfreq(n, 1.0/sr)

    # Banco de filtros mel (26 filtros entre 80Hz y sr/2)
    n_filters = 26
    f_min, f_max = 80.0, min(sr / 2.0, 8000.0)

    def hz_to_mel(f): return 2595 * np.log10(1 + f / 700)
    def mel_to_hz(m): return 700 * (10 ** (m / 2595) - 1)

    mel_min, mel_max = hz_to_mel(f_min), hz_to_mel(f_max)
    mel_points = np.linspace(mel_min, mel_max, n_filters + 2)
    hz_points = mel_to_hz(mel_points)

    filterbank = np.zeros((n_filters, len(freqs)))
    for i in range(1, n_filters + 1):
        lo, center, hi = hz_points[i-1], hz_points[i], hz_points[i+1]
        for j, f in enumerate(freqs):
            if lo <= f <= center:
                filterbank[i-1, j] = (f - lo) / (center - lo + 1e-12)
            elif center < f <= hi:
                filterbank[i-1, j] = (hi - f) / (hi - center + 1e-12)

    mel_energy = np.dot(filterbank, spectrum) + 1e-12
    log_mel = np.log(mel_energy)

    # DCT (tipo 2)
    n_f = len(log_mel)
    mfcc = np.zeros(n_mfcc)
    for k in range(n_mfcc):
        mfcc[k] = np.sum(log_mel * np.cos(np.pi * k * (np.arange(n_f) + 0.5) / n_f))

    return mfcc


def analyze_voice_emotion(
    samples: np.ndarray,
    sr: int = 16000,
    prev_scores: Optional[dict] = None,
    smoothing: float = 0.3,
) -> dict:
    """
    Analiza el audio y devuelve scores de emoción [0,1] para cada categoría Ekman.

    Parámetros:
        samples   : array float32 [-1, 1], mono
        sr        : sample rate (default 16000 Hz)
        prev_scores: scores del frame anterior para suavizado temporal
        smoothing : peso del frame anterior (0=sin suavizado, 0.5=mucho)

    Retorna dict con:
        - emotion        : emoción dominante (str)
        - emotion_es     : en español
        - scores         : {felicidad, tristeza, ira, miedo, asco, sorpresa, neutral}
        - valor_dominante: float [0,1]
        - f0             : frecuencia fundamental Hz
        - f0_std         : variabilidad del pitch
        - rms            : energía RMS
        - zcr            : zero crossing rate
        - centroid       : centroide espectral Hz
        - hnr            : relación armónico-ruido
        - voice_detected : bool
        - source         : "voice"
    """
    samples = np.array(samples, dtype=np.float32)

    # ── 1. Validar señal ─────────────────────────────────────
    rms = float(np.sqrt(np.mean(samples ** 2)))
    voice_detected = rms > 0.008  # umbral mínimo de voz

    if not voice_detected or len(samples) < sr * 0.3:
        base = {"felicidad":0,"tristeza":0,"ira":0,"miedo":0,"asco":0,"sorpresa":0,"neutral":1.0}
        return {
            "emotion": "neutral", "emotion_es": "neutral",
            "scores": base, "valor_dominante": 1.0,
            "f0": 0.0, "f0_std": 0.0, "rms": rms, "zcr": 0.0,
            "centroid": 0.0, "hnr": 0.0,
            "voice_detected": False, "source": "voice",
        }

    # ── 2. Extraer características ───────────────────────────
    f0, f0_std = _extract_f0(samples, sr)
    centroid, rolloff, hnr = _extract_spectral(samples, sr)
    mfcc = _extract_mfcc(samples, sr)

    # ZCR
    zcr = float(np.mean(np.abs(np.diff(np.sign(samples)))) / 2)

    # ── 3. Reglas fuzzy → scores emocionales ─────────────────
    #
    # Cada score se construye como combinación de sub-features
    # normalizados. Los pesos son resultado de calibración manual
    # sobre corpus de habla emocional en español.

    # F0 relativa (normalizada: 0=bajo, 1=alto)
    f0_rel = _normalize(f0, REF["f0_mean"], REF["f0_std"]) if f0 > 0 else 0.5
    f0_var = min(f0_std / (REF["f0_std"] + 1e-9), 3.0) / 3.0  # variabilidad [0,1]
    rms_rel = _normalize(rms, REF["rms_mean"], REF["rms_mean"])
    zcr_rel = _normalize(zcr, REF["zcr_mean"], REF["zcr_mean"])
    cen_rel = _normalize(centroid, REF["centroid_mean"], REF["centroid_mean"])
    hnr_rel = min(hnr / 5.0, 1.0)   # HNR normalizado

    # MFCC: m1 relacionado con timbre general, m2 con espectro
    m1 = float(np.clip((mfcc[1] + 200) / 400, 0, 1)) if len(mfcc) > 1 else 0.5
    m2 = float(np.clip((mfcc[2] + 100) / 200, 0, 1)) if len(mfcc) > 2 else 0.5

    scores_raw = {
        # Felicidad: pitch alto, energía alta, zcr alto, centroide alto, hnr alto
        "felicidad": (
            0.30 * f0_rel +
            0.20 * rms_rel +
            0.15 * zcr_rel +
            0.15 * cen_rel +
            0.10 * hnr_rel +
            0.10 * m1
        ),
        # Tristeza: pitch bajo, energía baja, zcr bajo, hnr bajo
        "tristeza": (
            0.35 * (1 - f0_rel) +
            0.30 * (1 - rms_rel) +
            0.20 * (1 - zcr_rel) +
            0.15 * (1 - hnr_rel)
        ),
        # Ira: pitch alto+variable, energía muy alta, zcr alto
        "ira": (
            0.25 * f0_rel +
            0.25 * f0_var +
            0.30 * rms_rel +
            0.20 * zcr_rel
        ),
        # Miedo: pitch alto errático, energía media, zcr alto
        "miedo": (
            0.30 * f0_var +          # irregularidad es clave
            0.20 * f0_rel +
            0.15 * zcr_rel +
            0.20 * (1 - hnr_rel) +   # más ruido = más miedo
            0.15 * (1 - rms_rel)     # energía media-baja
        ),
        # Asco: pitch medio-bajo, energía media, resonancia nasal (hnr medio)
        "asco": (
            0.30 * (1 - f0_rel) * f0_rel +   # pitch intermedio
            0.30 * (0.5 - abs(rms_rel - 0.5)) +
            0.20 * (1 - m2) +
            0.20 * (1 - hnr_rel)
        ),
        # Sorpresa: spike de pitch, energía alta rápida
        "sorpresa": (
            0.40 * f0_var +           # variabilidad súbita
            0.30 * rms_rel +
            0.20 * cen_rel +
            0.10 * f0_rel
        ),
        # Neutral: valores medios estables, hnr alto
        "neutral": (
            0.35 * hnr_rel +
            0.25 * (1 - f0_var) +
            0.20 * (0.5 - abs(rms_rel - 0.5)) +
            0.20 * (0.5 - abs(zcr_rel - 0.5))
        ),
    }

    # ── 4. Normalizar a suma = 1 ─────────────────────────────
    total = sum(scores_raw.values()) + 1e-9
    scores = {k: round(float(v / total), 4) for k, v in scores_raw.items()}

    # ── 5. Suavizado temporal (si hay frame previo) ───────────
    if prev_scores:
        for k in EMO_KEYS:
            scores[k] = round(
                (1 - smoothing) * scores[k] + smoothing * prev_scores.get(k, scores[k]),
                4
            )
        # Re-normalizar
        t2 = sum(scores.values()) + 1e-9
        scores = {k: round(v / t2, 4) for k, v in scores.items()}

    # ── 6. Dominante ─────────────────────────────────────────
    dominant_es = max(scores, key=scores.get)
    EN_MAP = {
        "felicidad": "happy", "tristeza": "sad", "ira": "angry",
        "miedo": "fearful", "asco": "disgusted", "sorpresa": "surprised",
        "neutral": "neutral",
    }
    dominant_en = EN_MAP.get(dominant_es, "neutral")

    return {
        "emotion":         dominant_en,
        "emotion_es":      dominant_es,
        "scores":          scores,
        "valor_dominante": scores[dominant_es],
        "f0":              round(f0, 2),
        "f0_std":          round(f0_std, 2),
        "rms":             round(rms, 5),
        "zcr":             round(zcr, 5),
        "centroid":        round(centroid, 1),
        "hnr":             round(hnr, 3),
        "voice_detected":  True,
        "source":          "voice",
    }


def fuse_modalities(
    voice:  Optional[dict] = None,
    vision: Optional[dict] = None,
    text:   Optional[dict] = None,
) -> dict:
    """
    Fusiona scores de las tres modalidades con pesos dinámicos.

    Pesos base:
        Voz    : 0.40  (contiene prosodia — muy informativa)
        Cámara : 0.40  (microexpresiones)
        Texto  : 0.20  (semántica — más lenta)

    Si falta una modalidad, su peso se redistribuye
    proporcionalmente entre las disponibles.
    """
    available = {}
    weights_base = {"voice": 0.40, "vision": 0.40, "text": 0.20}

    if voice  and voice.get("voice_detected"):   available["voice"]  = voice
    if vision and vision.get("emotion"):          available["vision"] = vision
    if text   and text.get("emotion"):            available["text"]   = text

    if not available:
        return {
            "emotion": "neutral", "emotion_es": "neutral",
            "scores": {k: (1.0 if k=="neutral" else 0.0) for k in EMO_KEYS},
            "valor_dominante": 1.0,
            "modalidades_activas": [],
            "source": "fusion",
        }

    # Redistribuir pesos
    w_total = sum(weights_base[m] for m in available)
    weights = {m: weights_base[m] / w_total for m in available}

    # Fusionar scores
    fused = {k: 0.0 for k in EMO_KEYS}
    for mod_name, mod_data in available.items():
        w = weights[mod_name]
        mod_scores = mod_data.get("scores", {})
        # Homologar claves español/inglés
        EN_ES = {
            "happy":"felicidad","sad":"tristeza","angry":"ira",
            "fearful":"miedo","disgusted":"asco","surprised":"sorpresa","neutral":"neutral"
        }
        for k in EMO_KEYS:
            s = mod_scores.get(k, mod_scores.get(EN_ES.get(k,k), 0.0))
            fused[k] += w * float(s)

    # Normalizar
    total = sum(fused.values()) + 1e-9
    fused = {k: round(v / total, 4) for k, v in fused.items()}

    dominant = max(fused, key=fused.get)
    EN_MAP = {
        "felicidad":"happy","tristeza":"sad","ira":"angry",
        "miedo":"fearful","asco":"disgusted","sorpresa":"surprised","neutral":"neutral"
    }

    return {
        "emotion":            EN_MAP.get(dominant, "neutral"),
        "emotion_es":         dominant,
        "scores":             fused,
        "valor_dominante":    fused[dominant],
        "modalidades_activas": list(available.keys()),
        "pesos":              {m: round(weights[m], 3) for m in available},
        "source":             "fusion",
    }