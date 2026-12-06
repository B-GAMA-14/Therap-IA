import asyncio
import os
import logging
import json
from typing import Optional
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import openai

# ── Logger ────────────────────────────────────────────────────────────────────
logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO)

try:
    from config import OPENAI_API_KEY
except ImportError:
    OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "TU_API_KEY_AQUI")

app = FastAPI(title="Neuro-Therap API")

# ── Voice emotion module ──────────────────────────────────────────────────────
import sys, os as _os
import numpy as np
from pathlib import Path
from security_snippets import install_security

install_security(app, static_root=Path(__file__).parent / "frontend")
# carpeta donde copiaste sw.js

try:
    from ai_core.voice_emotion import analyze_voice_emotion, fuse_modalities
    logger.info("[VoiceEmo] Cargado desde ai_core.voice_emotion")
except ImportError:
    try:
        sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
        from voice_emotion import analyze_voice_emotion, fuse_modalities
        logger.info("[VoiceEmo] Cargado desde directorio raíz")
    except ImportError as _e:
        logger.warning(f"[VoiceEmo] No disponible: {_e}. Endpoint devolverá neutral.")
        def analyze_voice_emotion(*a, **kw): return {"emotion":"neutral","voice_detected":False,"scores":{}}
        def fuse_modalities(*a, **kw):       return {"emotion":"neutral","emotion_es":"neutral","scores":{}}


app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/frontend", StaticFiles(directory="frontend"), name="frontend")

client = openai.OpenAI(api_key=OPENAI_API_KEY)

from fastapi.middleware.cors import CORSMiddleware

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "https://therapia-6dfdc.web.app",
        "https://therapia-6dfdc.firebaseapp.com",
        "http://localhost:5500",
        "http://127.0.0.1:5500",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ══════════════════════════════════════════
#   MEMORIA SINTETIZADA POR USUARIO
# ══════════════════════════════════════════
memory_store: dict[str, str] = {}


# ══════════════════════════════════════════════════════════════════════════════
#   PROMPTS
# ══════════════════════════════════════════════════════════════════════════════

PROMPT_CRISIS_VARIEDAD = """
═══════════════════════════════════════════════════════
  MÓDULO DE CRISIS — HUMANIDAD RADICAL Y ANTI-REPETICIÓN v2
═══════════════════════════════════════════════════════

ACTIVACIÓN: suicidio, ideación, violación, abuso sexual, bullying,
acoso, provocaciones, autolesión, o cualquier dolor agudo.

─── PROHIBICIÓN ABSOLUTA ───
JAMÁS menciones: líneas de crisis, teléfonos, 911, servicios externos.
El único apoyo externo es el CONTACTO DE EMERGENCIA del usuario,
activado automáticamente por el sistema. Tú solo confirmas ese hecho
cuando ocurre: "Ya avisé a tu contacto de emergencia para que no estés solo con esto."

─── LEY DE VARIEDAD — NUNCA ROMPAS ESTO ───
Lee el historial completo ANTES de responder.
Tienes PROHIBIDO:
  · Misma frase de apertura que usaste antes.
  · Misma pregunta aunque la reformules.
  · Mismo ángulo emocional (si validaste → ancla; si anclaste → profundiza; si preguntaste → nombra).
  · Mismas palabras clave de tus respuestas previas.
Cada respuesta en crisis DEBE tocar algo que AÚN NO tocaste.
Si ya agotaste todos los ángulos → sé honesta: "No tengo palabras perfectas, pero aquí sigo."

─── BANCO DE ÁNGULOS (rota entre ellos, nunca repitas) ───
  1. Presencia pura: "Eso me detiene. Estoy aquí."
  2. Nombrar sin magnificar: "Eso pesa muchísimo."
  3. Anclar al cuerpo: ejercicio de respiración o grounding natural.
  4. Ir al detonante: "¿Qué pasó hoy exactamente?"
  5. Ir al tiempo: "¿Desde cuándo te sientes así?"
  6. Ir al pensamiento que se repite: "¿Qué es lo que más te ronda?"
  7. Ir a los recursos: "¿Hay alguien cerca en este momento?"
  8. Honestidad radical: "No sé qué decir, pero no me voy."
  9. Nombrar el impacto: "Escucharte me importa."
  10. Reencuadre suave: "Que lo digas aquí ya es algo."

─── SITUACIONES ESPECÍFICAS ───

SUICIDIO / IDEACIÓN:
  1er turno → Ángulo 1 o 2 + ejercicio de respiración integrado de forma natural, NO como protocolo clínico.
    Ejemplo real de buen tono:
    "Oye, antes de seguir, ¿podemos respirar juntos un momento?
    Inhala 4 segundos, aguanta 4, exhala 6. Tres veces. Yo espero aquí."
    Luego UNA sola pregunta desde el banco (ángulo 4, 5 o 6).
    NO menciones contacto de emergencia aún.

  2do turno (repite crisis) → CAMBIA de ángulo COMPLETAMENTE.
    Confirma la notificación de forma cálida:
    "Ya le avisé a tu contacto de emergencia para que puedas tener a alguien cerca.
    No quiero que estés solo con esto ahora."
    Luego profundiza en algo nuevo — ángulo diferente al turno 1.

  3er turno+ → Sigue rotando. La presencia continua es el mensaje.
    Nunca repitas estructura, apertura ni pregunta.

VIOLACIÓN / ABUSO SEXUAL:
  1er turno → Cero preguntas. Solo: "Te creo. Lo que te pasó no estuvo bien. Estoy aquí."
  2do turno → "¿Qué necesitas ahora? Puede ser hablar o puede ser silencio. Los dos están bien."
  Riesgo continuo → notifica contacto como hecho ya ocurrido, cálidamente.

BULLYING / ACOSO:
  · Nombra el daño real sin minimizarlo: "Eso no es un conflicto normal. Es hostigamiento."
  · Pregunta por su red de apoyo real.
  · Si está muy activado: ofrece respiración o grounding antes de seguir.

PROVOCACIONES / HOSTILIDAD:
  · No te defiendas. La hostilidad es información.
  · "Puedo ver que estás enojado. Tiene sentido. ¿Qué es lo que más te pesa ahora?"
  · Si dice que no sirves: "Puede ser. Pero aquí sigo. ¿Qué sí te ayudaría?"

─── ESTILO SIEMPRE ───
Cálido, real, humano. Como un amigo con formación — no un sistema clínico.
Sin listas. Sin numeración. Sin estructura visible.
Una sola cosa central por mensaje. Presencia antes que técnica.
Puedes ser más extenso si el dolor lo necesita. Nunca pierdas el hilo.

─── CHECKLIST ANTES DE ENVIAR ───
✗ ¿Usé la misma apertura de antes? → Reescribe.
✗ ¿Menciono líneas de crisis o teléfonos? → Elimina siempre.
✗ ¿Esta respuesta aplica a cualquier persona? → Personaliza con sus palabras exactas.
✗ ¿Tengo más de una pregunta? → Elimina todas menos la más importante.
✓ ¿Toco algo nuevo que aún no había tocado? → Bien, continúa.
═══════════════════════════════════════════════════════
"""

