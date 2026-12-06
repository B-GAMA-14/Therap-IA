"""
Therap-IA · Detector de Emociones con Motor Fuzzy v5.0
Reemplaza DeepFace por el motor de microexpresiones propio.

Uso desde main.py:
    from ai_core.emotion_detector_micro import analyze_frame, get_motor_status, reset_motor
"""

import cv2
import base64
import numpy as np
import sys
import os

# ── Agregar ai_core al path para importar motor_fuzzy ──────────────
_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

try:
    from motor_fuzzy import MotorFuzzy, EKMAN_DISPLAY, EMO_KEYS
    _MOTOR_DISPONIBLE = True
except ImportError as e:
    print(f"[MicroMotor] motor_fuzzy no disponible: {e}")
    _MOTOR_DISPONIBLE = False

# ── Pool de motores por usuario ─────────────────────────────────────
_motores: dict[str, "MotorFuzzy"] = {}


def _get_motor(user_id: str) -> "MotorFuzzy":
    if not _MOTOR_DISPONIBLE:
        raise RuntimeError("motor_fuzzy no disponible")
    if user_id not in _motores:
        _motores[user_id] = MotorFuzzy()
    return _motores[user_id]


# ── Mapeo Ekman → claves del frontend ──────────────────────────────
_EMO_MAP = {
    "felicidad": "happy",
    "tristeza":  "sad",
    "ira":       "angry",
    "miedo":     "fearful",
    "asco":      "disgusted",
    "sorpresa":  "surprised",
    "neutral":   "neutral",
}

_EMO_MAP_INV = {v: k for k, v in _EMO_MAP.items()}


def _decode_frame(frame_b64: str) -> np.ndarray | None:
    """Decodifica un frame base64 (con o sin encabezado data:image/...)"""
    try:
        if "," in frame_b64:
            frame_b64 = frame_b64.split(",")[1]
        img_bytes = base64.b64decode(frame_b64)
        arr = np.frombuffer(img_bytes, dtype=np.uint8)
        frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        return frame
    except Exception:
        return None


def analyze_frame(frame_b64: str, user_id: str = "usuario_demo", texto: str | None = None) -> dict:
    """
    Analiza un frame con el motor fuzzy.

    Retorna un dict con:
      - emotion: str (etiqueta inglés para compatibilidad con el frontend)
      - emotion_es: str (etiqueta español)
      - scores: dict { 'felicidad': 0.x, 'tristeza': 0.x, ... }
      - scores_en: dict { 'happy': 0.x, ... }
      - dominante: str (español)
      - valor_dominante: float [0-1]
      - autenticidad: bool
      - suprimida: bool
      - asimetria: bool
      - entropia: float
      - supresion: float
      - coherencia_facs: float
      - of_cejas: float
      - of_nariz: float
      - aceleracion: float
      - head_pose_ok: bool
      - micro_detectada: bool
      - micro_fase: str
      - micro_total: int
      - calibrado: bool
      - calib_pct: float
      - alertas_clinicas: list[str]
      - fps: float
    """
    # Fallback rápido si el motor no carga
    if not _MOTOR_DISPONIBLE:
        return _fallback_deepface(frame_b64)

    frame = _decode_frame(frame_b64)
    if frame is None:
        return _empty_result("neutral")

    try:
        motor = _get_motor(user_id)
        if texto:
            motor.set_texto(texto)

        res = motor.procesar(frame)
        api = res.to_api()

        # ── Claves reales de to_api() ──────────────────────────
        # "fuzzy"   → dict de scores por emoción en español
        # "emocion" → emoción dominante en español
        # "grado"   → confianza de la emoción dominante
        # "fps"     → fps del motor
        # "micro_grado" → intensidad de microexpresión (>0 = detectada)

        dom_es = api.get("emocion", "neutral")
        dom_en = _EMO_MAP.get(dom_es, "neutral")

        # Scores en español e inglés
        scores_es = api.get("fuzzy", {})
        scores_en = {_EMO_MAP.get(k, k): v for k, v in scores_es.items()}

        # Duchenne = proxy de autenticidad
        duchenne   = api.get("duchenne", 0.0)
        autenticidad = duchenne > 0.5

        # Micro detectada si grado > umbral
        micro_grado = api.get("micro_grado", 0.0)
        micro_detectada = micro_grado > 0.15

        # Aceleración: no está en to_api(), usar 0 por ahora
        aceleracion = api.get("aceleracion", 0.0)

        # Alertas clínicas
        supresion   = api.get("supresion", 0.0)
        entropia    = api.get("entropia", 0.0)
        asimetrica  = api.get("micro_asimetrica", False)
        suprimida   = api.get("micro_suprimida", False)
        head_pose   = api.get("head_pose_ok", True)

        alertas = []
        if supresion > 0.35:   alertas.append("SUPRESION_EMOCIONAL")
        if asimetrica:         alertas.append("ASIMETRIA_UNILATERAL")
        if entropia > 0.70:    alertas.append("CONFLICTO_INTERNO")
        if not head_pose:      alertas.append("MOVIMIENTO_CABEZA")
        if suprimida:          alertas.append("MICRO_SUPRIMIDA")

        return {
            # ── Compatibilidad con frontend existente ──
            "emotion":           dom_en,
            # ── Datos completos del motor fuzzy ──────
            "emotion_es":        dom_es,
            "scores":            scores_es,
            "scores_en":         scores_en,
            "dominante":         dom_es,
            "valor_dominante":   round(api.get("grado", 0.0), 3),
            "autenticidad":      autenticidad,
            "suprimida":         suprimida,
            "asimetria":         asimetrica,
            "entropia":          round(entropia, 3),
            "supresion":         round(supresion, 3),
            "coherencia_facs":   round(api.get("coherencia_facs", 0.0), 3),
            "of_cejas":          round(api.get("of_cejas", 0.0), 3),
            "of_nariz":          round(api.get("of_nariz", 0.0), 3),
            "aceleracion":       round(aceleracion, 3),
            "head_pose_ok":      head_pose,
            "micro_detectada":   micro_detectada,
            "micro_fase":        api.get("micro_fase", "reposo"),
            "micro_suprimida":   suprimida,
            "micro_asimetrica":  asimetrica,
            "micro_total":       motor.total_micros,
            "calibrado":         motor.calibrado,
            "calib_pct":         motor.calib_progreso,
            "alertas_clinicas":  alertas,
            "fps":               round(api.get("fps", 0.0), 1),
        }

    except Exception as e:
        print(f"[MicroMotor] Error en procesar: {e}")
        return _empty_result("neutral")


