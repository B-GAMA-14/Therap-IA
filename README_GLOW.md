# Therap-IA Glow — actualización (offline · Mi Salud · rostro · seguridad)

## Qué contiene
```
index_Glow.html              ← versión Glow ya integrada
sw.js  manifest.webmanifest  ← modo offline (van en la RAÍZ que sirve tu servidor)
frontend/
  tia-core.js  tia-face.js  tia-health.js  tia-glow-ui.js  tia-glow.css
  vendor/face-api.js  models/*      ← reconocimiento facial 100 % local (sin CDN)
  especialista-salud.js             ← panel de salud para especialistas.html
  (tus TIA.png y T.png ya van en esta carpeta)
server/security_snippets.py          ← ruta /sw.js + cabeceras de seguridad (FastAPI)
firebase/firestore.rules             ← reglas para las colecciones nuevas
```

## Puesta en marcha (3 pasos)
1. Copia todo respetando carpetas y reemplaza `index_Glow.html`.
2. En tu FastAPI: `from security_snippets import install_security; install_security(app, Path("<carpeta con sw.js>"))`
   (el service worker **debe** salir de `/sw.js`; si no, el modo offline no se activa).
3. Abre la app por **https** o `http://localhost` / `http://127.0.0.1`. Cámara, Bluetooth, sensores de movimiento y service worker **no funcionan** en `http://192.168.x.x`.
   Entra una vez con internet (se cachea la app y los modelos); desde la segunda vez abre sin conexión.

## Qué hace cada parte
**Seguridad (Configuración → Seguridad y privacidad)**
- Bóveda AES-256-GCM: diario, salud, cola de sincronización y chat offline se guardan cifrados. PIN → PBKDF2-SHA256 (310 000 iteraciones). La clave solo vive en memoria mientras la sesión está abierta.
- Rostro: reconocimiento en el navegador (face-api) + **prueba de vida aleatoria** (parpadeo y/o giro de cabeza) + identidad verificada antes y después de los retos. Plantilla cifrada con clave de dispositivo no extraíble; no se envía a ningún servidor. Umbral 0.5.
- Bloqueo progresivo del PIN (15 s, 30 s, 60 s… hasta 15 min). 3 fallos de rostro → solo PIN. Cada 72 h se exige PIN aunque el rostro funcione.
- Auto-bloqueo por inactividad (1–30 min) y al pasar >1 min en segundo plano. Registro de seguridad local. Borrado total de datos locales.
- El bloqueo se muestra **antes** de que cargue la app, incluso con sesión de Firebase guardada.

**Mi Salud (menú nuevo)** pasos (sensor del teléfono), ritmo cardíaco (reloj/banda BLE estándar, Chrome/Edge), modo dormir con el teléfono, importación CSV/JSON (Zepp/Mi Fitness, Google Fit, Fitbit…), registro manual de sueño/agua/ánimo, metas, gráfica de 7 días y señales de bienestar.
**Compartir con el especialista:** apagado por defecto; interruptor general + uno por categoría; revocar borra lo ya enviado. Se sincroniza a `salud_resumen/{uid}` y `salud_paciente/{uid}/dias/{fecha}`.

**Offline:** la app abre sin red; Diario (ahora persistente), Mi Salud, respiración, juegos y un acompañante local (detecta emociones y crisis y muestra líneas de ayuda y tu contacto de emergencia) siguen funcionando. Lo que necesita red (IA, voz, videollamada, mapa, reporte) se pospone y los datos de salud se sincronizan solos al volver internet.

## Límites que conviene conocer
- Una página web **no puede** leer pasos/sueño de Apple Watch, Wear OS o Mi Band por sí sola ni contar pasos en segundo plano. Para eso hace falta importar datos o una app nativa (Health Connect / HealthKit). Por Bluetooth estándar solo se lee el ritmo cardíaco.
- El rostro con prueba de vida bloquea fotos y la mayoría de videos, pero ningún sistema web es infalible frente a ataques sofisticados (máscaras, deepfakes en vivo). Por eso hay PIN, bloqueo tras fallos y PIN periódico. No es una biometría certificada.
- Si se pierde el PIN no hay recuperación (así queda ilegible para terceros).
- Los datos que **sí** compartes con el especialista viajan a Firestore sin cifrado de extremo a extremo; los protegen las reglas + consentimiento.
- Tu backend hoy confía en el `user_id` que envía el navegador. Verifica el ID token de Firebase en el servidor.

## Para el especialista (no tengo tu `especialistas.html`)
```html
<script src="frontend/especialista-salud.js"></script>
<div id="salud-paciente"></div>
<script>TIAEspSalud.mount(document.getElementById('salud-paciente'), pacienteUid, FIREBASE_CONFIG);</script>
```
Además crea en Firestore `especialistas/{uid}` y `vinculos/{uidPaciente} = {especialistaUid}` y publica `firebase/firestore.rules`.

## Datos útiles
- Recursos de ayuda del acompañante offline: `window.TIA_CRISIS` (en `tia-glow-ui.js`; verifica los números de tu región).
- Formato de importación: columnas `fecha, pasos, sueno (h o min), fc, calorias, distancia`; acepta `;` o `,`, fechas `dd/mm/aaaa` o `aaaa-mm-dd`, o un JSON equivalente.
