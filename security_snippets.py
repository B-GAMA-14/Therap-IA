"""Fragmentos de FastAPI para Therap-IA Glow.
Uso en tu main.py:
    from security_snippets import install_security
    install_security(app, static_root=Path(__file__).parent / "frontend_root")   # carpeta que contiene sw.js y manifest.webmanifest
"""
from pathlib import Path
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse

def install_security(app: FastAPI, static_root: Path):
    # 1) El service worker DEBE servirse desde "/" para poder controlar toda la app (modo offline).
    @app.get("/sw.js", include_in_schema=False)
    async def sw():
        return FileResponse(static_root / "sw.js", media_type="application/javascript",
                            headers={"Service-Worker-Allowed": "/", "Cache-Control": "no-cache"})

    @app.get("/manifest.webmanifest", include_in_schema=False)
    async def manifest():
        return FileResponse(static_root / "manifest.webmanifest", media_type="application/manifest+json")

    # 2) Cabeceras de seguridad en todas las respuestas.
    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        r = await call_next(request)
        h = r.headers
        h.setdefault("X-Content-Type-Options", "nosniff")
        h.setdefault("X-Frame-Options", "SAMEORIGIN")
        h.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        h.setdefault("Cross-Origin-Opener-Policy", "same-origin-allow-popups")
        # Cámara, micrófono, GPS, Bluetooth y acelerómetro solo para tu propio origen:
        h.setdefault("Permissions-Policy", "camera=(self), microphone=(self), geolocation=(self), bluetooth=(self), accelerometer=(self), gyroscope=(self)")
        # Si sirves por HTTPS (recomendado en producción), descomenta:
        # h.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        # CSP en modo "solo reporte": no rompe nada; revisa la consola del navegador y endurécela poco a poco.
        h.setdefault("Content-Security-Policy-Report-Only",
                     "default-src 'self' https: data: blob:; "
                     "script-src 'self' 'unsafe-inline' 'unsafe-eval' 'wasm-unsafe-eval' https://www.gstatic.com https://cdnjs.cloudflare.com https://unpkg.com https://meet.jit.si; "
                     "connect-src 'self' https: wss: http://127.0.0.1:8000; media-src 'self' blob: https:; img-src 'self' data: blob: https:;")
        return r

# 3) Recomendado además (no incluido aquí): CORSMiddleware con allow_origins explícito (no "*"),
#    límite de peticiones en /chat (slowapi) y verificación del ID token de Firebase en los endpoints
#    que reciben user_id (hoy el backend confía en el user_id que manda el navegador).
