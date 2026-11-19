// Listening: bo'lim → AI audio (Gemini TTS) + 6 savol → darhol tekshirish → matn (transcript) → natija saqlanadi
import { $, $$, esc, icon, haptic, api, fail, pageHead, withLoader } from "../core.js";

const SECTIONS = [
  [1, "Section 1", "Kundalik suhbat: band qilish, ro'yxatdan o'tish"],
  [2, "Section 2", "Monolog: ekskursiya, e'lon, tanishtiruv"],
  [3, "Section 3", "Akademik muhokama: talabalar va o'qituvchi"],
  [4, "Section 4", "Ma'ruza: universitet mavzusi"],
];
const KEYS = "ABCDEFGHIJ";

export async function render(root) {
  let audioUrl = null, audioEl = null;
  const cleanup = () => { audioEl?.pause(); if (audioUrl) URL.revokeObjectURL(audioUrl); audioUrl = null; };

  function choose() {
    cleanup();
    root.innerHTML = pageHead("Listening", "AI ovozli audio va 6 ta savol", "volume", "ic-ls") + `
      <section class="options">${SECTIONS.map(([n, t, s]) => `
        <button class="glass option" data-s="${n}"><span class="badge-n" style="background:rgba(52,211,153,.15);color:var(--ls)">${n}</span>
          <div class="grow"><b>${t}</b><span>${s}</span></div><span class="chev">${icon("chev")}</span></button>`).join("")}</section>
      <div class="glass card small muted">🎧 Avval savollarni o'qib chiqing, keyin audioni tinglang. Imtihondagidek audioni <b>bir marta</b> tinglashga harakat qiling.</div>`;
    root.querySelector(".options").addEventListener("click", (e) => {
      const b = e.target.closest("[data-s]");
      if (b) { haptic("light"); load(Number(b.dataset.s)); }
    });
  }

  async function load(section) {
    cleanup();
    try {
      const d = await withLoader(root, "Audio tayyorlanmoqda… (yangi bo'lsa 30–60 soniya)", async () => {
        const t = await api("/api/listening/test", { method: "POST", body: { section } });
        t.blob = await api(`/api/listening/${encodeURIComponent(t.id)}/audio`);
        return t;
      });
      test(d, section);
    } catch (e) { fail(e); choose(); }
  }

  function test(d, section) {
    const answers = new Array(d.questions.length).fill(null);
    audioUrl = URL.createObjectURL(d.blob);
    let plays = 0;
    root.innerHTML = `
      <header class="page-head"><div class="page-icon ic-ls">${icon("volume")}</div>
        <div class="grow"><h1 style="font-size:21px">${esc(d.title)}</h1><p>${esc(d.section_name)} · ${d.questions.length} ta savol</p></div></header>
      <section class="glass card col">
        ${d.context_uz ? `<p class="small muted">📍 ${esc(d.context_uz)}</p>` : ""}
        <audio id="aud" controls preload="auto" src="${audioUrl}" style="width:100%"></audio>
        <span class="xs muted" id="plays">Hali tinglanmadi</span>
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
    audioEl = $("#aud", root);
    audioEl.addEventListener("play", () => { plays++; $("#plays", root).textContent = plays === 1 ? "▶ 1-marta tinglanmoqda" : `▶ ${plays}-marta tinglanmoqda (imtihonda faqat 1 marta!)`; });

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
      if (answers.every((a) => a !== null)) finish(d, correct, section);
    });
  }

  async function finish(d, correct, section) {
    const total = d.questions.length;
    const pct = Math.round((correct / total) * 100);
    const [em, msg] = pct >= 85 ? ["🏆", "Ajoyib eshitish qobiliyati!"] : pct >= 60 ? ["👏", "Yaxshi! Raqam va ismlarga ko'proq e'tibor bering."] : ["💪", "Matnni o'qib, audioni qayta tinglang."];
    $("#done", root).innerHTML = `
      <section class="glass card col" style="align-items:center;text-align:center">
        <div style="font-size:44px">${em}</div>
        <div class="result-big grad-text num">${correct}/${total}</div>
        <p class="muted">${msg}</p>
      </section>
      <details class="glass card"><summary class="small">📄 Audio matni (transcript)</summary>
        <div class="col" style="margin-top:10px">${d.transcript.map((t) => `<p class="small" style="color:var(--text-2)"><b>${esc(t.speaker)}:</b> ${esc(t.text)}</p>`).join("")}</div></details>
      <div class="btns"><button class="btn ghost" id="sec">Bo'limlar</button><button class="btn primary" id="next">${icon("refresh")}Yangi test</button></div>`;
    $("#done", root).scrollIntoView({ behavior: "smooth", block: "center" });
    $("#next", root).addEventListener("click", () => load(section));
    $("#sec", root).addEventListener("click", choose);
    try { await api("/api/listening/result", { method: "POST", body: { id: d.id, correct, total } }); }
    catch (e) { fail(e); }
  }

  choose();
  return cleanup;
}
