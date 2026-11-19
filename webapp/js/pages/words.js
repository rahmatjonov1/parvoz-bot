// Lug'at: kartochkalar (takrorlash), ro'yxat, AI bilan yangi so'zlar
import { $, $$, esc, icon, haptic, api, fail, toast, speak, loadWords, state, store, confirmBox, openSheet, closeSheet, withLoader } from "../core.js";

const TOPICS = ["Environment", "Technology", "Education", "Health", "Work", "Travel", "Media", "Crime", "Economy", "Culture"];

export async function render(root, { params }) {
  let tab = params.v || store.get("words-tab", "cards");
  let deck = [], pos = 0, answering = false;
  let fresh = null;   // AI bergan so'zlar { topic, words, saved:Set }

  root.innerHTML = `
    <header class="page-head">
      <div class="page-icon ic-vc">${icon("brain")}</div>
      <div class="grow"><h1>Lug'at</h1><p id="sub">…</p></div>
      <button class="icon-btn sm" id="add" aria-label="So'z qo'shish">${icon("plus")}</button>
    </header>
    <div class="seg full" id="seg">
      <button data-v="cards">Kartochkalar</button><button data-v="list">Ro'yxat</button><button data-v="new">✨ Yangi</button>
    </div>
    <div id="pane" class="col" style="gap:var(--gap)"></div>`;

  const pane = $("#pane", root);
  $("#seg", root).addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (b && b.dataset.v !== tab) { haptic("sel"); tab = b.dataset.v; store.set("words-tab", tab); show(); }
  });
  $("#add", root).addEventListener("click", addSheet);

  const sub = () => {
    const ws = state.words || [];
    $("#sub", root).textContent = ws.length ? `${ws.filter((w) => w.known).length} / ${ws.length} so'z o'rganilgan` : "So'z yig'ishni boshlang";
  };

  function show() {
    $$("#seg button", root).forEach((b) => b.classList.toggle("on", b.dataset.v === tab));
    sub();
    if (tab === "cards") cards();
    else if (tab === "list") list();
    else newWords();
  }

  // ------------------------------------------------ kartochkalar
  function buildDeck(onlyNew) {
    const ws = state.words || [];
    deck = ws.filter((w) => !onlyNew || !w.known);
    for (let i = deck.length - 1; i > 0; i--) { const j = (Math.random() * (i + 1)) | 0; [deck[i], deck[j]] = [deck[j], deck[i]]; }
    pos = 0;
  }

  function cards(rebuild = true) {
    const onlyNew = store.get("only-new", true);
    if (rebuild) buildDeck(onlyNew);
    const ws = state.words || [];
    if (!ws.length) {
      pane.innerHTML = `<div class="glass card empty"><div class="em">📭</div><b>Hali so'z yo'q</b>
        <span class="small">“✨ Yangi” bo'limida mavzu tanlab so'zlarni saqlang yoki ＋ bilan qo'shing.</span>
        <button class="btn primary" id="go-new" style="margin-top:6px">${icon("sparkle")}Yangi so'zlar</button></div>`;
      $("#go-new", pane).addEventListener("click", () => { tab = "new"; show(); });
      return;
    }
    if (pos >= deck.length) {
      const allKnown = !deck.length;
      pane.innerHTML = `<div class="glass card empty"><div class="em">${allKnown ? "🏆" : "🎉"}</div>
        <b>${allKnown ? "Hammasini bilasiz!" : "Tugadi!"}</b>
        <span class="small">${allKnown ? "Barcha so'zlarni qaytadan takrorlash mumkin." : `${deck.length} ta so'z takrorlandi.`}</span>
        <button class="btn primary" id="again" style="margin-top:6px">${icon("refresh")}${allKnown ? "Hammasini takrorlash" : "Yana bir bor"}</button></div>`;
      $("#again", pane).addEventListener("click", () => { if (allKnown) store.set("only-new", false); cards(); });
      return;
    }
    const w = deck[pos];
    pane.innerHTML = `
      <div class="deck-top"><span class="num">${pos + 1} / ${deck.length}</span>
        <label class="row small" style="gap:6px;cursor:pointer"><input type="checkbox" id="only" ${onlyNew ? "checked" : ""} style="accent-color:var(--a1)">Faqat o'rganilmaganlar</label></div>
      <div class="progress"><i style="width:${(pos / deck.length) * 100}%"></i></div>
      <div class="flip-wrap">
        <button class="icon-btn sm say" id="say" aria-label="Talaffuz">${icon("volume")}</button>
        <button class="flip" id="flip">
          <div class="face glass"><span class="pos">${esc(w.pos)}</span><span class="w">${esc(w.word)}</span><span class="tap">Tarjimani ko'rish uchun bosing</span></div>
          <div class="face glass back"><span class="uz grad-text">${esc(w.uz)}</span>${w.example ? `<span class="ex">${esc(w.example)}</span>` : ""}</div>
        </button>
      </div>
      <div class="btns"><button class="btn bad" id="no">${icon("x")}Bilmadim</button><button class="btn ok" id="yes">${icon("check")}Bildim</button></div>`;
    $("#flip", pane).addEventListener("click", (e) => { e.currentTarget.classList.toggle("on"); haptic("light"); });
    $("#say", pane).addEventListener("click", () => speak(w.word));
    $("#only", pane).addEventListener("change", (e) => { store.set("only-new", e.target.checked); cards(); });
    $("#yes", pane).addEventListener("click", () => answer(true));
    $("#no", pane).addEventListener("click", () => answer(false));
  }

  async function answer(known) {
    const w = deck[pos];
    if (!w || answering) return;
    answering = true;
    haptic(known ? "ok" : "medium");
    $("#flip", pane).classList.add(known ? "out-r" : "out-l");
    api(`/api/words/${w.id}/review`, { method: "POST", body: { known } })
      .then(() => { w.known = known; w.reviews++; sub(); })
      .catch(fail);
    await new Promise((r) => setTimeout(r, 240));
    pos++;
    answering = false;
    cards(false);
  }

  // ------------------------------------------------ ro'yxat
  function list() {
    pane.innerHTML = `
      <div class="glass row" style="padding:4px 14px;border-radius:16px">${icon("search")}<input class="input" id="q" placeholder="Qidirish…" style="border:0;background:transparent;box-shadow:none"></div>
      <section class="glass card" style="padding:6px 16px"><ul class="list" id="ul"></ul></section>`;
    const q = $("#q", pane), ul = $("#ul", pane);
    const paint = () => {
      const s = q.value.trim().toLowerCase();
      const ws = (state.words || []).filter((w) => !s || w.word.toLowerCase().includes(s) || w.uz.toLowerCase().includes(s));
      ul.innerHTML = ws.length ? ws.map((w) => `
        <li class="word-item" data-id="${w.id}">
          <div class="main"><div class="t"><b>${esc(w.word)}</b>${w.pos ? `<i class="xs muted">${esc(w.pos)}</i>` : ""}
            ${w.known ? `<span class="tag ok">bildim</span>` : w.reviews ? `<span class="tag rep">takrorlash</span>` : ""}</div>
            <div class="s">${esc(w.uz)}</div></div>
          <button class="icon-btn sm" data-act="say" aria-label="Talaffuz">${icon("volume")}</button>
          <button class="icon-btn sm" data-act="del" aria-label="O'chirish">${icon("trash")}</button>
        </li>`).join("") : `<li class="empty">${s ? "Hech narsa topilmadi" : "Hali so'z saqlanmagan"}</li>`;
    };
    q.addEventListener("input", paint);
    ul.addEventListener("click", async (e) => {
      const b = e.target.closest("button[data-act]");
      if (!b) return;
      const id = Number(b.closest("li").dataset.id);
      const w = state.words.find((x) => x.id === id);
      if (b.dataset.act === "say") return speak(w.word);
      if (!(await confirmBox(`"${w.word}" so'zini o'chirasizmi?`))) return;
      try {
        await api(`/api/words/${id}`, { method: "DELETE" });
        state.words = state.words.filter((x) => x.id !== id);
        haptic("ok"); toast("O'chirildi"); sub(); paint();
      } catch (err) { fail(err); }
    });
    paint();
  }

  // ------------------------------------------------ AI bilan yangi so'zlar
  function newWords() {
    pane.innerHTML = `
      <section class="glass card col">
        <h3>Mavzu tanlang</h3>
        <div class="chips" id="topics">${TOPICS.map((t) => `<button class="chip ${fresh?.topic === t ? "on" : ""}" data-t="${t}">${t}</button>`).join("")}</div>
        <form class="row" id="own"><input class="input" id="topic" maxlength="60" placeholder="yoki o'z mavzuingiz: space, sport…"><button class="icon-btn" style="background:var(--grad);color:#04201d;border:0">${icon("sparkle")}</button></form>
      </section>
      <div id="out" class="col" style="gap:var(--gap)"></div>`;
    $("#topics", pane).addEventListener("click", (e) => { const b = e.target.closest("[data-t]"); if (b) gen(b.dataset.t); });
    $("#own", pane).addEventListener("submit", (e) => { e.preventDefault(); const t = $("#topic", pane).value.trim(); if (t) gen(t); });
    $("#out", pane).addEventListener("click", onFresh);   // bir marta ulanadi
    if (fresh) paintFresh();
  }

  async function gen(topic) {
    haptic("light");
    const out = $("#out", pane);
    try {
      const r = await withLoader(out, `“${topic}” so'zlari tayyorlanmoqda…`, () => api("/api/vocab", { method: "POST", body: { topic } }));
      const have = new Set((state.words || []).map((w) => w.word.toLowerCase()));
      fresh = { topic: r.topic, words: r.words, saved: new Set(r.words.filter((w) => have.has(w.word.toLowerCase())).map((w) => w.word)) };
      $$("#topics .chip", pane).forEach((c) => c.classList.toggle("on", c.dataset.t === topic));
      paintFresh();
    } catch (e) { out.innerHTML = ""; fail(e); }
  }

  function paintFresh() {
    const out = $("#out", pane);
    const left = fresh.words.filter((w) => !fresh.saved.has(w.word));
    out.innerHTML = `
      <section class="glass card" style="padding:6px 16px">
        <ul class="list">${fresh.words.map((w, i) => `
          <li class="word-item">
            <div class="main"><div class="t"><b>${esc(w.word)}</b><i class="xs muted">${esc(w.pos)}</i></div>
              <div class="s spoiler" title="Ko'rish uchun bosing">${esc(w.uz)}</div>
              <div class="xs muted" style="margin-top:3px;font-style:italic">${esc(w.example)}</div></div>
            <button class="icon-btn sm" data-say="${i}" aria-label="Talaffuz">${icon("volume")}</button>
            <button class="icon-btn sm" data-save="${i}" aria-label="Saqlash" ${fresh.saved.has(w.word) ? `style="color:var(--warn)"` : ""}>${icon("star")}</button>
          </li>`).join("")}</ul>
      </section>
      <button class="btn primary block" id="save-all" ${left.length ? "" : "disabled"}>${icon("star")}${left.length ? `Hammasini saqlash (${left.length})` : "Hammasi saqlangan ✓"}</button>`;
  }

  let saving = false;
  async function onFresh(e) {
    if (!fresh) return;
    if (e.target.closest("#save-all")) return save(fresh.words.filter((w) => !fresh.saved.has(w.word)));
    if (e.target.closest(".spoiler")) { e.target.closest(".spoiler").classList.add("show"); return; }
    const s = e.target.closest("[data-say]"), v = e.target.closest("[data-save]");
    if (s) speak(fresh.words[Number(s.dataset.say)].word);
    if (v) { const w = fresh.words[Number(v.dataset.save)]; if (!fresh.saved.has(w.word)) save([w]); }
  }

  async function save(ws) {
    if (!ws.length || saving) return;
    saving = true;
    try {
      const r = await api("/api/words/bulk", { method: "POST", body: { words: ws } });
      ws.forEach((w) => fresh.saved.add(w.word));
      await loadWords(true);
      haptic("ok");
      toast(`⭐ Saqlandi! Jami ${r.total} ta so'z`);
      sub();
      paintFresh();
    } catch (e) { fail(e); }
    finally { saving = false; }
  }

  // ------------------------------------------------ qo'lda qo'shish
  function addSheet() {
    openSheet(`
      <h2>Yangi so'z</h2>
      <form class="col" id="f" autocomplete="off" style="gap:12px">
        <label class="field"><span>So'z (inglizcha)</span><input class="input" name="word" required maxlength="60"></label>
        <label class="field"><span>Tarjima</span><input class="input" name="uz" required maxlength="120"></label>
        <div class="form-grid">
          <label class="field"><span>Turkum</span><select class="input" name="pos"><option value="">—</option><option>noun</option><option>verb</option><option>adjective</option><option>adverb</option><option>phrase</option></select></label>
          <span></span>
        </div>
        <label class="field"><span>Misol gap</span><textarea class="input" name="example" rows="2" maxlength="300"></textarea></label>
        <button class="btn primary block">${icon("plus")}Saqlash</button>
      </form>`, (el) => {
      setTimeout(() => $("[name=word]", el).focus(), 80);
      $("#f", el).addEventListener("submit", async (e) => {
        e.preventDefault();
        const btn = $("button", e.target);
        btn.disabled = true;
        try {
          const r = await api("/api/words", { method: "POST", body: Object.fromEntries(new FormData(e.target)) });
          state.words = [r.word, ...(state.words || [])];
          closeSheet(); haptic("ok"); toast("⭐ Saqlandi");
          show();
        } catch (err) { fail(err); btn.disabled = false; }
      });
    });
  }

  try { await loadWords(true); } catch (e) { fail(e); }
  show();
}
