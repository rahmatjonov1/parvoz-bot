// Bosh sahifa: profil, joriy daraja kartochkasi, haftalik faollik, mashqlar
import { $, $$, esc, fmt, icon, haptic, api, fail, loadMe, state, openSheet, closeSheet, roundBand, md } from "../core.js";
import { lineChart } from "../chart.js";

const DAY = 86400e3;
const WEEKDAYS = ["Ya", "Du", "Se", "Ch", "Pa", "Ju", "Sh"];

const FEATURES = [
  ["speaking", "mic", "ic-sp", "Speaking", "🔴 Jonli AI suhbat va mock test"],
  ["listening", "volume", "ic-ls", "Listening", "AI ovozli audio va savollar"],
  ["writing", "pen", "ic-wr", "Writing", "Task 1 va 2 inshoni tekshirish"],
  ["reading", "book", "ic-rd", "Reading", "Matn va 6 ta savol"],
  ["grammar", "sparkle", "ic-gr", "Grammatika", "Darajangizga mos dars + mashq"],
  ["words", "brain", "ic-vc", "Lug'at", "Mavzu bo'yicha so'zlar, kartochkalar"],
  ["plan", "calendar", "ic-pl", "O'qish rejasi", "Shaxsiy haftalik reja"],
  ["calc", "calc", "ic-ca", "Kalkulyator", "Overall va band hisoblash"],
];

