// Gemini Live — jonli ovozli suhbat (brauzer → Google, WebSocket).
// API kalit brauzerga berilmaydi: backend bir martalik ephemeral token beradi (/api/live/token),
// imtihonchi ko'rsatmasi va model token ichida qulflangan.
//
// LiveClient — faqat protokol (Node'da ham ishlaydi, test uchun).
// MicStream / Player — brauzer audio (mikrofon 16 kHz → Google, Google 24 kHz → karnay).

export const IN_RATE = 16000;
export const OUT_RATE = 24000;

// ------------------------------------------------------------ base64 <-> PCM
export function pcmToB64(int16) {
  const u8 = new Uint8Array(int16.buffer, int16.byteOffset, int16.byteLength);
  let s = "";
  for (let i = 0; i < u8.length; i += 0x8000) s += String.fromCharCode.apply(null, u8.subarray(i, i + 0x8000));
  return btoa(s);
}
export function b64ToPcm(b64) {
  const bin = atob(b64);
  const u8 = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) u8[i] = bin.charCodeAt(i);
  return new Int16Array(u8.buffer, 0, u8.length >> 1);
}

export function wavFromPcm(int16, rate) {
  const buf = new ArrayBuffer(44 + int16.length * 2);
  const v = new DataView(buf);
  const w = (o, s) => [...s].forEach((c, i) => v.setUint8(o + i, c.charCodeAt(0)));
  w(0, "RIFF"); v.setUint32(4, 36 + int16.length * 2, true); w(8, "WAVE");
  w(12, "fmt "); v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
  v.setUint32(24, rate, true); v.setUint32(28, rate * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true);
  w(36, "data"); v.setUint32(40, int16.length * 2, true);
  new Int16Array(buf, 44).set(int16);
  return new Blob([buf], { type: "audio/wav" });
}

// ------------------------------------------------------------ protokol
export class LiveClient {
  /**
   * @param {object} h  hodisalar: onAudio(Int16Array), onText(role, text), onTurnComplete(), onInterrupted(),
   *                    onGoAway(), onClose(code, reason), onResumable(handle)
   */
  constructor(h = {}, WS = globalThis.WebSocket) {
    this.h = h;
    this.WS = WS;
    this.ws = null;
    this.usage = { in_text: 0, in_audio: 0, out_text: 0, out_audio: 0 };
    this.handle = null;
  }

  connect({ ws_url, token, model }) {
    return new Promise((resolve, reject) => {
      const ws = new this.WS(`${ws_url}?access_token=${encodeURIComponent(token)}`);
      ws.binaryType = "arraybuffer";
      this.ws = ws;
      let ready = false;
      const timer = setTimeout(() => { if (!ready) { reject(new Error("Ulanish vaqti tugadi")); ws.close(); } }, 15000);
      ws.onopen = () => ws.send(JSON.stringify({ setup: { model } }));   // qolgan sozlamalar token ichida
      ws.onerror = () => { if (!ready) { clearTimeout(timer); reject(new Error("Ulanib bo'lmadi")); } };
      ws.onclose = (e) => {
        clearTimeout(timer);
        if (!ready) reject(new Error(e.reason || `Ulanish yopildi (${e.code})`));
        else this.h.onClose?.(e.code, e.reason);
      };
      ws.onmessage = (e) => {
        let m;
        try {
          m = JSON.parse(typeof e.data === "string" ? e.data : new TextDecoder().decode(e.data));
        } catch { return; }
        if (m.setupComplete && !ready) { ready = true; clearTimeout(timer); resolve(); return; }
        this._handle(m);
      };
    });
  }

  _handle(m) {
    const sc = m.serverContent;
    if (sc) {
      if (sc.interrupted) this.h.onInterrupted?.();
      for (const p of sc.modelTurn?.parts || []) {
        if (p.inlineData?.data) this.h.onAudio?.(b64ToPcm(p.inlineData.data));
      }
      if (sc.inputTranscription?.text) this.h.onText?.("student", sc.inputTranscription.text);
      if (sc.outputTranscription?.text) this.h.onText?.("examiner", sc.outputTranscription.text);
      if (sc.turnComplete) this.h.onTurnComplete?.();
    }
    if (m.usageMetadata) {
      for (const d of m.usageMetadata.promptTokensDetails || []) {
        const k = d.modality === "AUDIO" ? "in_audio" : "in_text";
        this.usage[k] += d.tokenCount || 0;
      }
      for (const d of m.usageMetadata.responseTokensDetails || []) {
        const k = d.modality === "AUDIO" ? "out_audio" : "out_text";
        this.usage[k] += d.tokenCount || 0;
      }
    }
    if (m.sessionResumptionUpdate?.resumable && m.sessionResumptionUpdate.newHandle) {
      this.handle = m.sessionResumptionUpdate.newHandle;
      this.h.onResumable?.(this.handle);
    }
    if (m.goAway) this.h.onGoAway?.(m.goAway.timeLeft);
  }

