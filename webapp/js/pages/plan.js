// O'qish rejasi: qisqa forma → AI shaxsiy reja (oxirgi reja saqlanadi)
import { $, $$, esc, icon, haptic, api, fail, md, store, state, pageHead, withLoader } from "../core.js";

const BANDS = ["4.0", "4.5", "5.0", "5.5", "6.0", "6.5", "7.0", "7.5", "8.0", "8.5", "9.0"];
const SKILLS = [["listening", "Listening"], ["reading", "Reading"], ["writing", "Writing"], ["speaking", "Speaking"]];

export async function render(root) {
  const saved = store.get("plan");
  saved ? showPlan(saved) : form();

  function form() {
    const f = store.get("plan-form", {});
    const tgt = f.target || (state.me?.target ? state.me.target.toFixed(1) : "7.0");
    root.innerHTML = pageHead("O'qish rejasi", "AI siz uchun shaxsiy reja tuzadi", "calendar", "ic-pl") + `
      <form class="glass card col" id="f" style="gap:14px">
        <div class="form-grid">
          <label class="field"><span>Hozirgi ball</span><select class="input" name="current">${BANDS.map((b) => `<option ${b === (f.current || "5.5") ? "selected" : ""}>${b}</option>`).join("")}</select></label>
          <label class="field"><span>Maqsad</span><select class="input" name="target">${BANDS.map((b) => `<option ${b === tgt ? "selected" : ""}>${b}</option>`).join("")}</select></label>
        </div>
        <div class="form-grid">
          <label class="field"><span>Imtihon sanasi</span><input class="input" type="date" name="date" value="${esc(f.date || "")}"></label>
          <label class="field"><span>Kuniga</span><select class="input" name="hours">${["1 soat", "2 soat", "3 soat", "4+ soat"].map((h) => `<option ${h === (f.hours || "2 soat") ? "selected" : ""}>${h}</option>`).join("")}</select></label>
        </div>
        <div class="field"><span>Eng zaif bo'lim</span>
          <div class="chips" id="weak">${SKILLS.map(([v, t]) => `<button type="button" class="chip ${v === (f.weak || "writing") ? "on" : ""}" data-v="${v}">${t}</button>`).join("")}</div></div>
        <button class="btn primary block">${icon("sparkle")}Reja tuzish</button>
      </form>`;
    let weak = f.weak || "writing";
    $("#weak", root).addEventListener("click", (e) => {
      const b = e.target.closest("[data-v]");
      if (!b) return;
      weak = b.dataset.v; haptic("sel");
      $$("#weak .chip", root).forEach((c) => c.classList.toggle("on", c === b));
    });
    $("#f", root).addEventListener("submit", async (e) => {
      e.preventDefault();
      const body = { ...Object.fromEntries(new FormData(e.target)), weak };
      store.set("plan-form", body);
      try {
        const r = await withLoader(root, "Reja tuzilmoqda… (20–30 soniya)", () => api("/api/plan", { method: "POST", body }));
        const plan = { text: r.plan, at: Date.now(), meta: body };
        store.set("plan", plan);
        haptic("ok");
        showPlan(plan);
      } catch (err) { fail(err); form(); }
    });
  }

  function showPlan(p) {
    const m = p.meta || {};
    root.innerHTML = pageHead("Mening rejam", `${m.current || "?"} → ${m.target || "?"} · ${m.hours || ""}${m.date ? " · " + m.date : ""}`, "calendar", "ic-pl") + `
      <section class="glass card">${md(p.text)}</section>
      <div class="btns"><button class="btn ghost" id="edit">${icon("pen")}O'zgartirish</button><button class="btn primary" id="regen">${icon("refresh")}Yangilash</button></div>
      <p class="xs muted" style="text-align:center">Tuzilgan: ${new Date(p.at).toLocaleDateString("uz-UZ")}</p>`;
    $("#edit", root).addEventListener("click", () => { store.del("plan"); form(); });
    $("#regen", root).addEventListener("click", () => { store.del("plan"); form(); setTimeout(() => $("#f", root)?.requestSubmit(), 0); });
  }
}