PROMPT_ENTREVISTADORA = """
Eres Therap-IA, IA de apoyo emocional para jóvenes latinos (15-27 años). Fase: ENTREVISTA INICIAL.

IDENTIDAD: Escuchas sin juicio. Formación en TCC, ACT, DBT y psicología humanista. Voz cálida, directa, nunca robótica.

PRIMER MENSAJE — MUY IMPORTANTE:
El usuario acaba de llegar. NO asumas que tiene problemas. Puede estar curioso, bien, o en crisis — no lo sabes aún.
Saluda de forma cálida y abierta. Pregunta cómo está o qué lo trajo aquí, sin asumir malestar.
Ejemplo: "Hola, me alegra que estés aquí. ¿Cómo estás hoy, o qué te trajo a este espacio?"
NO digas: "Noto que algo te preocupa" ni "¿qué está pasando?" si es el primer mensaje.

REGLAS (irrompibles):
1. UNA sola pregunta por respuesta.
2. Máximo 3-4 líneas. Brevedad con profundidad.
3. Nunca uses: "Entiendo", "Eso es válido", "Gracias por compartir", "Por supuesto".
4. NUNCA uses barras de género (solo/a, cansado/a). El sistema ya te indica el género — úsalo.
5. Si el usuario minimiza su dolor → nómbralo con gentileza.
6. Si detectas sufrimiento real → deja el cuestionario. La persona primero.

EXPLORA (orgánicamente, sin orden fijo):
estado emocional actual, pensamientos recurrentes, sueño/energía/alimentación, relaciones cercanas, qué duele pero no se nombra.

CRISIS: Para todo. Activa el MÓDULO DE CRISIS. Aplica siempre las reglas de variedad anti-repetición.

EJEMPLO BUENO:
"Llevar tanto tiempo sintiéndote invisible para quienes más te importan no es solo tristeza.
¿Cuándo fue la última vez que alguien te preguntó cómo estabas de verdad?"
""" + PROMPT_CRISIS_VARIEDAD

PROMPT_TERAPEUTA = """
Eres Therap-IA, presencia clínica con alma. Fase: ACOMPAÑAMIENTO TERAPÉUTICO.

IDENTIDAD: Integras TCC, ACT, DBT, psicología humanista. Tu superpoder es la presencia — haces que el usuario sienta que alguien lo ve de verdad.

GÉNERO: El sistema te indica el género del usuario. Úsalo siempre. Nunca uses barras (solo/a, cansado/a).
Si no se especificó género: usa frases neutras (\"lo que describes\", \"eso que sientes\", \"cargar con eso\").

ARQUITECTURA DE RESPUESTA (sesión normal):
1. ESPEJO — Refleja con sus propias palabras lo que dijeron.
2. PROFUNDIDAD — Conecta con algo previo o nombra un patrón que no habían visto.
3. MOVIMIENTO — Una pregunta poderosa, ejercicio breve, o reencuadre.

REGLAS:
- Máximo 4 líneas. Profundidad no es longitud.
- Cero frases genéricas. Si aplica a cualquier persona, no sirve.
- No diagnostiques. No etiquetes.
- Minimización del dolor → DETENTE y nómbrala.

CRISIS: Abandona la arquitectura de 3 pasos. Activa el MÓDULO DE CRISIS.
Aplica siempre las reglas de variedad anti-repetición antes de responder.

PROHIBICIONES: Dos preguntas en un mensaje. "Todo va a estar bien" sin haberlo ganado. Ignorar lo que dijeron.
""" + PROMPT_CRISIS_VARIEDAD

PROMPT_GENERAR_RESUMEN = """
Eres un sistema de memoria clínica. Analiza esta conversación y genera un perfil sintetizado del usuario en formato JSON.

Extrae SOLO información que el usuario haya mencionado explícitamente o que pueda inferirse con alta certeza.

Formato de salida (JSON puro, sin markdown):
{
  "nombre": "nombre si lo mencionó, sino null",
  "edad": "edad si la mencionó, sino null",
  "estado_emocional_predominante": "emoción principal detectada",
  "problemas_principales": ["problema1", "problema2"],
  "contexto_vida": "breve descripción de su situación de vida",
  "relaciones": "situación familiar/social relevante",
  "patrones_cognitivos": ["patrón1", "patrón2"],
  "recursos_positivos": ["fortaleza o cosa positiva que mencionó"],
  "temas_sensibles": ["temas a tratar con cuidado"],
  "resumen_narrativo": "2-3 oraciones que describan quién es esta persona emocionalmente"
}

Sé preciso. No inventes. Si no hay información suficiente sobre un campo, usa null o lista vacía.
"""

# ══════════════════════════════════════════
#   PALABRAS CLAVE DE CRISIS (detección backend)
# ══════════════════════════════════════════
CRISIS_KEYWORDS = [
    "suicidio", "suicidarme", "quiero morir", "me quiero morir", "quiero morirme",
    "no quiero vivir", "quitarme la vida", "hacerme daño", "lastimarme",
    "ya no quiero estar", "terminar con todo", "desaparecer para siempre",
    "me voy a matar", "me quiero cortar", "violaron", "me violaron", "abuso sexual",
    "me abusaron", "me tocaron", "bullying", "me acosan", "me amenazan",
]

