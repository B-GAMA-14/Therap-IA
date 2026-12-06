/*! tia-health.js — Mi Salud: pasos, sueño, frecuencia cardíaca, hidratación y ánimo
 *  Fuentes: sensores del teléfono (pasos), reloj/banda BLE con servicio estándar de ritmo cardíaco (Web Bluetooth),
 *           modo dormir con el teléfono, importación CSV/JSON (Zepp, Mi Fitness, Google Fit, Fitbit, etc.) y registro manual.
 *  Datos: se guardan en el dispositivo (cifrados si hay bóveda). Solo se envían al especialista con consentimiento
 *         explícito por categoría, y se pueden revocar y borrar. Requiere tia-core.js.
 */
(function (g) {
  'use strict';
  const FB = 'https://www.gstatic.com/firebasejs/10.7.1/';
  const CONSENT_KEY = 'nt_health_consent', GOALS_KEY = 'nt_health_goals';
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const esc = s => String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  const H = {
    days: {}, locked: false, ready: false, saveT: null,
    goals: Object.assign({ steps: 8000, sleep: 8, water: 8 }, JSON.parse(localStorage.getItem(GOALS_KEY) || '{}')),
    consent: Object.assign({ compartir: false, pasos: false, sueno: false, fc: false, animo: false, hidratacion: false }, JSON.parse(localStorage.getItem(CONSENT_KEY) || '{}')),
    live: { steps: false, hr: false, hrNow: 0, hrDevice: '', sleep: false },
    delta: { steps: 0, hr: [], sleep: null }
  };
  const emptyDay = d => ({ date: d, steps: 0, distance_m: 0, kcal: 0, sleep: null, hr: null, water: 0, mood: 0, sources: {}, updated: 0 });
  const today = () => { const k = TIA.dayKey(); return H.days[k] || (H.days[k] = emptyDay(k)); };

  // ───────────── Persistencia ─────────────
  async function load() {
    H.days = {};
    for (const { key, value } of await TIA.SStore.list('health', 'd|')) if (value) H.days[key.slice(2)] = Object.assign(emptyDay(key.slice(2)), value);
    const t = today();
    // aplica lo acumulado mientras la app estuvo bloqueada
    if (H.delta.steps) { addStepsTo(t, H.delta.steps); H.delta.steps = 0; }
    H.delta.hr.forEach(b => mergeHR(t, b)); H.delta.hr = [];
    if (H.delta.sleep) { setSleep(H.delta.sleep.date, H.delta.sleep.data); H.delta.sleep = null; }
    H.ready = true;
  }
  async function saveDay(k) {
    const d = H.days[k]; if (!d) return; d.updated = Date.now();
    try { await TIA.SStore.put('health', 'd|' + k, d); } catch (e) { if (e.message !== 'LOCKED') console.warn('[health]', e); return; }
    queueSync(k);
  }
  function scheduleSave() { clearTimeout(H.saveT); H.saveT = setTimeout(() => saveDay(TIA.dayKey()), 4000); }

  // ───────────── Pasos ─────────────
  const stride = () => (parseFloat(localStorage.getItem('nt_health_height_cm')) || 165) * 0.415 / 100;
  function addStepsTo(d, n) {
    d.steps += n; d.distance_m = Math.round(d.steps * stride());
    d.kcal = Math.round(d.steps * 0.04 * ((parseFloat(localStorage.getItem('nt_health_weight_kg')) || 70) / 70));
    d.sources.pasos = d.sources.pasos || 'telefono';
  }
  function onStep(n) {
    if (H.locked) { H.delta.steps += n; return; }
    addStepsTo(today(), n); scheduleSave(); renderLive();
  }
  /** Detector de pasos por picos de aceleración, con racha mínima para descartar sacudidas. */
  class StepDetector {
    constructor(cb) { this.cb = cb; this.grav = 9.81; this.f = 0; this.p1 = 0; this.p2 = 0; this.last = 0; this.streak = 0; }
    push(ax, ay, az, t) {
      const m = Math.sqrt(ax * ax + ay * ay + az * az);
      this.grav = 0.98 * this.grav + 0.02 * m;
      this.f = 0.7 * this.f + 0.3 * (m - this.grav);
      const v = this.f;
      if (this.p1 > this.p2 && this.p1 >= v && this.p1 > 1.0 && (t - this.last) > 250) {
        this.streak = (t - this.last) < 1200 ? this.streak + 1 : 1;
        this.last = t;
        if (this.streak === 4) this.cb(4); else if (this.streak > 4) this.cb(1);   // cuenta tras 4 pasos seguidos
      }
      this.p2 = this.p1; this.p1 = v;
    }
  }
  let stepDet = null, motionHandler = null;
  function motionListener(ev) {
    const a = ev.accelerationIncludingGravity; if (!a || a.x == null) return;
    const t = performance.now();
    if (stepDet) stepDet.push(a.x, a.y, a.z, t);
    sleepMotion(a, t);
  }
  async function ensureMotion() {
    if (typeof DeviceMotionEvent === 'undefined') throw new Error('Este dispositivo no tiene sensor de movimiento (usa un teléfono).');
    if (typeof DeviceMotionEvent.requestPermission === 'function') {
      const r = await DeviceMotionEvent.requestPermission(); if (r !== 'granted') throw new Error('Permiso de movimiento denegado.');
    }
    if (!motionHandler) { motionHandler = motionListener; g.addEventListener('devicemotion', motionHandler); }
  }
  async function toggleSteps() {
    if (H.live.steps) { stepDet = null; H.live.steps = false; return render(); }
    await ensureMotion(); stepDet = new StepDetector(onStep); H.live.steps = true;
    toast('Contando pasos con este teléfono. Funciona con la app abierta; para todo el día conecta un reloj o importa datos.', '👟');
    render();
  }

  // ───────────── Frecuencia cardíaca (BLE) ─────────────
  let hrAgg = [];
  function mergeHR(d, b) {
    const h = d.hr || (d.hr = { min: 999, max: 0, avg: 0, n: 0, reposo: null });
    h.avg = Math.round((h.avg * h.n + b.sum) / (h.n + b.n)); h.n += b.n;
    h.min = Math.min(h.min, b.min); h.max = Math.max(h.max, b.max);
    if (b.min1 != null) h.reposo = h.reposo == null ? b.min1 : Math.min(h.reposo, b.min1);
    d.sources.fc = 'reloj';
  }
  function onBpm(bpm) {
    if (bpm < 30 || bpm > 220) return;
    H.live.hrNow = bpm; hrAgg.push(bpm);
    if (hrAgg.length >= 30) {   // cada 30 lecturas se consolida un bloque
      const sum = hrAgg.reduce((a, b) => a + b, 0), b = { sum, n: hrAgg.length, min: Math.min(...hrAgg), max: Math.max(...hrAgg), min1: Math.round(sum / hrAgg.length) };
      hrAgg = [];
      if (H.locked) H.delta.hr.push(b); else { mergeHR(today(), b); scheduleSave(); }
    }
    renderLive();
  }
  let hrDev = null;
  function info(title, html) {
    if (g.TIAGlow && g.TIAGlow.modal) {
      const m = g.TIAGlow.modal('<h3>' + esc(title) + '</h3><div style="text-align:left;font-size:.82rem;line-height:1.55">' + html + '</div><div class="tia-modal-act"><button class="tia-btn" id="inf-ok">Entendido</button></div>');
      m.querySelector('#inf-ok').onclick = () => m.remove();
    } else alert(title);
  }
  /** Muestra TODOS los dispositivos BLE cercanos (no solo los que anuncian ritmo cardíaco) y comprueba si el elegido expone el servicio estándar. */
  async function connectHR() {
    if (!navigator.bluetooth) throw new Error('Web Bluetooth no está disponible. Usa Chrome o Edge (Windows, Android o Mac); no funciona en iPhone/Safari ni en Firefox.');
    let dev;
    try { dev = await navigator.bluetooth.requestDevice({ acceptAllDevices: true, optionalServices: ['heart_rate', 'battery_service', 'device_information'] }); }
    catch (e) {
      if (e.name === 'NotFoundError') {
        if (/cancel/i.test(e.message || '')) return;
        return info('No apareció ningún dispositivo', '<p>El selector de Bluetooth no encontró nada. Revisa:</p><ul style="margin:6px 0 0 18px"><li>Bluetooth del equipo encendido y permiso concedido al navegador.</li><li>Reloj encendido y a menos de 1 m.</li><li><b>Desconéctalo del teléfono</b> (apaga el Bluetooth del teléfono o cierra la app del reloj): casi todos los relojes aceptan una sola conexión y mientras están enlazados no se anuncian a otros equipos.</li></ul>');
      }
      throw e;
    }
    const name = dev.name || 'Dispositivo sin nombre';
    let srv;
    try { srv = await dev.gatt.connect(); }
    catch (e) { return info('No pude conectar con ' + esc(name), '<p>El reloj rechazó o no completó la conexión (' + esc(e.message || e.name) + ').</p><p>Suele pasar cuando está enlazado al teléfono o cuando es un reloj que solo habla con su propia app. Desconéctalo del teléfono y prueba otra vez.</p>'); }
    let svc = null;
    try { svc = await srv.getPrimaryService('heart_rate'); } catch (_) { }
    if (!svc) {
      try { dev.gatt.disconnect(); } catch (_) { }
      return info(esc(name) + ' no comparte su ritmo cardíaco', '<p>Sí hubo conexión Bluetooth, pero este dispositivo <b>no expone el servicio estándar de ritmo cardíaco</b>, así que ninguna página web puede leerlo.</p><p>Es lo normal en relojes con sistema propio que envían sus datos solo a su app (por ejemplo los Moto Watch). Alternativas: <b>Importar</b> el archivo si su app permite exportar, o anotar pasos, sueño y pulso a mano.</p>');
    }
    const attach = async () => {
      const server = await dev.gatt.connect(); const sv = await server.getPrimaryService('heart_rate');
      const ch = await sv.getCharacteristic('heart_rate_measurement'); await ch.startNotifications();
      ch.addEventListener('characteristicvaluechanged', e => { const v = e.target.value; onBpm((v.getUint8(0) & 1) ? v.getUint16(1, true) : v.getUint8(1)); });
    };
    dev.addEventListener('gattserverdisconnected', async () => {
      H.live.hr = false; render();
      for (let i = 0; i < 3 && !H.live.hr; i++) { try { await new Promise(r => setTimeout(r, 2000)); await attach(); H.live.hr = true; render(); } catch (_) { } }
    });
    try { await attach(); } catch (e) { return info('No pude leer el pulso de ' + esc(name), '<p>' + esc(e.message || e.name) + '</p><p>En algunos relojes hay que activar "transmitir ritmo cardíaco" (o abrir un entrenamiento) para que empiece a enviarlo.</p>'); }
    hrDev = dev; H.live.hr = true; H.live.hrDevice = name; render();
    toast('Conectado a ' + name, '⌚');
  }
  async function addManualHR() {
    if (!g.TIAGlow) return;
    const r = await g.TIAGlow.ask('Anotar pulso', [{ id: 'v', label: 'Pulso en reposo (latidos por minuto)', type: 'number', ph: 'p. ej. 72' }], 'Guardar'); if (!r) return;
    const v = parseInt(r.v, 10); if (!(v >= 30 && v <= 220)) return toast('Escribe un pulso entre 30 y 220', '⚠️');
    mergeHR(today(), { sum: v, n: 1, min: v, max: v, min1: v }); today().sources.fc = 'manual'; saveDay(TIA.dayKey()); render();
  }
  function disconnectHR() { try { hrDev && hrDev.gatt.disconnect(); } catch (_) { } hrDev = null; H.live.hr = false; H.live.hrNow = 0; render(); }

  // ───────────── Sueño ─────────────
  let wakeLock = null, sleepBins = {}, sleepStart = 0, sleepGrav = 9.81;
  function setSleep(dateKey, data) {
    const d = H.days[dateKey] || (H.days[dateKey] = emptyDay(dateKey));
    d.sleep = data; saveDay(dateKey);
  }
  function sleepMotion(a, t) {
    if (!H.live.sleep) return;
    const m = Math.sqrt(a.x * a.x + a.y * a.y + a.z * a.z); sleepGrav = 0.98 * sleepGrav + 0.02 * m;
    if (Math.abs(m - sleepGrav) > 0.25) { const bin = Math.floor((Date.now() - sleepStart) / 60000); sleepBins[bin] = (sleepBins[bin] || 0) + 1; }
  }
  async function startSleep() {
    await ensureMotion(); sleepStart = Date.now(); sleepBins = {}; H.live.sleep = true;
    try { wakeLock = await navigator.wakeLock.request('screen'); } catch (_) { }
    toast('Modo dormir activo. Deja el teléfono sobre el colchón con la app abierta.', '🌙'); render();
  }
  async function stopSleep() {
    const mins = Math.round((Date.now() - sleepStart) / 60000); H.live.sleep = false;
    try { wakeLock && wakeLock.release(); } catch (_) { } wakeLock = null;
    if (mins < 30) { toast('Menos de 30 min: no se guardó como sueño.', 'ℹ️'); return render(); }
    const restless = Object.values(sleepBins).filter(n => n >= 3).length, eff = 1 - restless / Math.max(1, mins);
    const quality = Math.round(1 + 4 * clamp((eff - 0.6) / 0.4, 0, 1));
    const bed = new Date(sleepStart), wake = new Date();
    const data = { minutes: mins, quality, bed: hm(bed), wake: hm(wake), source: 'telefono-estimado', awakenings: restless };
    if (H.locked) H.delta.sleep = { date: TIA.dayKey(wake), data }; else setSleep(TIA.dayKey(wake), data);
    toast('Sueño guardado: ' + (mins / 60).toFixed(1) + ' h (estimado)', '😴'); render();
  }
  const hm = d => String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0');
  function saveManualSleep() {
    const bed = document.getElementById('hl-bed').value, wake = document.getElementById('hl-wake').value, q = parseInt(document.getElementById('hl-q').value, 10) || 3;
    if (!bed || !wake) return toast('Indica hora de dormir y de despertar', '⚠️');
    let m = (parseInt(wake.slice(0, 2), 10) * 60 + parseInt(wake.slice(3), 10)) - (parseInt(bed.slice(0, 2), 10) * 60 + parseInt(bed.slice(3), 10)); if (m <= 0) m += 1440;
    setSleep(TIA.dayKey(), { minutes: m, quality: q, bed, wake, source: 'manual' }); toast('Sueño guardado: ' + (m / 60).toFixed(1) + ' h', '😴'); render();
  }

  // ───────────── Registro rápido ─────────────
  function setWater(delta) { const d = today(); d.water = clamp(d.water + delta, 0, 30); d.sources.agua = 'manual'; saveDay(TIA.dayKey()); render(); }
  function setMood(v) { const d = today(); d.mood = v; d.sources.animo = 'manual'; saveDay(TIA.dayKey()); render(); }
  function addManualSteps() {
    const v = parseInt(prompt('¿Cuántos pasos quieres sumar?'), 10); if (!v || v < 0 || v > 100000) return;
    addStepsTo(today(), v); today().sources.pasos = 'manual'; saveDay(TIA.dayKey()); render();
  }
  function setGoal(k, v) { H.goals[k] = v; localStorage.setItem(GOALS_KEY, JSON.stringify(H.goals)); render(); }

  // ───────────── Importación CSV/JSON ─────────────
  const ALIAS = {
    date: ['date', 'fecha', 'day', 'dia', 'día'], steps: ['steps', 'pasos', 'step_count'], sleep: ['sleep', 'sueno', 'sueño', 'sleep_hours', 'horas_sueno', 'horas_sueño', 'sleep_minutes', 'minutos_sueno'],
    hr: ['hr', 'fc', 'heart_rate', 'bpm', 'avg_hr', 'frecuencia_cardiaca'], kcal: ['calories', 'kcal', 'calorias', 'calorías'], dist: ['distance', 'distancia', 'distance_km', 'km']
  };
  function pick(row, key) { for (const a of ALIAS[key]) { for (const k of Object.keys(row)) if (k.trim().toLowerCase() === a) return row[k]; } return undefined; }
  function parseCSV(text) {
    const lines = text.replace(/\r/g, '').split('\n').filter(l => l.trim()); if (lines.length < 2) return [];
    const sep = (lines[0].match(/;/g) || []).length > (lines[0].match(/,/g) || []).length ? ';' : ',';
    const head = lines[0].split(sep).map(s => s.replace(/^"|"$/g, '').trim());
    return lines.slice(1).map(l => { const c = l.split(sep).map(s => s.replace(/^"|"$/g, '').trim()); const o = {}; head.forEach((h, i) => o[h] = c[i]); return o; });
  }
  function normDate(s) {
    if (!s) return null; s = String(s).trim();
    let m = s.match(/^(\d{4})-(\d{1,2})-(\d{1,2})/); if (m) return m[1] + '-' + m[2].padStart(2, '0') + '-' + m[3].padStart(2, '0');
    m = s.match(/^(\d{1,2})[\/-](\d{1,2})[\/-](\d{4})/); if (m) return m[3] + '-' + m[2].padStart(2, '0') + '-' + m[1].padStart(2, '0');   // dd/mm/yyyy
    return null;
  }
  async function importFile(file) {
    const text = await file.text(); let rows;
    try { const j = JSON.parse(text); rows = Array.isArray(j) ? j : (j.days || j.data || [j]); } catch (_) { rows = parseCSV(text); }
    let n = 0;
    for (const r of rows) {
      const k = normDate(pick(r, 'date')); if (!k) continue;
      const d = H.days[k] || (H.days[k] = emptyDay(k));
      const st = parseFloat(pick(r, 'steps')); if (!isNaN(st)) { d.steps = Math.max(d.steps, Math.round(st)); d.distance_m = Math.round(d.steps * stride()); d.sources.pasos = 'importado'; }
      const kc = parseFloat(pick(r, 'kcal')); if (!isNaN(kc)) d.kcal = Math.round(kc);
      const di = parseFloat(pick(r, 'dist')); if (!isNaN(di)) d.distance_m = Math.round(di < 200 ? di * 1000 : di);
      const sl = parseFloat(pick(r, 'sleep')); if (!isNaN(sl)) d.sleep = { minutes: Math.round(sl <= 24 ? sl * 60 : sl), quality: (d.sleep && d.sleep.quality) || 0, source: 'importado' };
      const hr = parseFloat(pick(r, 'hr')); if (!isNaN(hr) && hr > 30 && hr < 220) { d.hr = Object.assign(d.hr || { min: hr, max: hr, n: 1, reposo: null }, { avg: Math.round(hr) }); d.sources.fc = 'importado'; }
      n++; await saveDay(k);
    }
    toast(n ? n + ' días importados' : 'No encontré columnas válidas (fecha, pasos, sueño…)', n ? '📥' : '⚠️'); render();
  }

  // ───────────── Señales y alertas ─────────────
  const lastDays = n => { const o = []; for (let i = n - 1; i >= 0; i--) { const d = new Date(); d.setDate(d.getDate() - i); const k = TIA.dayKey(d); o.push(H.days[k] || emptyDay(k)); } return o; };
  const avg = a => a.length ? a.reduce((x, y) => x + y, 0) / a.length : 0;
  function signals() {
    const w = lastDays(7), prev = lastDays(14).slice(0, 7), out = [], alerts = [];
    const sl = w.filter(d => d.sleep).map(d => d.sleep.minutes / 60), sl3 = w.slice(-3).filter(d => d.sleep).map(d => d.sleep.minutes / 60);
    if (sl3.length >= 3 && avg(sl3) < 6) { out.push('😴 Has dormido menos de 6 h las últimas 3 noches. Si te sientes agotado/a, vale la pena comentarlo con tu especialista.'); alerts.push('SUENO_BAJO_3D'); }
    if (sl3.length >= 3 && avg(sl3) > 10) { out.push('😴 Llevas varias noches durmiendo más de 10 h. Cuéntaselo a tu especialista si notas poca energía.'); alerts.push('SUENO_ALTO_3D'); }
    const st = w.filter(d => d.steps > 0).map(d => d.steps), stp = prev.filter(d => d.steps > 0).map(d => d.steps);
    if (st.length >= 4 && stp.length >= 4 && avg(st) < avg(stp) * 0.5) { out.push('👟 Tu actividad bajó a menos de la mitad frente a la semana anterior. Una caminata corta suele ayudar al ánimo.'); alerts.push('ACTIVIDAD_BAJA_7D'); }
    const mo = w.filter(d => d.mood > 0).map(d => d.mood);
    if (mo.length >= 5 && avg(mo.slice(-5)) <= 2) { out.push('💜 Tu ánimo se ha registrado bajo varios días seguidos. Hablar con tu especialista puede ayudarte.'); alerts.push('ANIMO_BAJO_5D'); }
    const rep = w.filter(d => d.hr && d.hr.reposo).map(d => d.hr.reposo);
    if (rep.length >= 3 && avg(rep.slice(-3)) > 100) { out.push('❤️ Tu pulso en reposo se ve alto estos días. Si te preocupa, consúltalo con un profesional de salud.'); alerts.push('FC_REPOSO_ALTA'); }
    const pairs = w.filter(d => d.sleep && d.mood > 0);
    if (pairs.length >= 4) {
      const lo = pairs.filter(d => d.sleep.minutes < 360).map(d => d.mood), hi = pairs.filter(d => d.sleep.minutes >= 360).map(d => d.mood);
      if (lo.length && hi.length && avg(hi) - avg(lo) >= 1) out.push('🔎 En tus datos, los días con poco sueño tu ánimo fue más bajo.');
    }
    if (!out.length) out.push('✨ Sin señales de atención esta semana. Seguimos registrando.');
    return { out, alerts };
  }

  // ───────────── Sincronización con el especialista (consentida) ─────────────
  const canShare = () => H.consent.compartir && TIA.uid() !== 'usuario_demo';
  function filterDay(d) {
    const c = H.consent, o = { date: d.date, updated: d.updated };
    if (c.pasos) { o.steps = d.steps; o.distance_m = d.distance_m; o.kcal = d.kcal; }
    if (c.sueno && d.sleep) o.sleep = { minutes: d.sleep.minutes, quality: d.sleep.quality || 0, bed: d.sleep.bed || null, wake: d.sleep.wake || null, source: d.sleep.source };
    if (c.fc && d.hr) o.hr = { min: d.hr.min, avg: d.hr.avg, max: d.hr.max, reposo: d.hr.reposo };
    if (c.animo) o.mood = d.mood;
    if (c.hidratacion) o.water = d.water;
    return o;
  }
  function buildSummary() {
    const w = lastDays(7), t = today(), c = H.consent, sg = signals();
    const s = { uid: TIA.uid(), nombre: localStorage.getItem('nt_nombre') || 'Usuario', actualizado: new Date().toISOString(), consentimiento: Object.assign({}, c), objetivos: H.goals, alertas_salud: [] };
    if (c.pasos) { s.pasos_hoy = t.steps; s.pasos_prom7 = Math.round(avg(w.filter(d => d.steps > 0).map(d => d.steps))); }
    if (c.sueno) { s.sueno_prom7_h = +avg(w.filter(d => d.sleep).map(d => d.sleep.minutes / 60)).toFixed(1); if (sg.alerts.some(a => a.startsWith('SUENO'))) s.alertas_salud.push(...sg.alerts.filter(a => a.startsWith('SUENO'))); }
    if (c.pasos && sg.alerts.includes('ACTIVIDAD_BAJA_7D')) s.alertas_salud.push('ACTIVIDAD_BAJA_7D');
    if (c.fc) { const f = w.filter(d => d.hr).map(d => d.hr.avg); s.fc_prom7 = Math.round(avg(f)); if (sg.alerts.includes('FC_REPOSO_ALTA')) s.alertas_salud.push('FC_REPOSO_ALTA'); }
    if (c.animo) { s.animo_prom7 = +avg(w.filter(d => d.mood > 0).map(d => d.mood)).toFixed(1); if (sg.alerts.includes('ANIMO_BAJO_5D')) s.alertas_salud.push('ANIMO_BAJO_5D'); }
    return s;
  }
  function queueSync(dateKey) {
    if (!canShare()) return;
    const d = H.days[dateKey]; if (!d) return;
    TIA.Outbox.add('salud_dia', { date: dateKey, data: filterDay(d) }, 'day|' + dateKey).catch(() => { });
    TIA.Outbox.add('salud_resumen', buildSummary(), 'resumen').catch(() => { });
  }
  async function fs() {
    const [F, A, Au] = await Promise.all([import(FB + 'firebase-firestore.js'), import(FB + 'firebase-app.js'), import(FB + 'firebase-auth.js')]);
    if (!g.TIA_FIREBASE_CONFIG) throw new Error('Falta TIA_FIREBASE_CONFIG');
    const app = A.getApps().length ? A.getApp() : A.initializeApp(g.TIA_FIREBASE_CONFIG);
    const auth = Au.getAuth(app); await auth.authStateReady();
    if (!auth.currentUser) throw new Error('NO_AUTH');
    return { db: F.getFirestore(app), F };
  }
  TIA.Outbox.register('salud_dia', async p => { const { db, F } = await fs(); await F.setDoc(F.doc(db, 'salud_paciente', TIA.uid(), 'dias', p.date), p.data); });
  TIA.Outbox.register('salud_resumen', async p => { const { db, F } = await fs(); await F.setDoc(F.doc(db, 'salud_resumen', TIA.uid()), p); });
  TIA.Outbox.register('salud_borrar', async p => {
    const { db, F } = await fs();
    for (const k of p.dates) await F.deleteDoc(F.doc(db, 'salud_paciente', TIA.uid(), 'dias', k));
    await F.deleteDoc(F.doc(db, 'salud_resumen', TIA.uid()));
  });
  async function setConsent(key, val) {
    H.consent[key] = val; localStorage.setItem(CONSENT_KEY, JSON.stringify(H.consent));
    TIA.Audit.log('consentimiento_' + key, String(val));
    if (key === 'compartir' && !val) {
      // revocar: detener envíos y borrar lo ya compartido (en cuanto haya red)
      await TIA.Outbox.add('salud_borrar', { dates: Object.keys(H.days) }, 'borrar');
      toast('Dejaste de compartir. Se borrará lo ya enviado a tu especialista.', '🔒');
    } else if (canShare()) { Object.keys(H.days).forEach(queueSync); }
    render();
  }

  // ───────────── UI ─────────────
  const toast = (m, i) => { if (g.showToast) g.showToast(m, i); };
  const ring = (pct, big, small) => {
    const r = 42, c = 2 * Math.PI * r, p = clamp(pct, 0, 1);
    return `<div class="hl-ring"><svg viewBox="0 0 100 100"><circle cx="50" cy="50" r="${r}" class="hl-ring-bg"/><circle cx="50" cy="50" r="${r}" class="hl-ring-fg" stroke-dasharray="${(c * p).toFixed(1)} ${c.toFixed(1)}" transform="rotate(-90 50 50)"/></svg><div class="hl-ring-t"><b>${big}</b><span>${small}</span></div></div>`;
  };
  const moods = ['😞', '😕', '😐', '🙂', '😄'];
  function render() {
    const root = document.getElementById('health-root'); if (!root) return;
    if (H.locked || !H.ready) { root.innerHTML = ''; return; }
    const t = today(), sl = t.sleep ? t.sleep.minutes / 60 : 0, sg = signals(), c = H.consent;
    const btBadge = navigator.bluetooth ? '' : ' <small>(no disponible en este navegador)</small>';
    root.innerHTML = `
    <div class="hl-grid">
      <div class="hl-card"><h4>👟 Pasos de hoy</h4>${ring(t.steps / H.goals.steps, t.steps.toLocaleString('es-MX'), 'meta ' + H.goals.steps.toLocaleString('es-MX'))}
        <div class="hl-mini">${(t.distance_m / 1000).toFixed(2)} km · ${t.kcal} kcal</div></div>
      <div class="hl-card"><h4>😴 Sueño</h4>${ring(sl / H.goals.sleep, sl ? sl.toFixed(1) + ' h' : '—', 'meta ' + H.goals.sleep + ' h')}
        <div class="hl-mini">${t.sleep ? 'Calidad ' + '★'.repeat(t.sleep.quality || 0) + '☆'.repeat(5 - (t.sleep.quality || 0)) + ' · ' + esc(t.sleep.source) : 'Sin registro de hoy'}</div></div>
      <div class="hl-card"><h4>❤️ Ritmo cardíaco</h4>
        <div class="hl-hr" id="hl-hr-now">${H.live.hr && H.live.hrNow ? H.live.hrNow : (t.hr ? t.hr.avg : '—')}<small> bpm</small></div>
        <div class="hl-mini">${t.hr ? `mín ${t.hr.min} · prom ${t.hr.avg} · máx ${t.hr.max}` : 'Conecta un reloj o banda'}</div></div>
      <div class="hl-card"><h4>💧 Agua · 🙂 Ánimo</h4>
        <div class="hl-row"><button data-act="water-" class="hl-btn sm">−</button><b>${t.water}/${H.goals.water} vasos</b><button data-act="water+" class="hl-btn sm">+</button></div>
        <div class="hl-moods">${moods.map((m, i) => `<button data-act="mood" data-v="${i + 1}" class="${t.mood === i + 1 ? 'on' : ''}">${m}</button>`).join('')}</div></div>
    </div>

    <div class="hl-card"><h4>📡 Fuentes de datos</h4>
      <div class="hl-actions">
        <button class="hl-btn ${H.live.steps ? 'on' : ''}" data-act="steps">👟 ${H.live.steps ? 'Contando pasos (tocar para detener)' : 'Contar pasos con este teléfono'}</button>
        <button class="hl-btn ${H.live.hr ? 'on' : ''}" data-act="hr">⌚ ${H.live.hr ? 'Conectado: ' + esc(H.live.hrDevice) + ' (desconectar)' : 'Conectar reloj / banda'}${btBadge}</button>
        <button class="hl-btn ${H.live.sleep ? 'on' : ''}" data-act="sleep">🌙 ${H.live.sleep ? 'Terminar modo dormir' : 'Iniciar modo dormir'}</button>
        <label class="hl-btn">📥 Importar CSV/JSON<input type="file" id="hl-file" accept=".csv,.json,text/csv,application/json" hidden></label>
        <button class="hl-btn" data-act="steps-manual">✍️ Sumar pasos a mano</button>
        <button class="hl-btn" data-act="hr-manual">❤️ Anotar pulso</button>
      </div>
      <p class="hl-note"><b>Reloj:</b> por Bluetooth solo se puede leer el <b>pulso</b>, y solo de relojes/bandas que lo transmitan con el servicio estándar. Los relojes con sistema propio (p. ej. Moto Watch) normalmente solo hablan con su app: usa <b>Importar</b> si esa app exporta un archivo, o anota a mano. Al pulsar "Conectar reloj" verás todos los dispositivos cercanos y la página te dirá si el tuyo es compatible.<br><b>Pasos con el teléfono:</b> solo cuentan con la app abierta.</p>
    </div>

    <div class="hl-card"><h4>📈 Últimos 7 días</h4><canvas id="hl-chart" width="640" height="220"></canvas></div>

    <div class="hl-card"><h4>🛏️ Registrar sueño a mano</h4>
      <div class="hl-form"><label>Me dormí<input type="time" id="hl-bed" value="23:00"></label><label>Desperté<input type="time" id="hl-wake" value="07:00"></label>
      <label>Calidad<select id="hl-q"><option value="1">1 · mala</option><option value="2">2</option><option value="3" selected>3 · regular</option><option value="4">4</option><option value="5">5 · excelente</option></select></label>
      <button class="hl-btn" data-act="sleep-save">Guardar</button></div></div>

    <div class="hl-card"><h4>🔎 Señales de la semana</h4>${sg.out.map(s => `<p class="hl-sig">${esc(s)}</p>`).join('')}
      <p class="hl-note">Son observaciones de bienestar, no un diagnóstico.</p></div>

    <div class="hl-card"><h4>🔐 Compartir con mi especialista</h4>
      <p class="hl-note">Tú decides qué se comparte. Está desactivado por defecto y puedes revocarlo cuando quieras (se borra lo ya enviado).${TIA.uid() === 'usuario_demo' ? ' <b>Inicia sesión con tu cuenta para poder compartir.</b>' : ''}</p>
      <div class="cfg-row"><span><b>Compartir mis datos de salud</b></span><div class="toggle ${c.compartir ? 'on' : ''}" data-act="consent" data-k="compartir"><div class="toggle-k"></div></div></div>
      ${['pasos:Pasos y actividad', 'sueno:Sueño', 'fc:Ritmo cardíaco', 'animo:Estado de ánimo', 'hidratacion:Hidratación'].map(s => { const [k, l] = s.split(':'); return `<div class="cfg-row ${c.compartir ? '' : 'dim'}"><span>${l}</span><div class="toggle ${c[k] ? 'on' : ''}" data-act="consent" data-k="${k}"><div class="toggle-k"></div></div></div>`; }).join('')}
      <div class="hl-mini" id="hl-pending"></div>
    </div>
    <div class="hl-card"><h4>🎯 Metas</h4><div class="hl-form">
      <label>Pasos<input type="number" id="hl-g-steps" value="${H.goals.steps}" min="1000" max="40000" step="500"></label>
      <label>Sueño (h)<input type="number" id="hl-g-sleep" value="${H.goals.sleep}" min="4" max="12" step="0.5"></label>
      <label>Altura (cm)<input type="number" id="hl-h" value="${localStorage.getItem('nt_health_height_cm') || ''}" placeholder="165" min="100" max="230"></label>
      <label>Peso (kg)<input type="number" id="hl-w" value="${localStorage.getItem('nt_health_weight_kg') || ''}" placeholder="70" min="30" max="250"></label>
      <button class="hl-btn" data-act="goals">Guardar</button></div></div>`;
    drawChart(); renderPending();
    const f = document.getElementById('hl-file'); if (f) f.onchange = () => f.files[0] && importFile(f.files[0]);
  }
  function renderLive() {
    const hr = document.getElementById('hl-hr-now'); if (hr && H.live.hrNow) hr.innerHTML = H.live.hrNow + '<small> bpm</small>';
    if (!renderLive._t) renderLive._t = setTimeout(() => { renderLive._t = null; if (document.getElementById('view-health')?.classList.contains('active')) render(); }, 2500);
  }
  async function renderPending() {
    const el = document.getElementById('hl-pending'); if (!el) return;
    const n = (await TIA.Outbox.count()); el.textContent = n ? '⏳ ' + n + ' elemento(s) esperando conexión para sincronizar' : (canShare() ? '✅ Sincronizado' : '');
  }
  function drawChart() {
    const cv = document.getElementById('hl-chart'); if (!cv) return; const x = cv.getContext('2d'), W = cv.width, Hh = cv.height;
    const cs = getComputedStyle(document.body), txt = cs.getPropertyValue('--text').trim() || '#311b92', pp = cs.getPropertyValue('--pp').trim() || '#7414b0';
    x.clearRect(0, 0, W, Hh); const w = lastDays(7), bw = W / 7, maxS = Math.max(H.goals.steps, ...w.map(d => d.steps));
    x.font = '12px sans-serif'; x.textAlign = 'center';
    w.forEach((d, i) => {
      const h = (Hh - 50) * d.steps / maxS, cx = i * bw + bw / 2;
      x.fillStyle = d.steps >= H.goals.steps ? '#2e7d32' : pp; x.globalAlpha = 0.85; x.fillRect(cx - bw * 0.28, Hh - 28 - h, bw * 0.56, h); x.globalAlpha = 1;
      x.fillStyle = txt; x.fillText(['D', 'L', 'M', 'M', 'J', 'V', 'S'][new Date(d.date + 'T12:00').getDay()], cx, Hh - 10);
      if (d.steps) x.fillText(d.steps >= 1000 ? (d.steps / 1000).toFixed(1) + 'k' : d.steps, cx, Hh - 32 - h);
    });
    x.strokeStyle = '#f59e0b'; x.lineWidth = 2.5; x.beginPath(); let st = false;
    w.forEach((d, i) => { if (!d.sleep) return; const cx = i * bw + bw / 2, cy = Hh - 28 - (Hh - 50) * clamp(d.sleep.minutes / 60 / 12, 0, 1); if (!st) { x.moveTo(cx, cy); st = true; } else x.lineTo(cx, cy); });
    x.stroke(); x.fillStyle = '#f59e0b'; x.textAlign = 'left'; x.fillText('— horas de sueño (escala 0-12 h)', 8, 14);
  }

  function act(el) {
    const a = el.dataset.act; const run = async () => {
      if (a === 'steps') await toggleSteps(); else if (a === 'hr') await (H.live.hr ? disconnectHR() : connectHR());
      else if (a === 'sleep') await (H.live.sleep ? stopSleep() : startSleep()); else if (a === 'steps-manual') addManualSteps(); else if (a === 'hr-manual') await addManualHR();
      else if (a === 'water+') setWater(1); else if (a === 'water-') setWater(-1); else if (a === 'mood') setMood(+el.dataset.v);
      else if (a === 'sleep-save') saveManualSleep(); else if (a === 'consent') await setConsent(el.dataset.k, !H.consent[el.dataset.k]);
      else if (a === 'goals') {
        setGoal('steps', +document.getElementById('hl-g-steps').value || 8000); setGoal('sleep', +document.getElementById('hl-g-sleep').value || 8);
        const h = document.getElementById('hl-h').value, w = document.getElementById('hl-w').value;
        if (h) localStorage.setItem('nt_health_height_cm', h); if (w) localStorage.setItem('nt_health_weight_kg', w); render();
      }
    };
    run().catch(e => { if (e && e.name !== 'NotFoundError') toast(e.message || 'No se pudo completar', '⚠️'); });
  }

  // ───────────── Ciclo de vida ─────────────
  async function start() { H.locked = false; await load(); render(); }
  g.addEventListener('tia:lock', () => { H.locked = true; H.days = {}; H.ready = false; const r = document.getElementById('health-root'); if (r) r.innerHTML = ''; });
  g.addEventListener('tia:unlock', () => start());
  g.addEventListener('tia:outbox', renderPending);
  g.addEventListener('tia:net', () => { if (H.ready) render(); });
  document.addEventListener('click', e => { const el = e.target.closest('#health-root [data-act]'); if (el) act(el); });

  g.TIAHealth = { start, render, state: H, StepDetector, signals, _parseCSV: parseCSV, _normDate: normDate };
})(window);
