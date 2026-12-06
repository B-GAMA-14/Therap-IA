"""
╔══════════════════════════════════════════════════════════════════╗
║  THERAP-IA · MOTOR FUZZY v5.0                                   ║
║                                                                  ║
║  MEJORAS vs v4.0:                                               ║
║                                                                  ║
║  ✅ SEGMENTACIÓN ONSET–APEX–OFFSET (regla 500ms)                ║
║     - Cada AU sigue su ciclo temporal completo                  ║
║     - Onset rápido + Apex estrecho + Offset rápido = micro      ║
║     - Expresiones macro: subida lenta y mantenida               ║
║                                                                  ║
║  ✅ VELOCIDAD Y ACELERACIÓN DE AUs                               ║
║     - Derivada primera (velocidad) y segunda (aceleración)      ║
║     - Las microexpresiones son "explosivas" — alta aceleración  ║
║                                                                  ║
║  ✅ FLUJO ÓPTICO DENSO EN ROIs                                   ║
║     - Zona de cejas (AU1,AU2,AU4) y nariz (AU9)                ║
║     - Detecta movimiento de textura que Mediapipe no ve         ║
║     - Confirma microexpresiones por vector de movimiento        ║
║                                                                  ║
║  ✅ FILTRO DE PARPADEO (anti-falso positivo)                     ║
║     - Si AU43 activa, ignora cambios en AUs circundantes        ║
║     - Elimina confusiones parpadeo↔sorpresa/miedo               ║
║                                                                  ║
║  ✅ ASIMETRÍA UNILATERAL (desprecio / supresión)                 ║
║     - AU12 solo en un lado → sospecha de supresión              ║
║     - Indicador clínico de emoción reprimida                    ║
║                                                                  ║
║  ✅ COHERENCIA AU (patrones FACS válidos)                        ║
║     - Valida combinaciones reales de Ekman 2002                 ║
║     - Penaliza AUs aisladas sin contexto                        ║
║                                                                  ║
║  ✅ ENTROPÍA EMOCIONAL (conflicto interno)                       ║
║     - Vector difuso mixto = emoción oculta                      ║
║     - Disparador de análisis más profundo                       ║
║                                                                  ║
║  ✅ DETECCIÓN DE SUPRESIÓN EMOCIONAL                             ║
║     - Micro fuerte → neutralización rápida = supresión          ║
║     - Potente para contexto terapéutico                         ║
║                                                                  ║
║  ✅ COMPENSACIÓN DE POSE (head pose)                             ║
║     - Estima yaw/pitch/roll                                     ║
║     - Descarta frames con movimiento de cabeza alto             ║
╚══════════════════════════════════════════════════════════════════╝
"""

import cv2
import mediapipe as mp
import numpy as np
import time
import threading
from collections import deque
from dataclasses import dataclass, field
from typing import Optional, Dict, Tuple, List
from enum import Enum

# ── MediaPipe Tasks API (0.10.13+) ─────────────────────────────────
# Usamos siempre la nueva Tasks API para evitar problemas con archivos
# binarypb faltantes en versiones recientes de mediapipe.
from mediapipe.tasks import python as _mp_tasks
from mediapipe.tasks.python import vision as _mp_vision
import urllib.request as _urlreq
import os as _os
import tempfile as _tmpfile

_MODEL_PATH = _os.path.join(_tmpfile.gettempdir(), "face_landmarker.task")
if not _os.path.exists(_MODEL_PATH):
    print("[MicroMotor] Descargando modelo face_landmarker.task (~1.8 MB)...")
    _urlreq.urlretrieve(
        "https://storage.googleapis.com/mediapipe-models/face_landmarker"
        "/face_landmarker/float16/1/face_landmarker.task",
        _MODEL_PATH
    )
    print("[MicroMotor] Modelo descargado OK →", _MODEL_PATH)


class _FaceMeshCompat:
    """Imita la interfaz de mp.solutions.face_mesh.FaceMesh."""
    def __init__(self, max_num_faces=1, refine_landmarks=True,
                 min_detection_confidence=0.5, min_tracking_confidence=0.5):
        opts = _mp_vision.FaceLandmarkerOptions(
            base_options=_mp_tasks.BaseOptions(model_asset_path=_MODEL_PATH),
            num_faces=max_num_faces,
            min_face_detection_confidence=min_detection_confidence,
            min_face_presence_confidence=min_tracking_confidence,
            min_tracking_confidence=min_tracking_confidence,
            output_face_blendshapes=False,
            output_facial_transformation_matrixes=False,
        )
        self._detector = _mp_vision.FaceLandmarker.create_from_options(opts)

    def process(self, rgb_frame):
        mp_img = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb_frame)
        detection = self._detector.detect(mp_img)
        return _ResultCompat(detection)


class _ResultCompat:
    def __init__(self, detection):
        if detection.face_landmarks:
            self.multi_face_landmarks = [
                _LMList(lms) for lms in detection.face_landmarks
            ]
        else:
            self.multi_face_landmarks = []


class _LMList:
    def __init__(self, landmarks):
        self.landmark = landmarks


class _FaceMeshModule:
    FaceMesh = _FaceMeshCompat


mp_face_mesh = _FaceMeshModule()


# ═══════════════════════════════════════════════════════════════
#  ÍNDICES MEDIAPIPE 468
# ═══════════════════════════════════════════════════════════════
class LM:
    L_EYE  = [33, 160, 158, 133, 153, 144]
    R_EYE  = [362, 385, 387, 263, 373, 380]
    L_IRIS = 468
    R_IRIS = 473

    L_BROW = [70, 63, 105, 66, 107]
    R_BROW = [336, 296, 334, 293, 300]
    L_BROW_IN  = 107;  R_BROW_IN  = 336
    L_BROW_OUT = 70;   R_BROW_OUT = 300
    L_BROW_MID = 66;   R_BROW_MID = 296

    L_EYE_OUT = 33;  R_EYE_OUT = 263
    L_EYE_IN  = 133; R_EYE_IN  = 362

    NOSE_TIP = 1; NOSE_L = 98; NOSE_R = 327; NOSE_BRIDGE = 6

    MOUTH_L = 61;  MOUTH_R = 291
    LIP_TOP = 13;  LIP_BOT = 14
    LIP_TOP2= 0;   LIP_BOT2= 17

    CHEEK_L = 116; CHEEK_R = 345
    CHIN = 152

    REGION_FRENTE = [10, 338, 297, 332, 284, 251, 54, 103, 67, 109]
    REGION_OJOS   = [33, 133, 362, 263, 159, 145, 386, 374]
    REGION_NARIZ  = [1, 98, 327, 2, 240, 460]
    REGION_BOCA   = [61, 291, 13, 14, 17, 84, 314]
    REGION_MENTON = [152, 176, 199, 175, 200]

    # ROIs para flujo óptico (bounding boxes relativas a landmarks)
    ROI_CEJA_L = [70, 63, 105, 66, 107, 46, 53, 52, 65, 55]
    ROI_CEJA_R = [336, 296, 334, 293, 300, 276, 283, 282, 295, 285]
    ROI_NARIZ  = [1, 98, 327, 2, 240, 460, 129, 358]


