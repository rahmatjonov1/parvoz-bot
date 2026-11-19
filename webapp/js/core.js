// Umumiy yordamchilar: Telegram, API, UI elementlari, ikonkalar
export const tg = window.Telegram?.WebApp;
export const inTelegram = Boolean(tg?.initData);

export const $ = (s, el = document) => el.querySelector(s);
export const $$ = (s, el = document) => [...el.querySelectorAll(s)];
export const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
export const fmt = (n) => (n == null ? "–" : Number(n).toFixed(1));
export const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
export const roundBand = (x) => Math.round(x * 2) / 2;   // IELTS: .25 → .5, .75 → keyingi butun

// ------------------------------------------------------------ haptic
export function haptic(kind = "light") {
  try {
    const h = tg?.HapticFeedback;
    if (!h) return;
    if (kind === "ok") h.notificationOccurred("success");
    else if (kind === "err") h.notificationOccurred("error");
    else if (kind === "sel") h.selectionChanged();
    else h.impactOccurred(kind);
  } catch { /* eski Telegram versiyasi */ }
}

// ------------------------------------------------------------ API
export class ApiError extends Error {
  constructor(message, status) { super(message); this.status = status; }
}

export async function api(path, { method = "GET", body, raw, type } = {}) {
  const headers = {};
  if (tg?.initData) headers.Authorization = "tma " + tg.initData;
  let payload;
  if (raw) { payload = raw; headers["Content-Type"] = type; }
  else if (typeof FormData !== "undefined" && body instanceof FormData) payload = body;   // multipart: brauzer o'zi sarlavha qo'yadi
  else if (body !== undefined) { payload = JSON.stringify(body); headers["Content-Type"] = "application/json"; }
  let res;
  try {
    res = await fetch(path, { method, headers, body: payload });
  } catch {
    throw new ApiError("Internet aloqasini tekshiring", 0);
  }
  if ((res.headers.get("Content-Type") || "").startsWith("audio/")) {
    if (!res.ok) throw new ApiError("Ovoz olinmadi", res.status);
    return res.blob();
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    if (res.status === 401) window.dispatchEvent(new CustomEvent("auth-error"));
    throw new ApiError(data.error || `Xatolik (${res.status})`, res.status);
  }
  return data;
}

// ------------------------------------------------------------ toast / dialog
let toastT;
export function toast(msg, { err = false, ms = 2400 } = {}) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast" + (err ? " err" : "");
  t.hidden = false;
  clearTimeout(toastT);
  toastT = setTimeout(() => (t.hidden = true), ms);
}

export function fail(e) {
  console.error(e);
  if (e?.status === 401) return;
  haptic("err");
  toast(e?.message || "Xatolik yuz berdi", { err: true });
}

export function confirmBox(text) {
  return new Promise((resolve) => {
    if (inTelegram && tg.showConfirm) tg.showConfirm(text, resolve);
    else resolve(window.confirm(text));
  });
}

const sheet = () => $("#sheet");
export function openSheet(html, bind) {
  $("#sheet-body").innerHTML = html;
  sheet().showModal();
  bind?.($("#sheet-body"));
}
export function closeSheet() { if (sheet().open) sheet().close(); }

// ------------------------------------------------------------ markdown (xavfsiz)
export function md(text) {
  const inline = (s) => esc(s)
    .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[^*])\*(?!\s)(.+?)\*(?!\*)/g, "$1<em>$2</em>")
    .replace(/`(.+?)`/g, "<code>$1</code>");
  const out = [];
  let list = null;
  const closeList = () => { if (list) { out.push(`<ul>${list.join("")}</ul>`); list = null; } };
  for (const line of String(text || "").split(/\r?\n/)) {
    const t = line.trim();
    if (!t) { closeList(); continue; }
    const h = t.match(/^#{1,4}\s+(.*)$/);
    const li = t.match(/^(?:[-*•]|\d+[.)])\s+(.*)$/);
    if (h) { closeList(); out.push(`<h3>${inline(h[1])}</h3>`); }
    else if (li) { (list ||= []).push(`<li>${inline(li[1])}</li>`); }
    else { closeList(); out.push(`<p>${inline(t)}</p>`); }
  }
  closeList();
  return `<div class="md">${out.join("")}</div>`;
}

