/* Checks the calculator engine against hand-worked and textbook answers. Run: node --test tests/ */
const test = require("node:test"), assert = require("node:assert/strict"), fs = require("node:fs"), path = require("node:path");
(0, eval)(fs.readFileSync(path.join(__dirname, "../features/toolbox/web/calc.js"), "utf8"));
const T = globalThis.ToolCalc;
const near = (a, b, tol = 1e-9) => assert.ok(Math.abs(a - b) <= tol * Math.max(1, Math.abs(b)), `${a} should be ${b}`);
const calc = (s, o) => T.evaluate(s, o).value.re;
const show = (s, o) => T.fmtComplex(T.evaluate(s, o).value);

test("bases and two's complement", () => {
  assert.equal(T.parseBase("0xFF", 16), 255n);
  assert.equal(T.parseBase("-1010", 2), -10n);
  assert.throws(() => T.parseBase("129", 8));
  const v = T.wordViews(-5, 8);
  assert.deepEqual([v.bin, v.hex, v.unsigned, v.signed, v.negated, v.fits], ["11111011", "FB", "251", "-5", "00000101", true]);
  assert.equal(T.wordViews(300, 8).fits, false);
  assert.equal(T.wordViews(-129, 8).fits, false);
  assert.equal(T.wordViews(2n ** 63n, 64).signed, "-9223372036854775808");
});
test("ALU flags", () => {
  let r = T.alu("add", 127, 1, 8); assert.deepEqual([r.raw, r.carry, r.overflow, r.negative], [128n, 0, 1, 1]);
  r = T.alu("add", 255, 1, 8); assert.deepEqual([r.raw, r.carry, r.overflow, r.zero], [0n, 1, 0, 1]);
  r = T.alu("sub", 5, 3, 8); assert.deepEqual([r.raw, r.carry, r.overflow], [2n, 1, 0]);
  r = T.alu("sub", -128, 1, 8); assert.deepEqual([r.raw, r.overflow], [127n, 1]);
  assert.equal(T.alu("sar", 0x80, 3, 8).raw, 0xF0n);
  assert.equal(T.alu("shr", 0x80, 3, 8).raw, 0x10n);
});
test("IEEE 754 fields, limits and exact values", () => {
  const f = T.floatFromText("-6.625", T.FLOATS.single);
  assert.deepEqual([f.hex, f.sign, f.biased, f.exponent, f.isExact], ["C0D40000", 1, 129, 2, true]);
  const t = T.floatFromText("0.1", T.FLOATS.single);
  assert.equal(t.hex, "3DCCCCCD"); assert.equal(t.exact, "0.100000001490116119384765625"); assert.equal(t.shortest, "0.1");
  near(t.relError, 1.4901161193847656e-8, 1e-12);
  assert.equal(T.floatFromText("1e40", T.FLOATS.single).kind, "infinity");
  assert.equal(T.floatFromText("65504", T.FLOATS.half).hex, "7BFF");
  assert.equal(T.floatFromText("65520", T.FLOATS.half).kind, "infinity");
  assert.equal(T.floatFromText("1/3", { e: 3, m: 4 }).bits, "00010101");      // 1.0101 x 2^-2, bias 3
  assert.equal(T.decodeFloat(1n, T.FLOATS.single).kind, "subnormal");
  assert.equal(T.decodeFloat(0x7FC00000n, T.FLOATS.single).kind, "quiet NaN");
  assert.equal(T.floatFromText("-0", T.FLOATS.single).hex, "80000000");
});
test("boolean parsing and minimising", () => {
  const tt = (s) => T.truthTable(T.parseBool(s)).join("");
  assert.equal(tt("AB + C'"), "10101011");
  assert.equal(tt("a xor b"), "0110"); assert.equal(tt("A NAND B"), "1110"); assert.equal(tt("!(A|B)"), "1000");
  assert.ok(T.compareLogic("(A+B)'", "A'B'").equal);
  assert.equal(T.compareLogic("A+B", "A^B").input, "A=1, B=1");
  assert.throws(() => T.parseBool("A + ")); assert.throws(() => T.parseBool("(A"));
  const r = T.analyzeLogic(["A", "B", "C", "D"], [0, 1, 2, 5, 6, 7, 8, 9, 10, 14]);
  assert.equal(r.sopTerms.length, 3);
  const dc = T.analyzeLogic(["A", "B", "C", "D"], [1, 3, 7, 11, 15], [0, 2, 5]);
  assert.equal(dc.sopTerms.length, 2);                                        // CD + A'B' (or A'D)
});
test("minimised forms always match the function", () => {
  let seed = 7; const rnd = () => (seed = seed * 1103515245 + 12345 & 0x7fffffff) / 0x7fffffff;
  for (let k = 0; k < 120; k++) {
    const n = 2 + k % 4, vars = [..."ABCDE"].slice(0, n), on = [], dc = [];
    for (let m = 0; m < 1 << n; m++) { const x = rnd(); if (x < 0.45) on.push(m); else if (x < 0.6) dc.push(m); }
    const r = T.analyzeLogic(vars, on, dc);
    for (const text of [r.sop, r.pos]) {
      const table = T.truthTable(T.parseBool(text), vars);
      table.forEach((v, m) => { if (!dc.includes(m)) assert.equal(v, +on.includes(m), `${text} at ${m}`); });
    }
  }
});
test("k-map layout is gray coded", () => {
  assert.deepEqual(T.kmap(4).maps[0], [[0, 1, 3, 2], [4, 5, 7, 6], [12, 13, 15, 14], [8, 9, 11, 10]]);
  assert.deepEqual(T.kmap(3).maps[0], [[0, 1, 3, 2], [4, 5, 7, 6]]);
});
test("scientific calculator", () => {
  assert.equal(show("0.1+0.2"), "0.3"); assert.equal(calc("2+3*4^2"), 50); assert.equal(calc("-2^2"), -4);
  assert.equal(calc("2^3^2"), 512); assert.equal(calc("2^-1"), 0.5); assert.equal(calc("10 % 3"), 1); near(calc("200*15%"), 30);
  assert.equal(calc("5!"), 120); assert.equal(calc("nCr(52,5)"), 2598960); near(calc("2pi"), 2 * Math.PI);
  assert.equal(calc("sin(30)", { deg: true }).toFixed(12), "0.500000000000"); assert.equal(calc("sin(pi)"), 0); near(calc("sin(1e-20)") * 1e20, 1);
  assert.throws(() => calc("tan(90)", { deg: true })); assert.throws(() => calc("1/0")); assert.throws(() => calc("2 3")); assert.throws(() => calc("foo"));
  near(calc("log(8,2)"), 3); near(calc("log(1000)"), 3); near(calc("0xFF + 0b1"), 256); near(calc("3(4)"), 12);
  near(calc("4k7"), 4700); near(calc("10k || 10k + 1k"), 6000); near(calc("100n*1M"), 0.1); near(calc("1e3"), 1000);
  assert.equal(T.evaluate("x = 5").name, "x"); near(calc("x^2", { vars: { x: T.C(5) } }), 25); assert.throws(() => T.evaluate("pi = 3"));
});
test("complex numbers and phasors", () => {
  assert.equal(show("sqrt(-4)"), "2j"); assert.equal(show("(3+4j)*(1-2j)"), "11 - 2j"); assert.equal(calc("abs(3+4j)"), 5);
  const z = T.evaluate("10∠30 / 2∠-15").value; near(Math.hypot(z.re, z.im), 5); near(Math.atan2(z.im, z.re) * 180 / Math.PI, 45);
  const e = T.evaluate("exp(j*pi)").value; near(e.re, -1);
});
test("plot sampling finds zeros and splits at poles", () => {
  const near1 = (a, b) => assert.deepEqual(a.map((x) => +x.toFixed(6)), b);
  near1(T.samplePlot("x^2-2", { x0: -5, x1: 5 }).roots, [-1.414214, 1.414214]);
  near1(T.samplePlot("x", { x0: -1, x1: 1 }).roots, [0]);
  near1(T.samplePlot("sin(x)", { x0: 0, x1: 7 }).roots, [0, 3.141593, 6.283185]);
  const p = T.samplePlot("1/(x-0.123)", { x0: -5, x1: 5 }); assert.equal(p.roots.length, 0); assert.equal(p.segments.length, 2);
  assert.equal(T.samplePlot("ln(x)", { x0: -1, x1: 2 }).segments.length, 1);
  assert.throws(() => T.samplePlot("foo(x)", { x0: 0, x1: 1 }), /not defined/);
  near(T.samplePlot("db(1/(1+j*x/1k))", { x0: 1000, x1: 1e5, log: true }).segments[0][0][1], -3.0102999566);
  assert.deepEqual(T.ticks(0, 10, 5), [0, 2, 4, 6, 8, 10]);
});
test("linear systems", () => {
  const x = T.solveLinear([[2, 1, -1], [-3, -1, 2], [-2, 1, 2]], [8, -11, -3]).map((v) => v.re);
  [2, 3, -1].forEach((v, i) => near(x[i], v));
  assert.throws(() => T.solveLinear([[1, 2], [2, 4]], [1, 2]));
  assert.ok(T.solveLinear([[1e-6, 0], [0, 1e6]], [1e-6, 1e6]).every((v) => Math.abs(v.re - 1) < 1e-9));
});
test("engineering notation", () => {
  assert.equal(T.parseEng("4.7k"), 4700); assert.equal(T.parseEng("10 uF"), 1e-5); assert.equal(T.parseEng("4k7"), 4700); assert.equal(T.parseEng("2meg"), 2e6);
  assert.equal(T.parseEng("5 V"), 5); assert.equal(T.parseEng("20mA"), 0.02); assert.equal(T.parseEng("3M"), 3e6); assert.equal(T.parseEng("5F"), 5);
  assert.equal(T.fmtEng(4700), "4.7k"); assert.equal(T.fmtEng(999.99e3, 3), "1M"); assert.equal(T.fmtEng(1e-3, 4, "A"), "1 mA");
});
test("resistor and capacitor codes", () => {
  assert.equal(T.bandsToValue(["yellow", "violet", "red", "gold"]).ohms, 4700);
  assert.equal(T.bandsToValue(["brown", "black", "black", "brown", "brown"]).ohms, 1000);
  assert.deepEqual(T.valueToBands(4700).bands, ["yellow", "violet", "red", "gold"]);
  assert.deepEqual(T.valueToBands(4.7).bands, ["yellow", "violet", "gold", "gold"]);
  for (const v of T.SERIES.E24) for (let e = -1; e < 7; e++) { const o = Number(`${v}e${e}`); near(T.bandsToValue(T.valueToBands(o).bands).ohms, o); }
  assert.equal(T.nearestStandard(5000).value, 5100); assert.equal(T.nearestStandard(980).value, 1000);
  assert.equal(T.smdCode("103").ohms, 10000); assert.equal(T.smdCode("4R7").ohms, 4.7); assert.equal(T.smdCode("01C").ohms, 10000); assert.equal(T.smdCode("68X").ohms, 49.9);
  assert.equal(T.capCode("104").farads, 1e-7);
});
test("circuit formulas", () => {
  for (const [a, b] of [["v", "i"], ["v", "r"], ["v", "p"], ["i", "r"], ["i", "p"], ["r", "p"]]) {
    const all = { v: 12, i: 0.5, r: 24, p: 6 }, got = T.ohmsLaw({ [a]: all[a], [b]: all[b] });
    for (const k in all) near(got[k], all[k]);
  }
  near(T.divider({ vin: 10, r1: 1e3, r2: 1e3 }).vout, 5); near(T.divider({ vin: 10, r1: 1e3, r2: 2e3, load: 2e3 }).vout, 5);
  const p = T.dividerPairs(5, 3.3)[0]; near(5 * p.r2 / (p.r1 + p.r2), 3.3, 0.01);
  const l = T.ledResistor({ vs: 5, vf: 2, i: 0.02 }); near(l.r, 150); near(l.standard, 150); assert.equal(T.ledResistor({ vs: 9, vf: 2, i: 0.02 }).standard, 390);
  near(T.rc({ r: 1e3, c: 1e-6 }).fc, 159.15494309189535); near(T.rc({ r: 1e3, c: 1e-6, vf: 5, t: 1e-3 }).vt, 5 * (1 - Math.exp(-1)));
  const r = T.rlc({ r: 10, l: 1e-3, c: 1e-7 }); near(r.f0, 15915.494309189535); near(r.q, 10); near(r.bandwidth, r.f0 / r.q);
  assert.equal(T.rlc({ r: 200, l: 1e-3, c: 1e-7 }).damping, "critically damped");
  near(T.timer555({ r1: 1e3, r2: 1e3, c: 1e-6 }).freq, 480.898, 1e-5); near(T.timer555({ r1: 1e3, r2: 1e3, c: 1e-6 }).duty, 200 / 3);
  near(T.opamp({ kind: "inverting", rf: 1e4, rin: 1e3 }).gain, -10);
});
test("cache layout and simulation", () => {
  const L = T.cacheLayout({ addrBits: 32, size: 32768, block: 64, ways: 4 }); assert.deepEqual([L.tag, L.index, L.offset], [19, 7, 6]);
  assert.throws(() => T.cacheLayout({ addrBits: 32, size: 1000, block: 64, ways: 1 }));
  const words = (a) => a.map((x) => x * 4), cfg = { addrBits: 32, size: 32, block: 4, ways: 1 };  // 8 one-word blocks
  const s = T.cacheSim(cfg, words([22, 26, 22, 26, 16, 3, 16, 18, 16]));                          // Patterson & Hennessy 5.3
  assert.deepEqual(s.steps.map((x) => +x.hit), [0, 0, 1, 1, 0, 0, 1, 0, 1]);
  const c = T.cacheSim(cfg, words([0, 8, 0, 8])); assert.deepEqual(c.steps.map((x) => x.why), ["compulsory", "compulsory", "conflict", "conflict"]);
  assert.equal(T.cacheSim({ ...cfg, ways: 2 }, words([0, 8, 0, 8])).hits, 2);
  near(T.amat([{ hit: 1, missRate: 0.05 }, { hit: 10, missRate: 0.2 }], 100), 2.5);
  near(T.amdahl(0.8, 4).overall, 2.5); near(T.cpuTime({ instructions: 1e9, cpi: 2, hz: 4e9 }).seconds, 0.5);
});
test("units", () => {
  near(T.convert("Length", 1, "mi", "km"), 1.609344); near(T.convert("Temperature", -40, "°F", "°C"), -40); near(T.convert("Temperature", 100, "°C", "K"), 373.15);
  near(T.convert("Volume", 1, "gal", "L"), 3.785411784); near(T.convert("Pressure", 1, "atm", "psi"), 14.695948775513, 1e-10); near(T.convert("Power", 1, "hp", "W"), 745.6998715822702);
  near(T.convert("Data size", 1, "GiB", "MB"), 1073.741824); near(T.convert("Mass", 1, "slug", "kg"), 14.593902937206364); near(T.convert("Frequency", 60, "rpm", "Hz"), 1);
});
test("GPA and course projections", () => {
  near(T.gpa([{ credits: 4, grade: "A" }, { credits: 3, grade: "B+" }, { credits: 1, grade: "S" }]).gpa, (16 + 9.999) / 7);
  const n = T.gpaNeeded([{ credits: 60, grade: "B" }], 60, 3.5); near(n.needed, 4); assert.ok(n.reachable);
  assert.equal(T.letterFor(89.99), "B+"); assert.equal(T.letterFor(90), "A-"); assert.equal(T.letterFor(12), "F");
  const p = T.projectCourse([{ weight: 60, score: 80 }, { weight: 40, score: null }]);
  near(p.current, 80); near(p.projected, 80); near(p.needed["B+"], 97.5, 1e-6); assert.equal(p.needed.A, null); assert.equal(p.needed.F, undefined);
  const items = [{ weight: 10, score: 50, category: "HW" }, { weight: 10, score: 100, category: "HW" }, { weight: 80, score: 90 }];
  near(T.projectCourse(items).current, 87); near(T.projectCourse(items, [{ name: "HW", drop_lowest: 1 }]).current, 92);
});
