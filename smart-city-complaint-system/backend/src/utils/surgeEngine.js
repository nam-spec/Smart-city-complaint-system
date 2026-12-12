const h3 = require("h3-js");
const Complaint = require("../models/Complaint");
const Surge = require("../models/Surge");
const CellBaseline = require("../models/CellBaseline");
const { getHourOfWeekUTC } = require("./poissonMath");
const { raiseAlert } = require("./alertService");

/*
 * Surge engine v2: the detector evaluated in the paper.
 *
 *  1. Expected rate: hierarchical empirical-Bayes (Gamma-Poisson) baseline per H3 res-8 cell and hour of week,
 *     cell -> ward (res-6 parent) -> city, prior strength k_cell = 4 weeks, k_ward = 20 cell-weeks.
 *  2. Multi-scale Poisson test on the 7-cell neighbourhood over 10, 30 and 60 minutes; the smallest p-value
 *     is Bonferroni-corrected (x3) so checking three windows does not add false alarms.
 *  3. Persistent-excess test: a Poisson CUSUM over the last 24 hours (5-min bins, rate x2 alternative). On
 *     verified NYC incidents this catches slow, repeated problems (e.g. a building's heating outage) that a
 *     short-window test misses; the hybrid keeps sudden-surge recall.
 *  4. Credibility gate and anti-spam: complaints flagged fake / duplicate are not counted, and alerts need a
 *     minimum number of complaints from distinct citizens.
 */

// Confirmed surge: corrected p < 0.01, >= 5 complaints from >= 3 citizens in the deciding window
const SURGE_P = 0.01;
const SURGE_MIN_OBS = 5;
const SURGE_MIN_USERS = 3;
// Early warning ("possible surge"): corrected p < 0.10, >= 3 complaints from >= 2 citizens
const WATCH_P = 0.10;
const WATCH_MIN_OBS = 3;
const WATCH_MIN_USERS = 2;
// Multi-scale windows (minutes) and Bonferroni factor
const WINDOWS_MIN = [10, 30, 60];
const WINDOW_MIN = WINDOWS_MIN[0];               // kept for backward compatibility (shortest window)
// Persistent excess (CUSUM): threshold in log-likelihood units, calibrated on NYC 311 at 25 alarms/day
const CUSUM_RHO = 2.0;
const CUSUM_H = Number(process.env.SURGE_CUSUM_H || 15.7);
const CUSUM_LOOKBACK_MIN = 1440;                 // 24 h, so a slow excess can build up
const BIN_MIN = 5;
// Empirical-Bayes prior strengths and cold-start rate (no history yet: ~0.3 complaints / 10 min / neighbourhood)
const K_CELL = 4;
const K_WARD = 20;
const DEFAULT_CELL_HOURLY = Number(process.env.SURGE_DEFAULT_CELL_HOURLY || (0.3 * 6) / 7);
const CITY_CACHE_MS = 10 * 60 * 1000;

/**
 * Upper-tail Poisson probability P(X >= n | lambda)
 */
function poissonTail(n, lambda) {
  if (n <= 0) return 1;
  const l = Math.max(lambda, 1e-6);
  let term = Math.exp(-l), cdf = 0;
  for (let k = 0; k < n; k++) {
    cdf += term;
    term *= l / (k + 1);
  }
  return Math.min(1, Math.max(1 - cdf, 1e-12));
}

// ---------------------------------------------------------------------------------------------------------
// Empirical-Bayes baseline
// ---------------------------------------------------------------------------------------------------------
const cityCache = new Map();   // category -> { at, nCells, weeks, totals: Float64Array(168) }

function weeksOf(records) {
  const w = records.map(r => r.nWeeks || 6);
  return w.length ? Math.max(...w) : 6;
}

async function cityStats(category) {
  const hit = cityCache.get(category);
  if (hit && Date.now() - hit.at < CITY_CACHE_MS) return hit;
  const recs = await CellBaseline.find({ category }).select("cellId hourOfWeek totalCount meanCount nWeeks");
  const totals = new Float64Array(168);
  const cellsSet = new Set();
  for (const r of recs) {
    totals[r.hourOfWeek] += r.totalCount || (r.meanCount || 0) * (r.nWeeks || 6);
    cellsSet.add(r.cellId);
  }
  const s = { at: Date.now(), nCells: cellsSet.size, weeks: weeksOf(recs), totals };
  cityCache.set(category, s);
  return s;
}

