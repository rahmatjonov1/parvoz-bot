// Admin: AI ishlatilishi, xarajat va limitlar (faqat ADMIN_IDS dagi foydalanuvchilar)
import { $, esc, icon, api, fail, pageHead, withLoader } from "../core.js";

const usd = (x) => "$" + Number(x || 0).toFixed(x >= 1 ? 2 : 4);
const k = (n) => (n >= 1e6 ? (n / 1e6).toFixed(1) + "M" : n >= 1e3 ? (n / 1e3).toFixed(1) + "K" : String(n || 0));

export async function render(root) {
  let d;
  try {
    d = await withLoader(root, "Statistika yuklanmoqda…", () => api("/api/admin/usage"));
  } catch (e) {
    fail(e);
    root.innerHTML = pageHead("Admin", "Ruxsat yo'q", "chart", "ic-ca") + `<div class="glass card empty"><div class="em">🔒</div><b>${esc(e.message)}</b></div>`;
    return;
  }
  const s = d.settings;
  const models = (obj) => Object.entries(obj || {});
  const table = (rows, head) => rows.length ? `<div class="tbl"><table><thead><tr>${head.map((h) => `<th>${h}</th>`).join("")}</tr></thead><tbody>${rows.join("")}</tbody></table></div>`
    : `<p class="small muted">Ma'lumot yo'q</p>`;
  const todayReq = models(d.today_models).reduce((a, [, m]) => a + m.req, 0);
  const todayErr = models(d.today_models).reduce((a, [, m]) => a + m.err, 0);

  root.innerHTML = `
    ${pageHead("Admin panel", "AI ishlatilishi va xarajat", "chart", "ic-ca")}
    <section class="glass card col">
      <div class="row between"><span class="label">Tarif</span>
        <span class="pill ${s.billing_enabled ? "bad" : "ok"}">${s.billing_enabled ? "💳 Pullik (billing yoqilgan)" : "🆓 Free tier — to'lov yo'q"}</span></div>
      <div class="kpis">
        <div><b class="num">${todayReq}</b><span>bugun so'rov</span></div>
        <div><b class="num">${todayErr}</b><span>bugun xato</span></div>
        <div><b class="num">${usd(d.month_cost)}</b><span>${s.billing_enabled ? "oy xarajati" : "oy (pullik bo'lsa)"}</span></div>
      </div>
      ${s.billing_enabled ? `<p class="xs muted">Oylik chegara: ${usd(s.monthly_budget_usd)} — yetganda AI so'rovlari avtomatik to'xtaydi.</p>`
        : `<p class="xs muted">Billing o'chiq: Google'ning bepul limiti tugasa so'rov rad etiladi, pul yechilmaydi. "$" ustunlari — pullik tarifda qancha bo'lishini taxminiy ko'rsatadi.</p>`}
    </section>

    <section class="glass card col"><h3>🤖 Modellar (bu oy)</h3>
      ${table(models(d.month_models).map(([n, m]) => `<tr><td>${esc(n)}</td><td>${m.req}</td><td>${m.err}</td><td>${k(m.in)}/${k(m.out)}</td><td>${m.audio_sec ? Math.round(m.audio_sec / 60) + " daq" : "–"}</td><td>${usd(m.cost)}</td></tr>`),
        ["Model", "So'rov", "Xato", "Token in/out", "Audio", "$"])}
    </section>

    <section class="glass card col"><h3>📅 Kunlik</h3>
      ${table(d.per_day.slice().reverse().map((x) => `<tr><td>${x.day.slice(5)}</td><td>${x.req}</td><td>${x.err}</td><td>${x.live_min}</td><td>${usd(x.cost)}</td></tr>`),
        ["Kun", "So'rov", "Xato", "Live daq", "$"])}
    </section>

    <section class="glass card col"><h3>👤 Foydalanuvchilar (bugun)</h3>
      ${table(d.today_users.map((u) => `<tr><td>${u.uid || "tizim"}</td><td>${u.req}</td><td>${u.text}/${s.text_daily_per_user}</td><td>${Math.round(u.live_sec / 60)}/${s.live_daily_min_per_user}</td><td>${u.listening_new}/${s.listening_new_daily_per_user}</td><td>${usd(u.cost)}</td></tr>`),
        ["ID", "Jami", "Matn", "Live daq", "Yangi audio", "$"])}
    </section>

    <section class="glass card col"><h3>⚠️ Bugungi xatolar</h3>
      ${d.errors.length ? d.errors.slice().reverse().map((e) => `<div class="explain"><b>${esc(e.t)} · ${esc(e.model)} · ${esc(e.task)}</b><br>${esc(e.error)}</div>`).join("") : `<p class="small muted">Xato yo'q 🎉</p>`}
    </section>

    <section class="glass card col small"><h3>⚙️ Sozlamalar (.env)</h3>
      <p class="muted">Matn: <b>${esc(s.models.teacher)}</b> (zaxira ${esc(s.models.fallback)}) · Live: <b>${esc(s.models.live)}</b> · TTS: <b>${esc(s.models.tts)}</b></p>
      <p class="muted">Limitlar: kuniga ${s.text_daily_per_user} matn so'rov, ${s.live_daily_min_per_user} daq jonli suhbat (sessiya ${s.live_session_max_min} daq), ${s.listening_new_daily_per_user} ta yangi audio.</p>
      <button class="btn ghost block" id="reload">${icon("refresh")}Yangilash</button>
    </section>`;
  $("#reload", root).addEventListener("click", () => render(root));
}