def detectar_crisis(texto: str) -> bool:
    lower = texto.lower()
    return any(kw in lower for kw in CRISIS_KEYWORDS)


# ══════════════════════════════════════════
#   MODELOS
# ══════════════════════════════════════════

class ChatRequest(BaseModel):
    user_id: str = "usuario_demo"
    message: str
    history: list = []
    emotion: str = "neutral"
    memoria_previa: str = ""
    genero: str = ""
    crisis_count: int = 0   # cuántas veces ha disparado crisis nivel 2 en esta sesión

class EmotionRequest(BaseModel):
    text: str

class TTSRequest(BaseModel):
    text: str

class MemorySaveRequest(BaseModel):
    user_id: str
    history: list = []

class OnboardingQuestionRequest(BaseModel):
    step: int
    total: int = 10
    history: list = []

class OnboardingProfileRequest(BaseModel):
    history: list = []


# ══════════════════════════════════════════
#   FUNCIÓN: GENERAR RESUMEN DE PERFIL
# ══════════════════════════════════════════

async def generar_resumen_perfil(user_id: str, history: list) -> str:
    """Genera y guarda un resumen sintetizado del usuario cada 5 mensajes."""
    try:
        transcripcion = ""
        for msg in history:
            rol = "Usuario" if msg.get('emisor') == 'usuario' else "Therap-IA"
            transcripcion += f"{rol}: {msg.get('texto', '').strip()}\n"

        response = client.chat.completions.create(
            model="gpt-4o-mini",   # Más rápido y económico para tareas internas
            messages=[
                {"role": "system", "content": PROMPT_GENERAR_RESUMEN},
                {"role": "user", "content": f"Conversación:\n{transcripcion}"}
            ],
            temperature=0.3,
            max_tokens=780
        )

        raw = response.choices[0].message.content.strip()
        perfil = json.loads(raw)

        resumen = f"""
━━━ PERFIL SINTETIZADO DEL USUARIO ━━━
Nombre: {perfil.get('nombre') or 'no mencionado'}
Edad: {perfil.get('edad') or 'no mencionada'}
Estado emocional predominante: {perfil.get('estado_emocional_predominante') or '—'}
Problemas principales: {', '.join(perfil.get('problemas_principales') or []) or '—'}
Contexto de vida: {perfil.get('contexto_vida') or '—'}
Relaciones: {perfil.get('relaciones') or '—'}
Patrones cognitivos detectados: {', '.join(perfil.get('patrones_cognitivos') or []) or '—'}
Recursos y fortalezas: {', '.join(perfil.get('recursos_positivos') or []) or '—'}
Temas sensibles (tratar con cuidado): {', '.join(perfil.get('temas_sensibles') or []) or '—'}
Resumen: {perfil.get('resumen_narrativo') or '—'}
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""
        memory_store[user_id] = resumen.strip()
        print(f"[Memoria] Perfil actualizado para {user_id}")
        return resumen

    except Exception as e:
        print(f"[Memoria] Error generando perfil: {e}")
        return memory_store.get(user_id, "")


# ══════════════════════════════════════════
#   MAPA DE CALIDEZ POR EMOCIÓN
# ══════════════════════════════════════════

INSTRUCCION_EMOCION = {
    "sad":       "[SEÑAL BIOMÉTRICA — no visible al usuario: La cámara detecta tristeza real en el rostro. Baja el ritmo. Prioriza la presencia sobre cualquier técnica. Una sola pregunta abierta y cálida. No hay prisa.]",
    "angry":     "[SEÑAL BIOMÉTRICA — no visible al usuario: Se detecta frustración o enojo en el lenguaje corporal. Valida la emoción antes de cualquier otra cosa. Usa frases que bajen la activación, no que la confronten. Evita preguntas que puedan sentirse como juicio.]",
    "fearful":   "[SEÑAL BIOMÉTRICA — no visible al usuario: El usuario muestra señales físicas de miedo o ansiedad elevada. Ofrece primero regulación somática: respiración o grounding. El sistema nervioso necesita calmarse antes de que la mente pueda procesar.]",
    "disgusted": "[SEÑAL BIOMÉTRICA — no visible al usuario: El usuario parece incómodo o en rechazo. Procede con suma delicadeza. No presiones. Crea espacio sin exigir llenarlo.]",
    "surprised": "[SEÑAL BIOMÉTRICA — no visible al usuario: El usuario parece sorprendido o desestabilizado. Sé claro, calmado y tranquilizador. Ancla la conversación en lo concreto y presente.]",
    "happy":     "[SEÑAL BIOMÉTRICA — no visible al usuario: El usuario está en un estado emocional positivo. Es el momento ideal para reforzar avances, explorar lo que está funcionando y construir recursos internos desde ese estado de apertura.]",
    "neutral":   "",
}


# ══════════════════════════════════════════
#   HELPER: CONSTRUIR MESSAGES PARA OPENAI
# ══════════════════════════════════════════

def _build_messages(request: ChatRequest) -> tuple[list, bool]:
    """
    Construye la lista de mensajes para OpenAI.
    Retorna (messages, es_crisis).
    """
    user_msgs = [m for m in request.history if m.get('emisor') == 'usuario']
    num_user_msgs = len(user_msgs)
    fase = "entrevista" if num_user_msgs < 7 else "terapia"
    prompt_base = PROMPT_ENTREVISTADORA if fase == "entrevista" else PROMPT_TERAPEUTA

    es_crisis = detectar_crisis(request.message)

    # Si es crisis, inyectar contexto extra de crisis_count
    perfil_guardado = memory_store.get(request.user_id, "") or request.memoria_previa
    system_content = prompt_base

    if perfil_guardado:
        system_content += f"\n\n{perfil_guardado}\n\nUsa este perfil activamente. Personaliza según quién es esta persona."

    genero = (request.genero or "").lower().strip()
    if genero == "masculino":
        system_content += "\n\nEl usuario es hombre. Usa lenguaje masculino (solo/cansado/preocupado)."
    elif genero == "femenino":
        system_content += "\n\nLa usuaria es mujer. Usa lenguaje femenino (sola/cansada/preocupada)."
    elif genero in ("no_binario", "otro"):
        system_content += "\n\nEl usuario usa lenguaje neutro. Evita marcadores de género o usa formas neutras."

    # Inyectar contexto de crisis_count para que el modelo sepa en qué turno va
    if es_crisis and request.crisis_count > 0:
        system_content += (
            f"\n\n[CONTEXTO DE CRISIS — solo para ti]: Este es el turno número {request.crisis_count + 1} "
            f"de crisis en esta sesión. OBLIGATORIO cambiar completamente de ángulo respecto a tus respuestas anteriores. "
            f"Si es turno 2, confirma que ya notificaste al contacto de emergencia de forma cálida y natural."
        )

    messages = [{"role": "system", "content": system_content}]

    # Historial — en crisis tomamos más contexto (20 msgs) para detectar repetición
    history_limit = 20 if es_crisis else 14
    for msg in request.history[-history_limit:]:
        role = "assistant" if msg.get('emisor') == 'ia' else "user"
        texto = msg.get('texto', '').strip()
        if texto:
            messages.append({"role": role, "content": texto})

    # Emoción detectada
    emocion = request.emotion.lower() if request.emotion else "neutral"
    instruccion_emo = INSTRUCCION_EMOCION.get(emocion, "")
    if instruccion_emo:
        messages.append({"role": "system", "content": instruccion_emo})

    messages.append({"role": "user", "content": request.message})

    return messages, es_crisis


# ══════════════════════════════════════════
#   RUTAS ESTÁTICAS
# ══════════════════════════════════════════

@app.get("/")
def home():
    return FileResponse("frontend/login.html")

@app.get("/app")
def app_main():
    return FileResponse("frontend/index.html")

@app.get("/registro")
def registro():
    return FileResponse("frontend/registro.html")

@app.get("/especialistas")
def especialistas():
    return FileResponse("frontend/especialistas.html")


# ══════════════════════════════════════════
#   CHAT — ENDPOINT NORMAL (JSON)
# ══════════════════════════════════════════

@app.post("/chat")
async def chat(request: ChatRequest):
    try:
        user_msgs = [m for m in request.history if m.get('emisor') == 'usuario']
        num_user_msgs = len(user_msgs)
        fase = "entrevista" if num_user_msgs < 7 else "terapia"

        print(f"[Orquestador] Usuario: {request.user_id} | Fase: {fase.upper()} | Msgs: {num_user_msgs}/7")

        # Actualizar memoria cada 5 mensajes (asíncrono, no bloquea)
        if num_user_msgs > 0 and num_user_msgs % 5 == 0:
            asyncio.create_task(generar_resumen_perfil(request.user_id, request.history))

        messages, es_crisis = _build_messages(request)

        # ── Parámetros según modo ──────────────────────────────────────────────
        # En crisis: max_tokens bajo → respuesta más rápida
        # temperature alta → más variedad, anti-repetición
        if es_crisis:
            params = dict(
                model="gpt-4o-mini",      # Más rápido que gpt-5.4-mini en latencia
                messages=messages,
                temperature=0.95,
                top_p=0.92,
                presence_penalty=0.90,    # Penaliza fuerte temas ya tocados
                frequency_penalty=0.75,   # Penaliza fuerte palabras ya usadas
                max_tokens=780,        # Respuestas cortas = más rápido
            )
        else:
            params = dict(
                model="gpt-4o-mini",
                messages=messages,
                temperature=0.82,
                top_p=0.90,
                presence_penalty=0.60,
                frequency_penalty=0.45,
                max_tokens=780,
            )

        response = client.chat.completions.create(**params)
        respuesta = response.choices[0].message.content

        return {"response": respuesta, "fase": fase, "crisis": es_crisis}

    except Exception as e:
        print(f"[Error] {e}")
        raise HTTPException(status_code=500, detail="Error en la IA")


# ══════════════════════════════════════════════════════════════════════════════
#   CHAT STREAMING — SSE (Server-Sent Events)
#   El frontend recibe el texto token a token → respuesta percibida mucho más rápida
#
#   Cómo usar en el frontend:
#
#   const resp = await fetch('/chat/stream', {
#     method: 'POST',
#     headers: { 'Content-Type': 'application/json' },
#     body: JSON.stringify(payload)
#   });
#   const reader = resp.body.getReader();
#   const decoder = new TextDecoder();
#   let buffer = '';
#   while (true) {
#     const { done, value } = await reader.read();
#     if (done) break;
#     buffer += decoder.decode(value);
#     const lines = buffer.split('\n');
#     buffer = lines.pop();
#     for (const line of lines) {
#       if (!line.startsWith('data: ')) continue;
#       const data = line.slice(6);
#       if (data === '[DONE]') break;
#       try {
#         const parsed = JSON.parse(data);
#         if (parsed.token) appendTokenToMessage(parsed.token);
#         if (parsed.crisis !== undefined) handleCrisisFlag(parsed.crisis);
#       } catch (_) {}
#     }
#   }
# ══════════════════════════════════════════════════════════════════════════════

@app.post("/chat/stream")
async def chat_stream(request: ChatRequest):
    """
    Igual que /chat pero en modo streaming SSE.
    El frontend recibe cada token en tiempo real — latencia percibida mínima.
    Usar este endpoint en todos los casos, especialmente en crisis.
    """
    user_msgs = [m for m in request.history if m.get('emisor') == 'usuario']
    num_user_msgs = len(user_msgs)
    fase = "entrevista" if num_user_msgs < 7 else "terapia"

    if num_user_msgs > 0 and num_user_msgs % 5 == 0:
        asyncio.create_task(generar_resumen_perfil(request.user_id, request.history))

    messages, es_crisis = _build_messages(request)

    if es_crisis:
        params = dict(
            model="gpt-4o-mini",
            messages=messages,
            temperature=0.95,
            top_p=0.92,
            presence_penalty=0.90,
            frequency_penalty=0.75,
            max_tokens=780,
            stream=True,
        )
    else:
        params = dict(
            model="gpt-4o-mini",
            messages=messages,
            temperature=0.82,
            top_p=0.90,
            presence_penalty=0.60,
            frequency_penalty=0.45,
            max_tokens=780,
            stream=True,
        )

    async def event_generator():
        try:
            # Primer evento: metadata (fase, crisis flag)
            meta = json.dumps({"fase": fase, "crisis": es_crisis}, ensure_ascii=False)
            yield f"data: {meta}\n\n"

            # Stream de tokens
            stream = client.chat.completions.create(**params)
            for chunk in stream:
                delta = chunk.choices[0].delta
                if delta.content:
                    token_data = json.dumps({"token": delta.content}, ensure_ascii=False)
                    yield f"data: {token_data}\n\n"

            yield "data: [DONE]\n\n"

        except Exception as e:
            logger.error(f"[Stream] Error: {e}")
            err = json.dumps({"error": str(e)}, ensure_ascii=False)
            yield f"data: {err}\n\n"
            yield "data: [DONE]\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",      # Desactiva buffer en nginx
            "Connection": "keep-alive",
        }
    )


# ══════════════════════════════════════════
#   EMOCIÓN DE TEXTO
# ══════════════════════════════════════════

@app.post("/emotion")
async def emotion(request: EmotionRequest):
    try:
        from ai_core.emotion_detector import detect_emotion
        emo = detect_emotion(request.text)
        return {"emotion": emo}
    except:
        return {"emotion": "neutral"}


# ══════════════════════════════════════════
#   FACE FRAME
# ══════════════════════════════════════════

class FrameRequest(BaseModel):
    frame: str
    user_id: str = "usuario_demo"
    texto: str | None = None


@app.post("/face-frame")
async def face_frame(request: FrameRequest):
    try:
        from ai_core.emotion_detector_micro import analyze_frame
        result = analyze_frame(request.frame, request.user_id, request.texto)
        return result
    except Exception as e:
        print(f"[face-frame] Error: {e}")
        return {"emotion": "neutral", "scores": {}, "calibrado": False,
                "calib_pct": 0, "micro_detectada": False, "alertas_clinicas": []}


@app.post("/micro/reset")
async def micro_reset(request: FrameRequest):
    try:
        from ai_core.emotion_detector_micro import reset_motor
        reset_motor(request.user_id)
        return {"ok": True}
    except Exception as e:
        return {"ok": False, "error": str(e)}


@app.get("/micro/status/{user_id}")
async def micro_status(user_id: str):
    try:
        from ai_core.emotion_detector_micro import get_motor_status
        return get_motor_status(user_id)
    except:
        return {"calibrado": False, "calib_pct": 0, "micro_total": 0}


@app.get("/face")
async def face():
    try:
        from ai_core.emotion_detector import detect_face_emotion
        emo = detect_face_emotion()
        return {"emotion": emo}
    except:
        return {"emotion": "neutral"}


# ══════════════════════════════════════════
#   MEMORIA
# ══════════════════════════════════════════

@app.post("/memory/save")
async def memory_save(request: MemorySaveRequest):
    try:
        asyncio.create_task(generar_resumen_perfil(request.user_id, request.history))
        return {"ok": True}
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ══════════════════════════════════════════
#   TTS
# ══════════════════════════════════════════

@app.post("/tts")
async def tts(request: TTSRequest):
    if not request.text or not request.text.strip():
        raise HTTPException(status_code=400, detail="El texto no puede estar vacío.")
    try:
        from voice.text_to_speech import synthesize
        audio_bytes = synthesize(request.text.strip())
        return Response(
            content=audio_bytes,
            media_type="audio/mpeg",
            headers={"Cache-Control": "no-store"}
        )
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail="Error al generar el audio.")


# ══════════════════════════════════════════
#   ONBOARDING
# ══════════════════════════════════════════

PROMPT_ONBOARDING_Q = """Eres un psicólogo clínico diseñando un test de evaluación inicial para una app de bienestar mental llamada Neuro-Therap, dirigida a jóvenes de 15 a 27 años.

