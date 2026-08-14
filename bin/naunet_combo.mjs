// The evaluator: naunet's autopilot, measured on rebis-money's terms.
//
// This is the whole hookup. rebis-money no longer scores a toy `signal()` — it
// scores a naunet combo config, using naunet's OWN engine and sizing code, and
// improves that config round after round.
//
// ── why it imports rather than ports ──────────────────────────────────────
//
// naunet's claim is "the same pure signal/sizing/compiler code runs in the live
// panel, the backtest, and the Rust backend — so the measured edge is the edge
// that trades." A Python re-implementation of the signal would break exactly
// that, and would be a fourth copy to keep in sync. So the signal, the plan and
// the sizing are IMPORTED from ~/code/naunet, read-only. Nothing here writes to
// that repository, and it is never a dependency of naunet on this one.
//
// The one thing reimplemented is the portfolio walk, because
// `scripts/combo-backtest.mjs` defines `simulate()` inline and exports nothing.
// It is a faithful copy, and `--fidelity` exists to prove it: it reproduces
// naunet's own published table. If that check fails the port is wrong, and
// nothing measured here means anything.
//
// ── why it does not reuse naunet's 24 symbols to SCORE ────────────────────
//
// naunet's universe (12 held-out + 12 fresh) is already spent: it is what tuned
// the presets this system starts from. A search that optimises against it is
// selecting on data that has already been selected on, which is the one failure
// this whole repository is arranged to prevent — `money/cycle` states it as
// "no round is ever measured on a window an earlier round selected against."
//
// So the roles are split, and the split is the point:
//   • naunet's 24 (--group heldout|fresh|all) SEED the bar. Reproducing the
//     published number is how we know the evaluator is honest.
//   • rebis-money's own universe (UNSELECTED below) SCORES every candidate.
//     Those symbols are Binance perps that appear in neither of naunet's lists,
//     so nothing has ever been tuned on them.
// `money/cycle`'s c-renew extends the second list over time, which is what that
// macro is for: time keeps producing data nobody has selected against.
//
// ── usage ────────────────────────────────────────────────────────────────
//
//   node bin/naunet_combo.mjs --config state/strategy.json --emit state/score/x
//   node bin/naunet_combo.mjs --config state/candidate.json --group unselected \
//        --fold 2 --folds 5 --emit state/score/test
//   node bin/naunet_combo.mjs --fidelity        # prove the port against naunet
//
// Emits JSON to stdout and, with --emit DIR, writes DIR/result.json. The key
// `annualized_return` is the one `money/cycle` reads.

import { register } from "node:module";
import { pathToFileURL } from "node:url";
import { mkdirSync, existsSync, readFileSync, writeFileSync } from "node:fs";
import { resolve, dirname } from "node:path";

const NAUNET = process.env.NAUNET_ROOT ?? `${process.env.HOME}/code/naunet`;
if (!existsSync(`${NAUNET}/src/trade/bot/backtest.ts`)) {
  console.error(`naunet not found at ${NAUNET} — set NAUNET_ROOT`);
  process.exit(2);
}
register(pathToFileURL(`${NAUNET}/test/loader.mjs`).href);

const { botBacktest, DEFAULT_BT } = await import(`${NAUNET}/src/trade/bot/backtest.ts`);
const { DEFAULT_BOT_CONFIG } = await import(`${NAUNET}/src/trade/bot/plan.ts`);

// naunet's own out-of-sample sets. Here to SEED and to verify, never to score.
const NAUNET_HELDOUT = ["ADAUSDT", "LTCUSDT", "TRXUSDT", "DOTUSDT", "ATOMUSDT", "UNIUSDT", "ETCUSDT", "XLMUSDT", "AAVEUSDT", "ALGOUSDT", "SANDUSDT", "XTZUSDT"];
const NAUNET_FRESH = ["FILUSDT", "INJUSDT", "SUIUSDT", "APTUSDT", "OPUSDT", "NEARUSDT", "RUNEUSDT", "GMTUSDT", "FETUSDT", "SEIUSDT", "TIAUSDT", "WLDUSDT"];