// ------------------------------------------------------------ AI kutish ekrani
const TIPS = [
  "💡 Speaking'da javobni 2–3 gap bilan kengaytiring: sabab + misol.",
  "💡 Writing Task 2: kirish, 2 ta asosiy paragraf va xulosa — 250+ so'z.",
  "💡 Reading'da avval savollarni o'qing, keyin matndan kalit so'zlarni qidiring.",
  "💡 Yangi so'zni 3 marta turli gapda ishlatsangiz, yaxshi eslab qolasiz.",
  "💡 “NOT GIVEN” — matnda bu haqda umuman ma'lumot yo'q degani.",
  "💡 Linking words: however, moreover, as a result — Coherence balini oshiradi.",
  "💡 Har kuni 15 daqiqa ovoz chiqarib o'qish talaffuzni yaxshilaydi.",
];
export function loader(el, title = "AI tayyorlamoqda…") {
  el.innerHTML = `<div class="glass loader"><div class="spinner"></div><h3>${esc(title)}</h3><p class="tipline"></p></div>`;
  const line = $(".tipline", el);
  let i = Math.floor(Math.random() * TIPS.length);
  const next = () => { line.style.opacity = 0; setTimeout(() => { line.textContent = TIPS[i++ % TIPS.length]; line.style.opacity = 1; }, 250); };
  next();
  const t = setInterval(next, 4500);
  return () => clearInterval(t);
}

// AI so'rovini kutish ekrani bilan bajarish
export async function withLoader(el, title, fn) {
  const stop = loader(el, title);
  try { return await fn(); } finally { stop(); }
}

// ------------------------------------------------------------ ovoz (TTS)
let audioEl;
export async function speak(text, { server = false } = {}) {
  if (!text) return;
  if (!server && "speechSynthesis" in window && speechSynthesis.getVoices().some((v) => v.lang.startsWith("en"))) {
    speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(text);
    u.lang = "en-GB"; u.rate = 0.92;
    speechSynthesis.speak(u);
    return;
  }
  try {
    const blob = await api("/api/tts", { method: "POST", body: { text: text.slice(0, 1500) } });
    audioEl?.pause();
    audioEl = new Audio(URL.createObjectURL(blob));
    await audioEl.play();
  } catch (e) { fail(e); }
}

// ------------------------------------------------------------ localStorage (xavfsiz)
export const store = {
  get(k, d = null) { try { const v = localStorage.getItem("pv:" + k); return v == null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem("pv:" + k, JSON.stringify(v)); } catch { /* yashirin rejim */ } },
  del(k) { try { localStorage.removeItem("pv:" + k); } catch { /* */ } },
};

// ------------------------------------------------------------ umumiy holat
export const state = { me: null, words: null };
export async function loadMe(force = false) {
  if (!state.me || force) state.me = await api("/api/me");
  return state.me;
}
export async function loadWords(force = false) {
  if (!state.words || force) state.words = (await api("/api/words")).words;
  return state.words;
}

