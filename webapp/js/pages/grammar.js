// Grammatika: mavzu → AI dars (o'zbekcha, CEFR darajangizga mos) + mashqlar
import { $, $$, esc, icon, haptic, api, fail, pageHead, withLoader, mistakesHtml } from "../core.js";

const TOPICS = ["Present perfect vs past simple", "Articles (a / an / the)", "Conditionals (if)", "Passive voice",
  "Relative clauses", "Comparatives & superlatives", "Modal verbs", "Future forms", "Linking words", "Reported speech"];
const KEYS = "ABCD";

export async function render(root) {
  function choose() {
    root.innerHTML = pageHead("Grammatika", "Darajangizga mos qisqa dars va mashqlar", "pen", "ic-gr") + `
      <section class="glass card col">
        <label class="field"><span>Mavzu</span><input class="input" id="topic" maxlength="80" placeholder="Masalan: Present perfect"></label>
        <button class="btn primary block" id="go">${icon("sparkle")}Darsni boshlash</button>
      </section>
      <div class="row between" style="padding:2px 2px 0"><h2>IELTS uchun muhim mavzular</h2></div>
      <section class="chips" id="chips">${TOPICS.map((t) => `<button class="chip">${esc(t)}</button>`).join("")}</section>`;
    const inp = $("#topic", root);
    $("#go", root).addEventListener("click", () => inp.value.trim() ? lesson(inp.value.trim()) : (haptic("err"), inp.focus()));
    inp.addEventListener("keydown", (e) => { if (e.key === "Enter" && inp.value.trim()) lesson(inp.value.trim()); });
    $("#chips", root).addEventListener("click", (e) => { const b = e.target.closest(".chip"); if (b) { haptic("sel"); lesson(b.textContent); } });
  }

  async function lesson(topic) {
    try {
      const d = await withLoader(root, "Ustoz dars tayyorlamoqda…", () => api("/api/grammar", { method: "POST", body: { topic } }));
      show(d);
    } catch (e) { fail(e); choose(); }
  }

  function show(d) {
    const answers = new Array(d.exercises.length).fill(null);
    root.innerHTML = `
      ${pageHead(d.title, `CEFR ${d.cefr} darajasi uchun`, "pen", "ic-gr")}
      <section class="glass card col"><h3>📘 Tushuntirish</h3><p class="md">${esc(d.explain_uz)}</p></section>
      ${d.rules.length ? `<section class="glass card col"><h3>📌 Qoidalar</h3>${d.rules.map((r) => `
        <div class="rule"><b>${esc(r.rule_uz)}</b><div class="quote">${esc(r.example)}</div></div>`).join("")}</section>` : ""}
      ${mistakesHtml(d.mistakes)}
      <section class="glass card col" id="ex">
        <div class="row between"><h2>✍️ Mashqlar</h2><span class="pill" id="score">0 / ${d.exercises.length}</span></div>
        ${d.exercises.map((q, i) => `
          <div class="question" data-i="${i}">
            <div class="qt"><b>${i + 1}.</b>${esc(q.q)}</div>
            ${q.options.map((o, j) => `<button class="ans" data-j="${j}"><span class="k">${KEYS[j] || j + 1}</span><span>${esc(o)}</span></button>`).join("")}
            <div class="explain" hidden></div>
          </div>`).join("")}
      </section>
      <div class="btns"><button class="btn ghost" id="back">Boshqa mavzu</button></div>`;
    $("#back", root).addEventListener("click", choose);
    $("#ex", root).addEventListener("click", (e) => {
      const btn = e.target.closest(".ans");
      if (!btn) return;
      const box = btn.closest(".question");
      const i = Number(box.dataset.i), j = Number(btn.dataset.j);
      if (answers[i] !== null) return;
      const q = d.exercises[i];
      answers[i] = j;
      const ok = j === q.answer;
      haptic(ok ? "ok" : "err");
      $$(".ans", box).forEach((b) => {
        b.disabled = true;
        const k = Number(b.dataset.j);
        if (k === q.answer) b.classList.add("right"); else if (k === j) b.classList.add("wrong");
      });
      const ex = $(".explain", box);
      ex.hidden = false;
      ex.textContent = (ok ? "✅ To'g'ri! " : "❌ ") + (q.explain_uz || "");
      $("#score", root).textContent = `${answers.filter((a, k) => a === d.exercises[k].answer).length} / ${d.exercises.length}`;
    });
  }

  choose();
}