// rebis-money's own universe. Liquid Binance perps in NEITHER naunet list, so
// no parameter anywhere has ever been fitted to them. This is the only set a
// candidate is scored on, and c-renew appends to it as time makes more.
const UNSELECTED = [
  "1INCHUSDT", "ANKRUSDT", "APEUSDT", "ARBUSDT", "AVAXUSDT", "AXSUSDT",
  "BALUSDT", "BATUSDT", "BONKUSDT", "CELOUSDT", "CHZUSDT", "COMPUSDT",
  "CRVUSDT", "DOGEUSDT", "EGLDUSDT", "ENAUSDT", "ENJUSDT", "FLOKIUSDT",
  "FLOWUSDT", "GALAUSDT", "GRTUSDT", "HBARUSDT", "ICPUSDT", "IMXUSDT",
  "IOTAUSDT", "JUPUSDT", "KAVAUSDT", "LDOUSDT", "LINKUSDT", "MANAUSDT",
  "MATICUSDT", "MKRUSDT", "NEOUSDT", "OCEANUSDT", "ONDOUSDT", "ONEUSDT",
  "PEPEUSDT", "PYTHUSDT", "QNTUSDT", "RENDERUSDT", "ROSEUSDT", "SHIBUSDT",
  "SKLUSDT", "SNXUSDT", "STXUSDT", "SUSHIUSDT", "THETAUSDT", "VETUSDT",
  "WIFUSDT", "YFIUSDT", "ZILUSDT", "ZRXUSDT",
];

const GROUPS = {
  heldout: NAUNET_HELDOUT,
  fresh: NAUNET_FRESH,
  naunet: [...NAUNET_HELDOUT, ...NAUNET_FRESH],
  unselected: UNSELECTED,
};

// Candles cache under rebis-money's own state/, never naunet's scripts/.candles.
const ROOT = resolve(dirname(new URL(import.meta.url).pathname), "..");
const CACHE = `${ROOT}/state/candles/`;
mkdirSync(CACHE, { recursive: true });

async function fetchCandles(symbol, interval, total) {
  const file = `${CACHE}${symbol}-${interval}-${total}.json`;
  if (existsSync(file)) return JSON.parse(readFileSync(file, "utf8"));
  let out = [];
  let endTime;
  while (out.length < total) {
    const u = `https://api.binance.com/api/v3/klines?symbol=${symbol}&interval=${interval}&limit=1000${endTime != null ? `&endTime=${endTime}` : ""}`;
    const r = await fetch(u);
    if (!r.ok) throw new Error(`${symbol} ${interval}: HTTP ${r.status}`);
    const rows = await r.json();
    if (!rows.length) break;
    out = [...rows.map((k) => ({ time: Math.floor(k[0] / 1000), open: +k[1], high: +k[2], low: +k[3], close: +k[4], volume: +k[5] })), ...out];
    endTime = rows[0][0] - 1;
  }
  out = out.slice(-total);
  writeFileSync(file, JSON.stringify(out));
  return out;
}

// Verbatim from scripts/combo-backtest.mjs. Every line of this is naunet's, and
// it must stay that way — see --fidelity.
function simulate(trades, years, riskPct, maxConcurrent, opts = {}) {
  const { marginCap = true, maxLeverage = 3 } = opts;
  const opens = trades.map((t) => ({ time: t.entryTime, t })).sort((a, b) => a.time - b.time);
  let equity = 10000, peak = equity, maxDD = 0, openCount = 0, taken = 0, skipped = 0;
  const pending = [];
  const pushClose = (c) => {
    let lo = 0, hi = pending.length;
    while (lo < hi) { const m = (lo + hi) >> 1; if (pending[m].time < c.time) lo = m + 1; else hi = m; }
    pending.splice(lo, 0, c);
  };
  const settleUntil = (time) => {
    while (pending.length && pending[0].time <= time) {
      const c = pending.shift();
      equity += c.r * c.riskUsd;
      openCount--;
      peak = Math.max(peak, equity);
      if (peak > 0) maxDD = Math.max(maxDD, ((peak - equity) / peak) * 100);
    }
  };
  for (const ev of opens) {
    settleUntil(ev.time);
    if (openCount >= maxConcurrent) { skipped++; continue; }
    const fullRisk = (equity * riskPct * (ev.t.riskMul ?? 1)) / 100;
    const riskUsd = (marginCap && ev.t.stopFrac > 0) ? Math.min(fullRisk, (maxLeverage * equity * ev.t.stopFrac) / maxConcurrent) : fullRisk;
    openCount++; taken++;
    pushClose({ time: ev.t.exitTime, riskUsd, r: ev.t.r });
    peak = Math.max(peak, equity);
  }
  settleUntil(Infinity);
  const cagr = (Math.pow(Math.max(0.0001, equity / 10000), 1 / years) - 1) * 100;
  return { cagr, maxDD, taken, skipped, finalEquity: equity };
}

