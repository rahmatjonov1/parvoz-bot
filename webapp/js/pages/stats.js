// Natijalar: ko'rsatkichlar, Speaking/Writing grafigi, so'nggi natijalar
import { $, $$, esc, fmt, icon, haptic, fail, loadMe, state } from "../core.js";
import { lineChart, dayLabel } from "../chart.js";
import { targetSheet } from "./home.js";

const KIND = {
  Speaking: ["mic", "ic-sp", "#38bdf8"],
  Writing: ["pen", "ic-wr", "#f59e0b"],
  Reading: ["book", "ic-rd", "#a78bfa"],
};

export async function render(root) {
  root.innerHTML = `
    <header class="page-head">
      <div class="grow"><h1>Natijalarim</h1><p>Barcha mashqlaringiz bir joyda</p></div>
      <button class="icon-btn" id="tgt" aria-label="Maqsad">${icon("target")}</button>
    </header>
    <section class="stats" id="stats">${'<div class="skel" style="height:110px"></div>'.repeat(4)}</section>
    <section class="glass card">
      <div class="row between" style="flex-wrap:wrap;gap:10px">
        <h2>Ballar dinamikasi</h2>
        <div class="seg" id="filter"><button class="on" data-f="all">Hammasi</button><button data-f="Speaking">Speaking</button><button data-f="Writing">Writing</button></div>
      </div>
      <div class="chart tall" id="chart"></div>
      <div class="legend"><span><i class="dot" style="background:#38bdf8"></i>Speaking</span><span><i class="dot" style="background:#f59e0b"></i>Writing</span><span><i style="width:14px;border-top:2px dashed var(--ok)"></i>Maqsad</span></div>
    </section>
    <section class="glass card"><h2>So'nggi natijalar</h2><ul class="list" id="recent"></ul></section>`;

  let filter = "all";
  $("#filter", root).addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    $$("#filter button", root).forEach((x) => x.classList.toggle("on", x === b));
    filter = b.dataset.f;
    haptic("sel");
    chart();
  });
  $("#tgt", root).addEventListener("click", () => targetSheet(() => { chart(); }));

  function chart() {
    const { history, target } = state.me;
    const scored = history.filter((h) => h.score != null).map((h) => ({ ...h, t: new Date(h.at) }));
    const series = ["Speaking", "Writing"]
      .filter((k) => filter === "all" || filter === k)
      .map((k) => ({ name: k, color: KIND[k][2], points: scored.filter((h) => h.type.startsWith(k)).map((h) => ({ t: h.t, y: h.score })) }));
    lineChart($("#chart", root), series, { target, height: 190 });
  }

  try {
    const { summary: s, history } = await loadMe(true);
    const wPct = s.words.total ? Math.round((s.words.known / s.words.total) * 100) : 0;
    $("#stats", root).innerHTML = `
      <div class="glass stat"><span class="label">🎤 Speaking</span><span class="v num">${fmt(s.speaking.avg)}</span><span class="xs muted">${s.speaking.count} ta mashq</span></div>
      <div class="glass stat"><span class="label">✍️ Writing</span><span class="v num">${fmt(s.writing.avg)}</span><span class="xs muted">${s.writing.count} ta insho</span></div>
      <div class="glass stat"><span class="label">📖 Reading</span><span class="v num">${s.reading.accuracy == null ? s.reading.count : s.reading.accuracy + "<small>%</small>"}</span>
        <span class="xs muted">${s.reading.accuracy == null ? "ta test" : `${s.reading.count} ta test · to'g'ri javob`}</span></div>
      <div class="glass stat"><span class="label">🧠 Lug'at</span><span class="v num">${s.words.known}<small> / ${s.words.total}</small></span><div class="bar"><i style="width:${wPct}%"></i></div></div>`;
    chart();

    const items = history.slice(-15).reverse();
    $("#recent", root).innerHTML = items.length ? items.map((h) => {
      const kind = h.type.split(" ")[0];
      const [ic, cls] = KIND[kind] || ["star", "ic-ca"];
      const d = new Date(h.at);
      const right = h.score != null ? fmt(h.score) : h.total ? `${h.correct}/${h.total}` : "✓";
      return `<li><span class="ic ${cls}">${icon(ic)}</span>
        <div class="main"><div class="t">${esc(h.type)}</div><div class="s">${esc(h.detail)} · ${dayLabel(d)}, ${d.toTimeString().slice(0, 5)}</div></div>
        <span class="score num">${right}</span></li>`;
    }).join("") : `<li class="empty"><div class="em">🚀</div>Hali natija yo'q — Speaking yoki Writing mashqidan boshlang</li>`;
  } catch (e) { fail(e); }
}