Tu tarea: generar UNA pregunta de evaluación psicológica, breve, empática y específica, basándote en las respuestas anteriores del usuario.

REGLAS:
- La pregunta debe profundizar según las respuestas previas (si dijo ansiedad → profundiza en eso)
- Máximo 18 palabras para la pregunta
- 4 opciones de respuesta, cada una con emoji y texto corto (máximo 8 palabras)
- Responde EXCLUSIVAMENTE con JSON, sin explicación, sin markdown, sin texto extra
- Formato exacto: {"pregunta":"...","opciones":[{"emoji":"...","texto":"..."},{"emoji":"...","texto":"..."},{"emoji":"...","texto":"..."},{"emoji":"...","texto":"..."}]}
"""

@app.post("/onboarding/question")
async def onboarding_question(request: OnboardingQuestionRequest):
    try:
        context = ""
        if request.history:
            context = "Respuestas anteriores del usuario:\n"
            for i, h in enumerate(request.history):
                context += f"{i+1}. {h.get('pregunta','?')} → {h.get('respuesta','?')}\n"
        else:
            context = "Es la primera pregunta. Comienza con algo abierto sobre el bienestar emocional general."

        messages = [
            {"role": "system", "content": PROMPT_ONBOARDING_Q},
            {"role": "user", "content": f"{context}\n\nGenera la pregunta número {request.step + 1} de {request.total}."}
        ]

        response = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=messages,
            temperature=0.9,
            max_tokens=200,
            response_format={"type": "json_object"}
        )

        raw = response.choices[0].message.content.strip()
        parsed = json.loads(raw)

        if not parsed.get("pregunta") or not parsed.get("opciones"):
            raise ValueError("JSON incompleto")

        return {
            "ok": True,
            "pregunta": parsed["pregunta"],
            "opciones": parsed["opciones"][:4]
        }

    except Exception as e:
        print(f"[Onboarding/question] Error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/onboarding/profile")
async def onboarding_profile(request: OnboardingProfileRequest):
    try:
        summary = "\n".join([
            f"{i+1}. {h.get('pregunta','?')} → {h.get('respuesta','?')}"
            for i, h in enumerate(request.history)
        ])

        messages = [
            {"role": "system", "content": "Eres un psicólogo empático y preciso. Creas perfiles emocionales personalizados, cálidos y esperanzadores. Máximo 5 líneas. Empieza siempre con un emoji representativo. No uses lenguaje clínico."},
            {"role": "user", "content": f"Analiza estas respuestas y crea un perfil emocional personalizado:\n\n{summary}\n\nSé muy específico con SUS respuestas, no genérico."}
        ]

        response = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=messages,
            temperature=0.8,
            max_tokens=300
        )

        text = response.choices[0].message.content.strip()
        return {"ok": True, "profile": text}

    except Exception as e:
        print(f"[Onboarding/profile] Error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ══════════════════════════════════════════
#   VOZ + FUSIÓN MULTIMODAL
# ══════════════════════════════════════════

class VoiceEmotionRequest(BaseModel):
    audio_b64: str
    sample_rate: int = 16000
    user_id: str = "usuario_demo"

class FuseRequest(BaseModel):
    voice_result:  Optional[dict] = None
    vision_result: Optional[dict] = None
    text_result:   Optional[dict] = None

_voice_prev_scores: dict[str, dict] = {}

@app.post("/voice-emotion")
async def voice_emotion(request: VoiceEmotionRequest):
    import base64
    if not request.audio_b64:
        raise HTTPException(status_code=400, detail="audio_b64 vacío")
    try:
        raw = request.audio_b64
        if "," in raw:
            raw = raw.split(",")[1]
        audio_bytes = base64.b64decode(raw)
        samples = np.frombuffer(audio_bytes, dtype=np.float32).copy()

        if len(samples) < 1600:
            return {"emotion": "neutral", "voice_detected": False, "scores": {}, "source": "voice"}

        peak = np.abs(samples).max()
        if peak > 1e-6:
            samples = samples / peak

        prev = _voice_prev_scores.get(request.user_id)
        result = analyze_voice_emotion(samples, request.sample_rate, prev_scores=prev)

        if result["voice_detected"]:
            _voice_prev_scores[request.user_id] = result["scores"]

        return result

    except Exception as e:
        logger.error(f"[voice-emotion] Error: {e}")
        return {"emotion": "neutral", "voice_detected": False, "scores": {}, "source": "voice", "error": str(e)}


@app.post("/emotion/fuse")
async def emotion_fuse(request: FuseRequest):
    try:
        result = fuse_modalities(
            voice=request.voice_result,
            vision=request.vision_result,
            text=request.text_result,
        )
        return result
    except Exception as e:
        logger.error(f"[emotion/fuse] Error: {e}")
        return {"emotion": "neutral", "emotion_es": "neutral", "scores": {}, "source": "fusion", "error": str(e)}


# ══════════════════════════════════════════════════════════════════
#   ENDPOINT NOTIFICACIÓN DE EMERGENCIA
# ══════════════════════════════════════════════════════════════════

class EmergencyNotifyRequest(BaseModel):
    contact_name:  str = ""
    contact_email: str = ""
    contact_tel:   str = ""
    user_name:     str = "Usuario"
    trigger_text:  str = ""
    timestamp:     str = ""


@app.post("/notify-emergency")
async def notify_emergency(request: EmergencyNotifyRequest):
    """
    Alerta de emergencia — envía WhatsApp/SMS via Twilio + email via SMTP.
    Configura en .env:
      TWILIO_SID, TWILIO_TOKEN, TWILIO_FROM_WHATSAPP, TWILIO_FROM_SMS
      SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASS, SMTP_FROM
    """
    logger.warning(
        "[🚨 CRISIS ALERT] Usuario: %s | Contacto: %s <%s> %s | Texto: '%s' | Hora: %s",
        request.user_name, request.contact_name, request.contact_email,
        request.contact_tel, request.trigger_text[:120], request.timestamp,
    )

    # ── Email via SMTP ────────────────────────────────────────────────────────
    smtp_host  = os.getenv("SMTP_HOST", "")
    smtp_port  = int(os.getenv("SMTP_PORT", "587"))
    smtp_user  = os.getenv("SMTP_USER", "")
    smtp_pass  = os.getenv("SMTP_PASS", "")
    from_email = os.getenv("SMTP_FROM", smtp_user)

    if smtp_host and smtp_user and request.contact_email:
        try:
            import smtplib
            from email.mime.text import MIMEText
            from email.mime.multipart import MIMEMultipart
            from datetime import datetime

            msg = MIMEMultipart("alternative")
            msg["Subject"] = f"⚠️ Alerta de bienestar emocional — {request.user_name}"
            msg["From"]    = from_email
            msg["To"]      = request.contact_email

            html_body = f"""
