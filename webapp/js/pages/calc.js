// Kalkulyatorlar: Overall band va to'g'ri javoblar → band
import { $, $$, haptic, pageHead, roundBand, store } from "../core.js";

const TABLES = {
  L:  [[39, 9], [37, 8.5], [35, 8], [32, 7.5], [30, 7], [26, 6.5], [23, 6], [18, 5.5], [16, 5], [13, 4.5], [10, 4], [8, 3.5], [6, 3], [4, 2.5], [0, 0]],
  RA: [[39, 9], [37, 8.5], [35, 8], [33, 7.5], [30, 7], [27, 6.5], [23, 6], [19, 5.5], [15, 5], [13, 4.5], [10, 4], [8, 3.5], [6, 3], [4, 2.5], [0, 0]],
  RG: [[40, 9], [39, 8.5], [37, 8], [36, 7.5], [34, 7], [32, 6.5], [30, 6], [27, 5.5], [23, 5], [19, 4.5], [15, 4], [12, 3.5], [9, 3], [6, 2.5], [0, 0]],
};
const PARTS = [["L", "Listening"], ["R", "Reading"], ["W", "Writing"], ["S", "Speaking"]];

export async function render(root) {
  const v = store.get("calc", { L: 6.5, R: 6.5, W: 6, S: 6 });
  let table = "L";

  root.innerHTML = pageHead("Kalkulyator", "Overall va band hisoblash", "calc", "ic-ca") + `
    <section class="glass card col" style="gap:14px">
      <div class="row between"><h2>Overall band</h2><span class="xs muted">O'rtacha <b class="num" id="avg">–</b></span></div>
      <div class="steppers">${PARTS.map(([k, n]) => `
        <div class="stepper" data-k="${k}"><span class="n">${n}</span>
          <div class="ctl"><button data-d="-0.5" aria-label="kamaytirish">−</button><output class="num">${v[k].toFixed(1)}</output><button data-d="0.5" aria-label="oshirish">+</button></div></div>`).join("")}</div>
      <div class="row between" style="align-items:flex-end">
        <span class="small muted">IELTS yaxlitlash qoidasi:<br>.25 → .5, .75 → keyingi butun</span>
        <span class="result-big grad-text num" id="res">–</span>
      </div>
    </section>

    <section class="glass card col" style="gap:14px">
      <h2>To'g'ri javoblar → band</h2>
      <div class="seg full" id="tbl"><button class="on" data-t="L">Listening</button><button data-t="RA">Reading A</button><button data-t="RG">Reading G</button></div>
      <input type="range" id="raw" min="0" max="40" value="30" aria-label="To'g'ri javoblar soni">
      <div class="row between" style="align-items:flex-end">
        <span><b class="num" id="raw-v" style="font-size:22px">30</b><span class="muted">/40 to'g'ri</span></span>
        <span class="result-big grad-text num" id="band">–</span>
      </div>
      <p class="xs muted">Jadval taxminiy, rasmiy IELTS jadvali emas.</p>
    </section>`;

  const paintOverall = () => {
    const avg = (v.L + v.R + v.W + v.S) / 4;
    $("#avg", root).textContent = avg.toFixed(2);
    $("#res", root).textContent = roundBand(avg).toFixed(1);
    store.set("calc", v);
  };
  $(".steppers", root).addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    const box = b.closest(".stepper"), k = box.dataset.k;
    v[k] = Math.min(9, Math.max(0, v[k] + Number(b.dataset.d)));
    $("output", box).textContent = v[k].toFixed(1);
    haptic("sel");
    paintOverall();
  });

  const paintRaw = () => {
    const raw = Number($("#raw", root).value);
    $("#raw-v", root).textContent = raw;
    $("#band", root).textContent = TABLES[table].find(([mn]) => raw >= mn)[1].toFixed(1);
  };
  let last = -1;
  $("#raw", root).addEventListener("input", () => { paintRaw(); const b = $("#band", root).textContent; if (b !== last) { last = b; haptic("sel"); } });
  $("#tbl", root).addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    $$("#tbl button", root).forEach((x) => x.classList.toggle("on", x === b));
    table = b.dataset.t; haptic("sel"); paintRaw();
  });

  paintOverall();
  paintRaw();
}
