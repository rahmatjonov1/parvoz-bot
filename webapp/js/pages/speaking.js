// Speaking trener:
//  • Jonli suhbat (Gemini Live): AI imtihonchi bilan real vaqtda ovozli suhbat → baho (talaffuz bilan)
//  • Oddiy rejim: Part tanlash → savol → ovoz/matn javob → AI baho
import { $, esc, icon, haptic, api, fail, toast, speak, pageHead, withLoader, scoreRing, animateRings, criteriaHtml, mistakesHtml, state } from "../core.js";
import { Recorder, micErrorText } from "../recorder.js";
import { LiveClient, MicStream, Player, wavFromPcm, IN_RATE } from "../live.js";

const PARTS = [
  [1, "Part 1 — Tanishuv", "Kundalik mavzular, 3 ta qisqa savol"],
  [2, "Part 2 — Cue card", "1 daqiqa tayyorgarlik, 1–2 daqiqa gapirish"],
  [3, "Part 3 — Muhokama", "Mavhum mavzular, chuqur fikr"],
];
const LIVE_MODES = [
  [0, "💬", "Erkin suhbat", "AI Ustoz bilan inglizcha gaplashing, xatolarni tuzatadi"],
  [1, "1", "Part 1 imtihon", "Imtihonchi savol beradi, siz javob berasiz"],
  [2, "2", "Part 2 imtihon", "Cue card: tayyorlanish va 2 daqiqa gapirish"],
  [3, "3", "Part 3 imtihon", "Mavhum mavzuda chuqur muhokama"],
  [4, "🎓", "To'liq mock test", "Part 1 → 2 → 3, ~14 daqiqa"],
];
const KICKOFF = { 0: "Hello!", 1: "Hello, I'm ready. Please start the test.", 2: "Hello, I'm ready for Part 2.", 3: "Hello, I'm ready for Part 3.", 4: "Hello, I'm ready. Please start the full speaking test." };
const MAX_STUDENT_SEC = 110;           // talaffuz bahosi uchun saqlanadigan o'z ovozingiz (oxirgi ~2 daqiqa)
const mmss = (s) => `${Math.floor(s / 60)}:${String(Math.max(0, Math.floor(s % 60))).padStart(2, "0")}`;

