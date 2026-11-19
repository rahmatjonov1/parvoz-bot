// AI Ustoz: chat (matn yoki ovoz)
import { $, esc, icon, haptic, api, fail, md, store, toast } from "../core.js";
import { Recorder, micErrorText } from "../recorder.js";

const SUGGEST = [
  "Present Perfect'ni tushuntir",
  "Let's talk about travel",
  "Writing Task 2 uchun foydali iboralar",
  "\"Make\" va \"do\" farqi nima?",
];
const MAX_KEEP = 30;

export async function render(root) {
  let msgs = store.get("tutor", []);
  let busy = false;
  let rec = null;

  root.innerHTML = `
    <header class="page-head">
      <div class="page-icon ic-vc">${icon("chat")}</div>
      <div class="grow"><h1>AI Ustoz</h1><p>O'zbek yoki ingliz tilida yozing</p></div>
      <button class="icon-btn sm" id="clear" aria-label="Suhbatni tozalash">${icon("trash")}</button>
    </header>
    <section class="chat" id="chat"></section>
    <form class="composer glass" id="form" autocomplete="off">
      <button type="button" class="icon-btn mic" id="mic" aria-label="Ovoz bilan yozish">${icon("mic")}</button>
      <textarea id="input" rows="1" placeholder="Savolingizni yozing…" maxlength="2000"></textarea>
      <button type="submit" class="icon-btn send" aria-label="Yuborish">${icon("send")}</button>
    </form>`;

  const chat = $("#chat", root), input = $("#input", root), micBtn = $("#mic", root);

  function paint() {
    if (!msgs.length) {
      chat.innerHTML = `<div class="glass card col" style="align-items:center;text-align:center;padding:26px 18px">
        <div class="orb-lone">${icon("sparkle")}</div>
        <h2>Salom! Men Parvoz Ustozman 👋</h2>
        <p class="muted small">Grammatikani tushuntiraman, inglizcha suhbat qilib xatolaringizni tuzataman.</p>
        <div class="chips" style="justify-content:center;margin-top:6px">${SUGGEST.map((s) => `<button class="chip" data-s="${esc(s)}">${esc(s)}</button>`).join("")}</div></div>`;
      return;
    }
    chat.innerHTML = msgs.map((m) => m.role === "user"
      ? `<div class="msg me">${esc(m.content).replace(/\n/g, "<br>")}</div>`
      : `<div class="msg ai">${md(m.content)}</div>`).join("") + (busy ? `<div class="msg ai typing"><i></i><i></i><i></i></div>` : "");
    requestAnimationFrame(() => window.scrollTo({ top: document.body.scrollHeight, behavior: "smooth" }));
  }

  async function send(text) {
    text = text.trim();
    if (!text || busy) return;
    msgs.push({ role: "user", content: text });
    busy = true;
    input.value = ""; autosize();
    haptic("light");
    paint();
    try {
      const r = await api("/api/tutor", { method: "POST", body: { messages: msgs.slice(-16) } });
      msgs.push({ role: "assistant", content: r.reply });
    } catch (e) {
      msgs.pop();
      input.value = text;
      fail(e);
    } finally {
      busy = false;
      msgs = msgs.slice(-MAX_KEEP);
      store.set("tutor", msgs);
      paint();
    }
  }

  function autosize() { input.style.height = "auto"; input.style.height = Math.min(input.scrollHeight, 120) + "px"; }
  input.addEventListener("input", autosize);
  input.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && !matchMedia("(pointer:coarse)").matches) { e.preventDefault(); send(input.value); } });
  $("#form", root).addEventListener("submit", (e) => { e.preventDefault(); send(input.value); });
  chat.addEventListener("click", (e) => { const b = e.target.closest("[data-s]"); if (b) send(b.dataset.s); });
  $("#clear", root).addEventListener("click", () => { msgs = []; store.del("tutor"); haptic("light"); paint(); });

  // ovozli savol
  micBtn.addEventListener("click", async () => {
    if (rec) {
      const r = rec; rec = null;
      micBtn.classList.remove("on"); micBtn.innerHTML = icon("mic");
      if (r.seconds() < 1) { r.cancel(); return; }
      input.placeholder = "🎧 Tinglanmoqda…";
      try {
        const wav = await r.stop();
        const { text } = await api("/api/transcribe", { method: "POST", raw: wav, type: "audio/wav" });
        input.value = text; autosize(); input.focus();
      } catch (e) { fail(e); }
      finally { input.placeholder = "Savolingizni yozing…"; }
      return;
    }
    if (!Recorder.supported()) return toast("Bu qurilmada ovoz yozish ishlamaydi", { err: true });
    try {
      rec = new Recorder({ maxSeconds: 60, onLimit: () => micBtn.click() });
      await rec.start();
      haptic("medium");
      micBtn.classList.add("on"); micBtn.innerHTML = icon("stop");
      input.placeholder = "🔴 Gapiring… (to'xtatish uchun bosing)";
    } catch (e) { rec = null; toast(micErrorText(e), { err: true, ms: 4000 }); }
  });

  paint();
  return () => rec?.cancel();
}