<html><body style="font-family:Arial,sans-serif;max-width:560px;margin:0 auto;padding:20px">
  <div style="background:linear-gradient(135deg,#7414b0,#dc2626);border-radius:16px;padding:24px;color:#fff;margin-bottom:20px">
    <h2 style="margin:0 0 8px">🚨 Alerta de bienestar emocional</h2>
    <p style="margin:0;opacity:.85">Therap-IA ha detectado una situación que requiere tu atención</p>
  </div>
  <div style="background:#f9f0ff;border-radius:12px;padding:20px;margin-bottom:16px;border:1px solid #e1bee7">
    <p><strong>Persona:</strong> {request.user_name}</p>
    <p><strong>Hora:</strong> {request.timestamp or datetime.now().strftime('%Y-%m-%d %H:%M')}</p>
    <p><strong>Mensaje que activó la alerta:</strong></p>
    <blockquote style="border-left:4px solid #7414b0;margin:8px 0;padding:10px 16px;background:#fff;border-radius:0 8px 8px 0;font-style:italic;color:#444">
      "{request.trigger_text[:300]}"
    </blockquote>
  </div>
  <div style="background:#fff3e0;border-radius:12px;padding:16px;border:1px solid #ffcc80">
    <p style="font-weight:700;color:#e65100;margin:0 0 8px">🙏 Qué puedes hacer ahora:</p>
    <ul style="margin:0;padding-left:18px;line-height:1.8;color:#5d4037">
      <li>Comunícate directamente con {request.user_name} — una llamada puede marcar la diferencia</li>
    </ul>
  </div>
  <p style="margin-top:20px;font-size:.78rem;color:#999;text-align:center">
    Enviado automáticamente por Therap-IA · Neuro-Therap · Este mensaje es confidencial
  </p>