/**
 * Returns a function hour -> expected hourly count summed over `cells`, using the hierarchical EB baseline.
 * Three bulk queries (cells, their wards, city), then everything is computed in memory.
 */
async function ebRateFunction(cells, category) {
  const city = await cityStats(category);
  const wards = [...new Set(cells.map(c => h3.cellToParent(c, 6)))];
  const [cellRecs, wardRecs] = await Promise.all([
    CellBaseline.find({ cellId: { $in: cells }, category }).select("cellId hourOfWeek totalCount meanCount nWeeks"),
    CellBaseline.find({ parentWardId: { $in: wards }, category }).select("cellId parentWardId hourOfWeek totalCount meanCount nWeeks")
  ]);
  const count = r => r.totalCount || (r.meanCount || 0) * (r.nWeeks || 6);
  const weeks = weeksOf(cellRecs.concat(wardRecs));

  const cellCount = new Map();                         // `${cell}|${hour}` -> count
  for (const r of cellRecs) cellCount.set(`${r.cellId}|${r.hourOfWeek}`, count(r));
  const wardTot = new Map(), wardCells = new Map();    // ward -> Float64Array(168), Set(cells)
  for (const r of wardRecs) {
    if (!wardTot.has(r.parentWardId)) { wardTot.set(r.parentWardId, new Float64Array(168)); wardCells.set(r.parentWardId, new Set()); }
    wardTot.get(r.parentWardId)[r.hourOfWeek] += count(r);
    wardCells.get(r.parentWardId).add(r.cellId);
  }

  const memo = new Map();
  return function expectedHourly(hour) {
    if (memo.has(hour)) return memo.get(hour);
    // city: per-cell hourly rate, shrunk towards the cold-start rate
    const cityRate = (city.totals[hour] + K_WARD * DEFAULT_CELL_HOURLY) / (city.nCells * city.weeks + K_WARD);
    let sum = 0;
    for (const cell of cells) {
      const w = h3.cellToParent(cell, 6);
      const wt = wardTot.get(w), wn = wardCells.has(w) ? wardCells.get(w).size : 0;
      const wardRate = ((wt ? wt[hour] : 0) + K_WARD * cityRate) / (wn * weeks + K_WARD);
      const c = cellCount.get(`${cell}|${hour}`) || 0;
      sum += (c + K_CELL * wardRate) / (weeks + K_CELL);
    }
    memo.set(hour, sum);
    return sum;
  };
}

// ---------------------------------------------------------------------------------------------------------
// Detector
// ---------------------------------------------------------------------------------------------------------
/**
 * Evaluates a spatio-temporal surge around a complaint.
 * - Complaints flagged as fake / duplicate are NOT counted.
 * - If `c.citizen` is given, the complaint being submitted right now is counted too (evaluated before saving).
 * Returns the deciding window's numbers (observed, expected, p) plus every window and the CUSUM statistic.
 */