const CFG_KEYS = [
  "fastMode", "fastRsiPeriod", "fastRsiBuy", "fastRsiSell", "fastBandPeriod", "fastBandK",
  "fastStopAtr", "fastTargetAtr", "fastMaxHold", "fastTrendEma", "fastMaxEr", "fastMinRR",
  "swingMode", "swingDonchian", "swingEmaFast", "swingStopAtr", "swingTargetAtr", "swingMaxHold",
  "withTrendOnly", "passiveEntries", "cooldownBars",
];

const legSpec = (leg) => {
  const engine = leg.engine ?? "swing";
  const interval = leg.interval ?? (engine === "fast" ? "1h" : "4h");
  return { engine, interval, bars: leg.bars ?? (interval === "1h" ? 20000 : 8000) };
};

/** The calendar the folds are cut from, in absolute seconds.
 *
 * A fold has to be the same STRETCH OF TIME for every leg, and slicing each
 * leg's own candle array by index does not give that: 20000×1h is ~2.3 years
 * while 8000×4h is ~3.7, so index-fold 1 of the two legs are different eras.
 * Merged onto one account they model an account holding a 4h position in 2022
 * against a 1h position in 2024, and the elapsed years — the divisor CAGR is
 * computed from — becomes the union of both, which is longer than either leg
 * was measured over. That inflates the denominator and under-reports the
 * config. Measured that way the ★★ preset scored 55%/yr with `years: 4.5` on a
 * FIFTH of the sample, which is what gave the bug away.
 *
 * The span is the UNION, not the intersection. Intersecting was tried and is
 * wrong twice over: a coin listed last year pushes the start past the end of
 * one that stopped trading, so the window inverts and every fold is empty. And
 * it misrepresents the thing being modelled — an account cannot hold a coin
 * before it lists, so a symbol contributing nothing to an early fold is the
 * truth about that fold, not a gap to be closed.
 */
async function foldCalendar(legs, universe) {
  let start = Infinity, end = -Infinity;
  for (const leg of legs) {
    const { interval, bars } = legSpec(leg);
    for (const s of universe) {
      let candles;
      try { candles = await fetchCandles(s, interval, bars); } catch { continue; }
      if (candles.length < 400) continue;
      start = Math.min(start, candles[0].time);
      end = Math.max(end, candles[candles.length - 1].time);
    }
  }
  return { start, end };
}

/** One engine-leg across a universe, restricted to an absolute time window. */
async function runLeg(leg, universe, window) {
  const { engine, interval, bars } = legSpec(leg);
  const riskMul = leg.riskMul ?? 1;
  const cfg = { ...DEFAULT_BOT_CONFIG, engine };
  for (const k of CFG_KEYS) if (leg[k] !== undefined) cfg[k] = leg[k];

  const trades = [];
  let holdSum = 0, winSum = 0, n = 0;
  let minStart = Infinity, maxEnd = -Infinity;
  for (const s of universe) {
    let candles;
    try { candles = await fetchCandles(s, interval, bars); } catch { continue; }
    if (window) candles = candles.filter((c) => c.time >= window.from && c.time < window.to);
    if (candles.length < 400) continue;
    const rep = await botBacktest(candles, { ...DEFAULT_BT, config: cfg });
    for (const t of rep.trades) {
      const stopFrac = t.entry > 0 ? Math.abs(t.entry - t.stop) / t.entry : 0;
      trades.push({ entryTime: t.entryTime, exitTime: t.exitTime, r: t.r, side: t.side, riskMul, stopFrac });
      holdSum += (t.exitTime - t.entryTime) / 86_400;
      winSum += t.r > 0 ? 1 : 0;
      n++;
    }
    minStart = Math.min(minStart, candles[0].time);
    maxEnd = Math.max(maxEnd, candles[candles.length - 1].time);
  }
  return { trades, holdSum, winSum, n, minStart, maxEnd, label: `${engine}/${interval}` };
}