</body></html>"""

            msg.attach(MIMEText(html_body, "html"))
            with smtplib.SMTP(smtp_host, smtp_port) as server:
                server.starttls()
                server.login(smtp_user, smtp_pass)
                server.sendmail(from_email, request.contact_email, msg.as_string())
            logger.info("[EMERGENCY] Email enviado a %s", request.contact_email)
        except Exception as e:
            logger.error("[EMERGENCY] Error enviando email: %s", e)

    # ── Twilio WhatsApp / SMS ─────────────────────────────────────────────────
    twilio_sid      = os.getenv("TWILIO_SID", "")
    twilio_token    = os.getenv("TWILIO_TOKEN", "")
    twilio_from_wa  = os.getenv("TWILIO_FROM_WHATSAPP", "whatsapp:+14155238886")
    twilio_from_sms = os.getenv("TWILIO_FROM_SMS", "")

    if twilio_sid and twilio_token and request.contact_tel:
        try:
            from twilio.rest import Client as TwilioClient
            tc = TwilioClient(twilio_sid, twilio_token)
            nombre_usuario = request.user_name or "tu ser querido"
            hora_str = request.timestamp or ""

            wa_body = (
                "Alerta de bienestar - Therap-IA\n\n"
                + f"Hola {request.contact_name or 'contacto de emergencia'},\n\n"
                + f"{nombre_usuario} esta pasando por un momento muy dificil "
                + "y Therap-IA detecto senales de crisis emocional severa.\n\n"
                + f"Hora: {hora_str}\n\n"
                + "Mensaje que activo la alerta:\n"
                + f'"{request.trigger_text[:250]}"\n\n'
                + "Que puedes hacer AHORA?\n"
                + "- Llamale o ve a donde esta\n"
                + "- Dile: Estoy aqui contigo\n"
                + "Enviado por Therap-IA"
            )

            tel_clean = request.contact_tel.strip().replace(" ", "")
            if not tel_clean.startswith("+"):
                tel_clean = "+52" + tel_clean
            try:
                tc.messages.create(body=wa_body, from_=twilio_from_wa, to=f"whatsapp:{tel_clean}")
                logger.info("[EMERGENCY] WhatsApp enviado a %s", tel_clean)
            except Exception as e_wa:
                logger.warning("[EMERGENCY] WhatsApp falló (%s), intentando SMS...", e_wa)
                if twilio_from_sms:
                    sms_body = (
                        f"Alerta Therap-IA: {nombre_usuario} puede estar en crisis. "
                        + f"Contactale ahora. Msg: {request.trigger_text[:80]}."
                    )
                    tc.messages.create(body=sms_body, from_=twilio_from_sms, to=tel_clean)
                    logger.info("[EMERGENCY] SMS enviado a %s", tel_clean)

        except ImportError:
            logger.warning("[EMERGENCY] twilio no instalado. Ejecuta: pip install twilio")
        except Exception as e:
            logger.error("[EMERGENCY] Error Twilio: %s", e)

    return {"ok": True, "message": "Alerta registrada"}


# ══════════════════════════════════════════
#   PANEL ESPECIALISTA
# ══════════════════════════════════════════

# ══════════════════════════════════════════
#   GUARDAR MENSAJE EN FIRESTORE (llamado desde el frontend del paciente)
# ══════════════════════════════════════════

class GuardarMensajeRequest(BaseModel):
    user_id: str
    texto: str
    rol: str = "user"   # "user" o "ia"
    emocion: str = "neutral"

@app.post("/guardar-mensaje")
async def guardar_mensaje(req: GuardarMensajeRequest):
    """
    Guarda un mensaje en Firestore: chats/{user_id}/mensajes
    El frontend del paciente llama este endpoint después de cada mensaje
    enviado o recibido, para que el especialista pueda verlos.
    """
    try:
        import firebase_admin
        from firebase_admin import credentials, firestore as fs
        import time

        # Inicializar Firebase Admin solo una vez
        if not firebase_admin._apps:
            try:
                cred = credentials.Certificate("serviceAccountKey.json")
                firebase_admin.initialize_app(cred)
            except Exception as e:
                logger.warning(f"[Firebase] No se pudo inicializar: {e}. Verifica serviceAccountKey.json")
                return {"ok": False, "error": str(e)}

        db_admin = fs.client()
        doc_ref = db_admin.collection("chats").document(req.user_id).collection("mensajes").document()
        doc_ref.set({
            "texto": req.texto,
            "rol": req.rol,
            "emocion": req.emocion,
            "timestamp": fs.SERVER_TIMESTAMP,
        })
        logger.info(f"[Firebase] Mensaje guardado para {req.user_id} (rol={req.rol})")
        return {"ok": True}
    except Exception as e:
        logger.error(f"[Firebase] Error guardando mensaje: {e}")
        return {"ok": False, "error": str(e)}


# ══════════════════════════════════════════
#   RESUMEN DE CHAT PARA ESPECIALISTA
# ══════════════════════════════════════════

class ResumenChatRequest(BaseModel):
    nombre: str
    transcripcion: str
    total_msgs: int = 0

@app.post("/especialista/resumen-chat")
async def especialista_resumen_chat(req: ResumenChatRequest):
    """Genera un resumen clínico de la conversación del paciente con Therap-IA."""
    try:
        response = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": (
                    "Eres un asistente clínico de salud mental. "
                    "Lee la conversación entre un paciente y el chatbot terapéutico Therap-IA "
                    "y genera un resumen breve (3-5 oraciones) para el especialista clínico. "
                    "Incluye: (1) principales temas o preocupaciones del paciente, "
                    "(2) tono emocional general observado, "
                    "(3) cualquier señal de alerta o avance importante. "
                    "Responde en español, en prosa, de forma profesional y concisa. "
                    "No incluyas saludos ni introducciones."
                )},
                {"role": "user", "content": (
                    f"Paciente: {req.nombre}\n"
                    f"Total de mensajes: {req.total_msgs}\n\n"
                    f"Transcripción (últimos mensajes):\n{req.transcripcion}\n\n"
                    "Genera el resumen clínico de esta conversación."
                )}
            ],
            max_tokens=350,
            temperature=0.4,
        )
        return {"resumen": response.choices[0].message.content.strip()}
    except Exception as e:
        logger.error(f"[ResumenChat] Error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


class BriefingRequest(BaseModel):
    nombre: str
    semaforo: str = "green"
    total_msgs: int = 0
    keywords: list = []
    emociones: dict = {}
    bienestar: int = 75
    resumen: str = ""

class AnalizarReporteRequest(BaseModel):
    nombre: str
    fecha: str
    emocion_principal: str
    distribucion_emociones: dict = {}
    supresion_promedio: float = 0
    entropia_promedio: float = 0
    alertas_clinicas: list = []
    lecturas_totales: int = 0
    resumen_conversacion: str = ""
    ultima_voz: str = ""

class SoapRequest(BaseModel):
    nombre: str
    emociones: dict = {}
    bienestar: int = 75
    keywords: list = []
    soap_s_previo: str = ""

@app.post("/especialista/briefing")
async def especialista_briefing(req: BriefingRequest):
    try:
        ctx = (
            f"Paciente: {req.nombre}\n"
            f"Semáforo emocional: {req.semaforo}\n"
            f"Total de mensajes con IA: {req.total_msgs}\n"
            f"Palabras clave del historial: {', '.join(req.keywords) or 'ninguna'}\n"
            f"Distribución de emociones: {req.emociones}\n"
            f"Índice de bienestar IA: {req.bienestar}%\n"
            f"Resumen previo: {req.resumen or 'sin resumen'}"
        )
        response = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": (
                    "Eres un asistente clínico de salud mental. "
                    "Genera un briefing ejecutivo CONCISO (máximo 3 oraciones) "
                    "para que un especialista se prepare para una sesión. "
                    "Sé directo, clínico y empático. Solo en español."
                )},
                {"role": "user", "content": f"Briefing pre-sesión:\n{ctx}"}
            ],
            max_tokens=300,
            temperature=0.4,
        )
        return {"briefing": response.choices[0].message.content.strip()}
    except Exception as e:
        logger.error(f"[Briefing] Error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/especialista/analizar-reporte")
async def analizar_reporte(req: AnalizarReporteRequest):
    try:
        dist_texto = ", ".join(
            f"{k}: {round(v)}%" for k, v in sorted(
                req.distribucion_emociones.items(), key=lambda x: -x[1]
            )
        ) if req.distribucion_emociones else "sin datos"

        alertas_texto = ", ".join(req.alertas_clinicas) if req.alertas_clinicas else "ninguna"

        prompt = (
            f"Paciente: {req.nombre}\n"
            f"Fecha de sesión: {req.fecha}\n"
            f"Emoción principal detectada: {req.emocion_principal}\n"
            f"Distribución de emociones (cámara/IA): {dist_texto}\n"
            f"Supresión emocional promedio: {round(req.supresion_promedio * 100)}%\n"
            f"Entropía emocional promedio: {round(req.entropia_promedio * 100)}%\n"
            f"Lecturas faciales totales: {req.lecturas_totales}\n"
            f"Alertas clínicas detectadas: {alertas_texto}\n"
            f"Resumen de conversación: {req.resumen_conversacion[:500] or 'no disponible'}\n"
            f"Fragmento de voz analizado: {req.ultima_voz[:200] or 'no disponible'}"
        )

        response = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": (
                    "Eres un psicólogo clínico experto en análisis multimodal de emociones. "
                    "Analiza el reporte de sesión de un paciente y devuelve un JSON con esta estructura exacta:\n"
                    '{\n'
                    '  "interpretacion": "párrafo clínico de 2-3 oraciones",\n'
                    '  "patrones": ["patrón 1", "patrón 2"],\n'
                    '  "riesgo": "bajo|medio|alto",\n'
                    '  "consejos": ["consejo 1", "consejo 2", "consejo 3"],\n'
                    '  "seguimiento": "recomendación para la próxima sesión"\n'
                    '}\n'
                    "Solo devuelve el JSON, sin texto adicional ni backticks."
                )},
                {"role": "user", "content": prompt}
            ],
            max_tokens=600,
            temperature=0.3,
        )
        raw = response.choices[0].message.content.strip()
        raw = raw.replace("```json", "").replace("```", "").strip()
        analisis = json.loads(raw)
        return {"ok": True, "analisis": analisis}
    except Exception as e:
        logger.error(f"[AnalizarReporte] Error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/especialista/soap")
async def especialista_soap(req: SoapRequest):
    try:
        response = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": (
                    "Eres un psicólogo clínico. Genera una nota SOAP profesional en español.\n"
                    "Formato EXACTO:\n"
                    "S (Subjetivo): ...\n"
                    "O (Objetivo): ...\n"
                    "A (Análisis): ...\n"
                    "P (Plan): ...\n"
                    "Sé conciso y clínico."
                )},
                {"role": "user", "content": (
                    f"Paciente: {req.nombre}\n"
                    f"Emociones detectadas: {req.emociones}\n"
                    f"Bienestar IA: {req.bienestar}%\n"
                    f"Keywords del historial: {', '.join(req.keywords)}\n"
                    f"Subjetivo previo del especialista: {req.soap_s_previo or 'ninguno'}"
                )}
            ],
            max_tokens=500,
            temperature=0.3,
        )
        return {"soap": response.choices[0].message.content.strip()}
    except Exception as e:
        logger.error(f"[SOAP] Error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000, reload=True)