/*! tia-glow-ui.js — Pantalla de bloqueo (rostro/PIN), panel de seguridad, modo offline, diario persistente y service worker.
 *  Requiere: tia-core.js, tia-face.js, tia-health.js
 */
(function (g) {
  'use strict';
  const $ = id => document.getElementById(id);
  const esc = s => String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const BASE = ((document.currentScript && document.currentScript.src) || 'frontend/x').replace(/[^/]*$/, '');
  const CFG_KEY = 'nt_sec_cfg';
  const cfg = () => Object.assign({ autolock: 5, level: 2 }, JSON.parse(localStorage.getItem(CFG_KEY) || '{}'));
  const saveCfg = o => localStorage.setItem(CFG_KEY, JSON.stringify(Object.assign(cfg(), o)));
  const toast = (m, i) => { if (g.showToast) g.showToast(m, i); };

  // Recursos de ayuda (México). Verifica y ajusta según tu región.
  g.TIA_CRISIS = g.TIA_CRISIS || [
    { n: 'Línea de la Vida', t: '800 911 2000' },
    { n: 'SAPTEL', t: '(55) 5259-8121' },
    { n: 'Emergencias', t: '911' }
  ];

  // ═════════════ Modal genérico ═════════════
  function modal(html) {
    const w = document.createElement('div'); w.className = 'tia-modal';
    w.innerHTML = '<div class="tia-modal-box">' + html + '</div>'; document.body.appendChild(w); return w;
  }
  function ask(title, fields, okText) {
    return new Promise(res => {
      const m = modal(`<h3>${esc(title)}</h3>${fields.map(f => `<label>${esc(f.label)}<input id="tia-f-${f.id}" type="${f.type || 'password'}" autocomplete="off" placeholder="${esc(f.ph || '')}"></label>`).join('')}
        <p class="tia-err" id="tia-f-err"></p><div class="tia-modal-act"><button class="tia-btn ghost" id="tia-f-no">Cancelar</button><button class="tia-btn" id="tia-f-ok">${esc(okText || 'Aceptar')}</button></div>`);
      const done = v => { m.remove(); res(v); };
      m.querySelector('#tia-f-no').onclick = () => done(null);
      m.querySelector('#tia-f-ok').onclick = () => { const o = {}; fields.forEach(f => o[f.id] = m.querySelector('#tia-f-' + f.id).value); done(o); };
      const first = m.querySelector('input'); first && first.focus();
    });
  }
  const confirmBox = (title, msg, ok) => new Promise(res => {
    const m = modal(`<h3>${esc(title)}</h3><p>${esc(msg)}</p><div class="tia-modal-act"><button class="tia-btn ghost" id="c-no">Cancelar</button><button class="tia-btn danger" id="c-ok">${esc(ok || 'Confirmar')}</button></div>`);
    m.querySelector('#c-no').onclick = () => { m.remove(); res(false); }; m.querySelector('#c-ok').onclick = () => { m.remove(); res(true); };
  });
  function camModal(title) {
    const m = modal(`<h3>${esc(title)}</h3><div class="tia-cam"><video playsinline muted></video><div class="tia-ring"></div></div><p class="tia-status" id="cm-st">Iniciando cámara…</p><p class="tia-debug" id="cm-dbg"></p><div class="tia-modal-act"><button class="tia-btn ghost" id="cm-x">Cancelar</button></div>`);
    const ac = new AbortController(); let stream = null;
    const v = m.querySelector('video');
    return {
      video: v, signal: ac.signal, status: t => { m.querySelector('#cm-st').textContent = t; },
      async open() { stream = await TIAFace.openCamera(v); }, 
      close() { ac.abort(); TIAFace.closeCamera(stream); m.remove(); },
      onCancel(fn) { m.querySelector('#cm-x').onclick = fn; }
    };
  }
  const fmtMetrics = m => m ? ('fps ' + (m.fps || 0).toFixed(0) + ' · ' + (m.backend || '?') + (m.faces === 0 ? ' · sin rostro' : '') + (m.yaw != null ? ' · giro ' + (m.y0 != null ? (m.yaw - m.y0 >= 0 ? '+' : '') + (m.yaw - m.y0).toFixed(2) : m.yaw.toFixed(2)) : '') + (m.mar != null ? ' · boca ' + m.mar.toFixed(2) : '')) : '';
  const msgFor = r => ({
    NO_MATCH: 'No te reconocí. Intenta con más luz de frente y sin lentes oscuros, o usa tu PIN.', LIVENESS: 'No detecté el movimiento pedido. Hazlo un poco más marcado (gira más la cabeza o abre más la boca), con buena luz, o usa tu PIN.',
    FACE_BLOCKED: 'Demasiados intentos con el rostro. Entra con tu PIN.', PIN_REQUIRED: 'Por seguridad, hoy toca entrar con tu PIN.',
    NO_FACE: 'No detecté tu rostro. Acércate y mejora la luz.', NOT_ENROLLED: 'Aún no registras tu rostro.', NO_POSE: 'No pude capturar tu rostro. Centra la cara, acércate y usa buena luz.',
    INCONSISTENT: 'Las capturas no coinciden entre sí (¿se movió mucho la cara o había otra persona?). Repite el registro solo/a, de frente y con buena luz.', ABORTED: 'Cancelado.', ERROR: 'No pude usar la cámara o el reconocimiento. Revisa permisos y conexión local.'
  }[r] || 'No se pudo completar.');

  // ═════════════ Pantalla de bloqueo ═════════════
  let lockEl = null, faceAC = null, faceStream = null;
  function buildLock() {
    if (lockEl) return lockEl;
    lockEl = document.createElement('div'); lockEl.id = 'tia-lock'; lockEl.className = 'tia-lock'; lockEl.hidden = true;
    lockEl.innerHTML = `<div class="tia-lock-box">
      <img src="${BASE}TIA.png" class="tia-lock-logo" alt="Therap-IA">
      <h3>Tu espacio está protegido</h3>
      <div class="tia-cam" id="tia-cam" style="display:none"><video id="tia-video" playsinline muted></video><div class="tia-ring"></div></div>
      <p class="tia-status" id="tia-lock-msg">Verifica que eres tú para continuar</p><p class="tia-debug" id="tia-lock-dbg"></p>
      <div class="tia-lock-actions"><button class="tia-btn" id="tia-face-btn">🙂 Entrar con rostro</button></div>
      <div class="tia-pin-row"><input type="password" id="tia-pin" autocomplete="current-password" placeholder="PIN o contraseña"><button class="tia-btn" id="tia-pin-btn">Entrar</button></div>
      <a href="#" id="tia-logout" class="tia-link">Cerrar sesión</a></div>`;
    document.body.appendChild(lockEl);
    $('tia-face-btn').onclick = faceUnlock;
    $('tia-pin-btn').onclick = pinUnlock;
    $('tia-pin').addEventListener('keydown', e => { if (e.key === 'Enter') pinUnlock(); });
    $('tia-logout').onclick = e => { e.preventDefault(); if (g.confirmLogout) g.confirmLogout(); else location.href = '/'; };
    return lockEl;
  }
  const lmsg = t => { const e = $('tia-lock-msg'); if (e) e.textContent = t; };
  async function showLock(autoFace) {
    buildLock(); lockEl.hidden = false; document.documentElement.classList.add('tia-locked');
    const enrolled = await TIAFace.isEnrolled(), fs = await TIA.Vault.faceStatus();
    const faceOK = enrolled && !fs.blocked && fs.pinFresh;
    $('tia-face-btn').style.display = enrolled ? '' : 'none';
    $('tia-face-btn').disabled = !faceOK;
    lmsg(!enrolled ? 'Ingresa tu PIN' : fs.blocked ? 'Rostro bloqueado por intentos fallidos: usa tu PIN' : !fs.pinFresh ? 'Por seguridad, hoy toca entrar con tu PIN' : 'Verifica que eres tú para continuar');
    if (faceOK && autoFace !== false) faceUnlock(); else setTimeout(() => $('tia-pin') && $('tia-pin').focus(), 100);
  }
  function hideLock() {
    if (lockEl) lockEl.hidden = true; document.documentElement.classList.remove('tia-locked');
    if ($('tia-pin')) $('tia-pin').value = '';
    TIA.AutoLock.start(cfg().autolock); afterUnlock();
  }
  async function faceUnlock() {
    if (faceAC) return; faceAC = new AbortController();
    const cam = $('tia-cam'), v = $('tia-video'); $('tia-face-btn').disabled = true;
    try {
      cam.style.display = ''; lmsg('Abriendo cámara…');
      faceStream = await TIAFace.openCamera(v);
      TIAFace.cfg.onMetrics = mm => { const e = $('tia-lock-dbg'); if (e) e.textContent = fmtMetrics(mm); };
      const r = await TIAFace.verify({ video: v, signal: faceAC.signal, onStatus: lmsg, challenges: cfg().level });
      if (r.ok) { lmsg('¡Listo!'); hideLock(); } else { lmsg(msgFor(r.reason)); }
    } catch (e) { lmsg(e && e.name === 'NotAllowedError' ? 'Permiso de cámara denegado. Usa tu PIN.' : msgFor('ERROR')); }
    finally {
      TIAFace.closeCamera(faceStream); faceStream = null; faceAC = null; cam.style.display = 'none';
      const fs = await TIA.Vault.faceStatus(); $('tia-face-btn').disabled = fs.blocked || !fs.pinFresh;
    }
  }
  async function pinUnlock() {
    const pin = $('tia-pin').value; if (!pin) return; $('tia-pin-btn').disabled = true;
    const r = await TIA.Vault.unlockWithPin(pin); $('tia-pin-btn').disabled = false;
    if (r.ok) return hideLock();
    $('tia-pin').value = '';
    lmsg(r.reason === 'LOCKED_OUT' ? 'Demasiados intentos. Espera ' + r.wait + ' s.' : r.wait ? 'PIN incorrecto. Espera ' + r.wait + ' s antes de reintentar.' : 'PIN incorrecto (' + r.fails + ').');
  }
  g.addEventListener('tia:lock', () => { if (faceAC) faceAC.abort(); showLock(true); });

  // ═════════════ Panel de seguridad (Configuración) ═════════════
  async function renderSecurity() {
    const el = $('sec-card-body'); if (!el) return;
    const c = cfg(), v = TIA.Vault.enabled, f = await TIAFace.isEnrolled(), fs = await TIA.Vault.faceStatus();
    const row = (label, val, ok) => `<div class="cfg-row"><span>${label}</span><b class="sec-pill ${ok ? 'ok' : 'off'}">${val}</b></div>`;
    el.innerHTML = `
      ${row('Bóveda cifrada (AES-256) + PIN', v ? 'Activa' : 'Desactivada', v)}
      ${row('Reconocimiento facial con prueba de vida', f ? (fs.blocked ? 'Bloqueado' : 'Registrado') : 'No registrado', f && !fs.blocked)}
      <div class="sec-actions">
        ${!v ? '<button class="tia-btn" data-sec="enable">🔐 Activar protección (crear PIN)</button>' : `
          <button class="tia-btn ghost" data-sec="change-pin">Cambiar PIN</button>
          <button class="tia-btn" data-sec="enroll">${f ? '🔄 Volver a registrar rostro' : '🙂 Registrar mi rostro'}</button>
          ${f ? '<button class="tia-btn ghost" data-sec="remove-face">Quitar rostro</button>' : ''}
          <button class="tia-btn ghost" data-sec="lock-now">🔒 Bloquear ahora</button>`}
      </div>
      ${v ? `<div class="cfg-row"><span>Bloqueo automático por inactividad</span>
        <select id="sec-autolock">${[1, 2, 5, 10, 15, 30].map(m => `<option value="${m}" ${c.autolock == m ? 'selected' : ''}>${m} min</option>`).join('')}<option value="0" ${c.autolock == 0 ? 'selected' : ''}>Nunca</option></select></div>
        <div class="cfg-row"><span>Seguridad facial</span><select id="sec-level"><option value="1" ${c.level == 1 ? 'selected' : ''}>Estándar (1 reto de vida)</option><option value="2" ${c.level == 2 ? 'selected' : ''}>Alta (2 retos de vida)</option></select></div>` : ''}
      <div class="sec-actions">
        <button class="tia-btn ghost" data-sec="audit">📜 Registro de seguridad</button>
        ${v ? '<button class="tia-btn ghost" data-sec="disable">Desactivar protección</button>' : ''}
        <button class="tia-btn danger" data-sec="wipe">🗑️ Borrar datos locales</button>
      </div>
      <p class="hl-note">Tu plantilla facial se guarda cifrada en este dispositivo y nunca se envía a ningún servidor. Si pierdes el PIN no hay recuperación: es lo que mantiene tus datos ilegibles para terceros.</p>`;
    const a = $('sec-autolock'); if (a) a.onchange = () => { saveCfg({ autolock: +a.value }); TIA.AutoLock.start(+a.value); };
    const l = $('sec-level'); if (l) l.onchange = () => saveCfg({ level: +l.value });
  }
  async function secAction(a) {
    if (a === 'enable') {
      const r = await ask('Crea tu PIN o contraseña', [{ id: 'p1', label: 'PIN (mínimo 6 caracteres)' }, { id: 'p2', label: 'Repítelo' }], 'Activar'); if (!r) return;
      if (r.p1.length < 6) return toast('El PIN debe tener al menos 6 caracteres', '⚠️');
      if (r.p1 !== r.p2) return toast('Los PIN no coinciden', '⚠️');
      await TIA.Vault.setup(r.p1); localStorage.setItem('nt_sec_on', '1'); TIA.AutoLock.start(cfg().autolock);
      toast('Bóveda activada. Ahora registra tu rostro para entrar más rápido.', '🔐'); await TIAHealth.start(); await diaryLoad();
    } else if (a === 'change-pin') {
      const r = await ask('Cambiar PIN', [{ id: 'o', label: 'PIN actual' }, { id: 'n1', label: 'PIN nuevo (mín. 6)' }, { id: 'n2', label: 'Repite el nuevo' }]); if (!r) return;
      if (r.n1 !== r.n2) return toast('Los PIN nuevos no coinciden', '⚠️');
      try { const x = await TIA.Vault.changePin(r.o, r.n1); toast(x.ok ? 'PIN actualizado' : 'PIN actual incorrecto', x.ok ? '✅' : '⚠️'); } catch (e) { toast('El PIN nuevo debe tener al menos 6 caracteres', '⚠️'); }
    } else if (a === 'enroll') {
      const cam = camModal('Registrar rostro'); let fin = false; cam.onCancel(() => { fin = true; TIAFace.cfg.onMetrics = null; cam.close(); });
      try {
        TIAFace.cfg.onMetrics = cam.metrics; await cam.open(); const r = await TIAFace.enroll({ video: cam.video, onStatus: cam.status, signal: cam.signal });
        if (!fin) { TIAFace.cfg.onMetrics = null; cam.close(); toast(r.ok ? 'Rostro registrado. Ya puedes entrar con tu cara.' : msgFor(r.reason), r.ok ? '🙂' : '⚠️'); }
      } catch (e) { if (!fin) { cam.close(); toast(e.name === 'NotAllowedError' ? 'Permiso de cámara denegado' : msgFor('ERROR'), '⚠️'); } }
    } else if (a === 'remove-face') { if (await confirmBox('Quitar rostro', 'Tendrás que entrar solo con PIN.', 'Quitar')) { await TIAFace.remove(); toast('Rostro eliminado', '🗑️'); } }
    else if (a === 'lock-now') TIA.lock('manual');
    else if (a === 'audit') {
      const list = await TIA.Audit.list(40);
      const m = modal(`<h3>Registro de seguridad</h3><div class="tia-audit">${list.length ? list.map(x => `<div><b>${esc(x.type.replace(/_/g, ' '))}</b> <small>${new Date(x.t).toLocaleString('es-MX')}${x.detail ? ' · ' + esc(x.detail) : ''}</small></div>`).join('') : '<p>Sin eventos todavía.</p>'}</div><div class="tia-modal-act"><button class="tia-btn" id="au-ok">Cerrar</button></div>`);
      m.querySelector('#au-ok').onclick = () => m.remove();
    } else if (a === 'disable') {
      const r = await ask('Desactivar protección', [{ id: 'p', label: 'Confirma con tu PIN' }]); if (!r) return;
      const x = await TIA.Vault.disable(r.p); if (x.ok) { localStorage.removeItem('nt_sec_on'); TIA.AutoLock.stop(); toast('Protección desactivada. Tus datos locales quedaron sin cifrar.', '⚠️'); } else toast('PIN incorrecto', '⚠️');
    } else if (a === 'wipe') {
      const r = await ask('Borrar datos locales', [{ id: 't', label: 'Escribe BORRAR para confirmar', type: 'text' }], 'Borrar');
      if (r && r.t.trim().toUpperCase() === 'BORRAR') { await TIA.wipeLocal(); localStorage.removeItem('nt_sec_on'); await TIAFace.remove().catch(() => { }); toast('Datos locales eliminados', '🗑️'); setTimeout(() => location.reload(), 800); }
    }
    renderSecurity();
  }
  document.addEventListener('click', e => { const b = e.target.closest('[data-sec]'); if (b) secAction(b.dataset.sec).catch(err => toast(err.message || 'Error', '⚠️')); });

  // ═════════════ Diario persistente ═════════════
  async function diaryLoad() {
    try {
      const rows = await TIA.SStore.list('diary', 'e|');
      if (rows.length && typeof diaryEntries !== 'undefined') {   // eslint-disable-line no-undef
        diaryEntries.length = 0; rows.sort((a, b) => b.value.ts - a.value.ts).forEach(r => diaryEntries.push({ text: r.value.text, date: r.value.date }));
        if (g.renderDiaryList) g.renderDiaryList();
      }
    } catch (_) { }
  }
  async function diarySave(entry) { const ts = Date.now(); try { await TIA.SStore.put('diary', 'e|' + ts, { text: entry.text, date: entry.date, ts }); } catch (_) { } }

  // ═════════════ Modo offline + acompañante local ═════════════
  const L = {
    ansiedad: ['ansios', 'nervio', 'panico', 'pánico', 'agobi', 'preocup', 'taquicard', 'no puedo respirar', 'miedo'],
    tristeza: ['triste', 'llor', 'vacío', 'vacio', 'deprim', 'sin ganas', 'desanim', 'desánim', 'melanc'],
    enojo: ['enoj', 'furios', 'coraje', 'rabia', 'ira ', 'molest', 'harto', 'harta'],
    soledad: ['solo ', 'sola ', 'soledad', 'nadie me', 'aislad'],
    estres: ['estres', 'estrés', 'presion', 'presión', 'agotad', 'cansad', 'saturad', 'examen', 'tarea', 'trabajo'],
    alegria: ['feliz', 'content', 'alegr', 'emocionad', 'orgullos', 'tranquil']
  };
  const CRISIS = ['suicid', 'quitarme la vida', 'quiero morir', 'no quiero vivir', 'matarme', 'hacerme daño', 'hacerme dano', 'autolesion', 'autolesión', 'cortarme', 'acabar con todo', 'desaparecer para siempre'];
  const TECH = {
    ansiedad: 'Probemos respiración 4-7-8: inhala por la nariz 4 segundos, sostén 7, exhala lento por la boca 8. Repite 4 veces. También puedes usar la sección de respiración guiada, que funciona sin internet.',
    tristeza: 'Ponle nombre a lo que sientes sin juzgarlo. Si puedes, toma agua, abre una ventana o da una vuelta corta; luego escríbelo en tu Diario, que se guarda en tu dispositivo.',
    enojo: 'Antes de responder a nada, exhala largo 5 veces y suelta los hombros. Si puedes, camina 5 minutos. Después escribe qué necesitas realmente en esa situación.',
    soledad: 'Esa sensación pesa. Un paso pequeño: manda un mensaje corto a alguien de confianza ("¿hablamos un rato?"). No tiene que ser una gran conversación.',
    estres: 'Prueba el 5-4-3-2-1: nombra 5 cosas que ves, 4 que sientes al tacto, 3 que oyes, 2 que hueles y 1 que saboreas. Luego elige UNA sola tarea pequeña para empezar.',
    alegria: '¡Qué bueno leerlo! Guarda este momento en tu Diario para recordarlo en días difíciles.',
    neutro: 'Estoy aquí para escucharte. Cuéntame un poco más: ¿qué es lo que más te pesa en este momento?'
  };
  const OPEN = { ansiedad: 'Se nota que hay mucha tensión y eso es agotador.', tristeza: 'Lamento que te sientas así; gracias por contármelo.', enojo: 'Tiene sentido que estés molesto/a; esa emoción también dice algo importante.', soledad: 'Sentirse solo/a duele, y me alegra que lo expreses.', estres: 'Suena a que cargas muchas cosas a la vez.', alegria: 'Me alegra mucho leerte así.', neutro: 'Te leo.' };
  function emotionOf(t) {
    const s = ' ' + t.toLowerCase() + ' '; let best = 'neutro', n = 0;
    for (const [k, ws] of Object.entries(L)) { const c = ws.filter(w => s.includes(w)).length; if (c > n) { n = c; best = k; } }
    return best;
  }
  function reply(text) {
    const s = text.toLowerCase();
    if (CRISIS.some(w => s.includes(w))) {
      let ec = ''; try { const e = JSON.parse(localStorage.getItem('nt_ec') || 'null'); if (e && (e.tel || e.nombre)) ec = '\n\nTu contacto de emergencia: ' + (e.nombre || '') + (e.tel ? ' · ' + e.tel : '') + '.'; } catch (_) { }
      return { crisis: true, text: 'Gracias por decírmelo; lo que sientes importa y no tienes que pasarlo solo/a. Estoy sin conexión, así que no puedo avisar a nadie por ti, pero puedes pedir ayuda ahora mismo:\n' +
        g.TIA_CRISIS.map(r => '• ' + r.n + ': ' + r.t).join('\n') + ec + '\n\nSi estás en peligro inmediato, llama a emergencias. Si puedes, acércate a alguien que esté cerca de ti.' };
    }
    const e = emotionOf(text);
    return { crisis: false, emotion: e, text: OPEN[e] + ' ' + TECH[e] + '\n\n📴 Estoy en modo sin conexión (respuesta local). Cuando vuelva internet seguimos con Therap-IA completo.' };
  }
  async function offlineReply(text, addMsg) {
    const r = reply(text); const el = addMsg(r.text, 'bot');
    try { await TIA.SStore.put('chatlog', 'm|' + Date.now(), { u: text, b: r.text, emo: r.emotion || (r.crisis ? 'crisis' : ''), t: Date.now() }); } catch (_) { }
    if (r.crisis) toast('Si necesitas ayuda ahora, llama a ' + g.TIA_CRISIS[0].n + ': ' + g.TIA_CRISIS[0].t, '🆘');
    return el;
  }

  let bar = null;
  async function updateBar() {
    if (!bar) { bar = document.createElement('div'); bar.id = 'tia-offline-bar'; document.body.appendChild(bar); }
    const n = await TIA.Outbox.count();
    if (!TIA.Net.online) { bar.className = 'show off'; bar.textContent = '📴 Sin internet — Diario, Mi Salud, respiración, juegos y acompañante local siguen funcionando' + (n ? ' · ' + n + ' pendiente(s) por sincronizar' : ''); }
    else if (TIA.Net.backendDown) { bar.className = 'show warn'; bar.textContent = '⚠️ Hay internet, pero no responde el servidor de Therap-IA (¿está encendido uvicorn en el puerto 8000?). Usando el acompañante local.'; }
    else if (n) { bar.className = 'show sync'; bar.textContent = '🔄 Sincronizando ' + n + ' pendiente(s)…'; }
    else { bar.className = ''; bar.textContent = ''; }
  }
  g.addEventListener('tia:net', updateBar); g.addEventListener('tia:outbox', updateBar);

  // ═════════════ Service worker ═════════════
  async function registerSW() {
    if (!('serviceWorker' in navigator)) return;
    try {
      const reg = await navigator.serviceWorker.register(g.TIA_SW_URL || '/sw.js', { scope: g.TIA_SW_SCOPE || '/' });
      await navigator.serviceWorker.ready;
      const urls = [location.pathname + location.search, BASE + 'tia-core.js', BASE + 'tia-face.js', BASE + 'tia-health.js', BASE + 'tia-glow-ui.js', BASE + 'tia-glow.css', BASE + 'vendor/face-api.js',
        BASE + 'TIA.png', BASE + 'T.png', ...['tiny_face_detector', 'face_landmark_68', 'face_recognition'].flatMap(m => [BASE + 'models/' + m + '_model-weights_manifest.json', BASE + 'models/' + m + '_model.bin'])];
      (reg.active || navigator.serviceWorker.controller)?.postMessage({ type: 'PRECACHE', urls });
    } catch (e) { console.warn('[TIA] Service worker no disponible:', e.message); }
  }

  // ═════════════ Arranque ═════════════
  function afterUnlock() { TIAHealth.start(); diaryLoad(); TIA.Outbox.flush(); renderSecurity(); updateBar(); }
  async function boot() {
    await TIA.init(); updateBar(); registerSW();
    if (TIA.Vault.enabled) { localStorage.setItem('nt_sec_on', '1'); showLock(true); }
    else {
      localStorage.removeItem('nt_sec_on'); document.documentElement.classList.remove('tia-locked'); afterUnlock();
      if (!sessionStorage.getItem('nt_sec_nudge')) { sessionStorage.setItem('nt_sec_nudge', '1'); setTimeout(() => toast('🔐 Protege tus datos: activa PIN y rostro en Configuración → Seguridad', ''), 6000); }
    }
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot); else boot();

  g.TIAGlow = { offlineReply, diarySave, diaryLoad, renderSecurity, showLock, ask, modal, _reply: reply };
})(window);
