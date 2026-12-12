/**
 * Offline tests for surge engine v2 (multi-scale + empirical Bayes + persistent excess).
 *   - surge early-warning / confirmed / escalation alerts (surgeEngine + alertService)
 *   - alert de-duplication and live SSE push
 *   - city-wide surge monitor
 *   - complaint creation with fake / duplicate evidence (complaintController)
 *
 * Database models and the ML HTTP call are replaced by in-memory stubs.
 * Run from the backend folder:   node src/tests/alertsAndVeracity.test.js
 */
process.env.JWT_SECRET = process.env.JWT_SECRET || "test-secret";
process.env.SURGE_ALERTS = "on";
const assert = require("assert");
const h3 = require("h3-js");
const axios = require("axios");
const jwt = require("jsonwebtoken");

const Complaint = require("../models/Complaint");
const Surge = require("../models/Surge");
const Alert = require("../models/Alert");
const CellBaseline = require("../models/CellBaseline");
const User = require("../models/User");

// ---------------------------------------------------------------- in-memory stubs
const db = { complaints: [], surges: [], alerts: [], baselines: [] };
let idSeq = 1;
const newId = () => {
  const s = (idSeq++).toString(16).padStart(24, "0");
  return s;
};

function chain(resultFn) {
  const q = {
    select: () => q, sort: () => q, limit: () => q, lean: () => q, populate: () => q,
    then: (res, rej) => Promise.resolve().then(resultFn).then(res, rej)
  };
  return q;
}
function match(doc, filter) {
  return Object.entries(filter).every(([k, cond]) => {
    const v = doc[k];
    if (cond && typeof cond === "object" && !(cond instanceof Date) && !Array.isArray(cond)) {
      if ("$in" in cond && !cond.$in.map(String).includes(String(v))) return false;
      if ("$nin" in cond && cond.$nin.includes(v)) return false;
      if ("$ne" in cond && v === cond.$ne) return false;
      if ("$gte" in cond && !(v >= cond.$gte)) return false;
      if ("$lt" in cond && !(v < cond.$lt)) return false;
      return true;
    }
    return String(v) === String(cond);
  });
}
function withSave(obj, arr) {
  obj.save = async () => obj;
  obj.toObject = () => ({ ...obj });
  arr.push(obj);
  return obj;
}

Complaint.find = (f = {}) => chain(() => db.complaints.filter(c => match(c, f)));
Complaint.findOne = (f = {}) => chain(() => db.complaints.find(c => match(c, f)) || null);
Complaint.countDocuments = async (f = {}) => db.complaints.filter(c => match(c, f)).length;
Complaint.create = async (d) => withSave({ _id: newId(), createdAt: new Date(), ...d }, db.complaints);
Complaint.aggregate = async () => {
  const since = Date.now() - 60 * 60 * 1000;
  const g = {};
  for (const c of db.complaints.filter(c => c.createdAt >= since && !c.isFake)) {
    g[c.category] = g[c.category] || { _id: c.category, observed: 0, users: new Set(), cells: new Set(), lat: 0, lng: 0 };
    g[c.category].observed++;
    g[c.category].users.add(String(c.citizen));
    g[c.category].cells.add(c.cellId);
    g[c.category].lat = c.latitude;
    g[c.category].lng = c.longitude;
  }
  return Object.values(g).filter(x => x.observed >= 10).map(x => ({ ...x, users: [...x.users], cells: [...x.cells] }));
};
Surge.find = (f = {}) => chain(() => db.surges.filter(s => match(s, f)));
Surge.create = async (d) => withSave({ _id: newId(), ...d }, db.surges);
Alert.findOne = (f = {}) => chain(() => db.alerts.find(a => match(a, f)) || null);
Alert.create = async (d) => withSave({ _id: newId(), createdAt: new Date(), acknowledged: false, ...d }, db.alerts);
CellBaseline.find = (f = {}) => chain(() => db.baselines.filter(b => match(b, f)));
CellBaseline.findOne = (f = {}) => chain(() => db.baselines.find(b => match(b, f)) || null);
User.findById = () => chain(() => ({ _id: "admin1", role: "admin" }));


// ======================================================================= surge engine v2 tests
const { evaluateSurge, evaluateAndUpdateSurgeLifecycle } = require("../utils/surgeEngine");
const LAT = 19.076, LNG = 72.8777;
const CELL = h3.latLngToCell(LAT, LNG, 8);
const DISC = h3.gridDisk(CELL, 1);
function seedAt(minutesAgoList, users, category = "water") {
  minutesAgoList.forEach((m, i) => db.complaints.push({
    _id: newId(), citizen: `u${i % users}`, category, cellId: DISC[i % DISC.length], latitude: LAT, longitude: LNG,
    createdAt: new Date(Date.now() - m * 60000), isFake: false
  }));
}
function seedBaselines(category, perCellHourly, weeks = 6) {
  for (const cell of DISC) for (let h = 0; h < 168; h++) {
    db.baselines.push({ cellId: cell, parentWardId: h3.cellToParent(cell, 6), hourOfWeek: h, category,
      totalCount: perCellHourly * weeks, meanCount: perCellHourly, nWeeks: weeks });
  }
}
function reset() { db.complaints = []; db.surges = []; db.alerts = []; db.baselines = []; }
let passed = 0;
async function test(name, fn) {
  try { await fn(); passed++; console.log(`[PASS] ${name}`); }
  catch (e) { console.log(`[FAIL] ${name}\n       ${e.stack.split("\n").slice(0, 3).join("\n       ")}`); process.exitCode = 1; }
}

