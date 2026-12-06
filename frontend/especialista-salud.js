/*! especialista-salud.js — Panel "Salud física" para el dashboard del especialista
 *  Uso en especialistas.html (con el especialista ya autenticado en Firebase):
 *    <script src="frontend/especialista-salud.js"></script>
 *    <div id="salud-paciente"></div>
 *    TIAEspSalud.mount(document.getElementById('salud-paciente'), pacienteUid, FIREBASE_CONFIG);
 *  Para una insignia en la lista de pacientes:  TIAEspSalud.badge(pacienteUid, FIREBASE_CONFIG).then(html => fila.innerHTML += html)
 *  Solo muestra lo que el paciente consintió compartir (las reglas de Firestore lo refuerzan; ver firebase/firestore.rules).
 */
(function (g) {
  'use strict';
  const FB = 'https://www.gstatic.com/firebasejs/10.7.1/';
  const esc = s => String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const ALERT = {
    SUENO_BAJO_3D: 'Durmió menos de 6 h las últimas 3 noches', SUENO_ALTO_3D: 'Durmió más de 10 h varias noches seguidas',
    ACTIVIDAD_BAJA_7D: 'Su actividad cayó a menos de la mitad vs. la semana previa', FC_REPOSO_ALTA: 'Pulso en reposo elevado (>100 lpm) varios días',
    ANIMO_BAJO_5D: 'Estado de ánimo registrado como bajo 5 días seguidos'
  };
  let _fs = null;
  async function fs(cfg) {
    if (_fs) return _fs;
    const [F, A, Au] = await Promise.all([import(FB + 'firebase-firestore.js'), import(FB + 'firebase-app.js'), import(FB + 'firebase-auth.js')]);
    const app = A.getApps().length ? A.getApp() : A.initializeApp(cfg);
    const auth = Au.getAuth(app); await auth.authStateReady();
    if (!auth.currentUser) throw new Error('Inicia sesión como especialista para ver estos datos.');
    return (_fs = { db: F.getFirestore(app), F });
  }
  async function fetchAll(uid, cfg) {
    const { db, F } = await fs(cfg);
    const sum = await F.getDoc(F.doc(db, 'salud_resumen', uid));
    if (!sum.exists()) return null;
    const snap = await F.getDocs(F.query(F.collection(db, 'salud_paciente', uid, 'dias'), F.orderBy(F.documentId(), 'desc'), F.limit(14)));
    return { resumen: sum.data(), dias: snap.docs.map(d => d.data()).sort((a, b) => a.date < b.date ? -1 : 1) };
  }
  const nombre = c => ({ pasos: 'pasos', sueno: 'sueño', fc: 'ritmo cardíaco', animo: 'ánimo', hidratacion: 'hidratación' }[c]);

  async function mount(el, uid, cfg) {
    el.innerHTML = '<p style="opacity:.7">Cargando salud física…</p>';
    let data; try { data = await fetchAll(uid, cfg); } catch (e) { el.innerHTML = '<p style="color:#c62828">' + esc(e.message || 'No se pudo cargar') + '</p>'; return; }
    if (!data) { el.innerHTML = '<p style="opacity:.75">El paciente no ha activado el uso compartido de datos de salud.</p>'; return; }
    const r = data.resumen, c = r.consentimiento || {}, d = data.dias;
    const chips = [];
    if (c.pasos) chips.push(['👟 Pasos hoy', (r.pasos_hoy ?? 0).toLocaleString('es-MX'), 'prom. 7 d: ' + (r.pasos_prom7 ?? 0).toLocaleString('es-MX')]);
    if (c.sueno) chips.push(['😴 Sueño (prom. 7 d)', (r.sueno_prom7_h ?? 0) + ' h', '']);
    if (c.fc) chips.push(['❤️ FC prom. 7 d', (r.fc_prom7 ?? 0) + ' lpm', '']);
    if (c.animo) chips.push(['🙂 Ánimo (prom. 7 d)', (r.animo_prom7 ?? 0) + ' / 5', '']);
    const alerts = (r.alertas_salud || []).map(a => `<li>⚠️ ${esc(ALERT[a] || a)}</li>`).join('');
    const rows = d.map(x => `<tr><td>${esc(x.date)}</td>${c.pasos ? `<td>${x.steps ?? '—'}</td>` : ''}${c.sueno ? `<td>${x.sleep ? (x.sleep.minutes / 60).toFixed(1) + ' h' : '—'}</td>` : ''}${c.fc ? `<td>${x.hr ? x.hr.avg : '—'}</td>` : ''}${c.animo ? `<td>${x.mood || '—'}</td>` : ''}${c.hidratacion ? `<td>${x.water ?? '—'}</td>` : ''}</tr>`).join('');
    const no = ['pasos', 'sueno', 'fc', 'animo', 'hidratacion'].filter(k => !c[k]).map(nombre);
    el.innerHTML = `<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin-bottom:12px">${chips.map(([t, v, s]) => `<div style="background:rgba(116,20,176,.08);border:1px solid rgba(116,20,176,.25);border-radius:12px;padding:10px"><div style="font-size:.72rem;opacity:.8">${t}</div><div style="font-size:1.3rem;font-weight:800">${esc(v)}</div><div style="font-size:.68rem;opacity:.7">${esc(s)}</div></div>`).join('')}</div>
      ${alerts ? `<ul style="list-style:none;padding:0;margin:0 0 12px;font-size:.82rem">${alerts}</ul>` : '<p style="font-size:.8rem;opacity:.75">Sin señales de atención esta semana.</p>'}
      <div style="overflow:auto"><table style="width:100%;border-collapse:collapse;font-size:.78rem"><thead><tr style="text-align:left;border-bottom:1px solid rgba(116,20,176,.3)"><th>Fecha</th>${c.pasos ? '<th>Pasos</th>' : ''}${c.sueno ? '<th>Sueño</th>' : ''}${c.fc ? '<th>FC</th>' : ''}${c.animo ? '<th>Ánimo</th>' : ''}${c.hidratacion ? '<th>Vasos</th>' : ''}</tr></thead><tbody>${rows}</tbody></table></div>
      <p style="font-size:.68rem;opacity:.65;margin-top:8px">Actualizado: ${esc(new Date(r.actualizado).toLocaleString('es-MX'))}.${no.length ? ' El paciente no comparte: ' + esc(no.join(', ')) + '.' : ''} Son indicadores de bienestar para apoyo clínico, no un diagnóstico.</p>`;
  }
  async function badge(uid, cfg) {
    try { const { db, F } = await fs(cfg); const s = await F.getDoc(F.doc(db, 'salud_resumen', uid)); if (!s.exists()) return '';
      const n = (s.data().alertas_salud || []).length; return n ? `<span title="Alertas de salud física" style="background:#f59e0b;color:#fff;border-radius:10px;padding:1px 8px;font-size:.7rem">⚠️ ${n}</span>` : '<span title="Salud física sin alertas" style="font-size:.8rem">💚</span>';
    } catch (_) { return ''; }
  }
  g.TIAEspSalud = { mount, badge };
})(window);
