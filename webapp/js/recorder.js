// Mikrofondan 16 kHz mono WAV yozish (Gemini barcha WAV'ni qabul qiladi; webm esa har doim emas)
const TARGET_RATE = 16000;

export class Recorder {
  constructor({ onLevel, maxSeconds = 120, onLimit } = {}) {
    this.onLevel = onLevel;
    this.maxSeconds = maxSeconds;
    this.onLimit = onLimit;
    this.chunks = [];
    this.length = 0;
  }

  static supported() {
    return Boolean(navigator.mediaDevices?.getUserMedia && (window.AudioContext || window.webkitAudioContext));
  }

  async start() {
    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true },
    });
    const Ctx = window.AudioContext || window.webkitAudioContext;
    this.ctx = new Ctx();
    await this.ctx.resume();
    this.rate = this.ctx.sampleRate;
    this.source = this.ctx.createMediaStreamSource(this.stream);
    // ScriptProcessor eskirgan, lekin barcha WebView'larda ishlaydi (AudioWorklet esa yo'q bo'lishi mumkin)
    this.proc = this.ctx.createScriptProcessor(4096, 1, 1);
    this.proc.onaudioprocess = (e) => {
      const data = e.inputBuffer.getChannelData(0);
      this.chunks.push(new Float32Array(data));
      this.length += data.length;
      if (this.onLevel) {
        let sum = 0;
        for (let i = 0; i < data.length; i += 16) sum += data[i] * data[i];
        this.onLevel(Math.min(1, Math.sqrt(sum / (data.length / 16)) * 4));
      }
      if (this.length / this.rate >= this.maxSeconds) this.onLimit?.();
    };
    this.source.connect(this.proc);
    this.proc.connect(this.ctx.destination);
    this.startedAt = performance.now();
  }

  seconds() { return this.startedAt ? (performance.now() - this.startedAt) / 1000 : 0; }

  async stop() {
    this.proc?.disconnect();
    this.source?.disconnect();
    this.stream?.getTracks().forEach((t) => t.stop());
    await this.ctx?.close().catch(() => {});
    const merged = new Float32Array(this.length);
    let off = 0;
    for (const c of this.chunks) { merged.set(c, off); off += c.length; }
    this.chunks = [];
    return encodeWav(downsample(merged, this.rate, TARGET_RATE), TARGET_RATE);
  }

  cancel() {
    this.proc?.disconnect();
    this.source?.disconnect();
    this.stream?.getTracks().forEach((t) => t.stop());
    this.ctx?.close().catch(() => {});
    this.chunks = [];
  }
}

function downsample(buf, from, to) {
  if (to >= from) return buf;
  const ratio = from / to;
  const out = new Float32Array(Math.floor(buf.length / ratio));
  for (let i = 0; i < out.length; i++) {
    const start = Math.floor(i * ratio), end = Math.min(buf.length, Math.floor((i + 1) * ratio));
    let s = 0;
    for (let j = start; j < end; j++) s += buf[j];
    out[i] = s / (end - start || 1);
  }
  return out;
}

function encodeWav(samples, rate) {
  const buf = new ArrayBuffer(44 + samples.length * 2);
  const v = new DataView(buf);
  const w = (o, s) => [...s].forEach((c, i) => v.setUint8(o + i, c.charCodeAt(0)));
  w(0, "RIFF"); v.setUint32(4, 36 + samples.length * 2, true); w(8, "WAVE");
  w(12, "fmt "); v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
  v.setUint32(24, rate, true); v.setUint32(28, rate * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true);
  w(36, "data"); v.setUint32(40, samples.length * 2, true);
  for (let i = 0, o = 44; i < samples.length; i++, o += 2) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    v.setInt16(o, s < 0 ? s * 0x8000 : s * 0x7fff, true);
  }
  return new Blob([buf], { type: "audio/wav" });
}

// Yozib, matnga aylantiradigan tayyor tugma mantiqi
export function micErrorText(e) {
  const n = e?.name || "";
  if (n === "NotAllowedError" || n === "SecurityError") return "Mikrofonga ruxsat berilmadi. Telegram sozlamalaridan ruxsat bering yoki matn bilan yozing.";
  if (n === "NotFoundError") return "Mikrofon topilmadi.";
  return "Mikrofonni ishga tushirib bo'lmadi — matn bilan yozing yoki botga ovozli xabar yuboring.";
}
