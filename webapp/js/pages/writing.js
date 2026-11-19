// Writing: Task tanlash → mavzu → insho (qoralama saqlanadi) → AI baho
import { $, esc, icon, haptic, api, fail, toast, store, pageHead, withLoader, scoreRing, animateRings, criteriaHtml, mistakesHtml } from "../core.js";

const TASKS = [
  [2, "Task 2 — Essay", "Fikr bildirish inshosi · kamida 250 so'z · 40 daqiqa"],
  [1, "Task 1 — Academic", "Jadval/grafik tavsifi · kamida 150 so'z · 20 daqiqa"],
];

export async function render(root) {
  let w = store.get("writing");   // { task, prompt, essay } — qoralama
  let timer = null;

  function choose() {
    clearInterval(timer);
    root.innerHTML = pageHead("Writing", "Inshoni AI imtihonchi tekshiradi", "pen", "ic-wr") + `
      ${w?.prompt ? `<button class="glass option" id="resume"><span class="badge-n" style="background:rgba(245,158,11,.14);color:var(--wr)">${icon("pen")}</span>
        <div class="grow"><b>Qoralamani davom ettirish</b><span>Task ${w.task} · ${wordCount(w.essay)} so'z yozilgan</span></div><span class="chev">${icon("chev")}</span></button>` : ""}
      <section class="options">${TASKS.map(([n, t, s]) => `
        <button class="glass option" data-t="${n}"><span class="badge-n" style="background:rgba(245,158,11,.14);color:var(--wr)">T${n}</span>
          <div class="grow"><b>${t}</b><span>${s}</span></div><span class="chev">${icon("chev")}</span></button>`).join("")}</section>
      <section class="glass card col">
        <h3>O'z mavzuim bor</h3>
        <p class="small muted">Imtihon savolini qo'yib, inshoingizni tekshirtiring.</p>
        <div class="btns"><button class="btn ghost" data-own="2">Task 2</button><button class="btn ghost" data-own="1">Task 1</button></div>
      </section>`;
    $("#resume", root)?.addEventListener("click", editor);
    root.querySelectorAll("[data-t]").forEach((b) => b.addEventListener("click", () => { haptic("light"); newTask(Number(b.dataset.t)); }));
    root.querySelectorAll("[data-own]").forEach((b) => b.addEventListener("click", () => {
      haptic("light");
      w = { task: Number(b.dataset.own), prompt: "", essay: "", own: true };
      save();
      editor();
    }));
  }

  async function newTask(task) {
    try {
      const d = await withLoader(root, "Mavzu tayyorlanmoqda…", () => api("/api/writing/task", { method: "POST", body: { task } }));
      w = { task, prompt: d.prompt, essay: "" };
      save();
      editor();
    } catch (e) { fail(e); choose(); }
  }

  const save = () => store.set("writing", w);
  const wordCount = (t) => (t || "").trim() ? t.trim().split(/\s+/).length : 0;

  function editor() {
    const min = w.task === 2 ? 250 : 150;
    root.innerHTML = `
      <header class="page-head"><div class="page-icon ic-wr">${icon("pen")}</div>
        <div class="grow"><h1>Task ${w.task}</h1><p>Kamida ${min} so'z</p></div>
        <span class="pill" id="clock">${icon("clock")}<span class="num">00:00</span></span></header>
      <section class="glass card q-card col">
        <span class="label">Savol</span>
        ${w.own ? `<textarea class="input" id="prompt" rows="4" placeholder="Imtihon savolini shu yerga qo'ying">${esc(w.prompt)}</textarea>`
                : `<pre>${esc(w.prompt)}</pre>`}
      </section>
      <section class="glass card col">
        <textarea class="input" id="essay" rows="14" placeholder="Inshongizni shu yerda yozing…">${esc(w.essay)}</textarea>
        <div class="progress"><i id="bar"></i></div>
        <div class="counter"><span id="wc"></span><span>${min} so'z</span></div>
        <button class="btn primary block" id="check">${icon("sparkle")}Tekshirish</button>
        <button class="btn ghost block" id="other">Boshqa mavzu</button>
      </section>`;

    const ta = $("#essay", root);
    const upd = () => {
      const n = wordCount(ta.value);
      $("#wc", root).innerHTML = n >= min ? `<b class="ok">${n} so'z ✓</b>` : `${n} so'z`;
      $("#bar", root).style.width = Math.min(100, (n / min) * 100) + "%";
    };
    let saveT;
    ta.addEventListener("input", () => { upd(); w.essay = ta.value; clearTimeout(saveT); saveT = setTimeout(save, 400); });
    $("#prompt", root)?.addEventListener("input", (e) => { w.prompt = e.target.value; save(); });
    upd();

    const started = Date.now();
    const clk = $("#clock .num", root);
    timer = setInterval(() => { const s = Math.floor((Date.now() - started) / 1000); clk.textContent = `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`; }, 1000);

    $("#other", root).addEventListener("click", () => { clearInterval(timer); choose(); });
    $("#check", root).addEventListener("click", async () => {
      const essay = ta.value.trim();
      if (wordCount(essay) < 50) { haptic("err"); return toast("Insho juda qisqa (kamida 50 so'z)", { err: true }); }
      clearInterval(timer);
      try {
        const r = await withLoader(root, "Insho tekshirilmoqda… (20–40 soniya)", () =>
          api("/api/writing/evaluate", { method: "POST", body: { task: w.task, prompt: w.prompt, essay } }));
        haptic("ok");
        store.del("writing");
        result(r);
      } catch (e) { fail(e); editor(); }
    });
  }

  function result(r) {
    const task = w.task;
    root.innerHTML = `
      ${pageHead("Natija", `Writing · Task ${task} · ${r.words} so'z`, "pen", "ic-wr")}
      <section class="glass card col">${scoreRing(r.overall)}${criteriaHtml(r.criteria)}</section>
      ${r.feedback_uz ? `<section class="glass card col"><h3>💬 Izoh</h3><p class="md">${esc(r.feedback_uz)}</p></section>` : ""}
      ${mistakesHtml(r.mistakes)}
      ${r.tips_uz?.length ? `<section class="glass card col"><h3>🚀 Ballni oshirish uchun</h3><div class="md"><ul>${r.tips_uz.map((t) => `<li>${esc(t)}</li>`).join("")}</ul></div></section>` : ""}
      ${r.improved_intro ? `<section class="glass card col"><h3>🌟 Kirish (Band 8)</h3><div class="quote">${esc(r.improved_intro)}</div></section>` : ""}
      <div class="btns"><button class="btn ghost" id="menu">Writing menyusi</button><button class="btn primary" id="again">${icon("refresh")}Yangi mavzu</button></div>`;
    animateRings(root);
    w = null;
    $("#again", root).addEventListener("click", () => newTask(task));
    $("#menu", root).addEventListener("click", choose);
  }

  choose();
  return () => clearInterval(timer);
}