async function evaluateSurge(c) {
  const lat = c.lat !== undefined ? c.lat : c.latitude;
  const lon = c.lon !== undefined ? c.lon : c.longitude;
  const category = (c.category || "unclassified").toLowerCase();
  const now = c.now ? new Date(c.now) : new Date();

  const centerCell = h3.latLngToCell(lat, lon, 8);
  const cells = h3.gridDisk(centerCell, 1);                        // 7 H3 resolution-8 cells
  const since = new Date(now.getTime() - CUSUM_LOOKBACK_MIN * 60 * 1000);

  const recent = await Complaint.find(
    { cellId: { $in: cells }, category, createdAt: { $gte: since }, isFake: { $ne: true } },
    "citizen user createdAt"
  );
  const events = recent.map(r => ({ t: new Date(r.createdAt || now).getTime(), u: String(r.citizen || r.user || r._id) }));
  if (c.citizen) events.push({ t: now.getTime(), u: String(c.citizen) });

  const rate = await ebRateFunction(cells, category);
  const hourNow = getHourOfWeekUTC(now);

  // 1) multi-scale Poisson test (Bonferroni over the windows)
  const windows = WINDOWS_MIN.map(w => {
    const from = now.getTime() - w * 60 * 1000;
    const inWin = events.filter(e => e.t >= from);
    const observed = inWin.length;
    const users = new Set(inWin.map(e => e.u)).size;
    const expected = Math.max(rate(hourNow) * (w / 60), 1e-4);
    return { minutes: w, observed, users, expected, p: poissonTail(observed, expected) };
  });
  const best = windows.reduce((a, b) => (b.p < a.p ? b : a));       // ties keep the shortest window
  const pCorrected = Math.min(1, best.p * WINDOWS_MIN.length);

  // 2) persistent excess: Poisson CUSUM over 5-min bins of the last 24 h
  const nBins = CUSUM_LOOKBACK_MIN / BIN_MIN;
  const bins = new Array(nBins).fill(0);
  for (const e of events) {
    const k = nBins - 1 - Math.floor((now.getTime() - e.t) / (BIN_MIN * 60 * 1000));
    if (k >= 0 && k < nBins) bins[k] += 1;
  }
  let cusum = 0;
  const lr = Math.log(CUSUM_RHO);
  for (let k = 0; k < nBins; k++) {
    const binTime = new Date(now.getTime() - (nBins - 1 - k) * BIN_MIN * 60 * 1000);
    const eBin = rate(getHourOfWeekUTC(binTime)) * (BIN_MIN / 60);
    cusum = Math.max(0, cusum + bins[k] * lr - eBin * (CUSUM_RHO - 1));
  }
  const lookbackUsers = new Set(events.map(e => e.u)).size;
  const persistent = cusum >= CUSUM_H && events.length >= SURGE_MIN_OBS && lookbackUsers >= SURGE_MIN_USERS;

  const burst = pCorrected < SURGE_P && best.observed >= SURGE_MIN_OBS && best.users >= SURGE_MIN_USERS;
  const isSurge = burst || persistent;
  const isPossibleSurge = !isSurge && pCorrected < WATCH_P && best.observed >= WATCH_MIN_OBS && best.users >= WATCH_MIN_USERS;
  const trigger = burst ? "burst" : persistent ? "persistent" : null;
  const strength = isSurge ? Math.min(1, Math.max(-Math.log10(pCorrected) / 6, persistent ? cusum / (2 * CUSUM_H) : 0)) : 0;
  const z = (best.observed - best.expected) / Math.sqrt(best.expected + 1);

  return {
    centerCell, cells, lat, lon, category,
    observed: best.observed, expected: best.expected, users: best.users, windowMinutes: best.minutes,
    p: pCorrected, pRaw: best.p, z, cusum, trigger,
    isSurge, isPossibleSurge, strength,
    windows
  };
}

function fmtP(p) {
  return p < 0.0001 ? p.toExponential(1) : p.toFixed(4);
}

function levelForStrength(strength) {
  return strength >= 0.66 ? "critical" : "warning";
}

/**
 * Evaluates surge for a new complaint and handles neighbourhood-aware surge deduplication.
 * Raises admin alerts: POSSIBLE_SURGE (early warning), SURGE_CONFIRMED, SURGE_ESCALATED.
 */