export async function render(root, { params }) {
  let q = null;        // joriy savol
  let rec = null, tick = null, prepT = null;
  let liveStop = null; // jonli sessiyani to'xtatish

  const stopAll = () => { rec?.cancel(); rec = null; clearInterval(tick); clearInterval(prepT); liveStop?.(true); liveStop = null; };

  function choose() {
    stopAll();
    const left = state.me?.live_seconds_left;
    root.innerHTML = pageHead("Speaking", "Jonli suhbat yoki savol-javob", "mic", "ic-sp") + `
      <div class="row between" style="padding:2px 2px 0"><h2>🔴 Jonli suhbat</h2>${left != null ? `<span class="pill">${icon("clock")}${Math.floor(left / 60)} daq qoldi</span>` : ""}</div>
      <section class="options" id="live-opts">${LIVE_MODES.map(([n, b, t, s]) => `
        <button class="glass option" data-live="${n}"><span class="badge-n live-badge">${b}</span>
          <div class="grow"><b>${t}</b><span>${s}</span></div><span class="chev">${icon("chev")}</span></button>`).join("")}
      </section>
      <div class="glass card small muted">🎧 Quloqchin taqing. AI gapirayotganda mikrofon o'zi pauza qiladi — u tugatgach javob bering. Suhbat oxirida IELTS bahosi (talaffuz ham) beriladi.</div>
      <div class="row between" style="padding:6px 2px 0"><h2>📝 Savol-javob</h2></div>
      <section class="options" id="parts">${PARTS.map(([n, t, s]) => `
        <button class="glass option" data-p="${n}"><span class="badge-n">${n}</span>
          <div class="grow"><b>${t}</b><span>${s}</span></div><span class="chev">${icon("chev")}</span></button>`).join("")}
      </section>
      <div class="glass card small muted">🎙 Javobni ovoz bilan yozing — AI matnga aylantirib, IELTS mezonlari bo'yicha baholaydi.</div>`;
    $("#parts", root).addEventListener("click", (e) => {
      const b = e.target.closest("[data-p]");
      if (b) { haptic("light"); newQuestion(Number(b.dataset.p)); }
    });
    $("#live-opts", root).addEventListener("click", (e) => {
      const b = e.target.closest("[data-live]");
      if (b) { haptic("medium"); liveSession(Number(b.dataset.live)); }
    });
  }

  // ------------------------------------------------------------ JONLI SUHBAT
  async function liveSession(mode) {
    stopAll();
    const modeName = LIVE_MODES.find((m) => m[0] === mode)[2];
    // Audio kontekstlar bosish hodisasi ichida yaratiladi (iOS / Telegram WebView talabi)
    let player;
    try { player = new Player(); } catch { return toast("Bu qurilmada ovoz ijro etilmaydi", { err: true }); }
    const turns = [];                // [{role, text}]
    const studentPcm = [];           // o'z ovozingiz (talaffuz bahosi uchun)
    let studentLen = 0, client = null, mic = null, info = null, left = 0, ended = false, clock = null, muteT = null;

    root.innerHTML = `
      <header class="page-head"><div class="page-icon ic-sp">${icon("mic")}</div>
        <div class="grow"><h1>${esc(modeName)}</h1><p id="lv-status">Ulanmoqda…</p></div>
        <span class="pill num" id="lv-time">–:––</span></header>
      <section class="glass card live-stage">
        <div class="live-orb" id="lv-orb"><span></span>${icon("mic")}</div>
        <p class="small muted" id="lv-hint">Mikrofonga ruxsat bering</p>
      </section>
      <section class="glass card col live-log" id="lv-log"><p class="xs muted" style="text-align:center">Suhbat matni shu yerda paydo bo'ladi</p></section>
      <button class="btn primary block" id="lv-end">${icon("stop")}Suhbatni tugatish</button>`;
    const orb = $("#lv-orb", root), status = $("#lv-status", root), hint = $("#lv-hint", root), log = $("#lv-log", root), timeEl = $("#lv-time", root);

    const addText = (role, text) => {
      const last = turns[turns.length - 1];
      if (last && last.role === role) last.text += text;
      else {
        turns.push({ role, text });
        if (turns.length === 1) log.innerHTML = "";
        log.insertAdjacentHTML("beforeend", `<div class="msg ${role === "examiner" ? "ai" : "me"}"></div>`);
      }
      log.lastElementChild.textContent = turns[turns.length - 1].text.trim();
      log.scrollTop = log.scrollHeight;
    };

    const handlers = {
      onAudio: (pcm) => { player.play(pcm); orb.classList.add("talk"); },
      onText: addText,
      onInterrupted: () => player.flush(),
      onTurnComplete: () => { hint.textContent = "🎙 Sizning navbatingiz — gapiring"; },
      onGoAway: () => reconnect(),
      onClose: () => { if (!ended) reconnect(); },
    };

    async function openClient(tok) {
      const c = new LiveClient(handlers);
      await c.connect(tok);
      return c;
    }

    let reconnecting = false;
    async function reconnect() {
      if (ended || reconnecting) return;
      reconnecting = true;
      status.textContent = "Qayta ulanmoqda…";
      const old = client;
      try {
        const tok = await api("/api/live/token", { method: "POST", body: { session_id: info.session_id, resume: old?.handle || null } });
        const c = await openClient(tok);
        if (old) { for (const k in old.usage) c.usage[k] += old.usage[k]; old.close(); }
        client = c;
        left = tok.seconds_left;
        status.textContent = "Jonli · ulangan";
      } catch (e) {
        toast("Aloqa uzildi: " + (e.message || ""), { err: true });
        finish();
      } finally { reconnecting = false; }
    }

    async function finish(silent = false) {
      if (ended) return;
      ended = true;
      clearInterval(clock); clearInterval(muteT);
      mic?.stop();
      const usage = client?.usage;
      client?.close();
      setTimeout(() => player.close(), silent ? 0 : 300);
      if (info) api("/api/live/end", { method: "POST", body: { session_id: info.session_id, usage } })
        .then((r) => { if (state.me) state.me.live_seconds_left = r.seconds_left; }).catch(() => {});
      if (!silent) liveSummary(mode, turns, studentPcm, studentLen);
    }
    liveStop = (silent) => finish(silent);
    $("#lv-end", root).addEventListener("click", () => { haptic("medium"); finish(); });

    try {
      mic = new MicStream({
        onLevel: (l) => orb.style.setProperty("--lvl", (mic?.muted ? 0 : l).toFixed(2)),
        onChunk: (pcm) => {
          if (!client?.open) return;
          client.sendAudio(pcm);
          if (mic.muted) return;
          let peak = 0;
          for (let i = 0; i < pcm.length; i += 16) peak = Math.max(peak, Math.abs(pcm[i]));
          if (peak > 900) {             // faqat gapirgan qismlar
            studentPcm.push(pcm); studentLen += pcm.length;
            while (studentLen > MAX_STUDENT_SEC * IN_RATE) studentLen -= studentPcm.shift().length;
          }
        },
      });
      await player.resume();
      await mic.start();
      info = await api("/api/live/token", { method: "POST", body: { mode } });
      if (ended) return;
      client = await openClient(info);
      if (ended) { client.close(); return; }
    } catch (e) {
      mic?.stop(); player.close(); liveStop = null;
      if (e?.name && /NotAllowed|NotFound|Security/.test(e.name)) toast(micErrorText(e), { err: true, ms: 4500 });
      else fail(e);
      if (info) api("/api/live/end", { method: "POST", body: { session_id: info.session_id } }).catch(() => {});
      return choose();
    }

    haptic("ok");
    status.textContent = "Jonli · ulangan";
    hint.textContent = "AI gapirmoqda…";
    left = info.seconds_left;
    timeEl.textContent = mmss(left);
    clock = setInterval(() => {
      left -= 1;
      timeEl.textContent = mmss(left);
      timeEl.classList.toggle("bad", left <= 60);
      if (left <= 0) { toast("Sessiya vaqti tugadi"); finish(); }
    }, 1000);
    // AI gapirayotganda mikrofonni pauza qilamiz (karnaydan qaytgan ovoz AI'ni bo'lmasligi uchun)
    muteT = setInterval(() => {
      const talking = player.playing;
      mic.muted = talking;
      orb.classList.toggle("talk", talking);
      if (talking) hint.textContent = "🔊 AI gapirmoqda…";
    }, 100);
    client.sendText(KICKOFF[mode]);
  }

  function liveSummary(mode, turns, pcmChunks, len) {
    const words = turns.filter((t) => t.role === "student").reduce((n, t) => n + t.text.trim().split(/\s+/).filter(Boolean).length, 0);
    const modeName = LIVE_MODES.find((m) => m[0] === mode)[2];
    root.innerHTML = `
      ${pageHead("Suhbat tugadi", modeName, "mic", "ic-sp")}
      <section class="glass card col live-log" style="max-height:none">${turns.length ? turns.map((t) => `<div class="msg ${t.role === "examiner" ? "ai" : "me"}">${esc(t.text.trim())}</div>`).join("") : `<p class="muted small">Suhbat matni yo'q</p>`}</section>
      ${words >= 25 ? `<button class="btn primary block" id="lv-eval">${icon("sparkle")}IELTS bahosini olish</button>`
        : `<div class="glass card small muted">Baholash uchun kamida 25 so'z gapirish kerak (siz: ${words}).</div>`}
      <div class="btns"><button class="btn ghost" id="lv-back">Rejimlar</button><button class="btn ghost" id="lv-again">${icon("refresh")}Yana suhbat</button></div>`;
    $("#lv-back", root).addEventListener("click", choose);
    $("#lv-again", root).addEventListener("click", () => liveSession(mode));
    $("#lv-eval", root)?.addEventListener("click", async () => {
      const fd = new FormData();
      fd.append("meta", JSON.stringify({ mode, turns: turns.map((t) => ({ role: t.role, text: t.text.trim().slice(0, 3000) })).filter((t) => t.text).slice(-200) }));
      if (len > IN_RATE * 3) {
        const all = new Int16Array(len);
        let off = 0;
        for (const c of pcmChunks) { all.set(c, off); off += c.length; }
        fd.append("audio", wavFromPcm(all, IN_RATE), "student.wav");
      }
      try {
        const r = await withLoader(root, "Imtihonchi baholamoqda…", () => api("/api/speaking/live-eval", { method: "POST", body: fd }));
        haptic("ok");
        const answer = turns.filter((t) => t.role === "student").map((t) => t.text.trim()).join(" ");
        result(r, answer, { sub: `Jonli · ${modeName}`, again: () => liveSession(mode) });
      } catch (e) { fail(e); liveSummary(mode, turns, pcmChunks, len); }
    });
  }

  async function newQuestion(part) {
    stopAll();
    try {
      q = await withLoader(root, "Savol tayyorlanmoqda…", () => api("/api/speaking/question", { method: "POST", body: { part } }));
      question();
    } catch (e) { fail(e); choose(); }
  }

  function question(draft = "") {
    const items = q.points.length ? q.points : q.questions;
    const speakText = q.part === 2 ? `${q.topic}. ${q.points.join(". ")}` : q.questions.join(" ... ");
    root.innerHTML = `
      <header class="page-head"><div class="page-icon ic-sp">${icon("mic")}</div>
        <div class="grow"><h1>Part ${q.part}</h1><p>${q.part === 2 ? "Cue card" : "Savollarga javob bering"}</p></div>
        <button class="icon-btn sm" id="new" aria-label="Boshqa savol">${icon("refresh")}</button></header>

      <section class="glass card q-card">
        <div class="row between"><span class="label">${q.part === 2 ? "Mavzu" : "Mavzu"}</span>
          <button class="pill" id="listen">${icon("volume")}Tinglash</button></div>
        <p class="topic" style="margin-top:8px">${esc(q.topic)}</p>
        ${q.part === 2 ? `<ul>${items.map((p) => `<li>${esc(p)}</li>`).join("")}</ul>` : `<ol>${items.map((x) => `<li>${esc(x)}</li>`).join("")}</ol>`}
        ${q.part === 2 ? `<button class="btn ghost block" id="prep" style="margin-top:14px">${icon("clock")}<span>1 daqiqa tayyorlanish</span></button>` : ""}
      </section>

      <section class="glass card col">
        <div class="rec">
          <button class="rec-btn" id="rec" aria-label="Yozishni boshlash">${icon("mic")}</button>
          <span class="time num" id="time">0:00</span>
          <span class="small muted" id="rec-hint">Bosing va javob bering (2 daqiqagacha)</span>
        </div>
        <div class="or">yoki matn bilan</div>
        <textarea class="input" id="answer" rows="5" placeholder="Javobingizni shu yerga yozing yoki ovoz yozing — matn shu yerda paydo bo'ladi">${esc(draft)}</textarea>
        <div class="counter"><span id="wc">0 so'z</span><span>kamida 12 so'z</span></div>
        <button class="btn primary block" id="eval">${icon("sparkle")}Baholash</button>
      </section>`;

    const ta = $("#answer", root), wc = $("#wc", root);
    const count = () => { const n = ta.value.trim() ? ta.value.trim().split(/\s+/).length : 0; wc.innerHTML = n >= 12 ? `<b class="ok">${n} so'z ✓</b>` : `${n} so'z`; };
    ta.addEventListener("input", count); count();

    $("#new", root).addEventListener("click", () => newQuestion(q.part));
    $("#listen", root).addEventListener("click", () => speak(speakText, { server: true }));
    $("#prep", root)?.addEventListener("click", (e) => {
      const b = e.currentTarget;
      clearInterval(prepT);
      let left = 60;
      b.disabled = true;
      const upd = () => { b.querySelector("span").textContent = `Tayyorlaning… ${left} s`; };
      upd();
      prepT = setInterval(() => {
        left--; upd();
        if (left <= 0) { clearInterval(prepT); haptic("ok"); b.disabled = false; b.querySelector("span").textContent = "Vaqt tugadi — gapiring! 🎙"; }
      }, 1000);
    });

    const recBtn = $("#rec", root), time = $("#time", root), hint = $("#rec-hint", root);
    recBtn.addEventListener("click", async () => {
      if (rec) return finishRec();
      if (!Recorder.supported()) return toast("Bu qurilmada ovoz yozish ishlamaydi — matn bilan yozing", { err: true });
      try {
        rec = new Recorder({ maxSeconds: 120, onLevel: (l) => recBtn.style.setProperty("--lvl", l.toFixed(2)), onLimit: () => finishRec() });
        await rec.start();
        haptic("medium");
        recBtn.classList.add("on"); recBtn.innerHTML = icon("stop");
        hint.textContent = "Gapiring… tugatgach bosing";
        tick = setInterval(() => { const s = Math.floor(rec?.seconds() || 0); time.textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; }, 250);
      } catch (e) { rec = null; toast(micErrorText(e), { err: true, ms: 4500 }); }
    });

    async function finishRec() {
      if (!rec) return;
      const r = rec; rec = null;
      clearInterval(tick);
      recBtn.classList.remove("on"); recBtn.innerHTML = icon("mic"); recBtn.style.removeProperty("--lvl");
      if (r.seconds() < 2) { r.cancel(); hint.textContent = "Juda qisqa — qaytadan urinib ko'ring"; return; }
      recBtn.disabled = true;
      hint.textContent = "🎧 Matnga aylantirilmoqda…";
      try {
        const wav = await r.stop();
        const { text } = await api("/api/transcribe", { method: "POST", raw: wav, type: "audio/wav" });
        ta.value = (ta.value.trim() ? ta.value.trim() + " " : "") + text;
        count();
        haptic("ok");
        hint.textContent = "✓ Tayyor. Matnni tekshirib, “Baholash”ni bosing";
      } catch (e) { fail(e); hint.textContent = "Qaytadan urinib ko'ring"; }
      finally { recBtn.disabled = false; }
    }

    $("#eval", root).addEventListener("click", async () => {
      const answer = ta.value.trim();
      if (answer.split(/\s+/).length < 12) { haptic("err"); return toast("Javob juda qisqa. Kamida 2–3 gap ayting 🙂", { err: true }); }
      stopAll();
      try {
        const r = await withLoader(root, "Imtihonchi baholamoqda…", () =>
          api("/api/speaking/evaluate", { method: "POST", body: { part: q.part, topic: q.topic, items, answer } }));
        haptic("ok");
        result(r, answer);
      } catch (e) { fail(e); question(answer); }
    });
  }

  function result(r, answer, opts = {}) {
    const pron = r.pronunciation || [];
    root.innerHTML = `
      ${pageHead("Natija", opts.sub || `Speaking · Part ${q.part}`, "mic", "ic-sp")}
      <section class="glass card col" style="align-items:stretch">
        ${scoreRing(r.overall)}
        ${criteriaHtml(r.criteria)}
        <p class="xs muted" style="text-align:center">${r.criteria.length > 3 ? "Talaffuz ovozingizdan taxminiy baholandi" : "Talaffuz matn orqali baholanmaydi"}</p>
      </section>
      ${r.feedback_uz ? `<section class="glass card col"><h3>💬 Izoh</h3><p class="md">${esc(r.feedback_uz)}</p></section>` : ""}
      ${pron.length ? `<section class="glass card col"><h3>🗣 Talaffuz</h3>${pron.map((p) => `
        <div class="mistake"><span class="r">${esc(p.word)}</span><span class="y">${esc(p.tip_uz)}</span></div>`).join("")}</section>` : ""}
      ${mistakesHtml(r.mistakes)}
      ${r.better_answer ? `<section class="glass card col">
        <div class="row between"><h3>🌟 Namuna javob (Band 8)</h3><button class="icon-btn sm" id="say">${icon("volume")}</button></div>
        <div class="quote">${esc(r.better_answer)}</div></section>` : ""}
      <details class="glass card"><summary class="small muted">Sizning javobingiz</summary><p class="small" style="margin-top:10px;color:var(--text-2)">${esc(answer)}</p></details>
      <div class="btns"><button class="btn ghost" id="parts">Boshqa part</button><button class="btn primary" id="again">${icon("refresh")}Yana savol</button></div>`;
    animateRings(root);
    $("#say", root)?.addEventListener("click", () => speak(r.better_answer, { server: true }));
    $("#again", root).addEventListener("click", () => (opts.again ? opts.again() : newQuestion(q.part)));
    $("#parts", root).addEventListener("click", choose);
  }

  const p = Number(params.part);
  if (params.live != null && LIVE_MODES.some((m) => m[0] === Number(params.live))) choose();
  else p >= 1 && p <= 3 ? newQuestion(p) : choose();
  return stopAll;
}