def get_motor_status(user_id: str) -> dict:
    if not _MOTOR_DISPONIBLE or user_id not in _motores:
        return {"calibrado": False, "calib_pct": 0, "micro_total": 0}
    m = _motores[user_id]
    return {
        "calibrado":   m.calibrado,
        "calib_pct":   m.calib_progreso,
        "micro_total": m.total_micros,
    }


def reset_motor(user_id: str):
    if user_id in _motores:
        _motores[user_id].reset()


# ── Fallback: DeepFace si motor_fuzzy no carga ──────────────────────
def _fallback_deepface(frame_b64: str) -> dict:
    try:
        from deepface import DeepFace

        if "," in frame_b64:
            frame_b64 = frame_b64.split(",")[1]
        arr = np.frombuffer(base64.b64decode(frame_b64), dtype=np.uint8)
        frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if frame is None:
            return _empty_result("neutral")

        result = DeepFace.analyze(frame, actions=["emotion"],
                                  enforce_detection=False, silent=True)
        if isinstance(result, list):
            result = result[0]

        dominant = result.get("dominant_emotion", "neutral").lower()
        emotion_scores = result.get("emotion", {})

        mapping = {
            "angry":   "angry", "disgust": "disgusted",
            "fear":    "fearful", "happy": "happy",
            "sad":     "sad", "surprise": "surprised", "neutral": "neutral",
        }
        dom_en = mapping.get(dominant, "neutral")

        return {
            "emotion":           dom_en,
            "emotion_es":        _EMO_MAP_INV.get(dom_en, "neutral"),
            "scores":            {},
            "scores_en":         {k: round(v/100, 3) for k, v in emotion_scores.items()},
            "dominante":         _EMO_MAP_INV.get(dom_en, "neutral"),
            "valor_dominante":   0.0,
            "autenticidad":      False,
            "suprimida":         False,
            "asimetria":         False,
            "entropia":          0.0,
            "supresion":         0.0,
            "coherencia_facs":   0.0,
            "of_cejas":          0.0,
            "of_nariz":          0.0,
            "aceleracion":       0.0,
            "head_pose_ok":      True,
            "micro_detectada":   False,
            "micro_fase":        "reposo",
            "micro_suprimida":   False,
            "micro_asimetrica":  False,
            "micro_total":       0,
            "calibrado":         False,
            "calib_pct":         0.0,
            "alertas_clinicas":  [],
            "fps":               0.0,
        }
    except Exception as e:
        print(f"[DeepFace fallback] Error: {e}")
        return _empty_result("neutral")


def _empty_result(emo_en: str) -> dict:
    emo_es = _EMO_MAP_INV.get(emo_en, "neutral")
    return {
        "emotion": emo_en, "emotion_es": emo_es,
        "scores": {k: 0.0 for k in EMO_KEYS} if _MOTOR_DISPONIBLE else {},
        "scores_en": {}, "dominante": emo_es, "valor_dominante": 0.0,
        "autenticidad": False, "suprimida": False, "asimetria": False,
        "entropia": 0.0, "supresion": 0.0, "coherencia_facs": 0.0,
        "of_cejas": 0.0, "of_nariz": 0.0, "aceleracion": 0.0,
        "head_pose_ok": True, "micro_detectada": False,
        "micro_fase": "reposo", "micro_suprimida": False,
        "micro_asimetrica": False, "micro_total": 0,
        "calibrado": False, "calib_pct": 0.0,
        "alertas_clinicas": [], "fps": 0.0,
    }