(async () => {
  await test("sudden burst: 5 complaints / 3 citizens in 10 min (new area) -> confirmed via 10-min window", async () => {
    reset(); seedAt([1, 2, 3, 4], 3);
    const r = await evaluateAndUpdateSurgeLifecycle({ latitude: LAT, longitude: LNG, category: "water", citizen: "u2" });
    assert.strictEqual(r.isSurge, true); assert.strictEqual(r.trigger, "burst"); assert.strictEqual(r.windowMinutes, 10);
  });

  await test("slow surge: 10 complaints spread over 55 min -> missed by 10-min window, confirmed by 30/60-min window", async () => {
    reset(); seedAt([5, 11, 17, 23, 29, 35, 41, 47, 53], 4);
    const ev = await evaluateSurge({ latitude: LAT, longitude: LNG, category: "water", citizen: "u9" });
    const w10 = ev.windows.find(w => w.minutes === 10);
    assert.ok(w10.observed < 5, "10-min window alone has too few complaints");
    assert.strictEqual(ev.isSurge, true); assert.ok(ev.windowMinutes >= 30, `decided by ${ev.windowMinutes}-min window`);
  });

  await test("Bonferroni: p-value is corrected for checking 3 windows", async () => {
    reset(); seedAt([1, 2, 3, 4], 3);
    const ev = await evaluateSurge({ latitude: LAT, longitude: LNG, category: "water", citizen: "u2" });
    assert.ok(Math.abs(ev.p - Math.min(1, ev.pRaw * 3)) < 1e-12);
  });

  await test("busy area (learned baseline ~10/h per cell): 5 complaints in 10 min is normal -> no surge", async () => {
    reset(); seedBaselines("water", 10); seedAt([1, 2, 3, 4], 3);
    const ev = await evaluateSurge({ latitude: LAT, longitude: LNG, category: "water", citizen: "u2" });
    assert.ok(ev.expected > 5, `expected ${ev.expected}`); assert.strictEqual(ev.isSurge, false);
  });

  await test("empirical Bayes: a cell with no history borrows the ward / city rate (no zero baseline)", async () => {
    reset(); seedBaselines("noise", 2);
    db.baselines = db.baselines.filter(b => b.cellId !== CELL);           // centre cell has no records
    const { ebRateFunction } = require("../utils/surgeEngine");
    const one = await ebRateFunction([CELL], "noise");
    assert.ok(one(10) > 0.5 && one(10) < 2, `borrowed rate ${one(10)}`);
  });

  await test("persistent excess: ~1.8x normal for 24 h -> confirmed by CUSUM, not by the short windows", async () => {
    reset(); seedBaselines("water", 0.857);
    const mins = []; for (let m = 2; m < 1440; m += 5.55) mins.push(m);    // ~0.9 per 5 min vs ~0.5 expected
    seedAt(mins, 20);
    const ev = await evaluateSurge({ latitude: LAT, longitude: LNG, category: "water" });
    assert.ok(ev.p >= 0.01, `short windows not significant (p=${ev.p})`);
    assert.ok(ev.cusum >= 15.7, `cusum ${ev.cusum}`);
    assert.strictEqual(ev.isSurge, true); assert.strictEqual(ev.trigger, "persistent");
    const r = await evaluateAndUpdateSurgeLifecycle({ latitude: LAT, longitude: LNG, category: "water" });
    assert.ok(db.alerts.find(a => a.type === "SURGE_CONFIRMED" && /Persistent/.test(a.title)), "persistent alert raised");
    assert.strictEqual(r.trigger, "persistent");
  });

  await test("fake complaints are ignored by both the burst and the persistent test", async () => {
    reset(); seedAt([1, 2, 3, 4, 5, 6, 7, 8], 5);
    db.complaints.forEach(c => { c.isFake = true; });
    const ev = await evaluateSurge({ latitude: LAT, longitude: LNG, category: "water", citizen: "u1" });
    assert.strictEqual(ev.observed, 1); assert.strictEqual(ev.isSurge, false); assert.ok(ev.cusum < 1);
  });

  console.log(`\n${passed} v2 tests passed${process.exitCode ? " (some FAILED)" : ""}`);
  process.exit(process.exitCode || 0);
})();
