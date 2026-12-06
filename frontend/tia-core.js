/*! tia-core.js — Núcleo de seguridad y offline de Therap-IA Glow
 *  - IndexedDB local
 *  - Bóveda AES-256-GCM (clave de datos protegida por PIN con PBKDF2 y por clave de dispositivo)
 *  - Bloqueo progresivo por intentos fallidos, auto-bloqueo, bitácora de seguridad
 *  - Estado de red y cola de sincronización (outbox)
 */
(function (g) {
  'use strict';
  if (g.TIA && g.TIA.core) return;

  const TE = new TextEncoder(), TD = new TextDecoder();
  const rnd = n => g.crypto.getRandomValues(new Uint8Array(n));
  const ITER = 310000;               // PBKDF2-SHA256 (recomendación OWASP)
  const PIN_FRESH_MS = 72 * 3600e3;  // pasado este tiempo el rostro solo NO basta: pide PIN

  function b64(buf) {
    const u = new Uint8Array(buf); let s = '';
    for (let i = 0; i < u.length; i += 0x8000) s += String.fromCharCode.apply(null, u.subarray(i, i + 0x8000));
    return btoa(s);
  }
  function unb64(s) { return Uint8Array.from(atob(s), c => c.charCodeAt(0)); }
  const uid = () => localStorage.getItem('nt_uid') || 'usuario_demo';
  const ns = k => uid() + '|' + k;
  const dayKey = (d) => { d = d || new Date(); return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0'); };
  const emit = (name, detail) => g.dispatchEvent(new CustomEvent(name, { detail }));

  // ───────────────────────── IndexedDB ─────────────────────────
  const STORES = ['kv', 'health', 'diary', 'outbox', 'audit', 'chatlog'];
  const DB = {
    _p: null,
    open() {
      if (this._p) return this._p;
      this._p = new Promise((res, rej) => {
        const r = indexedDB.open('tia_glow', 1);
        r.onupgradeneeded = () => { const d = r.result; STORES.forEach(n => { if (!d.objectStoreNames.contains(n)) d.createObjectStore(n); }); };
        r.onsuccess = () => res(r.result);
        r.onerror = () => rej(r.error);
      });
      return this._p;
    },
    async tx(store, mode, fn) {
      const db = await this.open();
      return new Promise((res, rej) => {
        const t = db.transaction(store, mode); const s = t.objectStore(store);
        let q, out; try { q = fn(s); } catch (e) { return rej(e); }
        if (q) q.onsuccess = () => { out = q.result; };
        t.oncomplete = () => res(out); t.onerror = () => rej(t.error); t.onabort = () => rej(t.error);
      });
    },
    get(store, key) { return this.tx(store, 'readonly', s => s.get(key)); },
    set(store, key, val) { return this.tx(store, 'readwrite', s => s.put(val, key)); },
    del(store, key) { return this.tx(store, 'readwrite', s => s.delete(key)); },
    clear(store) { return this.tx(store, 'readwrite', s => s.clear()); },
    async all(store) {
      const db = await this.open();
      return new Promise((res, rej) => {
        const t = db.transaction(store, 'readonly'); const out = [];
        const c = t.objectStore(store).openCursor();
        c.onsuccess = () => { const cur = c.result; if (cur) { out.push({ key: cur.key, value: cur.value }); cur.continue(); } else res(out); };
        c.onerror = () => rej(c.error);
      });
    }
  };

  // ───────────────────────── Bitácora ─────────────────────────
  const Audit = {
    async log(type, detail) {
      try {
        await DB.set('audit', ns(Date.now() + '-' + Math.random().toString(36).slice(2, 5)), { t: Date.now(), type, detail: detail || '' });
        if (Math.random() < 0.1) this.prune();
      } catch (_) { }
    },
    async list(limit) {
      const all = (await DB.all('audit')).filter(r => String(r.key).startsWith(uid() + '|'));
      return all.map(r => r.value).sort((a, b) => b.t - a.t).slice(0, limit || 50);
    },
    async prune() {
      const all = (await DB.all('audit')).filter(r => String(r.key).startsWith(uid() + '|')).sort((a, b) => b.value.t - a.value.t);
      for (const r of all.slice(200)) await DB.del('audit', r.key);
    }
  };

  // ───────────────────────── Bóveda ─────────────────────────
  const Vault = {
    dek: null,        // CryptoKey AES-GCM no extraíble, solo en memoria mientras la sesión está desbloqueada
    enabled: false,   // ¿existe bóveda para este usuario?
    async init() { this.enabled = !!(await DB.get('kv', ns('vault'))); return this.enabled; },

    async _deviceKey() {
      let k = await DB.get('kv', 'deviceKey');
      if (!k) {
        k = await g.crypto.subtle.generateKey({ name: 'AES-GCM', length: 256 }, false, ['encrypt', 'decrypt', 'wrapKey', 'unwrapKey']);
        await DB.set('kv', 'deviceKey', k);
      }
      return k;
    },
    async _kek(pin, salt, iters) {
      const base = await g.crypto.subtle.importKey('raw', TE.encode(pin), 'PBKDF2', false, ['deriveKey']);
      return g.crypto.subtle.deriveKey({ name: 'PBKDF2', salt, iterations: iters, hash: 'SHA-256' }, base,
        { name: 'AES-GCM', length: 256 }, false, ['wrapKey', 'unwrapKey']);
    },
    async _lockState() { return (await DB.get('kv', ns('lock'))) || { fails: 0, until: 0, lastPin: 0, faceFails: 0, faceBlocked: false }; },
    async _saveLock(st) { return DB.set('kv', ns('lock'), st); },

    /** Crea la bóveda con un PIN. Migra a cifrado los datos locales existentes. */
    async setup(pin) {
      if (typeof pin !== 'string' || pin.length < 6) throw new Error('PIN_CORTO');
      if (this.enabled) throw new Error('YA_EXISTE');
      const salt = rnd(16), iv1 = rnd(12), iv2 = rnd(12);
      const kek = await this._kek(pin, salt, ITER);
      const dek = await g.crypto.subtle.generateKey({ name: 'AES-GCM', length: 256 }, true, ['encrypt', 'decrypt']);
      const wp = await g.crypto.subtle.wrapKey('raw', dek, kek, { name: 'AES-GCM', iv: iv1 });
      const dk = await this._deviceKey();
      const wd = await g.crypto.subtle.wrapKey('raw', dek, dk, { name: 'AES-GCM', iv: iv2 });
      await DB.set('kv', ns('vault'), { v: 1, salt: b64(salt), iters: ITER, iv1: b64(iv1), wp: b64(wp), iv2: b64(iv2), wd: b64(wd), created: Date.now() });
      this.dek = await g.crypto.subtle.unwrapKey('raw', wp, kek, { name: 'AES-GCM', iv: iv1 }, { name: 'AES-GCM' }, false, ['encrypt', 'decrypt']);
      this.enabled = true;
      const st = await this._lockState(); st.lastPin = Date.now(); st.fails = 0; st.until = 0; await this._saveLock(st);
      await SStore.migrate(true);
      await Audit.log('boveda_creada');
      emit('tia:unlock', { via: 'setup' });
    },

    async unlockWithPin(pin) {
      const st = await this._lockState(), now = Date.now();
      if (st.until > now) return { ok: false, reason: 'LOCKED_OUT', wait: Math.ceil((st.until - now) / 1000) };
      const rec = await DB.get('kv', ns('vault'));
      if (!rec) return { ok: false, reason: 'NO_VAULT' };
      try {
        const kek = await this._kek(String(pin), unb64(rec.salt), rec.iters);
        this.dek = await g.crypto.subtle.unwrapKey('raw', unb64(rec.wp), kek, { name: 'AES-GCM', iv: unb64(rec.iv1) },
          { name: 'AES-GCM' }, false, ['encrypt', 'decrypt']);
      } catch (_) {
        st.fails = (st.fails || 0) + 1;
        const wait = st.fails >= 3 ? Math.min(900, 15 * Math.pow(2, st.fails - 3)) : 0; // 15s, 30s, 60s … tope 15 min
        st.until = wait ? now + wait * 1000 : 0;
        await this._saveLock(st); await Audit.log('pin_fallido', 'intento ' + st.fails);
        return { ok: false, reason: 'BAD_PIN', fails: st.fails, wait };
      }
      st.fails = 0; st.until = 0; st.lastPin = now; st.faceFails = 0; st.faceBlocked = false;
      await this._saveLock(st); await Audit.log('desbloqueo_pin');
      emit('tia:unlock', { via: 'pin' });
      return { ok: true };
    },

    /** Solo debe llamarse tras verificar el rostro con liveness (tia-face.js). */
    async unlockWithDevice() {
      const st = await this._lockState();
      if (st.faceBlocked) return { ok: false, reason: 'FACE_BLOCKED' };
      if (!st.lastPin || Date.now() - st.lastPin > PIN_FRESH_MS) return { ok: false, reason: 'PIN_REQUIRED' };
      const rec = await DB.get('kv', ns('vault'));
      if (!rec) return { ok: false, reason: 'NO_VAULT' };
      try {
        const dk = await this._deviceKey();
        this.dek = await g.crypto.subtle.unwrapKey('raw', unb64(rec.wd), dk, { name: 'AES-GCM', iv: unb64(rec.iv2) },
          { name: 'AES-GCM' }, false, ['encrypt', 'decrypt']);
      } catch (_) { return { ok: false, reason: 'DEVICE_KEY' }; }
      st.faceFails = 0; await this._saveLock(st); await Audit.log('desbloqueo_rostro');
      emit('tia:unlock', { via: 'face' });
      return { ok: true };
    },

    async faceFailed() {
      const st = await this._lockState(); st.faceFails = (st.faceFails || 0) + 1;
      if (st.faceFails >= 3) st.faceBlocked = true;   // tras 3 fallos solo PIN
      await this._saveLock(st); await Audit.log('rostro_fallido', 'intento ' + st.faceFails);
      return st;
    },
    async faceStatus() { const st = await this._lockState(); return { blocked: !!st.faceBlocked, pinFresh: st.lastPin && (Date.now() - st.lastPin) < PIN_FRESH_MS }; },

    async changePin(oldPin, newPin) {
      if (typeof newPin !== 'string' || newPin.length < 6) throw new Error('PIN_CORTO');
      const rec = await DB.get('kv', ns('vault'));
      const kek = await this._kek(String(oldPin), unb64(rec.salt), rec.iters);
      let dek;
      try { dek = await g.crypto.subtle.unwrapKey('raw', unb64(rec.wp), kek, { name: 'AES-GCM', iv: unb64(rec.iv1) }, { name: 'AES-GCM' }, true, ['encrypt', 'decrypt']); }
      catch (_) { return { ok: false, reason: 'BAD_PIN' }; }
      const salt = rnd(16), iv1 = rnd(12), nk = await this._kek(newPin, salt, ITER);
      const wp = await g.crypto.subtle.wrapKey('raw', dek, nk, { name: 'AES-GCM', iv: iv1 });
      rec.salt = b64(salt); rec.iters = ITER; rec.iv1 = b64(iv1); rec.wp = b64(wp);
      await DB.set('kv', ns('vault'), rec);
      const st = await this._lockState(); st.lastPin = Date.now(); await this._saveLock(st);
      await Audit.log('pin_cambiado');
      return { ok: true };
    },

    /** Quita la bóveda: descifra todo a texto plano. Requiere PIN. */
    async disable(pin) {
      const r = await this.unlockWithPin(pin); if (!r.ok) return r;
      await SStore.migrate(false);
      await DB.del('kv', ns('vault')); this.enabled = false; this.dek = null;
      await Audit.log('boveda_desactivada');
      return { ok: true };
    },

    async encrypt(obj, aad) {
      if (!this.dek) throw new Error('LOCKED');
      const iv = rnd(12);
      const ct = await g.crypto.subtle.encrypt({ name: 'AES-GCM', iv, additionalData: TE.encode(aad || '') }, this.dek, TE.encode(JSON.stringify(obj)));
      return { v: 1, iv: b64(iv), ct: b64(ct) };
    },
    async decrypt(env, aad) {
      if (!this.dek) throw new Error('LOCKED');
      const pt = await g.crypto.subtle.decrypt({ name: 'AES-GCM', iv: unb64(env.iv), additionalData: TE.encode(aad || '') }, this.dek, unb64(env.ct));
      return JSON.parse(TD.decode(pt));
    },
    // Cifrado con la clave de dispositivo (plantilla facial: no sale del equipo)
    async deviceEncrypt(obj) {
      const dk = await this._deviceKey(), iv = rnd(12);
      const ct = await g.crypto.subtle.encrypt({ name: 'AES-GCM', iv }, dk, TE.encode(JSON.stringify(obj)));
      return { v: 1, iv: b64(iv), ct: b64(ct) };
    },
    async deviceDecrypt(env) {
      const dk = await this._deviceKey();
      const pt = await g.crypto.subtle.decrypt({ name: 'AES-GCM', iv: unb64(env.iv) }, dk, unb64(env.ct));
      return JSON.parse(TD.decode(pt));
    }
  };

  // ───────────────────────── Almacén (cifra si hay bóveda) ─────────────────────────
  const SStore = {
    async _open(store, r) {
      if (!r) return null;
      if (r.p !== undefined) return r.p;
      if (r.e) return Vault.decrypt(r.e, store);
      return null;
    },
    async put(store, key, obj) {
      if (Vault.enabled) {
        if (!Vault.dek) throw new Error('LOCKED');
        return DB.set(store, ns(key), { e: await Vault.encrypt(obj, store) });
      }
      return DB.set(store, ns(key), { p: obj });
    },
    async get(store, key) { return this._open(store, await DB.get(store, ns(key))); },
    async del(store, key) { return DB.del(store, ns(key)); },
    async list(store, prefix) {
      const base = ns(prefix || ''), out = [];
      for (const { key, value } of await DB.all(store)) {
        if (typeof key === 'string' && key.startsWith(base)) out.push({ key: key.slice(uid().length + 1), value: await this._open(store, value) });
      }
      return out;
    },
    /** toEncrypted=true cifra los registros en claro; false descifra todo. */
    async migrate(toEncrypted) {
      for (const store of ['health', 'diary', 'outbox', 'chatlog']) {
        for (const { key, value } of await DB.all(store)) {
          if (typeof key !== 'string' || !key.startsWith(uid() + '|')) continue;
          if (toEncrypted && value && value.p !== undefined) await DB.set(store, key, { e: await Vault.encrypt(value.p, store) });
          if (!toEncrypted && value && value.e) await DB.set(store, key, { p: await Vault.decrypt(value.e, store) });
        }
      }
    }
  };

  // ───────────────────────── Auto-bloqueo ─────────────────────────
  const AutoLock = {
    min: 5, t: null, on: false, hiddenAt: 0,
    start(min) {
      if (min !== undefined) this.min = min;
      if (!this.on) {
        this.on = true;
        ['pointerdown', 'keydown', 'touchstart', 'wheel'].forEach(e => g.addEventListener(e, () => this.reset(), { passive: true }));
        document.addEventListener('visibilitychange', () => {
          if (document.hidden) this.hiddenAt = Date.now();
          else if (this.hiddenAt && this.min && Date.now() - this.hiddenAt > 60000) lock('segundo_plano');
        });
      }
      this.reset();
    },
    reset() { clearTimeout(this.t); if (this.min && Vault.dek) this.t = setTimeout(() => lock('inactividad'), this.min * 60000); },
    stop() { clearTimeout(this.t); }
  };

  function lock(reason) {
    if (!Vault.enabled) return;
    Vault.dek = null; AutoLock.stop();
    Audit.log('bloqueo', reason || '');
    emit('tia:lock', { reason });
  }

  // ───────────────────────── Red ─────────────────────────
  const Net = {
    online: navigator.onLine, backendDown: false,
    init() {
      g.addEventListener('online', () => this.set(true));
      g.addEventListener('offline', () => this.set(false));
      setInterval(async () => { if (!this.online && navigator.onLine) { if (await this.probe()) this.set(true); } }, 20000);
    },
    set(v) {
      if (v === this.online) return;
      this.online = v; emit('tia:net', { online: v, backendDown: this.backendDown });
      if (v) Outbox.flush();
    },
    /** Estado del backend propio (127.0.0.1:8000): es distinto de "no hay internet". */
    setBackend(ok) {
      const down = !ok; if (down === this.backendDown) return;
      this.backendDown = down; emit('tia:net', { online: this.online, backendDown: down });
    },
    /** Comprueba salida real a internet y ajusta el estado. */
    async recheck() { const ok = await this.probe(); this.set(ok); return ok; },
    markOffline() { return this.recheck(); },   // ya no marca "sin conexión" a ciegas: primero comprueba internet
    async probe() {
      if (!navigator.onLine) return false;
      const urls = ['https://www.gstatic.com/generate_204', 'https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.0.0/css/all.min.css', 'https://www.google.com/generate_204'];
      const one = async u => { const c = new AbortController(); const t = setTimeout(() => c.abort(), 6000); try { await fetch(u, { mode: 'no-cors', cache: 'no-store', signal: c.signal }); return true; } finally { clearTimeout(t); } };
      try { await Promise.any(urls.map(one)); return true; } catch (_) { return false; }
    }
  };

  // ───────────────────────── Cola de sincronización ─────────────────────────
  const Outbox = {
    handlers: {}, _busy: false,
    register(kind, fn) { this.handlers[kind] = fn; },
    async add(kind, payload, dedupe) {
      const key = 'q|' + kind + '|' + (dedupe || (Date.now() + '-' + Math.random().toString(36).slice(2, 6)));
      await SStore.put('outbox', key, { kind, payload, t: Date.now(), tries: 0 });
      emit('tia:outbox', {});
      if (Net.online) this.flush();
      return key;
    },
    async count() { try { return (await SStore.list('outbox', 'q|')).length; } catch (_) { return 0; } },
    async flush() {
      if (this._busy) { this._again = true; return; }
      if (!Net.online || (Vault.enabled && !Vault.dek)) return;
      this._busy = true;
      try {
        for (const { key, value } of await SStore.list('outbox', 'q|')) {
          const h = this.handlers[value.kind]; if (!h) continue;
          try { await h(value.payload); await SStore.del('outbox', key); }
          catch (e) {
            value.tries = (value.tries || 0) + 1;
            if (value.tries > 30) await SStore.del('outbox', key); else await SStore.put('outbox', key, value);
            if (!(await Net.probe())) { Net.set(false); break; }
          }
        }
      } catch (_) { } finally { this._busy = false; emit('tia:outbox', {}); if (this._again) { this._again = false; this.flush(); } }
    }
  };

  // ───────────────────────── Borrado local ─────────────────────────
  async function wipeLocal() {
    const prefix = uid() + '|';
    for (const s of STORES) for (const { key } of await DB.all(s)) if (typeof key === 'string' && key.startsWith(prefix)) await DB.del(s, key);
    Object.keys(localStorage).filter(k => k.startsWith('nt_sec') || k.startsWith('nt_health') || k === 'nt_user_avatar_photo').forEach(k => localStorage.removeItem(k));
    Vault.dek = null; Vault.enabled = false;
    emit('tia:wiped', {});
  }

  async function init() {
    await Vault.init(); Net.init();
    g.addEventListener('online', () => Outbox.flush());
    setInterval(() => Outbox.flush(), 60000);
  }

  g.TIA = { core: true, DB, Vault, SStore, Audit, AutoLock, Net, Outbox, uid, dayKey, b64, unb64, lock, wipeLocal, init, ITER };
})(typeof window !== 'undefined' ? window : globalThis);
