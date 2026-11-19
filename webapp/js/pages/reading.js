// Reading: daraja → matn + 6 savol → darhol tekshirish → natija saqlanadi
import { $, $$, esc, icon, haptic, api, fail, pageHead, withLoader } from "../core.js";

const LEVELS = [
  ["5.5", "Band 5 – 5.5", "Boshlang'ich: oddiyroq lug'at"],
  ["6.5", "Band 6 – 6.5", "O'rta: imtihon darajasiga yaqin"],
  ["7.5", "Band 7+", "Yuqori: akademik matn"],
];
const KEYS = "ABCDEFGHIJ";

export async function render(root) {
  let level = "6.5";

  function choose() {
    root.innerHTML = pageHead("Reading", "Akademik matn va 6 ta savol", "book", "ic-rd") + `
      <section class="options">${LEVELS.map(([v, t, s]) => `
        <button class="glass option" data-l="${v}"><span class="badge-n" style="background:rgba(167,139,250,.15);color:var(--rd)">${v.replace(".5", "")}</span>
          <div class="grow"><b>${t}</b><span>${s}</span></div><span class="chev">${icon("chev")}</span></button>`).join("")}</section>
      <div class="glass card small muted">💡 Maslahat: avval savollarni o'qing, keyin matndan kalit so'zlarni qidiring. TRUE / FALSE / NOT GIVEN savollarida faqat matndagi ma'lumotga tayaning.</div>`;
    root.querySelector(".options").addEventListener("click", (e) => {
      const b = e.target.closest("[data-l]");
      if (b) { haptic("light"); level = b.dataset.l; load(); }
    });
  }

  async function load() {
    try {
      const d = await withLoader(root, "Matn tayyorlanmoqda… (30 soniyagacha)", () => api("/api/reading/test", { method: "POST", body: { level } }));
      test(d);
    } catch (e) { fail(e); choose(); }
  }

  function test(d) {
    const answers = new Array(d.questions.length).fill(null);
    const paras = d.passage.split(/\n\s*\n/).map((p) => {
      const m = p.trim().match(/^([A-H])[.):\s]\s*(.*)$/s);
      return m ? `<p><b>${m[1]}</b>${esc(m[2])}</p>` : `<p>${esc(p.trim())}</p>`;
    }).join("");

    root.innerHTML = `
      <header class="page-head"><div class="page-icon ic-rd">${icon("book")}</div>
        <div class="grow"><h1 style="font-size:21px">${esc(d.title)}</h1><p>Band ${level} · ${d.questions.length} ta savol</p></div></header>
      <section class="glass card col">
        <div class="passage clamp" id="passage">${paras}</div>
        <button class="btn ghost block" id="toggle">Matnni to'liq ochish</button>
      </section>
      <section class="glass card col" id="qs">
        <div class="row between"><h2>Savollar</h2><span class="pill" id="score">0 / ${d.questions.length}</span></div>
        ${d.questions.map((q, i) => `
          <div class="question" data-i="${i}">
            <div class="qt"><b>${i + 1}.</b>${esc(q.q)}</div>
            ${q.options.map((o, j) => `<button class="ans" data-j="${j}"><span class="k">${KEYS[j]}</span><span>${esc(o)}</span></button>`).join("")}
            <div class="explain" hidden></div>
          </div>`).join("")}
      </section>
      <div id="done"></div>`;

    $("#toggle", root).addEventListener("click", (e) => {
      const p = $("#passage", root);
      p.classList.toggle("clamp");
      e.currentTarget.textContent = p.classList.contains("clamp") ? "Matnni to'liq ochish" : "Matnni yig'ish";
    });

    $("#qs", root).addEventListener("click", (e) => {
      const btn = e.target.closest(".ans");
      if (!btn) return;
      const box = btn.closest(".question");
      const i = Number(box.dataset.i), j = Number(btn.dataset.j);
      if (answers[i] !== null) return;
      const q = d.questions[i];
      answers[i] = j;
      const ok = j === q.answer;
      haptic(ok ? "ok" : "err");
      $$(".ans", box).forEach((b) => {
        b.disabled = true;
        const k = Number(b.dataset.j);
        if (k === q.answer) b.classList.add("right");
        else if (k === j) b.classList.add("wrong");
      });
      const ex = $(".explain", box);
      ex.hidden = false;
      ex.textContent = (ok ? "✅ To'g'ri! " : "❌ ") + (q.explain_uz || "");
      const correct = answers.filter((a, k) => a === d.questions[k].answer).length;
      $("#score", root).textContent = `${correct} / ${d.questions.length}`;
      if (answers.every((a) => a !== null)) finish(d, correct);
    });
  }

  async function finish(d, correct) {
    const total = d.questions.length;
    const pct = Math.round((correct / total) * 100);
    const [em, msg] = pct >= 85 ? ["🏆", "Ajoyib natija!"] : pct >= 60 ? ["👏", "Yaxshi! Biroz mashq — va 7+ sizniki."] : ["💪", "Xatolar ustida ishlang — tushuntirishlarni o'qing."];
    $("#done", root).innerHTML = `
      <section class="glass card col" style="align-items:center;text-align:center">
        <div style="font-size:44px">${em}</div>
        <div class="result-big grad-text num">${correct}/${total}</div>
        <p class="muted">${msg}</p>
        <div class="btns" style="width:100%"><button class="btn ghost" id="lv">Daraja</button><button class="btn primary" id="next">${icon("refresh")}Yangi test</button></div>
      </section>`;
    $("#done", root).scrollIntoView({ behavior: "smooth", block: "center" });
    $("#next", root).addEventListener("click", load);
    $("#lv", root).addEventListener("click", choose);
    try { await api("/api/reading/result", { method: "POST", body: { title: d.title, correct, total } }); }
    catch (e) { fail(e); }
  }

  choose();
}
