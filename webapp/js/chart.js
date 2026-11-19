// Kutubxonasiz SVG chiziqli grafik: vaqt o'qi, gradient maydon, maqsad chizig'i, bosilganda tooltip
import { esc, fmt } from "./core.js";

const MONTHS = ["yan", "fev", "mar", "apr", "may", "iyun", "iyul", "avg", "sen", "okt", "noy", "dek"];
export const dayLabel = (d) => `${d.getDate()}-${MONTHS[d.getMonth()]}`;

/**
 * series: [{ name, color, points: [{ t: Date, y: number, label?: string }] }]
 * opts: { target, from: Date, to: Date, area: bool, height }
 */
export function lineChart(el, series, opts = {}) {
  const W = 340, H = opts.height || 150, L = 24, R = 10, T = 14, B = 22;
  const all = series.flatMap((s) => s.points);
  if (!all.length) {
    el.innerHTML = `<svg viewBox="0 0 ${W} ${H}"><text class="empty" x="${W / 2}" y="${H / 2}" text-anchor="middle">${esc(opts.emptyText || "Hali ball yo'q — birinchi mashqni bajaring")}</text></svg>`;
    return;
  }
  const to = (opts.to || new Date()).getTime();
  const from = (opts.from || new Date(Math.min(...all.map((p) => +p.t)))).getTime();
  const span = Math.max(to - from, 3600e3);
  const vals = all.map((p) => p.y).concat(opts.target ? [opts.target] : []);
  const lo = Math.max(0, Math.floor(Math.min(...vals) - 0.5));
  const hi = Math.min(9, Math.ceil(Math.max(...vals) + 0.5));
  const x = (t) => L + ((+t - from) / span) * (W - L - R);
  const y = (v) => T + (1 - (v - lo) / (hi - lo || 1)) * (H - T - B);

  let svg = `<defs>${series.map((s, i) => `<linearGradient id="ar${i}" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0" stop-color="${s.color}" stop-opacity=".32"/><stop offset="1" stop-color="${s.color}" stop-opacity="0"/></linearGradient>`).join("")}</defs>`;
  const step = hi - lo > 4 ? 2 : 1;
  for (let v = lo; v <= hi; v += step) svg += `<line class="gl" x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}"/><text class="ax" x="${L - 7}" y="${y(v) + 3}" text-anchor="end">${v}</text>`;
  if (opts.target) svg += `<line class="tg" x1="${L}" x2="${W - R}" y1="${y(opts.target)}" y2="${y(opts.target)}"/>`;

  const dots = [];
  series.forEach((s, i) => {
    const pts = [...s.points].sort((a, b) => a.t - b.t);
    if (!pts.length) return;
    const line = pts.map((p) => `${x(p.t).toFixed(1)},${y(p.y).toFixed(1)}`);
    if (opts.area && pts.length > 1) {
      svg += `<path d="M${line[0]} L${line.join(" L")} L${x(pts.at(-1).t).toFixed(1)},${H - B} L${x(pts[0].t).toFixed(1)},${H - B} Z" fill="url(#ar${i})"/>`;
    }
    if (pts.length > 1) svg += `<polyline class="ln" stroke="${s.color}" points="${line.join(" ")}" style="filter:drop-shadow(0 0 6px ${s.color}66)"/>`;
    pts.forEach((p) => {
      svg += `<circle class="pt" fill="${s.color}" r="4.5" cx="${x(p.t)}" cy="${y(p.y)}"/>`;
      dots.push({ ...p, cx: x(p.t), cy: y(p.y), color: s.color, name: s.name });
    });
  });

  // pastki o'q: boshi, o'rtasi, oxiri
  const mid = new Date((from + to) / 2);
  svg += `<text class="ax" x="${L}" y="${H - 4}">${dayLabel(new Date(from))}</text>`;
  svg += `<text class="ax" x="${(L + W - R) / 2}" y="${H - 4}" text-anchor="middle">${dayLabel(mid)}</text>`;
  svg += `<text class="ax" x="${W - R}" y="${H - 4}" text-anchor="end">Bugun</text>`;

  el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Ballar grafigi">${svg}</svg><div class="tip" hidden></div>`;

  const tip = el.querySelector(".tip");
  const svgEl = el.querySelector("svg");
  const show = (d) => {
    const r = svgEl.getBoundingClientRect();
    const k = r.width / W;
    tip.hidden = false;
    tip.style.left = Math.min(Math.max(d.cx * k, 60), r.width - 60) + "px";
    tip.style.top = d.cy * (r.height / H) + "px";
    tip.innerHTML = `${esc(d.name)} · ${dayLabel(d.t)}<b style="color:${d.color}">${fmt(d.y)}</b>`;
  };
  const pick = (ev) => {
    const r = svgEl.getBoundingClientRect();
    const px = ((ev.touches?.[0]?.clientX ?? ev.clientX) - r.left) / (r.width / W);
    let best = dots[0];
    for (const d of dots) if (Math.abs(d.cx - px) < Math.abs(best.cx - px)) best = d;
    show(best);
  };
  svgEl.addEventListener("pointerdown", pick);
  svgEl.addEventListener("pointermove", (e) => e.buttons && pick(e));
  // standart: eng oxirgi nuqta
  show(dots.reduce((a, b) => (b.t > a.t ? b : a)));
}