async function score(combo, universe, fold, folds) {
  let window = null;
  if (folds > 1) {
    const span = await foldCalendar(combo.legs, universe);
    const width = (span.end - span.start) / folds;
    window = { from: span.start + (fold - 1) * width, to: span.start + fold * width };
  }
  const bundles = [];
  for (const leg of combo.legs) bundles.push(await runLeg(leg, universe, window));
  const all = bundles.flatMap((b) => b.trades);
  // Elapsed time is the fold's own width when there is one, never the union of
  // the legs' coverage — see commonSpan.
  const years = window
    ? (window.to - window.from) / 31_557_600
    : (Math.max(...bundles.map((b) => b.maxEnd)) - Math.min(...bundles.map((b) => b.minStart))) / 31_557_600;
  const riskPct = combo.riskPct ?? 1;
  const maxConcurrent = combo.maxConcurrent ?? 10;
  const r = simulate(all, years, riskPct, maxConcurrent, {
    marginCap: combo.marginCap ?? true,
    maxLeverage: combo.maxLeverage ?? 3,
  });
  const n = bundles.reduce((s, b) => s + b.n, 0);
  return {
    name: combo.name ?? "candidate",
    // The key money/cycle reads. A RATIO, because the numeric plane reads ratios
    // and `n-better` compares them directly.
    annualized_return: r.cagr / 100,
    cagr_pct: +r.cagr.toFixed(2),
    max_drawdown_pct: +r.maxDD.toFixed(2),
    calmar: r.maxDD > 0 ? +(r.cagr / r.maxDD).toFixed(3) : null,
    trades: n,
    taken: r.taken,
    skipped: r.skipped,
    avg_hold_days: n ? +(bundles.reduce((s, b) => s + b.holdSum, 0) / n).toFixed(2) : 0,
    win_rate: n ? +(bundles.reduce((s, b) => s + b.winSum, 0) / n).toFixed(4) : 0,
    years: +years.toFixed(2),
    symbols: universe.length,
    fold: folds > 1 ? `${fold}/${folds}` : "all",
    legs: combo.legs.map((l, i) => bundles[i].label + (l.riskMul && l.riskMul !== 1 ? `×${l.riskMul}` : "")),
  };
}

// ── the presets, as naunet ships them ────────────────────────────────────
// Both legs are the SWING breakout at two timescales on one account; "fast" is
// the name of the 1h leg, not a different signal. Values from
// scripts/combo-backtest.mjs and docs/engines/fast.md.
const legsFast = () => [
  { engine: "swing", interval: "4h", riskMul: 1 },
  { engine: "swing", interval: "1h", swingDonchian: 30, swingMaxHold: 120, riskMul: 0.4 },
];
export const PRESET = {
  "fast": { name: "fast ★", riskPct: 1.5, maxConcurrent: 10, legs: legsFast() },
  "fast-risky": { name: "fast risky ★★", riskPct: 2, maxConcurrent: 14, legs: legsFast() },
  "swing": { name: "swing only", riskPct: 2, maxConcurrent: 7, legs: [{ engine: "swing", interval: "4h", riskMul: 1 }] },
};

// ── cli ──────────────────────────────────────────────────────────────────
const argv = process.argv.slice(2);
const flag = (name, fallback) => {
  const i = argv.indexOf(`--${name}`);
  return i >= 0 && argv[i + 1] ? argv[i + 1] : fallback;
};

if (argv.includes("--fidelity")) {
  // The acceptance test. naunet publishes these; if this port does not
  // reproduce them, every number this system later reports is meaningless.
  // docs/engines/fast.md — margin-cap-on, re-measured 2026-06-19.
  const expect = [
    ["swing", 49.8, 1.08],
    ["fast", 65.9, 1.52],
    ["fast-risky", 132.6, 2.69],
  ];
  let worst = 0;
  for (const [key, cagr, calmar] of expect) {
    const got = await score(PRESET[key], GROUPS.naunet, 1, 1);
    const drift = Math.abs(got.cagr_pct - cagr) / cagr;
    worst = Math.max(worst, drift);
    console.log(
      `${key.padEnd(11)} expected ${cagr}%/yr Calmar ${calmar}  ·  got ${got.cagr_pct}%/yr Calmar ${got.calmar}  ·  drift ${(drift * 100).toFixed(1)}%`,
    );
  }
  console.log(worst < 0.02 ? "\nFIDELITY OK" : `\nFIDELITY FAILED · worst drift ${(worst * 100).toFixed(1)}%`);
  process.exit(worst < 0.02 ? 0 : 1);
}

const configPath = flag("config");
const preset = flag("preset");
const combo = configPath
  ? JSON.parse(readFileSync(configPath, "utf8"))
  : PRESET[preset ?? "fast-risky"];

const group = flag("group", "unselected");
const universe = GROUPS[group];
if (!universe) {
  console.error(`unknown --group ${group} · one of ${Object.keys(GROUPS).join(", ")}`);
  process.exit(2);
}

const result = await score(combo, universe, +flag("fold", 1), +flag("folds", 1));
result.group = group;
const out = JSON.stringify(result, null, 2);
console.log(out);

const emit = flag("emit");
if (emit) {
  mkdirSync(`${ROOT}/${emit}`, { recursive: true });
  writeFileSync(`${ROOT}/${emit}/result.json`, out);
  writeFileSync(`${ROOT}/${emit}/annualized_return`, String(result.annualized_return));
}
