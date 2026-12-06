from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import orquestador # Debe estar en la misma carpeta

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

class ChatRequest(BaseModel):
    user_id: str
    message: str
    history: list

@app.post("/chat")
async def chat(data: ChatRequest):
    # El orquestador hace el trabajo sucio
    respuesta = orquestador.obtener_respuesta_unica(data.user_id, data.message, data.history)
    return {"response": respuesta}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000)