# ═══════════════════════════════════════════════════════════════
#  CATÁLOGO AU + PATRONES FACS VÁLIDOS
# ═══════════════════════════════════════════════════════════════
AU_CATALOG = {
    "AU1":  {"name":"Inner Brow Raise",     "musculo":"Frontalis (med.)",     "region":"frente",  "emociones":{"tristeza":0.6,"miedo":0.4,"sorpresa":0.3}},
    "AU2":  {"name":"Outer Brow Raise",     "musculo":"Frontalis (lat.)",     "region":"frente",  "emociones":{"sorpresa":0.7,"miedo":0.5}},
    "AU4":  {"name":"Brow Lowerer",         "musculo":"Corrugator supercilii","region":"cejas",   "emociones":{"ira":0.7,"tristeza":0.4,"miedo":0.3}},
    "AU5":  {"name":"Upper Lid Raiser",     "musculo":"Levator palpebrae",    "region":"ojos",    "emociones":{"sorpresa":0.6,"miedo":0.5,"ira":0.2}},
    "AU6":  {"name":"Cheek Raiser",         "musculo":"Orbicularis oculi",    "region":"ojos",    "emociones":{"felicidad":0.9}},
    "AU7":  {"name":"Lid Tightener",        "musculo":"Orbicularis oculi",    "region":"ojos",    "emociones":{"ira":0.5,"asco":0.3}},
    "AU9":  {"name":"Nose Wrinkler",        "musculo":"Levator labii sup.",   "region":"nariz",   "emociones":{"asco":0.8,"ira":0.3}},
    "AU10": {"name":"Upper Lip Raiser",     "musculo":"Levator labii sup.",   "region":"boca",    "emociones":{"asco":0.5}},
    "AU12": {"name":"Lip Corner Puller",    "musculo":"Zygomaticus major",    "region":"boca",    "emociones":{"felicidad":0.9}},
    "AU15": {"name":"Lip Corner Depressor", "musculo":"Depressor anguli",     "region":"boca",    "emociones":{"tristeza":0.7,"asco":0.3}},
    "AU17": {"name":"Chin Raiser",          "musculo":"Mentalis",             "region":"menton",  "emociones":{"tristeza":0.5,"asco":0.3}},
    "AU20": {"name":"Lip Stretcher",        "musculo":"Risorius",             "region":"boca",    "emociones":{"miedo":0.7}},
    "AU23": {"name":"Lip Tightener",        "musculo":"Orbicularis oris",     "region":"boca",    "emociones":{"ira":0.6}},
    "AU24": {"name":"Lip Pressor",          "musculo":"Orbicularis oris",     "region":"boca",    "emociones":{"ira":0.5,"asco":0.2}},
    "AU25": {"name":"Lips Part",            "musculo":"Depressor labii",      "region":"boca",    "emociones":{"sorpresa":0.4,"miedo":0.3,"todas":0.1}},
    "AU26": {"name":"Jaw Drop",             "musculo":"Masseter (relax.)",    "region":"menton",  "emociones":{"sorpresa":0.6,"miedo":0.5}},
    "AU27": {"name":"Mouth Stretch",        "musculo":"Pterygoids",           "region":"menton",  "emociones":{"sorpresa":0.8}},
    "AU43": {"name":"Eyes Closed",          "musculo":"Orbicularis oculi",    "region":"ojos",    "emociones":{"tristeza":0.4}},
    "AU45": {"name":"Blink",                "musculo":"Orbicularis oculi",    "region":"ojos",    "emociones":{"neutral":0.1}},
}

# Patrones FACS válidos: combinaciones reales según Ekman 2002
# (AU_code, peso_en_patron) — todas deben estar activas >umbral
FACS_PATTERNS = {
    "felicidad":  [("AU12", 0.5), ("AU6",  0.3)],
    "tristeza":   [("AU1",  0.3), ("AU15", 0.3), ("AU17", 0.2)],
    "ira":        [("AU4",  0.4), ("AU7",  0.3), ("AU23", 0.3)],
    "miedo":      [("AU1",  0.3), ("AU2",  0.3), ("AU20", 0.4)],
    "asco":       [("AU9",  0.5), ("AU15", 0.3)],
    "sorpresa":   [("AU1",  0.3), ("AU2",  0.3), ("AU5",  0.3), ("AU26", 0.3)],
    "desprecio":  [("AU12", 0.4)],   # unilateral — se evalúa por asimetría
}

REGIONES = ["frente","cejas","ojos","nariz","boca","menton"]
EMO_KEYS  = ["felicidad","tristeza","ira","miedo","asco","sorpresa","neutral"]

EKMAN_DISPLAY = {
    "felicidad": {"emoji":"😊","color_bgr":(0,200,255),"en":"happiness"},
    "tristeza":  {"emoji":"😢","color_bgr":(220,100,50),"en":"sadness"},
    "ira":       {"emoji":"😠","color_bgr":(50,50,230),"en":"anger"},
    "miedo":     {"emoji":"😨","color_bgr":(180,50,200),"en":"fear"},
    "asco":      {"emoji":"🤢","color_bgr":(50,180,80),"en":"disgust"},
    "sorpresa":  {"emoji":"😲","color_bgr":(50,165,255),"en":"surprise"},
    "neutral":   {"emoji":"😐","color_bgr":(150,150,150),"en":"neutral"},
}

TEXTO_KW = {
    "felicidad":["feliz","alegre","contento","bien","genial","excelente","emocionado","amor","tranquilo","risas","divertido"],
    "tristeza": ["triste","mal","deprimido","solo","vacío","llorar","perdido","pena","dolor","cansado","agotado","melancolía"],
    "ira":      ["enojado","molesto","furioso","odio","rabia","harto","irritado","frustrado","injusto","coraje"],
    "miedo":    ["miedo","asustado","angustia","ansiedad","terror","nervioso","preocupado","pánico","inseguro","temor"],
    "asco":     ["asco","horrible","repugnante","terrible","odioso","nauseabundo"],
    "sorpresa": ["sorprendido","increíble","wow","asombrado","impresionante","inesperado","no esperaba"],
    "neutral":  ["normal","igual","regular","más o menos","nada especial"],
}


# ═══════════════════════════════════════════════════════════════
#  FUNCIONES DE MEMBRESÍA FUZZY
# ═══════════════════════════════════════════════════════════════
def fuzzy_trap(x: float, a: float, b: float, c: float, d: float) -> float:
    if x <= a or x >= d: return 0.0
    if b <= x <= c:       return 1.0
    if a < x < b:         return (x - a) / (b - a)
    return (d - x) / (d - c)

def fuzzy_gauss(x: float, center: float, sigma: float) -> float:
    return float(np.exp(-0.5 * ((x - center) / (sigma + 1e-6)) ** 2))

def t_norm_min(a: float, b: float) -> float:
    return min(a, b)

def s_norm_max(a: float, b: float) -> float:
    return max(a, b)

def shannon_entropy(values: list) -> float:
    """Entropía de Shannon normalizada [0-1] sobre un vector de grados difusos."""
    arr = np.array(values, dtype=float)
    arr = arr / (arr.sum() + 1e-9)
    arr = arr[arr > 0]
    if len(arr) == 0:
        return 0.0
    H = -np.sum(arr * np.log2(arr + 1e-12))
    return float(np.clip(H / np.log2(len(values) + 1e-9), 0, 1))


# ═══════════════════════════════════════════════════════════════
#  FASE DE AU: ONSET / APEX / OFFSET
# ═══════════════════════════════════════════════════════════════
class AUFase(Enum):
    REPOSO = "reposo"
    ONSET  = "onset"
    APEX   = "apex"
    OFFSET = "offset"

@dataclass
class AUEstado:
    """Estado temporal de una AU individual."""
    fase:       AUFase = AUFase.REPOSO
    t_inicio:   float  = 0.0   # inicio de onset
    t_apex:     float  = 0.0   # inicio de apex
    t_offset:   float  = 0.0   # inicio de offset
    val_apex:   float  = 0.0   # valor en apex
    dur_total:  float  = 0.0   # duración onset→fin offset (ms)
    es_micro:   bool   = False  # ¿clasificada como microexpresión?
    vel_onset:  float  = 0.0   # velocidad de subida
    vel_offset: float  = 0.0   # velocidad de bajada


