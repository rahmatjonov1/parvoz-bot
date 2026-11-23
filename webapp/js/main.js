// Ilovani ishga tushirish va sahifalar orasida yurish (hash router)
import { $, $$, tg, icon, haptic, closeSheet, store } from "./core.js";

// sahifa → modul. Har bir modul: export async function render(root, ctx) → ixtiyoriy tozalash funksiyasi
const PAGES = {
  home: () => import("./pages/home.js"),
  tutor: () => import("./pages/tutor.js"),
  words: () => import("./pages/words.js"),
  stats: () => import("./pages/stats.js"),
  speaking: () => import("./pages/speaking.js"),
  writing: () => import("./pages/writing.js"),
  reading: () => import("./pages/reading.js"),
  plan: () => import("./pages/plan.js"),
  calc: () => import("./pages/calc.js"),
  listening: () => import("./pages/listening.js"),
  grammar: () => import("./pages/grammar.js"),
  admin: () => import("./pages/admin.js"),
};
const TABS = ["home", "tutor", "words", "stats"];
const TAB_ICONS = { home: "home", tutor: "chat", words: "cards", stats: "chart" };

let view = $("#view");
const tabbar = $("#tabbar");
let cleanup = null;
let renderId = 0;

$$("a", tabbar).forEach((a) => (a.innerHTML = icon(TAB_ICONS[a.dataset.tab])));
tabbar.addEventListener("click", () => haptic("sel"));

function parse() {
  const [name, query = ""] = location.hash.slice(1).split("?");
  return { name: PAGES[name] ? name : "home", params: Object.fromEntries(new URLSearchParams(query)) };
}

export function go(name, params) {
  const q = params ? "?" + new URLSearchParams(params) : "";
  location.hash = name + q;
}

async function route() {
  const { name, params } = parse();
  const id = ++renderId;
  closeSheet();
  try { cleanup?.(); } catch { /* */ }
  cleanup = null;

  const isTab = TABS.includes(name);
  // ichki sahifalarda (speaking, writing…) yuqori bo'lim "Bosh sahifa" bo'lib ko'rinadi
  const tab = isTab ? name : "home";
  $$("a", tabbar).forEach((a) => a.classList.toggle("on", a.dataset.tab === tab));

  // Telegram "orqaga" tugmasi: ichki sahifalarda ko'rinadi
  if (tg?.BackButton) isTab ? tg.BackButton.hide() : tg.BackButton.show();

  // yangi bo'sh konteyner: oldingi sahifaning hodisa tinglovchilari qolib ketmaydi
  const fresh = view.cloneNode(false);
  view.replaceWith(fresh);
  view = fresh;
  window.scrollTo(0, 0);
  if (isTab) store.set("tab", name);

  try {
    const mod = await PAGES[name]();
    if (id !== renderId) return;                     // foydalanuvchi allaqachon boshqa sahifaga o'tdi
    cleanup = (await mod.render(view, { params, go, isCurrent: () => id === renderId })) || null;
  } catch (e) {
    console.error(e);
    view.innerHTML = `<div class="glass card empty"><div class="em">⚠️</div><b>Sahifani ochib bo'lmadi</b><span class="small">${e.message || ""}</span></div>`;
  }
}

// ------------------------------------------------------------ Telegram sozlamalari
if (tg) {
  tg.ready();
  tg.expand();
  try {
    tg.setHeaderColor("#070b10");
    tg.setBackgroundColor("#070b10");
    tg.setBottomBarColor?.("#070b10");
    tg.disableVerticalSwipes?.();
  } catch { /* eski versiya */ }
  tg.BackButton?.onClick(() => {
    if ($("#sheet").open) return closeSheet();
    history.length > 1 ? history.back() : go("home");
  });
}

// oyna fonini bosganda yopish
$("#sheet").addEventListener("click", (e) => { if (e.target.id === "sheet") closeSheet(); });

window.addEventListener("auth-error", () => {
  tabbar.hidden = true;
  view.innerHTML = `<div class="glass card empty" style="margin-top:30vh"><div class="em">🔒</div><h2>Telegram orqali oching</h2>
    <p class="small">Bu ilova faqat Parvoz IELTS boti ichida ishlaydi.</p></div>`;
}, { once: true });

window.addEventListener("hashchange", route);

// boshlang'ich sahifa: ?tab=… (botdagi tugmalar), Telegram start_param yoki oxirgi ochilgan tab
const startTab = new URLSearchParams(location.search).get("tab") || tg?.initDataUnsafe?.start_param;
if (!location.hash && startTab && PAGES[startTab]) history.replaceState(null, "", "#" + startTab);
else if (!location.hash) history.replaceState(null, "", "#" + (store.get("tab") || "home"));
route().finally(hideSplash);

// Kirish ekrani: kamida ~1 soniya ko'rinadi (lip etib yo'qolmasin), keyin silliq yo'qoladi
function hideSplash() {
  const splash = document.getElementById("splash");
  if (!splash) return;
  const wait = Math.max(0, 1000 - performance.now());
  setTimeout(() => {
    splash.classList.add("out");
    setTimeout(() => splash.remove(), 500);
  }, wait);
}
