import cv2
import numpy as np
import base64
from transformers import pipeline

# ── Modelo de texto ──
emotion_model = pipeline(
    "text-classification",
    model="j-hartmann/emotion-english-distilroberta-base",
    top_k=1
)

def detect_emotion(text: str) -> str:
    """Detecta emoción a partir de texto usando DistilRoBERTa."""
    try:
        result = emotion_model(text)[0][0]
        return result["label"].lower()
    except:
        return "neutral"


def detect_face_emotion_from_frame(frame_b64: str) -> str:
    """
    Recibe un frame en base64 (capturado desde el navegador),
    lo decodifica y analiza con DeepFace para detectar la emoción facial.
    """
    try:
        from deepface import DeepFace

        # Decodificar base64 → imagen numpy
        if "," in frame_b64:
            frame_b64 = frame_b64.split(",")[1]

        img_bytes = base64.b64decode(frame_b64)
        img_array = np.frombuffer(img_bytes, dtype=np.uint8)
        frame = cv2.imdecode(img_array, cv2.IMREAD_COLOR)

        if frame is None:
            return "neutral"

        # Analizar con DeepFace
        result = DeepFace.analyze(
            frame,
            actions=["emotion"],
            enforce_detection=False,  # No falla si no hay cara clara
            silent=True
        )

        # Puede devolver lista o dict
        if isinstance(result, list):
            result = result[0]

        dominant = result.get("dominant_emotion", "neutral").lower()

        # Normalizar etiquetas al formato del main.py
        mapping = {
            "angry":     "angry",
            "disgust":   "disgusted",
            "fear":      "fearful",
            "happy":     "happy",
            "sad":       "sad",
            "surprise":  "surprised",
            "neutral":   "neutral",
        }
        return mapping.get(dominant, "neutral")

    except Exception as e:
        print(f"[DeepFace] Error: {e}")
        return "neutral"


def detect_face_emotion() -> str:
    """
    Fallback: captura un frame desde la cámara del servidor.
    Se usa solo si el frontend no manda el frame.
    """
    try:
        cam = cv2.VideoCapture(0)
        if not cam.isOpened():
            return "neutral"
        ret, frame = cam.read()
        cam.release()
        if not ret:
            return "neutral"

        from deepface import DeepFace
        result = DeepFace.analyze(frame, actions=["emotion"], enforce_detection=False, silent=True)
        if isinstance(result, list):
            result = result[0]
        return result.get("dominant_emotion", "neutral").lower()
    except:
        return "neutral"