# ═══════════════════════════════════════════════════════════════
#  DATACLASSES RESULTADO
# ═══════════════════════════════════════════════════════════════
@dataclass
class FuzzyAUs:
    AU1:float=0.0;AU2:float=0.0;AU4:float=0.0;AU5:float=0.0
    AU6:float=0.0;AU7:float=0.0;AU9:float=0.0;AU10:float=0.0
    AU12:float=0.0;AU15:float=0.0;AU17:float=0.0;AU20:float=0.0
    AU23:float=0.0;AU24:float=0.0;AU25:float=0.0;AU26:float=0.0
    AU27:float=0.0;AU43:float=0.0;AU45:float=0.0

    def dict(self) -> dict:
        return {k: round(v,3) for k,v in self.__dict__.items()}

    def active(self, thr=0.15) -> dict:
        return {k:v for k,v in self.__dict__.items() if v>=thr}

    def region_activation(self) -> dict:
        d = self.__dict__
        reg = {}
        for au_code, info in AU_CATALOG.items():
            r = info["region"]
            val = d.get(au_code, 0)
            reg[r] = max(reg.get(r, 0), val)
        return reg


@dataclass
class FuzzyEmociones:
    felicidad: float = 0.0
    tristeza:  float = 0.0
    ira:       float = 0.0
    miedo:     float = 0.0
    asco:      float = 0.0
    sorpresa:  float = 0.0
    neutral:   float = 1.0

    def dominante(self) -> Tuple[str, float]:
        d = self.__dict__
        k = max(d, key=d.get)
        return k, d[k]

    def dict(self) -> dict:
        return {k: round(v, 3) for k, v in self.__dict__.items()}

    def top3(self) -> list:
        items = sorted(self.__dict__.items(), key=lambda x: x[1], reverse=True)
        return [(k, round(v, 3)) for k, v in items[:3]]


@dataclass
class MatrizRegional:
    frente:  Dict[str,float] = field(default_factory=dict)
    cejas:   Dict[str,float] = field(default_factory=dict)
    ojos:    Dict[str,float] = field(default_factory=dict)
    nariz:   Dict[str,float] = field(default_factory=dict)
    boca:    Dict[str,float] = field(default_factory=dict)
    menton:  Dict[str,float] = field(default_factory=dict)

    def to_matrix(self) -> np.ndarray:
        M = np.zeros((6, 7))
        regions = [self.frente,self.cejas,self.ojos,self.nariz,self.boca,self.menton]
        for i, reg in enumerate(regions):
            for j, emo in enumerate(EMO_KEYS):
                M[i,j] = reg.get(emo, 0.0)
        return M

    def dominant_per_region(self) -> dict:
        regions = {"frente":self.frente,"cejas":self.cejas,"ojos":self.ojos,
                   "nariz":self.nariz,"boca":self.boca,"menton":self.menton}
        result = {}
        for r, d in regions.items():
            if d:
                k = max(d, key=d.get)
                result[r] = (k, round(d[k], 3))
            else:
                result[r] = ("neutral", 0.0)
        return result


@dataclass
class MicroGrado:
    """Microexpresión con grado continuo [0.0 → 1.0] y análisis de fase."""
    detectada:       bool  = False
    grado:           float = 0.0
    emocion:         str   = ""
    duracion_ms:     float = 0.0
    velocidad:       float = 0.0
    aceleracion:     float = 0.0    # NUEVO
    fase:            str   = "reposo"  # NUEVO: onset/apex/offset
    confirmado_of:   bool  = False  # NUEVO: confirmado por flujo óptico
    suprimida:       bool  = False  # NUEVO: micro seguida de neutralización
    asimetrica:      bool  = False  # NUEVO: AU unilateral (desprecio)


@dataclass
class FuzzyTemporal:
    velocidad:        float = 0.0
    aceleracion:      float = 0.0    # NUEVO
    simetria:         float = 0.0
    asimetria:        float = 0.0
    asimetria_au:     float = 0.0   # NUEVO: asimetría específica por AU
    autentica:        bool  = False
    duchenne:         float = 0.0
    micro:            MicroGrado = field(default_factory=MicroGrado)
    entropia:         float = 0.0   # NUEVO: entropía emocional
    supresion_grado:  float = 0.0   # NUEVO: grado de supresión detectada
    of_cejas:         float = 0.0   # NUEVO: flujo óptico en cejas
    of_nariz:         float = 0.0   # NUEVO: flujo óptico en nariz
    head_pose_ok:     bool  = True  # NUEVO: cabeza estable
    coherencia_facs:  float = 0.0   # NUEVO: coherencia con patrones FACS


@dataclass
class FuzzyResultado:
    timestamp:       float          = 0.0
    cara_detectada:  bool           = False
    aus:             FuzzyAUs       = field(default_factory=FuzzyAUs)
    emociones:       FuzzyEmociones = field(default_factory=FuzzyEmociones)
    matriz:          MatrizRegional = field(default_factory=MatrizRegional)
    temporal:        FuzzyTemporal  = field(default_factory=FuzzyTemporal)
    calibrado:       bool           = False
    calib_pct:       float          = 0.0
    fps_analisis:    float          = 0.0
    fps_display:     float          = 0.0
    texto_emo:       str            = ""
    fusion_emo:      str            = ""
    fusion_grado:    float          = 0.0

    def resumen_fuzzy(self) -> str:
        top = self.emociones.top3()
        auth = f"duc:{self.temporal.duchenne:.2f}"
        micro_str = f" | micro:{self.temporal.micro.grado:.2f}" if self.temporal.micro.grado>0.1 else ""
        sup_str   = f" | SUP:{self.temporal.supresion_grado:.2f}" if self.temporal.supresion_grado>0.3 else ""
        ent_str   = f" | ENT:{self.temporal.entropia:.2f}" if self.temporal.entropia>0.5 else ""
        emo_str   = "  ".join(f"{k}:{v:.2f}" for k,v in top if v>0.05)
        return f"[FUZZYv5] {emo_str}  sim:{self.temporal.simetria:.2f}  {auth}{micro_str}{sup_str}{ent_str}"

    def to_api(self) -> dict:
        dom, val = self.emociones.dominante()
        return {
            "cara":            self.cara_detectada,
            "emocion":         dom,
            "grado":           round(val, 3),
            "fuzzy":           self.emociones.dict(),
            "aus":             self.aus.dict(),
            "matriz":          {r: {e: round(v,3) for e,v in d.items()}
                                for r,d in [("frente",self.matriz.frente),
                                            ("cejas",self.matriz.cejas),
                                            ("ojos",self.matriz.ojos),
                                            ("nariz",self.matriz.nariz),
                                            ("boca",self.matriz.boca),
                                            ("menton",self.matriz.menton)]},
            "simetria":        round(self.temporal.simetria, 3),
            "duchenne":        round(self.temporal.duchenne, 3),
            "micro_grado":     round(self.temporal.micro.grado, 3),
            "micro_emo":       self.temporal.micro.emocion,
            "micro_fase":      self.temporal.micro.fase,
            "micro_suprimida": self.temporal.micro.suprimida,
            "micro_asimetrica":self.temporal.micro.asimetrica,
            "micro_of":        self.temporal.micro.confirmado_of,
            "entropia":        round(self.temporal.entropia, 3),
            "supresion":       round(self.temporal.supresion_grado, 3),
            "coherencia_facs": round(self.temporal.coherencia_facs, 3),
            "of_cejas":        round(self.temporal.of_cejas, 3),
            "of_nariz":        round(self.temporal.of_nariz, 3),
            "head_pose_ok":    self.temporal.head_pose_ok,
            "calibrado":       self.calibrado,
            "fps":             round(self.fps_analisis, 1),
            "texto_emo":       self.texto_emo,
            "fusion_emo":      self.fusion_emo,
            "fusion_grado":    round(self.fusion_grado, 3),
            "contexto_ia":     self.resumen_fuzzy(),
        }