// ------------------------------------------------------------ ikonkalar (chiziqli SVG)
const P = {
  home: '<path d="M3 10.5 12 3l9 7.5"/><path d="M5 9.5V20a1 1 0 0 0 1 1h4v-6h4v6h4a1 1 0 0 0 1-1V9.5"/>',
  chat: '<path d="M21 12a8 8 0 0 1-11.6 7.1L4 20.5l1.4-4.6A8 8 0 1 1 21 12Z"/><path d="M8.5 11h.01M12 11h.01M15.5 11h.01"/>',
  cards: '<rect x="3" y="6" width="13" height="15" rx="2.5"/><path d="M8 3h10.5A2.5 2.5 0 0 1 21 5.5V17"/>',
  chart: '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>',
  mic: '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/>',
  pen: '<path d="M4 20h4L19 9a2.8 2.8 0 0 0-4-4L4 16v4Z"/><path d="m13.5 6.5 4 4"/>',
  book: '<path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H20v15H6.5A2.5 2.5 0 0 0 4 20.5v-15Z"/><path d="M4 20.5A2.5 2.5 0 0 1 6.5 18H20v3H6.5"/>',
  brain: '<path d="M12 5a3 3 0 0 0-5.6-1.5A3 3 0 0 0 4 8a3 3 0 0 0 0 6 3 3 0 0 0 3 4 3 3 0 0 0 5 1V5Z"/><path d="M12 5a3 3 0 0 1 5.6-1.5A3 3 0 0 1 20 8a3 3 0 0 1 0 6 3 3 0 0 1-3 4 3 3 0 0 1-5 1"/>',
  calendar: '<rect x="3" y="5" width="18" height="16" rx="3"/><path d="M3 10h18M8 3v4M16 3v4"/>',
  calc: '<rect x="5" y="3" width="14" height="18" rx="3"/><path d="M9 7h6M9 12h.01M12 12h.01M15 12h.01M9 16h.01M12 16h.01M15 16h.01"/>',
  target: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1.5"/>',
  bell: '<path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.9 1.9 0 0 0 3.4 0"/>',
  send: '<path d="m22 2-7 20-4-9-9-4 20-7Z"/><path d="M22 2 11 13"/>',
  stop: '<rect x="6" y="6" width="12" height="12" rx="2.5"/>',
  play: '<path d="M7 4v16l13-8L7 4Z"/>',
  volume: '<path d="M11 5 6 9H3v6h3l5 4V5Z"/><path d="M15.5 8.5a5 5 0 0 1 0 7M18.5 5.5a9 9 0 0 1 0 13"/>',
  refresh: '<path d="M21 12a9 9 0 1 1-2.6-6.4"/><path d="M21 3v6h-6"/>',
  check: '<path d="m5 12.5 4.5 4.5L19 7"/>',
  x: '<path d="M6 6l12 12M18 6 6 18"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  trash: '<path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/>',
  chev: '<path d="m9 6 6 6-6 6"/>',
  sparkle: '<path d="M11 3c.6 4.7 2.3 6.4 7 7-4.7.6-6.4 2.3-7 7-.6-4.7-2.3-6.4-7-7 4.7-.6 6.4-2.3 7-7Z"/><path d="M19 15.5c.2 1.5.8 2.1 2.3 2.3-1.5.2-2.1.8-2.3 2.3-.2-1.5-.8-2.1-2.3-2.3 1.5-.2 2.1-.8 2.3-2.3Z"/>',
  trend: '<path d="m3 17 6-6 4 4 8-8"/><path d="M14 7h7v7"/>',
  flame: '<path d="M12 22a7 7 0 0 0 7-7c0-4-3-6-4-9-1.5 2-2 3-3 3-1-1.5-1-3-1-5-3 2-6 6-6 11a7 7 0 0 0 7 7Z"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
  star: '<path d="m12 3 2.8 5.8 6.2.9-4.5 4.4 1 6.2L12 17.3 6.5 20.3l1-6.2L3 9.7l6.2-.9L12 3Z"/>',
  keyboard: '<rect x="2" y="6" width="20" height="13" rx="3"/><path d="M6 10h.01M10 10h.01M14 10h.01M18 10h.01M7 15h10"/>',
};
export const icon = (name, cls = "") => `<svg class="i ${cls}" viewBox="0 0 24 24" aria-hidden="true">${P[name] || ""}</svg>`;

// baho halqasi (0–9)
export function scoreRing(score, label = "Umumiy band") {
  return `<div class="score-ring" data-score="${score}">
    <svg viewBox="0 0 120 120"><defs><linearGradient id="ringGrad" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#5eead4"/><stop offset="1" stop-color="#38bdf8"/></linearGradient></defs>
      <circle class="bg" cx="60" cy="60" r="52" pathLength="100"/><circle class="fg" cx="60" cy="60" r="52" pathLength="100"/></svg>
    <div class="c"><b class="num">${fmt(score)}</b><span>${esc(label)}</span></div></div>`;
}
export function animateRings(root) {
  requestAnimationFrame(() => requestAnimationFrame(() => {
    $$(".score-ring", root).forEach((r) => { $(".fg", r).style.strokeDasharray = `${(Number(r.dataset.score) / 9) * 100} 100`; });
  }));
}

export function criteriaHtml(criteria) {
  return `<div class="crit">${criteria.map(([n, v]) => `
    <div><div class="row"><span>${esc(n)}</span><b class="num">${fmt(v)}</b></div>
    <div class="bar"><i style="width:${v == null ? 0 : (v / 9) * 100}%"></i></div></div>`).join("")}</div>`;
}

export function mistakesHtml(list) {
  if (!list?.length) return "";
  return `<div class="glass card col"><h3>🔍 Xatolar ustida ishlash</h3>${list.map((m) => `
    <div class="mistake"><span class="w">${esc(m.wrong)}</span><span class="r">✓ ${esc(m.right)}</span>${m.why_uz ? `<span class="y">${esc(m.why_uz)}</span>` : ""}</div>`).join("")}</div>`;
}

export function pageHead(title, sub, ic, icCls) {
  return `<header class="page-head"><div class="page-icon ${icCls}">${icon(ic)}</div>
    <div class="grow"><h1>${esc(title)}</h1>${sub ? `<p>${esc(sub)}</p>` : ""}</div></header>`;
}