async function evaluateAndUpdateSurgeLifecycle(c) {
  const r = await evaluateSurge(c);
  const { centerCell, cells, observed, expected, p, z, isSurge, isPossibleSurge, strength, users, lat, lon, category,
    windowMinutes, cusum, trigger } = r;
  const metrics = {
    observed,
    expected: Math.round(expected * 1000) / 1000,
    pValue: p,
    zScore: Math.round(z * 100) / 100,
    distinctUsers: users,
    strength: Math.round(strength * 100) / 100,
    windowMinutes,
    cusum: Math.round(cusum * 100) / 100,
    trigger
  };

  // 1. existing active surge in the 7-cell neighbourhood?
  const activeSurges = await Surge.find({ status: "active", category, cellId: { $in: cells } });
  const activeSurge = activeSurges.length > 0 ? activeSurges[0] : null;

  if (activeSurge) {
    const previousPeakZ = activeSurge.peakZ || 0;
    activeSurge.complaintCount = Math.max(activeSurge.complaintCount + 1, observed);
    activeSurge.distinctUsers = Math.max(activeSurge.distinctUsers, users);
    if (z > activeSurge.peakZ) {
      activeSurge.peakZ = z;
      activeSurge.peakAt = new Date();
    }
    if (p < activeSurge.minP) activeSurge.minP = p;
    activeSurge.quietWindows = 0;
    await activeSurge.save();

    if (previousPeakZ > 0 && z >= previousPeakZ * 1.5) {
      await raiseAlert({
        type: "SURGE_ESCALATED",
        level: "critical",
        title: `Surge escalating: ${category} (${activeSurge.complaintCount} complaints)`,
        message: `The active ${category} surge near (${activeSurge.centroid.lat.toFixed(4)}, ${activeSurge.centroid.lng.toFixed(4)}) is growing: ` +
          `${observed} complaints in ${windowMinutes} min vs ${expected.toFixed(2)} expected (z=${z.toFixed(1)}, previous peak ${previousPeakZ.toFixed(1)}).`,
        category,
        cellId: activeSurge.cellId,
        centroid: activeSurge.centroid,
        surgeId: activeSurge._id,
        metrics
      }, { dedupKey: `escalated:${activeSurge._id}`, cooldownMinutes: 15 });
    }

    return {
      surgeFlag: true, surgeId: activeSurge._id, observedCount: observed,
      expectedCount: Math.round(expected * 1000) / 1000, pValue: p, surgeStrength: strength,
      isSurge: true, isPossibleSurge: false, windowMinutes, trigger
    };
  } else if (isSurge) {
    const newSurge = await Surge.create({
      cellId: centerCell,
      centroid: { lat, lng: lon },
      category,
      startedAt: new Date(),
      peakAt: new Date(),
      status: "active",
      complaintCount: observed,
      distinctUsers: users,
      peakZ: z,
      minP: p,
      quietWindows: 0
    });

    const why = trigger === "persistent"
      ? `${category} complaints have stayed well above normal for this area over the last hours ` +
        `(persistent-excess statistic ${cusum.toFixed(1)} >= ${CUSUM_H}). This often means one unresolved problem reported repeatedly.`
      : `${observed} ${category} complaints from ${users} different citizens within ${windowMinutes} minutes near ` +
        `(${lat.toFixed(4)}, ${lon.toFixed(4)}). Normally ${expected.toFixed(2)} are expected (p=${fmtP(p)} after checking 10/30/60 min, z=${z.toFixed(1)}).`;
    await raiseAlert({
      type: "SURGE_CONFIRMED",
      level: levelForStrength(strength),
      title: trigger === "persistent"
        ? `Persistent surge: ${category} near (${lat.toFixed(3)}, ${lon.toFixed(3)})`
        : `Surge detected: ${category} - ${observed} complaints in ${windowMinutes} min`,
      message: `${why} Dispatch a team and check for a common root cause.`,
      category,
      cellId: centerCell,
      centroid: { lat, lng: lon },
      surgeId: newSurge._id,
      metrics
    }, { dedupKey: `confirmed:${newSurge._id}`, cooldownMinutes: 60 });

    return {
      surgeFlag: true, surgeId: newSurge._id, observedCount: observed,
      expectedCount: Math.round(expected * 1000) / 1000, pValue: p, surgeStrength: strength,
      isSurge: true, isPossibleSurge: false, windowMinutes, trigger
    };
  }

  if (isPossibleSurge) {
    // one early warning per neighbourhood (res-7 parent ~ 5 km²) and category per 30 minutes
    const area = h3.cellToParent(centerCell, 7);
    await raiseAlert({
      type: "POSSIBLE_SURGE",
      level: "watch",
      title: `Possible surge building: ${category} (${observed} complaints in ${windowMinutes} min)`,
      message: `${observed} ${category} complaints from ${users} citizens near (${lat.toFixed(4)}, ${lon.toFixed(4)}) in the last ` +
        `${windowMinutes} minutes, ${expected.toFixed(2)} expected (p=${fmtP(p)}). Not yet a confirmed surge - keep watching.`,
      category,
      cellId: centerCell,
      centroid: { lat, lng: lon },
      metrics
    }, { dedupKey: `possible:${area}:${category}`, cooldownMinutes: 30 });
  }

  return {
    surgeFlag: false, surgeId: null, observedCount: observed,
    expectedCount: Math.round(expected * 1000) / 1000, pValue: p, surgeStrength: 0,
    isSurge: false, isPossibleSurge, windowMinutes, trigger: null
  };
}

module.exports = {
  poissonTail,
  evaluateSurge,
  evaluateAndUpdateSurgeLifecycle,
  ebRateFunction,
  SURGE_P,
  SURGE_MIN_OBS,
  SURGE_MIN_USERS,
  WINDOWS_MIN,
  WINDOW_MIN,
  CUSUM_H
};