export async function render(root, { go }) {
  root.innerHTML = `
    <section class="profile">
      <div class="avatar" id="avatar">P</div>
      <div class="who"><span class="muted small" id="hello">Salom!</span><b id="name">…</b></div>
      <button class="icon-btn" id="target-btn" aria-label="Maqsad band">${icon("target")}</button>
    </section>

    <section class="glass card hero">
      <div class="row between">
        <span class="label">Joriy daraja</span>
        <div class="seg" id="range"><button data-d="7" class="on">7K</button><button data-d="30">30K</button></div>
      </div>
      <div class="big num" id="level">–<small>band</small></div>
      <div class="row" style="margin-top:10px;flex-wrap:wrap" id="pills"></div>
      <div class="chart" id="chart"></div>
    </section>

    <section class="glass card">
      <div class="row between"><span class="label">Haftalik faollik</span><span class="small muted" id="week-sum"></span></div>
      <div class="week" id="week"></div>
      <div class="row between small"><span class="muted" id="streak"></span><span class="grad-text" style="font-weight:700" id="words-sum"></span></div>
    </section>

    <a class="cta" href="#tutor">
      <div class="orb">${icon("chat")}</div>
      <div class="grow"><b>AI Ustoz bilan suhbat</b><span>Grammatika, speaking mashqi, istalgan savol</span></div>
      ${icon("chev")}
    </a>

    <button class="glass card row" id="advice" style="width:100%;text-align:left;gap:12px">
      <div class="page-icon ic-gr" style="flex:none">${icon("trend")}</div>
      <div class="grow"><b>AI tahlil</b><div class="small muted" id="lvl-line">Natijalaringiz bo'yicha shaxsiy maslahat</div></div>${icon("chev")}
    </button>

    <div class="row between" style="padding:4px 2px 0"><h2>Mashqlar</h2></div>
    <section class="tiles">
      ${FEATURES.map(([to, ic, cls, t, s]) => `
        <a class="glass tile" href="#${to}"><div class="ic ${cls}">${icon(ic)}</div><b>${t}</b><span>${s}</span></a>`).join("")}
    </section>
    <div id="admin-link"></div>`;

  $$(".tile, .cta", root).forEach((a) => a.addEventListener("click", () => haptic("light")));
  $("#advice", root).addEventListener("click", async () => {
    haptic("light");
    openSheet(`<h2>📈 AI tahlil</h2><div class="loader" style="padding:24px 0"><div class="spinner"></div><p class="small muted">Natijalaringiz tahlil qilinmoqda…</p></div>`);
    try {
      const r = await api("/api/progress/advice", { method: "POST", body: {} });
      if ($("#sheet").open) $("#sheet-body").innerHTML = `<h2>📈 AI tahlil</h2><p class="small muted">Daraja: CEFR ${esc(r.cefr)}${r.band != null ? ` · ~${fmt(r.band)} band` : ""}</p>${md(r.advice)}`;
    } catch (e) { closeSheet(); fail(e); }
  });

  let days = 7;
  $("#range", root).addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    $$("#range button", root).forEach((x) => x.classList.toggle("on", x === b));
    days = Number(b.dataset.d);
    haptic("sel");
    paint();
  });
  $("#target-btn", root).addEventListener("click", () => targetSheet(paint));

  function paint() {
    const me = state.me;
    if (!me) return;
    const { user, summary: s, history, target } = me;
    const h = new Date().getHours();
    $("#hello", root).textContent = h < 12 ? "Xayrli tong ☀️" : h < 18 ? "Xayrli kun 👋" : "Xayrli kech 🌙";
    $("#name", root).textContent = user.username ? "@" + user.username : user.first_name || "IELTS o'quvchisi";
    const av = $("#avatar", root);
    if (user.photo_url) av.innerHTML = `<img src="${esc(user.photo_url)}" alt="">`;
    else av.textContent = (user.first_name || user.username || "P").trim()[0].toUpperCase();

    const scored = history.filter((x) => x.score != null).map((x) => ({ ...x, t: new Date(x.at) }));
    const now = Date.now();
    const inRange = scored.filter((x) => now - x.t < days * DAY);
    const prev = scored.filter((x) => now - x.t >= days * DAY && now - x.t < 2 * days * DAY);
    const avg = (a) => (a.length ? a.reduce((s, x) => s + x.score, 0) / a.length : null);
    const last5 = avg(scored.slice(-5));
    $("#level", root).innerHTML = `${last5 == null ? "–" : fmt(roundBand(last5))}<small>band</small>`;

    const cur = avg(inRange), was = avg(prev);
    const delta = cur != null && was != null ? cur - was : null;
    $("#pills", root).innerHTML = `
      <span class="pill ${delta != null && delta < 0 ? "bad" : "ok"}">${icon("trend")}${delta == null ? `${inRange.length} ta baho` : `${delta >= 0 ? "+" : ""}${delta.toFixed(1)} ${days === 7 ? "haftada" : "oyda"}`}</span>
      <button class="pill" id="tgt-pill">${icon("target")}${target ? `Maqsad ${fmt(target)}` : "Maqsad qo'ying"}</button>`;
    $("#tgt-pill", root).addEventListener("click", () => targetSheet(paint));

    lineChart($("#chart", root), [{ name: "Ball", color: "#5eead4", points: inRange.map((x) => ({ t: x.t, y: x.score })) }],
      { target, area: true, from: new Date(now - days * DAY), to: new Date(now), emptyText: `So'nggi ${days} kunda baho yo'q` });

    // haftalik faollik (har qanday natija — Reading ham)
    const active = new Set(history.map((x) => new Date(x.at).toDateString()));
    const cells = [];
    for (let i = 6; i >= 0; i--) {
      const d = new Date(now - i * DAY);
      const on = active.has(d.toDateString());
      cells.push(`<div class="day ${on ? "on" : ""} ${i === 0 ? "today" : ""}"><span>${WEEKDAYS[d.getDay()]}</span><b>${on ? "✓" : d.getDate()}</b></div>`);
    }
    $("#week", root).innerHTML = cells.join("");
    let streak = 0;
    for (let i = 0; i < 365 && active.has(new Date(now - i * DAY).toDateString()); i++) streak++;
    if (!streak && active.has(new Date(now - DAY).toDateString())) streak = -1;
    $("#week-sum", root).textContent = `${s.active_days_7}/7 kun`;
    $("#streak", root).innerHTML = streak > 0 ? `🔥 ${streak} kun ketma-ket` : streak < 0 ? "Bugun mashq qilib, seriyani davom ettiring" : "Bugun birinchi mashqni bajaring 💪";
    $("#words-sum", root).textContent = s.words.total ? `🧠 ${s.words.known}/${s.words.total} so'z` : "";
    if (me.level) $("#lvl-line", root).textContent = `Darajangiz: CEFR ${me.level.cefr} — shaxsiy maslahat oling`;
    if (me.is_admin) $("#admin-link", root).innerHTML = `<a class="glass card row" href="#admin" style="gap:12px"><div class="page-icon ic-ca" style="flex:none">${icon("chart")}</div><div class="grow"><b>Admin panel</b><div class="small muted">AI ishlatilishi va xarajat</div></div>${icon("chev")}</a>`;
  }

  try {
    await loadMe(true);
    paint();
  } catch (e) { fail(e); }
}

export function targetSheet(onChange) {
  const cur = state.me?.target;
  const opts = [];
  for (let v = 5; v <= 9; v += 0.5) opts.push(v);
  openSheet(`
    <h2>🎯 Maqsad band</h2>
    <p class="muted small">Qaysi ballga intilyapsiz? Grafikda yashil chiziq bo'lib ko'rinadi.</p>
    <div class="target-grid">${opts.map((v) => `<button data-v="${v}" class="${cur === v ? "on" : ""}">${v.toFixed(1)}</button>`).join("")}</div>
    <button class="btn ghost block" data-v="">Maqsadni olib tashlash</button>`, (el) => {
    el.addEventListener("click", async (e) => {
      const b = e.target.closest("button[data-v]");
      if (!b) return;
      try {
        const v = b.dataset.v ? Number(b.dataset.v) : null;
        const r = await api("/api/me/target", { method: "PUT", body: { target: v } });
        state.me.target = r.target;
        haptic("ok");
        closeSheet();
        onChange?.();
      } catch (err) { fail(err); }
    });
  });
}