  get open() { return this.ws?.readyState === 1; }

  sendAudio(int16) {
    if (this.open) this.ws.send(JSON.stringify({ realtimeInput: { audio: { data: pcmToB64(int16), mimeType: `audio/pcm;rate=${IN_RATE}` } } }));
  }

  sendText(text) {
    if (this.open) this.ws.send(JSON.stringify({ realtimeInput: { text } }));
  }

  close() {
    const ws = this.ws;
    this.ws = null;
    if (ws) { ws.onclose = null; try { ws.close(1000, "bye"); } catch { /* */ } }
  }
}

// ------------------------------------------------------------ mikrofon (brauzer)
export class MicStream {
  /** onChunk(Int16Array 16 kHz), onLevel(0..1) */
  constructor({ onChunk, onLevel }) { this.onChunk = onChunk; this.onLevel = onLevel; this.muted = false; }

  async start() {
    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
    const Ctx = window.AudioContext || window.webkitAudioContext;
    this.ctx = new Ctx();
    await this.ctx.resume();
    const rate = this.ctx.sampleRate;
    this.src = this.ctx.createMediaStreamSource(this.stream);
    this.proc = this.ctx.createScriptProcessor(2048, 1, 1);
    this.proc.onaudioprocess = (e) => {
      const f = e.inputBuffer.getChannelData(0);
      let sum = 0;
      for (let i = 0; i < f.length; i += 8) sum += f[i] * f[i];
      this.onLevel?.(Math.min(1, Math.sqrt(sum / (f.length / 8)) * 4));
      const ratio = rate / IN_RATE;
      const out = new Int16Array(Math.floor(f.length / ratio));
      for (let i = 0; i < out.length; i++) {
        const a = Math.floor(i * ratio), b = Math.min(f.length, Math.floor((i + 1) * ratio));
        let s = 0;
        for (let j = a; j < b; j++) s += f[j];
        const x = this.muted ? 0 : Math.max(-1, Math.min(1, s / (b - a || 1)));
        out[i] = x < 0 ? x * 0x8000 : x * 0x7fff;
      }
      this.onChunk?.(out);
    };
    this.src.connect(this.proc);
    this.proc.connect(this.ctx.destination);
  }

  stop() {
    this.proc?.disconnect();
    this.src?.disconnect();
    this.stream?.getTracks().forEach((t) => t.stop());
    this.ctx?.close().catch(() => {});
  }
}

// ------------------------------------------------------------ karnay (brauzer)
export class Player {
  constructor() {
    const Ctx = window.AudioContext || window.webkitAudioContext;
    this.ctx = new Ctx();          // foydalanuvchi bosganda yaratiladi (iOS talabi)
    this.next = 0;
    this.sources = new Set();
  }

  resume() { return this.ctx.resume(); }

  play(int16) {
    const buf = this.ctx.createBuffer(1, int16.length, OUT_RATE);
    const ch = buf.getChannelData(0);
    for (let i = 0; i < int16.length; i++) ch[i] = int16[i] / 0x8000;
    const src = this.ctx.createBufferSource();
    src.buffer = buf;
    src.connect(this.ctx.destination);
    this.next = Math.max(this.ctx.currentTime + 0.05, this.next);
    src.start(this.next);
    this.next += buf.duration;
    this.sources.add(src);
    src.onended = () => this.sources.delete(src);
  }

  get playing() { return this.ctx.currentTime < this.next - 0.02; }

  flush() {                         // foydalanuvchi gapni bo'lsa — darhol to'xtatish
    this.sources.forEach((s) => { try { s.stop(); } catch { /* */ } });
    this.sources.clear();
    this.next = 0;
  }

  close() { this.flush(); this.ctx.close().catch(() => {}); }
}
