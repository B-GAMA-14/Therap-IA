/*! tia-face.js v2 — Reconocimiento facial local con prueba de vida (liveness)
 *  - Todo corre en el navegador (face-api.js + modelos locales). Nada se envía a servidores.
 *  - La plantilla (5 vectores de 128 valores) se guarda CIFRADA con una clave de dispositivo no extraíble.
 *  - Prueba de vida relativa a cada persona: primero se mide su posición "de frente" y los retos se miden contra ella
 *    (giro de cabeza a un lado / abrir la boca). Una foto o pantalla plana no cambia la proporción nariz–mandíbula
 *    al girarla, así que no puede pasar el reto de giro.
 *  - Tras 3 fallos de rostro solo se puede entrar con PIN. Requiere tia-core.js.
 */
(function (g) {
  'use strict';
  const BASE = (document.currentScript && document.currentScript.src) ? document.currentScript.src.replace(/[^/]*$/, '') : 'frontend/';
  const CFG = {
    threshold: 0.5,         // distancia euclídea máx. en la identidad final (face-api usa 0.6 por defecto)
    firstProbe: 0.55,       // primera comprobación (más tolerante; la final es la que manda)
    minFaceRatio: 0.18,     // el rostro debe ocupar ≥18 % del ancho del video
    challenges: 2,          // 1 = estándar, 2 = alto
    challengeTimeout: 15000,
    poseTimeout: 12000,
    inputSize: 320,         // mismo tamaño en todas las medidas (cambiarlo desplaza los puntos y falsea el giro)
    turnDelta: 0.10,        // cuánto debe cambiar la proporción nariz–mandíbula respecto a "de frente"
    turnDeltaEnroll: 0.08,
    frontTol: 0.07,         // tolerancia para considerar "de frente" respecto a la base de la persona
    marDelta: 0.22,         // apertura de boca mínima sobre la boca cerrada
    models: BASE + 'models',
    lib: BASE + 'vendor/face-api.js',
    onMetrics: null         // (m) => void   fps, giro, boca, backend… para depurar en pantalla
  };
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const dist = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);

  // ── Geometría (pura; probada en Node) ──
  function ear(eye) { return (dist(eye[1], eye[5]) + dist(eye[2], eye[4])) / (2 * dist(eye[0], eye[3])); }
  /** Proporción nariz–mandíbula: ~0.5 de frente; sube al girar a la IZQUIERDA del usuario, baja a su DERECHA (imagen sin espejar). */
  function yaw(p) { return (p[30].x - p[0].x) / (p[16].x - p[0].x); }
  /** Apertura de boca (labios internos 60-67). Cerrada ≈ 0.02–0.12; muy abierta > 0.4. */
  function mar(p) { return ((dist(p[61], p[67]) + dist(p[62], p[66]) + dist(p[63], p[65])) / 3) / dist(p[60], p[64]); }
  function median(a) { const s = a.slice().sort((x, y) => x - y); return s[Math.floor(s.length / 2)]; }

  let ready = null;
  function loadScript(src) {
    return new Promise((res, rej) => { const s = document.createElement('script'); s.src = src; s.async = true; s.onload = res; s.onerror = () => rej(new Error('NO_LIB')); document.head.appendChild(s); });
  }
  function ensure() {
    if (ready) return ready;
    ready = (async () => {
      if (!g.faceapi) await loadScript(CFG.lib);
      const f = g.faceapi;
      await Promise.all([f.nets.tinyFaceDetector.loadFromUri(CFG.models), f.nets.faceLandmark68Net.loadFromUri(CFG.models), f.nets.faceRecognitionNet.loadFromUri(CFG.models)]);
      try { await f.tf.ready(); } catch (_) { }
    })().catch(e => { ready = null; throw e; });
    return ready;
  }

  async function openCamera(video) {
    const stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'user', width: { ideal: 640 }, height: { ideal: 480 } }, audio: false });
    video.srcObject = stream; video.muted = true; video.setAttribute('playsinline', '');
    await video.play();
    if (!video.videoWidth) await new Promise(r => { video.onloadedmetadata = r; });
    return stream;
  }
  const closeCamera = s => { if (s) s.getTracks().forEach(t => t.stop()); };

  const opts = () => new g.faceapi.TinyFaceDetectorOptions({ inputSize: CFG.inputSize, scoreThreshold: 0.4 });
  const detect = video => g.faceapi.detectAllFaces(video, opts()).withFaceLandmarks();
  const detectDesc = video => g.faceapi.detectAllFaces(video, opts()).withFaceLandmarks().withFaceDescriptors();
  const bigEnough = (d, video) => d.detection.box.width / video.videoWidth >= CFG.minFaceRatio;
  const abortIf = sig => { if (sig && sig.aborted) throw new Error('ABORTED'); };

  // Medidor de cuadros por segundo + métricas en vivo
  let _last = 0, _fps = 0;
  function tick(extra) {
    const n = performance.now(); if (_last) { const f = 1000 / Math.max(1, n - _last); _fps = _fps ? 0.8 * _fps + 0.2 * f : f; } _last = n;
    if (CFG.onMetrics) { try { CFG.onMetrics(Object.assign({ fps: _fps, backend: g.faceapi && g.faceapi.tf ? g.faceapi.tf.getBackend() : '' }, extra)); } catch (_) { } }
  }

  /** Mide la posición "de frente" de la persona (mediana del giro en varios cuadros) y devuelve su descriptor. */
  async function baseline(video, say, sig, timeout) {
    const t0 = performance.now(), ys = [], ms = [];
    while (performance.now() - t0 < (timeout || CFG.poseTimeout)) {
      abortIf(sig);
      const ds = await detect(video);
      if (ds.length > 1) { say('Debe haber una sola persona frente a la cámara'); ys.length = 0; ms.length = 0; }
      else if (ds.length === 1) {
        const d = ds[0], y = yaw(d.landmarks.positions); tick({ yaw: y, mar: mar(d.landmarks.positions), faces: 1 });
        if (!bigEnough(d, video)) { say('Acércate un poco a la cámara'); ys.length = 0; ms.length = 0; }
        else if (y < 0.34 || y > 0.66) { say('Mira de frente a la cámara'); ys.length = 0; ms.length = 0; }
        else { say('Mira de frente, sin moverte…'); ys.push(y); ms.push(mar(d.landmarks.positions)); if (ys.length >= 4) break; }
      } else { tick({ faces: 0 }); say('No veo tu rostro: mejora la luz y centra la cara'); ys.length = 0; ms.length = 0; }
      await sleep(40);
    }
    if (ys.length < 4) return null;
    const full = await detectDesc(video);                         // descriptor del cuadro actual
    const f1 = full.length === 1 ? full[0] : null; if (!f1) return null;
    return { y0: median(ys), m0: median(ms), det: f1, descriptor: f1.descriptor };
  }

  /** Espera una pose relativa a la base: 'front' | 'L' | 'R'. Calcula el descriptor solo al final (más rápido). */
  async function waitPose(video, pose, y0, say, sig, delta, timeout) {
    const t0 = performance.now(); let ok = 0; const need = delta || CFG.turnDelta;
    while (performance.now() - t0 < (timeout || CFG.poseTimeout)) {
      abortIf(sig);
      const ds = await detect(video);
      if (ds.length > 1) { say('Debe haber una sola persona frente a la cámara'); ok = 0; }
      else if (ds.length === 1) {
        const d = ds[0], y = yaw(d.landmarks.positions), dy = y - y0; tick({ yaw: y, y0, mar: mar(d.landmarks.positions), faces: 1 });
        const hit = pose === 'front' ? Math.abs(dy) <= CFG.frontTol : pose === 'L' ? dy >= need : dy <= -need;
        if (!bigEnough(d, video)) { say('Acércate un poco a la cámara'); ok = 0; }
        else if (hit) { if (++ok >= 2) { const full = await detectDesc(video); if (full.length === 1) return full[0]; ok = 0; } }
        else ok = 0;
      } else { tick({ faces: 0 }); ok = 0; }
      await sleep(30);
    }
    return null;
  }

  const PROMPTS = {
    turnL: 'Gira la cabeza un poco hacia TU izquierda y mantenla un segundo', turnR: 'Gira la cabeza un poco hacia TU derecha y mantenla un segundo',
    mouth: 'Abre la boca bien grande un momento'
  };

  /** Reto de vida relativo a la base. Devuelve true si se cumple antes del timeout. */
  async function runChallenge(video, kind, y0, m0, say, sig) {
    const t0 = performance.now(); let hold = 0; const mars = [m0];
    while (performance.now() - t0 < CFG.challengeTimeout) {
      abortIf(sig);
      const ds = await detect(video);
      if (ds.length !== 1) { say('Debe haber una sola persona frente a la cámara'); hold = 0; await sleep(40); continue; }
      const p = ds[0].landmarks.positions, y = yaw(p), m = mar(p); tick({ yaw: y, y0, mar: m, faces: 1 });
      if (kind === 'mouth') {
        mars.push(m); if (mars.length > 20) mars.shift();
        const base = Math.min(...mars);
        hold = (mars.length >= 4 && m - base >= CFG.marDelta && m >= 0.3) ? hold + 1 : 0;   // base = boca cerrada (la de reposo o la más cerrada vista)
      } else {
        const dy = y - y0; const got = kind === 'turnL' ? dy : -dy;
        hold = got >= CFG.turnDelta ? hold + 1 : 0;
        if (got > 0.02 && got < CFG.turnDelta) say(PROMPTS[kind] + '  (' + Math.round(100 * got / CFG.turnDelta) + ' %)');
      }
      if (hold >= 2) return true;
      await sleep(30);
    }
    return false;
  }

  function pickChallenges(n) {
    const turn = Math.random() < 0.5 ? 'turnL' : 'turnR';
    if (n <= 1) return [['turnL', 'turnR', 'mouth'][Math.floor(Math.random() * 3)]];
    return Math.random() < 0.5 ? [turn, 'mouth'] : ['mouth', turn];
  }

  // ── Plantilla cifrada ──
  const tplKey = () => 'face|' + TIA.uid();
  async function loadTemplates() {
    const env = await TIA.DB.get('kv', tplKey()); if (!env) return null;
    try { const o = await TIA.Vault.deviceDecrypt(env); return (o.t || o).map(a => Float32Array.from(a)); } catch (_) { return null; }
  }
  const bestDist = (d, tpl) => tpl.reduce((m, t) => Math.min(m, g.faceapi.euclideanDistance(d, t)), 9);

  const TIAFace = {
    cfg: CFG, ready: ensure, openCamera, closeCamera,
    _math: { ear, yaw, mar, median },
    async isEnrolled() { return !!(await TIA.DB.get('kv', tplKey())); },
    async remove() { await TIA.DB.del('kv', tplKey()); await TIA.Audit.log('rostro_eliminado'); },

    /** Registra el rostro: base de frente + 5 muestras (frente, izquierda, derecha, frente, sonrisa). El giro a cada lado es la prueba de vida. */
    async enroll({ video, onStatus, signal }) {
      const say = onStatus || (() => { });
      try {
        say('Cargando reconocimiento facial…'); await ensure();
        say('Mira de frente a la cámara'); const b = await baseline(video, say, signal);
        if (!b) return { ok: false, reason: 'NO_FACE' };
        const steps = [['Mira al frente', 'front', 0], ['Gira la cabeza un poco hacia TU izquierda', 'L', 1], ['Ahora un poco hacia TU derecha', 'R', 1], ['Vuelve al frente', 'front', 0], ['Mira al frente y sonríe', 'front', 0]];
        const out = [{ d: Array.from(b.descriptor), side: false }];
        for (const [msg, pose, side] of steps) {
          say(msg); const d = await waitPose(video, pose, b.y0, say, signal, CFG.turnDeltaEnroll, 14000);
          if (!d) return { ok: false, reason: side ? 'LIVENESS' : 'NO_POSE' };
          out.push({ d: Array.from(d.descriptor), side: !!side }); await sleep(350);
        }
        const fr = out.filter(o => !o.side).map(o => Float32Array.from(o.d)), sd = out.filter(o => o.side).map(o => Float32Array.from(o.d));
        for (let i = 1; i < fr.length; i++) if (g.faceapi.euclideanDistance(fr[0], fr[i]) > 0.5) return { ok: false, reason: 'INCONSISTENT' };
        for (const s of sd) if (bestDist(s, fr) > 0.75) return { ok: false, reason: 'INCONSISTENT' };
        await TIA.DB.set('kv', tplKey(), await TIA.Vault.deviceEncrypt({ v: 2, t: out.map(o => o.d) }));
        await TIA.Audit.log('rostro_registrado');
        return { ok: true };
      } catch (e) { return { ok: false, reason: e.message === 'ABORTED' ? 'ABORTED' : 'ERROR', error: e.message }; }
    },

    /** Verifica identidad + vida. Si pasa, desbloquea la bóveda con la clave de dispositivo. */
    async verify({ video, onStatus, signal, challenges }) {
      const say = onStatus || (() => { });
      try {
        const st = await TIA.Vault.faceStatus();
        if (st.blocked) return { ok: false, reason: 'FACE_BLOCKED' };
        if (TIA.Vault.enabled && !st.pinFresh) return { ok: false, reason: 'PIN_REQUIRED' };
        const tpl = await loadTemplates(); if (!tpl) return { ok: false, reason: 'NOT_ENROLLED' };
        say('Cargando reconocimiento facial…'); await ensure();
        const fail = async (reason, d) => { if (reason === 'NO_MATCH' || reason === 'LIVENESS') await TIA.Vault.faceFailed(); return { ok: false, reason, distance: d }; };

        const b = await baseline(video, say, signal, 10000);
        if (!b) return { ok: false, reason: 'NO_FACE' };
        const d0 = bestDist(b.descriptor, tpl);
        if (d0 > CFG.firstProbe) return fail('NO_MATCH', d0);

        for (const k of pickChallenges(challenges || CFG.challenges)) {
          say(PROMPTS[k]);
          if (!(await runChallenge(video, k, b.y0, b.m0, say, signal))) return fail('LIVENESS');
        }

        say('Vuelve a mirar al frente');
        const ds = []; let good = 0;
        for (let i = 0; i < 6 && good < 2; i++) {
          const p = await waitPose(video, 'front', b.y0, say, signal, 0, 4000);
          if (!p) continue;
          const d = bestDist(p.descriptor, tpl); ds.push(d); if (d <= CFG.threshold) good++;
          await sleep(100);
        }
        if (good < 2) return fail('NO_MATCH', ds.length ? median(ds) : 9);

        const r = await (TIA.Vault.enabled ? TIA.Vault.unlockWithDevice() : Promise.resolve({ ok: true }));
        if (!r.ok) return { ok: false, reason: r.reason };
        await TIA.Audit.log('rostro_verificado', 'dist=' + median(ds).toFixed(2));
        return { ok: true, distance: median(ds) };
      } catch (e) { return { ok: false, reason: e.message === 'ABORTED' ? 'ABORTED' : 'ERROR', error: e.message }; }
    }
  };
  g.TIAFace = TIAFace;
})(window);