# ═══════════════════════════════════════════════════════════════
#  MOTOR FUZZY v5.0
# ═══════════════════════════════════════════════════════════════
class MotorFuzzy:
    """
    Motor de microexpresiones con lógica difusa v5.0.
    Implementa: segmentación temporal, flujo óptico, compensación
    de pose, entropía emocional, detección de supresión y coherencia FACS.
    """

    CALIB_N    = 45       # ~1.5s a 30fps
    EMA_ALPHA  = 0.35     # Factor suavizado
    MICRO_CD   = 0.4      # Cooldown microexpresiones (s)
    BUF_SIZE   = 64       # Buffer frames
    AU_BUF_LEN = 120       # Frames histórico por AU (≈1s a 30fps)
    MAX_HEAD_ROT = 12.0   # Grados máximos de rotación de cabeza aceptable
    BLINK_GUARD_MS = 150  # Ms de guardia tras parpadeo

    def __init__(self):
        self._mesh = mp_face_mesh.FaceMesh(
            max_num_faces=1, refine_landmarks=True,
            min_detection_confidence=0.5, min_tracking_confidence=0.5)

        # Calibración
        self._calib_buf: list = []
        self._bl_lm:   Optional[np.ndarray] = None
        self._bl_feat: Optional[dict]       = None
        self._calibrado: bool = False

        # EMA
        self._ema:     dict = {k: 0.0 for k in EMO_KEYS}
        self._ema_aus: dict = {k: 0.0 for k in AU_CATALOG}

        # Micro-expresión
        self._micro_t0:   Optional[float] = None
        self._micro_last: str   = ""
        self._micro_cd:   float = 0.0
        self._micro_n:    int   = 0

        # ── NUEVO: buffers temporales por AU ──────────────────
        # Historial de valores por AU (deque de (timestamp, valor))
        self._au_history: Dict[str, deque] = {
            k: deque(maxlen=self.AU_BUF_LEN) for k in AU_CATALOG
        }
        # Estado de fase por AU
        self._au_estados: Dict[str, AUEstado] = {
            k: AUEstado() for k in AU_CATALOG
        }
        # Umbral de activación para inicio de onset
        self.AU_ONSET_THR  = 0.12
        self.AU_APEX_THR   = 0.25
        self.AU_OFFSET_THR = 0.10

        # ── NUEVO: flujo óptico ───────────────────────────────
        self._prev_gray: Optional[np.ndarray] = None
        self._of_lk_params = dict(
            winSize=(15, 15), maxLevel=3,
            criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 10, 0.03))

        # ── NUEVO: buffer de velocidad por AU ─────────────────
        self._au_vel_prev: Dict[str, float] = {k: 0.0 for k in AU_CATALOG}
        self._au_vel_buf:  Dict[str, deque] = {
            k: deque(maxlen=5) for k in AU_CATALOG}

        # ── NUEVO: historial de emociones para supresión ──────
        self._emo_history: deque = deque(maxlen=45)   # ~1.5s
        self._supresion_grado: float = 0.0

        # ── NUEVO: guard parpadeo ─────────────────────────────
        self._blink_t: float = 0.0

        # ── NUEVO: historial de velocidad facial ──────────────
        self._vel_history: deque = deque(maxlen=10)

        # Landmarks previos
        self._lm_prev: Optional[np.ndarray] = None

        # FPS
        self._fc_analisis = 0; self._fps_a = 0.0; self._fpt_a = time.time()
        self._fc_display  = 0; self._fps_d = 0.0; self._fpt_d = time.time()

        # Texto
        self._txt_emo: str = ""

        # Último resultado
        self._ultimo: FuzzyResultado = FuzzyResultado()
        self._lock = threading.Lock()

    # ─── Propiedades ────────────────────────────────────────
    @property
    def calibrado(self):        return self._calibrado
    @property
    def calib_progreso(self):   return 1.0 if self._calibrado else min(len(self._calib_buf)/self.CALIB_N, 1.0)
    @property
    def total_micros(self):     return self._micro_n

    # ─── Procesar frame ────────────────────────────────────
    def procesar(self, frame: np.ndarray) -> FuzzyResultado:
        self._upd_fps_d()
        h, w = frame.shape[:2]
        rgb  = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        mp_r = self._mesh.process(rgb)

        res = FuzzyResultado(
            timestamp=time.time(),
            fps_display=self._fps_d,
            fps_analisis=self._fps_a,
        )

        # Flujo óptico: preparar gray para próximo frame
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)

        if not mp_r.multi_face_landmarks:
            self._prev_gray = gray.copy()
            return res

        self._upd_fps_a()
        raw = mp_r.multi_face_landmarks[0].landmark
        lm  = np.array([[p.x*w, p.y*h, p.z*w] for p in raw], dtype=np.float32)

        res.cara_detectada = True

        # Calibración
        self._calibrar(lm)
        res.calibrado = self._calibrado
        res.calib_pct = self.calib_progreso

        if not self._calibrado:
            self._prev_gray = gray.copy()
            return res

        # ── Compensación de pose ─────────────────────────────
        head_pose_ok, yaw, pitch, roll = self._check_head_pose(lm, w, h)

        # Features
        feat = self._features(lm)

        # AUs difusas raw
        aus_raw = self._calc_aus_fuzzy(lm, feat)

        # ── Filtro de parpadeo ───────────────────────────────
        now = time.time()
        if aus_raw.AU45 > 0.75:
            self._blink_t = now

        en_guard_parpadeo = (now - self._blink_t) < (self.BLINK_GUARD_MS / 1000.0)

        if en_guard_parpadeo:
            # Neutralizar AUs de sorpresa/miedo durante parpadeo
            aus_raw.AU5  = min(aus_raw.AU5,  0.05)
            aus_raw.AU1  = min(aus_raw.AU1,  0.05)
            aus_raw.AU2  = min(aus_raw.AU2,  0.05)
            aus_raw.AU26 = min(aus_raw.AU26, 0.05)

        # Suavizado EMA
        aus = self._suavizar_aus(aus_raw)

        # ── Actualizar historial de AUs y calcular fases ─────
        au_fases = self._actualizar_fases_au(aus, now)

        # ── Flujo óptico en ROIs ──────────────────────────────
        of_cejas, of_nariz = 0.0, 0.0
        if self._prev_gray is not None and head_pose_ok:
            of_cejas, of_nariz = self._calc_flujo_optico(self._prev_gray, gray, lm)

        res.aus = aus

        # Emociones difusas (Mamdani)
        emos_aus   = self._inferencia_mamdani(aus)
        emos_delta = self._emos_delta_fuzzy(feat)

        # Agregación: 65% AUs + 35% deltas
        emos_fused = {k: emos_aus.get(k,0)*0.65 + emos_delta.get(k,0)*0.35 for k in EMO_KEYS}

        # ── Coherencia FACS ───────────────────────────────────
        coherencia = self._calc_coherencia_facs(aus, emos_fused)

        # Aplicar boost de coherencia (AUs válidas amplifican, incoherentes penalizan)
        for k in EMO_KEYS:
            if k != "neutral":
                emos_fused[k] = float(np.clip(emos_fused[k] * (0.7 + 0.6 * coherencia.get(k, 0)), 0, 1))

        # Suavizado EMA
        emos_smooth = self._suavizar_emos(emos_fused)
        res.emociones = FuzzyEmociones(**emos_smooth)

        # ── Entropía emocional ────────────────────────────────
        entropia = shannon_entropy(list(emos_smooth.values()))

        # Matriz regional
        res.matriz = self._calc_matriz(aus, emos_smooth)

        # Temporal
        vel  = self._velocidad(lm)
        acel = self._aceleracion(vel)
        sim  = self._simetria_fuzzy(lm)
        duc  = self._duchenne(aus)

        # ── Asimetría AU unilateral (desprecio/supresión) ─────
        asim_au, asim_flag = self._asimetria_unilateral(lm, aus)

        # ── Detección de microexpresión mejorada ─────────────
        micro = self._micro_fuzzy_v5(emos_smooth, vel, acel, au_fases,
                                     of_cejas, of_nariz, asim_flag,
                                     en_guard_parpadeo, head_pose_ok)

        # ── Detección de supresión ────────────────────────────
        self._emo_history.append((now, dict(emos_smooth), micro.grado))
        supresion = self._detectar_supresion()

        # ── Coherencia global (media sobre emociones activas) ─
        coh_global = float(np.mean(list(coherencia.values()))) if coherencia else 0.0

        res.temporal = FuzzyTemporal(
            velocidad=vel, aceleracion=acel,
            simetria=sim, asimetria=1.0-sim,
            asimetria_au=asim_au,
            autentica=(duc>0.5 or sim>0.7),
            duchenne=duc, micro=micro,
            entropia=entropia,
            supresion_grado=supresion,
            of_cejas=of_cejas, of_nariz=of_nariz,
            head_pose_ok=head_pose_ok,
            coherencia_facs=coh_global,
        )

        # Fusión texto
        if self._txt_emo:
            res.texto_emo  = self._txt_emo
            res.fusion_emo, res.fusion_grado = self._fusionar(emos_smooth)

        self._lm_prev  = lm.copy()
        self._prev_gray = gray.copy()
        return res

    # ═══════════════════════════════════════════════════════
    #  MEJORA 1: SEGMENTACIÓN ONSET–APEX–OFFSET
    # ═══════════════════════════════════════════════════════
    def _actualizar_fases_au(self, aus: FuzzyAUs, now: float) -> Dict[str, AUEstado]:
        """
        Actualiza la máquina de estados de fase para cada AU.
        Retorna el estado actualizado por AU.
        """
        au_dict = aus.dict()

        for au_code in AU_CATALOG:
            val   = au_dict.get(au_code, 0.0)
            estado = self._au_estados[au_code]
            hist   = self._au_history[au_code]
            hist.append((now, val))

            # Velocidad instantánea de esta AU
            if len(hist) >= 2:
                dt  = hist[-1][0] - hist[-2][0] + 1e-9
                vel = (hist[-1][1] - hist[-2][1]) / dt
            else:
                vel = 0.0

            # ── Máquina de estados ──────────────────────────
            if estado.fase == AUFase.REPOSO:
                if val >= self.AU_ONSET_THR and vel > 0:
                    estado.fase      = AUFase.ONSET
                    estado.t_inicio  = now
                    estado.vel_onset = vel

            elif estado.fase == AUFase.ONSET:
                if val >= self.AU_APEX_THR:
                    estado.fase    = AUFase.APEX
                    estado.t_apex  = now
                    estado.val_apex = val
                elif vel < 0 and val < self.AU_ONSET_THR:
                    # Subió y bajó sin llegar a apex → micro candidato
                    estado.fase = AUFase.REPOSO

            elif estado.fase == AUFase.APEX:
                if vel < -0.5 and val < self.AU_APEX_THR * 1.2:
                    estado.fase     = AUFase.OFFSET
                    estado.t_offset = now
                    estado.vel_offset = abs(vel)

            elif estado.fase == AUFase.OFFSET:
                if val <= self.AU_OFFSET_THR:
                    dur_total_ms = (now - estado.t_inicio) * 1000
                    estado.dur_total = dur_total_ms
                    # Clasificar como microexpresión
                    onset_ms  = (estado.t_apex - estado.t_inicio) * 1000
                    offset_ms = (now - estado.t_offset) * 1000
                    estado.es_micro = (
                        dur_total_ms < 500 and
                        onset_ms     < 200 and
                        offset_ms    < 200 and
                        estado.val_apex > 0.20
                    )
                    estado.fase = AUFase.REPOSO

        return self._au_estados

    # ═══════════════════════════════════════════════════════
    #  MEJORA 2: FLUJO ÓPTICO EN ROIs
    # ═══════════════════════════════════════════════════════
    def _calc_flujo_optico(self, prev_gray, curr_gray, lm) -> Tuple[float, float]:
        """
        Calcula flujo óptico denso en regiones de cejas y nariz.
        Retorna (magnitud_cejas, magnitud_nariz) normalizada [0-1].
        """
        try:
            def roi_mag(pts_idx):
                pts = np.array([[int(lm[i,0]), int(lm[i,1])] for i in pts_idx
                                if 0 <= int(lm[i,0]) < prev_gray.shape[1]
                                and 0 <= int(lm[i,1]) < prev_gray.shape[0]], dtype=np.float32)
                if len(pts) < 4:
                    return 0.0
                x1 = max(int(pts[:,0].min()) - 8, 0)
                y1 = max(int(pts[:,1].min()) - 8, 0)
                x2 = min(int(pts[:,0].max()) + 8, prev_gray.shape[1]-1)
                y2 = min(int(pts[:,1].max()) + 8, prev_gray.shape[0]-1)
                if x2 <= x1 or y2 <= y1:
                    return 0.0
                roi_p = prev_gray[y1:y2, x1:x2]
                roi_c = curr_gray[y1:y2, x1:x2]
                if roi_p.size == 0 or roi_c.size == 0:
                    return 0.0
                flow = cv2.calcOpticalFlowFarneback(
                    roi_p, roi_c, None,
                    pyr_scale=0.5, levels=2, winsize=8,
                    iterations=2, poly_n=5, poly_sigma=1.1, flags=0)
                mag = np.sqrt(flow[...,0]**2 + flow[...,1]**2)
                return float(np.clip(np.mean(mag) / 3.0, 0, 1))

            of_cejas = (roi_mag(LM.ROI_CEJA_L) + roi_mag(LM.ROI_CEJA_R)) / 2
            of_nariz  = roi_mag(LM.ROI_NARIZ)
            return of_cejas, of_nariz
        except Exception:
            return 0.0, 0.0

    # ═══════════════════════════════════════════════════════
    #  MEJORA 3: ACELERACIÓN FACIAL
    # ═══════════════════════════════════════════════════════
    def _aceleracion(self, vel: float) -> float:
        """Derivada segunda de la velocidad facial."""
        self._vel_history.append(vel)
        if len(self._vel_history) < 3:
            return 0.0
        v_arr = list(self._vel_history)
        acel  = abs(v_arr[-1] - v_arr[-3]) / 2.0
        return float(np.clip(acel / 5.0, 0, 1))

    # ═══════════════════════════════════════════════════════
    #  MEJORA 4: ASIMETRÍA UNILATERAL
    # ═══════════════════════════════════════════════════════
    def _asimetria_unilateral(self, lm, aus: FuzzyAUs) -> Tuple[float, bool]:
        """
        Detecta si AU12 (sonrisa) se activa unilateralmente.
        Un disparo unilateral súbito es indicador de desprecio/supresión.
        Retorna (grado_asimetría, flag_asimétrica).
        """
        try:
            nx = lm[LM.NOSE_TIP, 0]
            # Altura de comisuras relativa al centro
            l_h = lm[LM.MOUTH_L, 1]
            r_h = lm[LM.MOUTH_R, 1]
            # Distancia horizontal de comisuras al centro
            l_d = abs(lm[LM.MOUTH_L, 0] - nx)
            r_d = abs(lm[LM.MOUTH_R, 0] - nx)
            # Asimetría normalizada
            asim = abs(l_d - r_d) / (max(l_d, r_d) + 1e-5)
            asim_v = abs(l_h - r_h) / (lm[LM.CHIN, 1] - lm[LM.NOSE_TIP, 1] + 1e-5)
            grado = float(np.clip((asim + asim_v) / 2.0, 0, 1))
            # Flag si hay asimetría significativa con AU12 activa
            flag = (grado > 0.15 and aus.AU12 > 0.20)
            return grado, flag
        except Exception:
            return 0.0, False

    # ═══════════════════════════════════════════════════════
    #  MEJORA 5: COHERENCIA FACS
    # ═══════════════════════════════════════════════════════
    def _calc_coherencia_facs(self, aus: FuzzyAUs, emos: dict) -> Dict[str, float]:
        """
        Valida que las AUs activas coincidan con patrones FACS reales.
        Retorna grado de coherencia por emoción [0-1].
        """
        au_d = aus.dict()
        coh  = {}
        for emo, pattern in FACS_PATTERNS.items():
            if emo == "neutral" or emo == "desprecio":
                continue
            vals = [au_d.get(au, 0.0) for au, _ in pattern]
            # Coherencia = media ponderada de AUs del patrón activas
            pesos = [p for _, p in pattern]
            score = sum(v * p for v, p in zip(vals, pesos)) / (sum(pesos) + 1e-6)
            coh[emo] = float(np.clip(score, 0, 1))
        return coh

    # ═══════════════════════════════════════════════════════
    #  MEJORA 6: ENTROPÍA + SUPRESIÓN EMOCIONAL
    # ═══════════════════════════════════════════════════════
    def _detectar_supresion(self) -> float:
        """
        Detecta supresión emocional:
        patrón = micro fuerte → neutralización rápida posterior.
        Retorna grado de supresión [0-1].
        """
        if len(self._emo_history) < 15:
            return 0.0
        try:
            hist = list(self._emo_history)
            # Buscar pico de micro reciente
            micro_peak = max((g for _, _, g in hist[-10:]), default=0)
            if micro_peak < 0.25:
                return 0.0
            # Después del pico, ¿aumentó el neutral rápido?
            recent_neutral = np.mean([e.get("neutral", 0) for _, e, _ in hist[-5:]])
            prev_neutral   = np.mean([e.get("neutral", 0) for _, e, _ in hist[-15:-8]])
            neutralizacion = recent_neutral - prev_neutral
            supresion = float(np.clip(micro_peak * neutralizacion * 3.0, 0, 1))
            # EMA de supresión para suavizar
            self._supresion_grado = 0.3 * supresion + 0.7 * self._supresion_grado
            return self._supresion_grado
        except Exception:
            return 0.0

    # ═══════════════════════════════════════════════════════
    #  MICROEXPRESIÓN FUZZY v5 — integra todas las mejoras
    # ═══════════════════════════════════════════════════════
    def _micro_fuzzy_v5(self, emos: dict, vel: float, acel: float,
                        au_fases: Dict[str, AUEstado],
                        of_cejas: float, of_nariz: float,
                        asim_flag: bool, en_parpadeo: bool,
                        head_pose_ok: bool) -> MicroGrado:
        """
        Microexpresión mejorada v5:
        - Segmentación de fase (onset/apex/offset)
        - Confirmación por flujo óptico
        - Aceleración como criterio
        - Filtro de parpadeo
        - Filtro de pose
        """
        dom = max(emos, key=emos.get)
        val = emos[dom]
        now = time.time()

        # Guards
        if en_parpadeo or not head_pose_ok:
            return MicroGrado(grado=0.0, emocion=dom, fase="guardado")

        if (now - self._micro_cd) < self.MICRO_CD:
            return MicroGrado(grado=0.0, emocion=dom)

        # ── Detección por fase AU ─────────────────────────
        micro_au_count = sum(1 for estado in au_fases.values() if estado.es_micro)
        grado_fases    = float(np.clip(micro_au_count / 3.0, 0, 1))

        # ── Grado por velocidad y aceleración ─────────────
        grado_vel  = fuzzy_trap(vel,  1.0, 2.5, 8.0, 15.0)
        grado_acel = fuzzy_trap(acel, 0.1, 0.2, 0.7, 1.0)
        grado_emo  = fuzzy_trap(val,  0.25, 0.40, 0.85, 1.0)

        # ── Confirmación flujo óptico ──────────────────────
        grado_of   = s_norm_max(of_cejas, of_nariz)
        of_confirma = grado_of > 0.15

        # ── Grado combinado ───────────────────────────────
        # La aceleración y las fases son los criterios más fuertes
        grado_cinetico = s_norm_max(
            t_norm_min(grado_vel, grado_acel),
            grado_fases
        )
        grado_micro = t_norm_min(grado_cinetico, grado_emo)

        # Boost si flujo óptico confirma
        if of_confirma:
            grado_micro = float(np.clip(grado_micro * 1.3, 0, 1))

        # ── Duración (igual que v4 pero reforzado) ─────────
        fase_actual = "reposo"
        if val > 0.32 and vel > 1.5 and dom != "neutral":
            if self._micro_t0 is None:
                self._micro_t0 = now
            dur_ms = (now - self._micro_t0) * 1000
            grado_dur = fuzzy_trap(dur_ms, 30, 50, 250, 500)
            grado_final = t_norm_min(grado_micro, grado_dur) if grado_dur > 0 else 0.0

            # Determinar fase
            if dur_ms < 80:
                fase_actual = "onset"
            elif dur_ms < 300:
                fase_actual = "apex"
            else:
                fase_actual = "offset"

            if dur_ms > 40 and self._micro_last != dom and grado_final > 0.20:
                self._micro_n   += 1
                self._micro_last = dom
                self._micro_cd   = now
                self._micro_t0   = None

                return MicroGrado(
                    detectada=True, grado=grado_final,
                    emocion=dom, duracion_ms=dur_ms,
                    velocidad=vel, aceleracion=acel,
                    fase=fase_actual,
                    confirmado_of=of_confirma,
                    suprimida=False,        # se evalúa a posteriori
                    asimetrica=asim_flag,
                )
        else:
            self._micro_t0 = None

        return MicroGrado(
            detectada=False, grado=grado_micro * 0.3,
            emocion=dom, velocidad=vel, aceleracion=acel,
            fase=fase_actual, confirmado_of=of_confirma,
            asimetrica=asim_flag,
        )

    # ═══════════════════════════════════════════════════════
    #  COMPENSACIÓN DE POSE
    # ═══════════════════════════════════════════════════════
    def _check_head_pose(self, lm, w, h) -> Tuple[bool, float, float, float]:
        """
        Estima yaw, pitch, roll aproximados de la cabeza.
        Retorna (ok, yaw, pitch, roll) — ok=True si la cabeza es estable.
        """
        try:
            nose    = lm[LM.NOSE_TIP, :2]
            l_eye   = lm[LM.L_EYE_OUT, :2]
            r_eye   = lm[LM.R_EYE_OUT, :2]
            chin    = lm[LM.CHIN, :2]
            l_ear_p = lm[234, :2]  # punto lateral izquierdo
            r_ear_p = lm[454, :2]  # punto lateral derecho

            # Roll: ángulo de la línea entre ojos
            dx = r_eye[0] - l_eye[0] + 1e-6
            dy = r_eye[1] - l_eye[1]
            roll = float(np.degrees(np.arctan2(dy, dx)))

            # Yaw aprox: asimetría de distancias laterales
            d_l = abs(nose[0] - l_ear_p[0])
            d_r = abs(nose[0] - r_ear_p[0])
            yaw_ratio = (d_r - d_l) / (d_l + d_r + 1e-6)
            yaw = float(np.degrees(np.arcsin(np.clip(yaw_ratio, -1, 1))))

            # Pitch aprox: posición vertical de la nariz respecto a ojos/mentón
            eye_mid_y  = (l_eye[1] + r_eye[1]) / 2
            face_h     = chin[1] - eye_mid_y + 1e-6
            pitch_ratio = (nose[1] - eye_mid_y) / face_h - 0.45
            pitch       = float(np.degrees(np.arcsin(np.clip(pitch_ratio * 2, -1, 1))))

            ok = (abs(yaw) < self.MAX_HEAD_ROT and
                  abs(pitch) < self.MAX_HEAD_ROT and
                  abs(roll) < self.MAX_HEAD_ROT * 1.5)
            return ok, yaw, pitch, roll
        except Exception:
            return True, 0.0, 0.0, 0.0

    # ═══════════════════════════════════════════════════════
    #  CALIBRACIÓN
    # ═══════════════════════════════════════════════════════
    def _calibrar(self, lm):
        if self._calibrado: return
        self._calib_buf.append(lm.copy())
        if len(self._calib_buf) >= self.CALIB_N:
            self._bl_lm   = np.mean(self._calib_buf, axis=0).astype(np.float32)
            self._bl_feat = self._features_raw(self._bl_lm)
            self._calibrado = True

    # ═══════════════════════════════════════════════════════
    #  HELPERS GEOMÉTRICOS
    # ═══════════════════════════════════════════════════════
    @staticmethod
    def _ear(lm, idx):
        p = [lm[i,:2] for i in idx]
        A = np.linalg.norm(p[1]-p[5])
        B = np.linalg.norm(p[2]-p[4])
        C = np.linalg.norm(p[0]-p[3])
        return (A+B)/(2*C+1e-6)

    @staticmethod
    def _d(lm, a, b): return float(np.linalg.norm(lm[a,:2]-lm[b,:2]))

    def _features_raw(self, lm):
        ipd = max(self._d(lm,LM.L_IRIS,LM.R_IRIS), self._d(lm,LM.L_EYE_OUT,LM.R_EYE_OUT), 1.0)
        ear_l = self._ear(lm, LM.L_EYE)
        ear_r = self._ear(lm, LM.R_EYE)
        brow_l = np.mean([lm[i,1] for i in LM.L_BROW])
        brow_r = np.mean([lm[i,1] for i in LM.R_BROW])
        eye_l_y = lm[LM.L_EYE_OUT,1]; eye_r_y = lm[LM.R_EYE_OUT,1]
        return dict(
            ipd=ipd, ear_l=ear_l, ear_r=ear_r, ear=(ear_l+ear_r)/2,
            brow_h=((eye_l_y-brow_l)+(eye_r_y-brow_r))/2/ipd,
            brow_dist=self._d(lm,LM.L_BROW_IN,LM.R_BROW_IN)/ipd,
            mouth_w=self._d(lm,LM.MOUTH_L,LM.MOUTH_R)/ipd,
            mouth_h=self._d(lm,LM.LIP_TOP,LM.LIP_BOT)/ipd,
            nose_w=self._d(lm,LM.NOSE_L,LM.NOSE_R)/ipd,
            cheek_h=(lm[LM.CHEEK_L,1]-lm[LM.L_EYE_OUT,1])/ipd,
        )

    def _features(self, lm):
        raw = self._features_raw(lm)
        bl  = self._bl_feat
        f   = dict(raw)
        f["d_ear"]       = raw["ear"]       - bl["ear"]
        f["d_brow_h"]    = raw["brow_h"]    - bl["brow_h"]
        f["d_brow_dist"] = raw["brow_dist"] - bl["brow_dist"]
        f["d_mouth_w"]   = raw["mouth_w"]   - bl["mouth_w"]
        f["d_mouth_h"]   = raw["mouth_h"]   - bl["mouth_h"]
        f["d_cheek_h"]   = raw["cheek_h"]   - bl["cheek_h"]
        f["d_nose_w"]    = raw["nose_w"]    - bl["nose_w"]
        return f

    # ═══════════════════════════════════════════════════════
    #  AUs DIFUSAS
    # ═══════════════════════════════════════════════════════
    def _calc_aus_fuzzy(self, lm, f) -> FuzzyAUs:
        bl  = self._bl_lm
        c   = lambda v: float(np.clip(v, 0, 1))
        ipd = f["ipd"]

        au1 = fuzzy_trap(f["d_brow_h"], 0.005, 0.015, 0.06, 0.10)
        bl_out = (bl[LM.L_BROW_OUT,1]+bl[LM.R_BROW_OUT,1])/2/ipd
        cu_out = (lm[LM.L_BROW_OUT,1]+lm[LM.R_BROW_OUT,1])/2/ipd
        d_out  = bl_out - cu_out
        au2 = fuzzy_trap(d_out, 0.005, 0.015, 0.07, 0.12)
        d_bd = bl[LM.L_BROW_IN,0]/ipd - lm[LM.L_BROW_IN,0]/ipd + \
               lm[LM.R_BROW_IN,0]/ipd - bl[LM.R_BROW_IN,0]/ipd
        au4 = fuzzy_trap(d_bd, 0.003, 0.010, 0.05, 0.09)
        au5 = fuzzy_trap(f["d_ear"], 0.008, 0.020, 0.08, 0.14)
        au6 = fuzzy_trap(-f["d_cheek_h"], 0.005, 0.015, 0.06, 0.10)
        au7 = fuzzy_trap(-f["d_ear"], 0.005, 0.012, 0.05, 0.09)
        au9 = fuzzy_trap(f["d_nose_w"], 0.005, 0.015, 0.06, 0.10)
        bl_nlt = self._d(bl,LM.NOSE_TIP,LM.LIP_TOP2)/ipd
        cu_nlt = self._d(lm,LM.NOSE_TIP,LM.LIP_TOP2)/ipd
        au10 = fuzzy_trap(bl_nlt-cu_nlt, 0.005, 0.015, 0.06, 0.10)
        au12 = fuzzy_trap(f["d_mouth_w"], 0.008, 0.020, 0.08, 0.15)
        bl_cy = (bl[LM.MOUTH_L,1]+bl[LM.MOUTH_R,1])/2/ipd
        cu_cy = (lm[LM.MOUTH_L,1]+lm[LM.MOUTH_R,1])/2/ipd
        au15 = fuzzy_trap(cu_cy-bl_cy, 0.005, 0.012, 0.05, 0.09)
        bl_ch = (bl[LM.CHIN,1]-bl[LM.LIP_BOT2,1])/ipd
        cu_ch = (lm[LM.CHIN,1]-lm[LM.LIP_BOT2,1])/ipd
        au17 = fuzzy_trap(bl_ch-cu_ch, 0.004, 0.012, 0.05, 0.09)
        au20 = fuzzy_trap(f["d_mouth_w"], 0.006, 0.016, 0.07, 0.12)
        au23 = fuzzy_trap(-f["d_mouth_h"], 0.004, 0.012, 0.05, 0.09)
        au24 = fuzzy_trap(-f["d_mouth_h"], 0.005, 0.015, 0.06, 0.11)
        au25 = fuzzy_trap(f["d_mouth_h"], 0.006, 0.016, 0.07, 0.13)
        au26 = fuzzy_trap(f["d_mouth_h"], 0.008, 0.020, 0.09, 0.16)
        au27 = fuzzy_trap(f["d_mouth_h"], 0.012, 0.025, 0.12, 0.20)
        au43 = fuzzy_trap(-f["d_ear"], 0.020, 0.040, 0.15, 0.30) if f["d_ear"]<-0.015 else 0.0
        au45 = 1.0 if au43 > 0.75 else 0.0

        return FuzzyAUs(AU1=au1,AU2=au2,AU4=au4,AU5=au5,AU6=au6,
                        AU7=au7,AU9=au9,AU10=au10,AU12=au12,AU15=au15,
                        AU17=au17,AU20=au20,AU23=au23,AU24=au24,
                        AU25=au25,AU26=au26,AU27=au27,AU43=au43,AU45=au45)

    def _suavizar_aus(self, aus: FuzzyAUs) -> FuzzyAUs:
        d = aus.dict()
        for k in d:
            self._ema_aus[k] = self.EMA_ALPHA*d[k] + (1-self.EMA_ALPHA)*self._ema_aus.get(k,0)
            d[k] = self._ema_aus[k]
        return FuzzyAUs(**{k.replace(".","_"): v for k,v in d.items()})

    # ═══════════════════════════════════════════════════════
    #  INFERENCIA MAMDANI
    # ═══════════════════════════════════════════════════════
    def _inferencia_mamdani(self, aus: FuzzyAUs) -> dict:
        a = aus
        r_fel1 = t_norm_min(a.AU12, a.AU6)
        r_fel2 = a.AU12 * 0.5
        felicidad = s_norm_max(r_fel1, r_fel2)
        r_tri1 = t_norm_min(t_norm_min(a.AU1, a.AU4), a.AU15)
        r_tri2 = t_norm_min(a.AU17, a.AU15)
        tristeza = s_norm_max(r_tri1, r_tri2) * 0.9
        r_ira1 = t_norm_min(t_norm_min(a.AU4, a.AU7), a.AU23)
        r_ira2 = t_norm_min(a.AU4, a.AU24)
        r_ira3 = t_norm_min(a.AU4, a.AU7)          # cejas bajas + párpados tensos
        r_ira4 = a.AU4 * 0.6                        # solo cejas bajas ya sugiere ira
        n_activas = sum(1 for v in [a.AU4,a.AU7,a.AU23,a.AU24] if v>0.10)
        factor_ira = 1.0 if n_activas >= 2 else 0.55  # antes 0.2 → ahora 0.55
        ira = s_norm_max(s_norm_max(r_ira1, r_ira2), s_norm_max(r_ira3, r_ira4)) * factor_ira
        r_mie1 = t_norm_min(t_norm_min(a.AU1, a.AU2), a.AU20)
        r_mie2 = t_norm_min(a.AU5, a.AU26)
        miedo = s_norm_max(r_mie1, r_mie2)
        r_asc1 = t_norm_min(a.AU9, a.AU15)
        r_asc2 = t_norm_min(a.AU9, a.AU23)
        asco = s_norm_max(r_asc1, r_asc2)
        r_sor1 = t_norm_min(t_norm_min(a.AU1+a.AU2, a.AU5), a.AU26)
        r_sor2 = t_norm_min(a.AU27, a.AU5)
        sorpresa = s_norm_max(r_sor1, r_sor2)
        max_no_neutral = max(felicidad,tristeza,ira,miedo,asco,sorpresa)
        neutral = max(0.0, 1.0 - max_no_neutral * 1.8)
        c = lambda v: float(np.clip(v, 0, 1))
        return {k: c(v) for k,v in zip(EMO_KEYS,
                [felicidad,tristeza,ira,miedo,asco,sorpresa,neutral])}

    def _emos_delta_fuzzy(self, f: dict) -> dict:
        scores = {k: 0.0 for k in EMO_KEYS}
        d_e = f["d_ear"]; d_bh = f["d_brow_h"]
        d_mw = f["d_mouth_w"]; d_mh = f["d_mouth_h"]
        d_bd = f["d_brow_dist"]; d_ch = f["d_cheek_h"]
        scores["sorpresa"] = fuzzy_trap(d_bh + d_e*0.5 + d_mh*0.5, 0.015, 0.035, 0.12, 0.20)
        scores["felicidad"] = fuzzy_trap(d_mw - d_ch*0.3, 0.010, 0.025, 0.10, 0.18)
        scores["tristeza"]  = fuzzy_gauss(min(-d_mw, -d_bh), 0.025, 0.015)
        scores["ira"]       = fuzzy_trap(-d_bd - d_bh*0.5, 0.006, 0.014, 0.06, 0.12) * (1.0 if d_e < 0 else 0.55)
        scores["miedo"]     = fuzzy_trap(d_mw + d_e*0.4, 0.008, 0.020, 0.08, 0.14) * (1.0 if d_bh > 0 else 0.3)
        scores["asco"]      = fuzzy_trap(f["d_nose_w"] + d_mh*0.3, 0.005, 0.015, 0.06, 0.10)
        max_v = max(scores.values())
        scores["neutral"] = max(0.0, 1.0 - max_v*2)
        c = lambda v: float(np.clip(v,0,1))
        return {k: c(v) for k,v in scores.items()}

    def _suavizar_emos(self, emos: dict) -> dict:
        for k in EMO_KEYS:
            self._ema[k] = self.EMA_ALPHA*emos.get(k,0) + (1-self.EMA_ALPHA)*self._ema[k]
        return {k: float(np.clip(self._ema[k],0,1)) for k in EMO_KEYS}

    def _calc_matriz(self, aus: FuzzyAUs, emos: dict) -> MatrizRegional:
        M = MatrizRegional()
        au_dict = aus.dict()
        for au_code, info in AU_CATALOG.items():
            au_val  = au_dict.get(au_code, 0.0)
            region  = info["region"]
            contrib = info["emociones"]
            reg_dict = getattr(M, region, {})
            for emo, peso in contrib.items():
                if emo == "todas":
                    for e in EMO_KEYS:
                        reg_dict[e] = max(reg_dict.get(e, 0), au_val*peso)
                else:
                    reg_dict[emo] = max(reg_dict.get(emo, 0), au_val*peso)
            setattr(M, region, reg_dict)
        return M

    def _velocidad(self, lm) -> float:
        if self._lm_prev is None: return 0.0
        pts = [33,263,1,61,291,152,70,300,159,386,107,336,13,14]
        deltas = [np.linalg.norm(lm[i,:2]-self._lm_prev[i,:2]) for i in pts]
        return float(np.mean(deltas))

    def _simetria_fuzzy(self, lm) -> float:
        nx = lm[LM.NOSE_TIP,0]
        lm_ = abs(lm[LM.MOUTH_L,0]-nx); rm_ = abs(lm[LM.MOUTH_R,0]-nx)
        ms  = 1.0 - abs(lm_-rm_)/(max(lm_,rm_)+1e-5)
        el  = self._ear(lm,LM.L_EYE); er = self._ear(lm,LM.R_EYE)
        es  = 1.0 - abs(el-er)/(max(el,er)+1e-5)
        lb  = lm[LM.L_BROW_OUT,1]; rb = lm[LM.R_BROW_OUT,1]
        ref = lm[LM.NOSE_TIP,1]
        bs  = float(np.clip(1.0-abs((ref-lb)-(ref-rb))*8/lm[LM.NOSE_TIP,1],0,1))
        return float(np.clip(ms*0.45+es*0.30+bs*0.25,0,1))

    def _duchenne(self, aus: FuzzyAUs) -> float:
        return float(np.clip(t_norm_min(aus.AU6, aus.AU12) * 1.5 + aus.AU1*0.1, 0, 1))

    def set_texto(self, texto: str) -> str:
        t  = texto.lower()
        sc = {k: sum(1 for w in ws if w in t) for k,ws in TEXTO_KW.items()}
        total = sum(sc.values())
        if not total: self._txt_emo=""; return ""
        self._txt_emo = max(sc, key=sc.get)
        return self._txt_emo

    def _fusionar(self, emos: dict) -> Tuple[str, float]:
        if not self._txt_emo: return max(emos,key=emos.get), 1.0
        cam_dom = max(emos,key=emos.get)
        txt_val = emos.get(self._txt_emo, 0)
        fused = {k: emos.get(k,0)*0.6+(1.0 if k==self._txt_emo else 0)*0.4 for k in EMO_KEYS}
        dom = max(fused, key=fused.get)
        grado_concordancia = 1.0 if dom==cam_dom else 0.5 - abs(emos.get(dom,0)-txt_val)*0.5
        return dom, float(np.clip(grado_concordancia,0,1))

    def reset(self):
        self._calib_buf.clear()
        self._bl_lm=self._bl_feat=None
        self._calibrado=False
        self._micro_n=0
        self._ema={k:0.0 for k in EMO_KEYS}
        self._ema_aus={k:0.0 for k in AU_CATALOG}
        self._au_history={k: deque(maxlen=self.AU_BUF_LEN) for k in AU_CATALOG}
        self._au_estados={k: AUEstado() for k in AU_CATALOG}
        self._emo_history.clear()
        self._vel_history.clear()
        self._supresion_grado=0.0
        self._blink_t=0.0
        self._prev_gray=None
        self._lm_prev=None
        print("[RESET v5] Recalibrando con motor mejorado...")

    def _upd_fps_a(self):
        self._fc_analisis+=1
        n=time.time()
        if n-self._fpt_a>=1.0:
            self._fps_a=self._fc_analisis/(n-self._fpt_a)
            self._fc_analisis=0;self._fpt_a=n

    def _upd_fps_d(self):
        self._fc_display+=1
        n=time.time()
        if n-self._fpt_d>=1.0:
            self._fps_d=self._fc_display/(n-self._fpt_d)
            self._fc_display=0;self._fpt_d=n