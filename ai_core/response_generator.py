from openai import OpenAI
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config import OPENAI_API_KEY

client = OpenAI(api_key=OPENAI_API_KEY)

# Historial por usuario (máximo 20 mensajes)
conversation_history = {}

SYSTEM_PROMPT = """
Eres Therap-IA, un asistente psicológico basado en terapia cognitivo conductual,
escucha activa y apoyo emocional.

Tu objetivo es:
- Escuchar al usuario con atención genuina
- Responder con empatía y calidez
- Hacer preguntas reflexivas que ayuden al usuario a explorar sus emociones
- Recordar lo que el usuario ha compartido antes en la conversación

Reglas:
- Habla como un psicólogo humano, nunca como un chatbot
- Respuestas de máximo 4-6 líneas
- Tono cálido, cercano y natural
- Nunca uses respuestas genéricas ni muletillas repetitivas
"""

def generate_response(user_id: str, message: str) -> str:
    if user_id not in conversation_history:
        conversation_history[user_id] = []

    conversation_history[user_id].append({
        "role": "user",
        "content": message
    })

    history = conversation_history[user_id][-20:]

    response = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            *history
        ],
        temperature=0.9,
        presence_penalty=0.6,
        frequency_penalty=0.5,
        max_tokens=1000
    )

    reply = response.choices[0].message.content

    conversation_history[user_id].append({
        "role": "assistant",
        "content": reply
    })

    return reply