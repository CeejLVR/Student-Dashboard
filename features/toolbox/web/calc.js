/* Calculator engine for the Toolbox and Grades pages: pure functions, no DOM, no network, no eval.
   Sets globalThis.ToolCalc in the browser; tests/toolbox_calc.test.cjs loads it with node.
   Integers and floating-point formats use BigInt so results are exact, not "close enough". */
"use strict";
(function (root) {

/* ================================================================ Number bases */
const DIGITS = "0123456789abcdefghijklmnopqrstuvwxyz";
const mask = (w) => (1n << BigInt(w)) - 1n;

/* Text in a base (2 to 36) to BigInt. Accepts a sign, spaces, underscores and 0x / 0b / 0o prefixes. */
function parseBase(text, base) {
  let s = String(text).trim().toLowerCase().replace(/[\s_,]/g, "").replace(/^\u2212/, "-");
  let neg = false;
  if (/^[+-]/.test(s)) { neg = s[0] === "-"; s = s.slice(1); }
  const prefix = { 16: "0x", 2: "0b", 8: "0o" }[base];
  if (prefix && s.startsWith(prefix)) s = s.slice(2);
  if (!s) throw new Error("Enter a number");
  let v = 0n;
  for (const ch of s) {
    const d = DIGITS.indexOf(ch);
    if (d < 0 || d >= base) throw new Error(`"${ch}" is not a base-${base} digit`);
    v = v * BigInt(base) + BigInt(d);
  }
  return neg ? -v : v;
}
const toSigned = (raw, w) => (raw >> BigInt(w - 1) & 1n ? raw - (1n << BigInt(w)) : raw);
const group = (s, n) => s.replace(new RegExp(`\\B(?=(.{${n}})+$)`, "g"), " ");

/* Every view of one w-bit word. `fits` is false when the value needed more bits and was cut down. */
function wordViews(value, w) {
  if (!(Number.isInteger(w) && w >= 1 && w <= 128)) throw new Error("Width must be 1 to 128 bits");
  const v = BigInt(value), raw = v & mask(w);
  const lo = -(1n << BigInt(w - 1)), hi = mask(w);
  const bytes = [];
  for (let i = Math.ceil(w / 8) - 1; i >= 0; i--) bytes.push(Number(raw >> BigInt(8 * i) & 255n));
  return {
    width: w, raw, fits: v >= lo && v <= hi,
    unsigned: raw.toString(), signed: toSigned(raw, w).toString(),
    bin: raw.toString(2).padStart(w, "0"), binGrouped: group(raw.toString(2).padStart(w, "0"), 4),
    hex: raw.toString(16).toUpperCase().padStart(Math.ceil(w / 4), "0"),
    oct: raw.toString(8),
    onesComplement: (raw ^ mask(w)).toString(2).padStart(w, "0"),
    negated: (-raw & mask(w)).toString(2).padStart(w, "0"),
    ascii: bytes.map((b) => (b >= 32 && b < 127 ? String.fromCharCode(b) : "\u00b7")).join(""),
    bytes,
  };
}

/* w-bit ALU: result plus the flags a processor would set. Sub's carry follows a + ~b + 1 (1 = no borrow). */
function alu(op, a, b, w) {
  const m = mask(w);
  a = BigInt(a) & m; b = BigInt(b) & m;
  const n = Number(b);
  if (["shl", "shr", "sar"].includes(op) && b >= BigInt(w)) throw new Error(`Shift amount must be 0 to ${w - 1}`);
  let r, carry = null, overflow = null;
  const add = (x, y, c) => {
    const full = x + y + c, res = full & m, s = BigInt(w - 1);
    carry = Number(full >> BigInt(w));
    overflow = Number((x >> s & 1n) === (y >> s & 1n) && (res >> s & 1n) !== (x >> s & 1n));
    return res;
  };
  switch (op) {
    case "add": r = add(a, b, 0n); break;
    case "sub": r = add(a, b ^ m, 1n); break;
    case "and": r = a & b; break;
    case "or": r = a | b; break;
    case "xor": r = a ^ b; break;
    case "nor": r = (a | b) ^ m; break;
    case "not": r = a ^ m; break;
    case "shl": r = a << BigInt(n) & m; break;
    case "shr": r = a >> BigInt(n); break;
    case "sar": r = toSigned(a, w) >> BigInt(n) & m; break;
    default: throw new Error("Unknown operation");
  }
  return { raw: r, carry, overflow, zero: Number(r === 0n), negative: Number(r >> BigInt(w - 1) & 1n) };
}

/* ================================================================ IEEE 754 */
const FLOATS = {
  half: { name: "Half (16-bit)", e: 5, m: 10 }, bfloat: { name: "bfloat16", e: 8, m: 7 },
  single: { name: "Single (32-bit)", e: 8, m: 23 }, double: { name: "Double (64-bit)", e: 11, m: 52 },
};
function checkFmt(f) {
  if (!(Number.isInteger(f.e) && Number.isInteger(f.m) && f.e >= 2 && f.e <= 15 && f.m >= 1 && f.m <= 112))
    throw new Error("Exponent must be 2 to 15 bits and fraction 1 to 112 bits");
}
const bitLen = (n) => (n === 0n ? 0 : n.toString(2).length);

/* "-1.5e-3", "3/8", "0.1", "inf", "nan" to an exact fraction. */
function parseExact(text) {
  const s = String(text).trim().replace(/\u2212/g, "-").replace(/[\s_]/g, "");
  if (/^[+-]?(inf|infinity|\u221e)$/i.test(s)) return { neg: s[0] === "-", inf: true };
  if (/^[+-]?nan$/i.test(s)) return { nan: true };
  const part = (t) => {
    const m = /^([+-]?)(\d*)(?:\.(\d*))?(?:e([+-]?\d+))?$/i.exec(t);
    if (!m || !((m[2] || "") + (m[3] || ""))) throw new Error("Enter a decimal such as -6.625, 1e-3 or 3/8");
    const exp = Number(m[4] || 0) - (m[3] || "").length;
    if (Math.abs(exp) > 6000) throw new Error("That exponent is too large");
    let n = BigInt((m[2] || "") + (m[3] || "")), d = 1n;
    if (exp >= 0) n *= 10n ** BigInt(exp); else d = 10n ** BigInt(-exp);
    return { neg: m[1] === "-", n, d };
  };
  const bits = s.split("/");
  if (bits.length > 2) throw new Error("Use one / at most");
  const a = part(bits[0]);
  if (bits.length === 1) return a;
  const b = part(bits[1]);
  if (b.n === 0n) throw new Error("Cannot divide by zero");
  return { neg: a.neg !== b.neg, n: a.n * b.d, d: a.d * b.n };
}

/* Exact fraction to bits with round-half-to-even, the IEEE default. */
function encodeFloat(x, fmt) {
  checkFmt(fmt);
  const E = BigInt(fmt.e), M = BigInt(fmt.m), bias = (1 << (fmt.e - 1)) - 1;
  const expMax = (1n << E) - 1n, sign = x.neg ? 1n << (E + M) : 0n;
  if (x.nan) return expMax << M | 1n << (M - 1n);
  if (x.inf) return sign | expMax << M;
  if (x.n === 0n) return sign;
  let e = bitLen(x.n) - bitLen(x.d);                       // floor(log2) or one more
  const below = e >= 0 ? x.n < x.d << BigInt(e) : x.n << BigInt(-e) < x.d;
  if (below) e--;
  e = Math.max(e, 1 - bias);
  const sh = fmt.m - e;                                    // significand = x * 2^sh, rounded
  let n = x.n, d = x.d;
  if (sh >= 0) n <<= BigInt(sh); else d <<= BigInt(-sh);
  let q = n / d;
  const r2 = (n % d) * 2n;
  if (r2 > d || (r2 === d && q & 1n)) q++;
  if (q >> (M + 1n)) { q >>= 1n; e++; }
  if (e > bias) return sign | expMax << M;
  const biased = q >> M ? BigInt(e + bias) : 0n;
  return sign | biased << M | q & mask(fmt.m);
}

/* m * 2^e written out in full. */
function exactDecimal(m, e) {
  if (e >= 0) return (m << BigInt(e)).toString();
  const s = (m * 5n ** BigInt(-e)).toString().padStart(-e + 1, "0");
  const frac = s.slice(e).replace(/0+$/, "");
  return s.slice(0, e) + (frac ? `.${frac}` : "");
}

function decodeFloat(raw, fmt) {
  checkFmt(fmt);
  const w = 1 + fmt.e + fmt.m, bias = (1 << (fmt.e - 1)) - 1;
  raw = BigInt(raw);
  if (raw < 0n || raw > mask(w)) throw new Error(`That is more than ${w} bits`);
  const bits = raw.toString(2).padStart(w, "0");
  const sign = Number(bits[0]), biased = parseInt(bits.slice(1, 1 + fmt.e), 2), frac = raw & mask(fmt.m);
  const top = (1 << fmt.e) - 1;
  const out = { bits, sign, expBits: bits.slice(1, 1 + fmt.e), fracBits: bits.slice(1 + fmt.e), biased, bias, width: w,
    hex: raw.toString(16).toUpperCase().padStart(Math.ceil(w / 4), "0"), raw };
  const sg = sign ? "-" : "";
  if (biased === top) {
    const kind = frac ? (frac >> BigInt(fmt.m - 1) ? "quiet NaN" : "signaling NaN") : "infinity";
    return { ...out, kind, exact: frac ? "NaN" : `${sg}\u221e`, shortest: frac ? "NaN" : `${sg}\u221e`, exponent: null };
  }
  if (biased === 0 && frac === 0n) return { ...out, kind: "zero", exact: `${sg}0`, shortest: `${sg}0`, exponent: null };
  const sub = biased === 0, exponent = sub ? 1 - bias : biased - bias;
  const sig = sub ? frac : frac | 1n << BigInt(fmt.m);
  const pow = exponent - fmt.m;
  const exact = sg + exactDecimal(sig, pow);
  return { ...out, kind: sub ? "subnormal" : "normal", exponent, sig, pow, exact,
    significand: exactDecimal(sig, -fmt.m), shortest: shortest(raw, exact, fmt) };
}
/* Fewest digits that still round back to the same bits. */
function shortest(raw, exact, fmt) {
  const neg = exact[0] === "-", s = neg ? exact.slice(1) : exact;
  const [ip, fp = ""] = s.split(".");
  const all = (ip + fp).replace(/^0+/, "");
  const lead = ip !== "0" ? ip.length : -/^0*/.exec(fp)[0].length;   // value = 0.all * 10^lead
  for (let p = 1; p <= Math.min(all.length, 36); p++) {
    let d = BigInt(all.slice(0, p));
    if (Number(all[p] || 0) >= 5) d++;
    const txt = `${neg ? "-" : ""}${d}e${lead - p}`;
    if (encodeFloat(parseExact(txt), fmt) === raw) return sciText(neg, d.toString(), lead - p);
  }
  return exact;
}
function sciText(neg, digits, exp) {
  const z = /0*$/.exec(digits)[0].length;
  digits = digits.slice(0, digits.length - z) || "0"; exp += z;
  const point = digits.length + exp;                        // position of the decimal point
  let out;
  if (point > 21 || point < -6) out = digits[0] + (digits.length > 1 ? `.${digits.slice(1)}` : "") + `e${point - 1}`;
  else if (exp >= 0) out = digits + "0".repeat(exp);
  else if (point > 0) out = `${digits.slice(0, point)}.${digits.slice(point)}`;
  else out = `0.${"0".repeat(-point)}${digits}`;
  return (neg ? "-" : "") + out;
}
/* Decimal in, everything out: fields, exact stored value and the relative rounding error. */
function floatFromText(text, fmt) {
  const x = parseExact(text), raw = encodeFloat(x, fmt), out = decodeFloat(raw, fmt);
  if (x.n !== undefined && x.n !== 0n && (out.kind === "normal" || out.kind === "subnormal")) {
    let sn = out.sig, sd = 1n;
    if (out.pow >= 0) sn <<= BigInt(out.pow); else sd <<= BigInt(-out.pow);
    const num = sn * x.d - x.n * sd, den = sd * x.n;
    out.isExact = num === 0n;
    const abs = num < 0n ? -num : num;
    const k = Math.max(0, bitLen(den) - bitLen(abs) + 60);   // keep 60 good bits, then scale back
    out.relError = num === 0n ? 0 : Number((abs << BigInt(k)) / den) * 2 ** -k;
  } else if (x.n !== undefined) {
    out.isExact = x.n === 0n;
    out.relError = x.n === 0n ? 0 : (out.kind === "zero" ? 1 : Infinity);
  }
  return out;
}

/* ================================================================ Boolean algebra */
const BOOL_WORDS = { AND: "&", OR: "+", NOT: "!", XOR: "^", XNOR: "=", NAND: "%", NOR: "-" };
function boolTokens(text) {
  let s = String(text).toUpperCase().replace(/\b(AND|OR|NOT|XOR|XNOR|NAND|NOR)\b/g, (w) => ` ${BOOL_WORDS[w]} `);
  s = s.replace(/&&/g, "&").replace(/\|\|/g, "+").replace(/[|\u2228]/g, "+").replace(/[*\u00b7.\u2227]/g, "&")
    .replace(/[~\u00ac]/g, "!").replace(/\u2295/g, "^").replace(/\u2299/g, "=").replace(/[\u2019\u2032`]/g, "'");
  const out = [];
  const re = /\s*([A-Z][0-9]*|[01]|[()&+!^=%\-'])/gy;
  let pos = 0, m;
  while ((m = re.exec(s))) { out.push(m[1]); pos = re.lastIndex; }
  if (s.slice(pos).trim()) throw new Error(`Can't read "${s.slice(pos).trim()[0]}"`);
  return out;
}
/* NOT binds tightest, then AND (also AB or A(B+C)), then XOR, then OR. Returns { vars, fn(assignment) }. */
function parseBool(text) {
  const t = boolTokens(text);
  if (!t.length) throw new Error("Enter an expression such as AB + C'D");
  let i = 0;
  const vars = new Set();
  const level = (next, ops) => () => {
    let a = next();
    while (t[i] in ops) { const f = ops[t[i++]], x = a, y = next(); a = (v) => f(x(v), y(v)); }
    return a;
  };
  const primary = () => {
    const k = t[i++];
    let a;
    if (k === undefined) throw new Error("The expression ends too early");
    if (k === "!") { const x = primary(); return (v) => 1 - x(v); }
    if (k === "(") { a = or(); if (t[i++] !== ")") throw new Error("Missing )"); }
    else if (k === "0" || k === "1") a = () => +k;
    else if (/^[A-Z]/.test(k)) { vars.add(k); a = (v) => v[k]; }
    else throw new Error(`Unexpected "${k}"`);
    while (t[i] === "'") { i++; const x = a; a = (v) => 1 - x(v); }
    return a;
  };
  const and = () => {
    let a = primary();
    for (;;) {
      const k = t[i];
      if (k === "&" || k === "%") { i++; const x = a, y = primary(); a = k === "&" ? (v) => x(v) & y(v) : (v) => 1 - (x(v) & y(v)); }
      else if (k !== undefined && /^([A-Z(!01])/.test(k)) { const x = a, y = primary(); a = (v) => x(v) & y(v); }
      else return a;
    }
  };
  const xor = level(and, { "^": (a, b) => a ^ b, "=": (a, b) => 1 - (a ^ b) });
  const or = level(xor, { "+": (a, b) => a | b, "-": (a, b) => 1 - (a | b) });
  const fn = or();
  if (i < t.length) throw new Error(t[i] === ")" ? "Extra )" : `Unexpected "${t[i]}"`);
  return { vars: sortVars([...vars]), fn };
}
const sortVars = (v) => v.sort((a, b) => a[0].localeCompare(b[0]) || (Number(a.slice(1) || -1) - Number(b.slice(1) || -1)));
/* Output column over `vars`, first variable most significant. */
function truthTable(parsed, vars = parsed.vars) {
  const n = vars.length, out = [];
  if (n > 8) throw new Error("Up to 8 variables");
  for (let r = 0; r < 1 << n; r++) {
    const a = {};
    vars.forEach((v, k) => { a[v] = r >> (n - 1 - k) & 1; });
    out.push(parsed.fn(a));
  }
  return out;
}

/* Quine-McCluskey prime implicants. An implicant is { v, d }: d marks the variables that dropped out. */
function primes(n, on, dc) {
  let cur = new Map([...on, ...dc].map((m) => [`${m}|0`, { v: m, d: 0 }]));
  const out = [];
  while (cur.size) {
    const next = new Map(), used = new Set(), list = [...cur.values()];
    for (const a of list) for (let b = 0; b < n; b++) {
      const bit = 1 << b;
      if (a.d & bit || a.v & bit) continue;
      const mate = `${a.v | bit}|${a.d}`;
      if (cur.has(mate)) { used.add(`${a.v}|${a.d}`); used.add(mate); next.set(`${a.v}|${a.d | bit}`, { v: a.v, d: a.d | bit }); }
    }
    for (const a of list) if (!used.has(`${a.v}|${a.d}`)) out.push(a);
    cur = next;
  }
  return out;
}
const covers = (p, m) => (m & ~p.d) === p.v;
const popcount = (x) => { let c = 0; for (; x; x &= x - 1) c++; return c; };

/* Fewest terms, then fewest literals. Exact (branch and bound) unless the search limit is hit. */
function minimize(n, on, dc = []) {
  if (n > 6) throw new Error("Simplifying works up to 6 variables");
  on = [...new Set(on)]; dc = [...new Set(dc)].filter((m) => !on.includes(m));
  if (!on.length) return { terms: [], essential: [], primes: [], minimal: true };
  const ps = primes(n, on, dc), lits = (p) => n - popcount(p.d);
  const cost = (sel) => sel.length * 100 + sel.reduce((s, p) => s + lits(p), 0);
  const essential = ps.filter((p) => on.some((m) => covers(p, m) && ps.filter((q) => covers(q, m)).length === 1));
  const left = on.filter((m) => !essential.some((p) => covers(p, m)));
  let best = null, bestCost = Infinity, steps = 0;
  const cheapest = Math.min(...ps.map(lits));
  const go = (todo, sel, c) => {
    if (steps++ > 300000) return;
    if (!todo.length) { if (c < bestCost) { best = sel; bestCost = c; } return; }
    const reach = Math.max(...ps.map((p) => todo.filter((m) => covers(p, m)).length));
    if (c + Math.ceil(todo.length / reach) * (100 + cheapest) >= bestCost) return;
    let pick = null;                                        // hardest minterm first
    for (const m of todo) { const o = ps.filter((p) => covers(p, m)); if (!pick || o.length < pick.length) pick = o; }
    pick.sort((a, b) => todo.filter((m) => covers(b, m)).length - todo.filter((m) => covers(a, m)).length || lits(a) - lits(b));
    for (const p of pick) go(todo.filter((m) => !covers(p, m)), [...sel, p], c + 100 + lits(p));
  };
  go(left, essential, cost(essential));
  return { terms: best, essential, primes: ps, minimal: steps <= 300000 };
}
function termText(p, vars, pos = false) {
  const n = vars.length, parts = [];
  vars.forEach((name, k) => {
    const bit = 1 << (n - 1 - k);
    if (!(p.d & bit)) parts.push(name + ((p.v & bit ? 1 : 0) === (pos ? 1 : 0) ? "'" : ""));
  });
  if (!pos) return parts.join(vars.some((v) => v.length > 1) ? "\u00b7" : "") || "1";
  return parts.length ? `(${parts.join(" + ")})` : "0";
}
/* Full analysis from a list of minterms and don't-cares. */
function analyzeLogic(vars, on, dc = []) {
  const n = vars.length, size = 1 << n;
  for (const m of [...on, ...dc]) if (!(Number.isInteger(m) && m >= 0 && m < size)) throw new Error(`${m} is outside 0 to ${size - 1} for ${n} variables`);
  const off = [];
  for (let m = 0; m < size; m++) if (!on.includes(m) && !dc.includes(m)) off.push(m);
  const s = minimize(n, on, dc), p = minimize(n, off, dc);
  for (const r of [s, p]) r.terms = [...r.terms].sort((a, b) => a.d - b.d || b.v - a.v);
  return {
    vars, on: [...on].sort((a, b) => a - b), dc: [...dc].sort((a, b) => a - b), off,
    sop: on.length ? s.terms.map((t) => termText(t, vars)).join(" + ") : "0",
    pos: off.length ? p.terms.map((t) => termText(t, vars, true)).join("") : "1",
    sopTerms: s.terms, essential: s.essential, primes: s.primes, minimal: s.minimal && p.minimal,
  };
}
const GRAY = { 1: [0, 1], 2: [0, 1, 3, 2], 0: [0] };
/* K-map cells as minterm numbers. 5 and 6 variables become 2 or 4 maps on the leading variables. */
function kmap(n) {
  if (n < 2 || n > 6) return null;
  const extra = Math.max(0, n - 4), rowBits = Math.floor((n - extra) / 2), colBits = n - extra - rowBits;
  return { extra, rowBits, colBits, rows: GRAY[rowBits], cols: GRAY[colBits],
    maps: Array.from({ length: 1 << extra }, (_, k) => GRAY[rowBits].map((r) => GRAY[colBits].map((c) => k << (n - extra) | r << colBits | c))) };
}
/* Same function? If not, the first input where they differ. */
function compareLogic(a, b) {
  const pa = parseBool(a), pb = parseBool(b), vars = sortVars([...new Set([...pa.vars, ...pb.vars])]);
  const ta = truthTable(pa, vars), tb = truthTable(pb, vars), at = ta.findIndex((v, i) => v !== tb[i]);
  if (at < 0) return { equal: true, vars };
  return { equal: false, vars, at, a: ta[at], b: tb[at], input: vars.map((v, k) => `${v}=${at >> (vars.length - 1 - k) & 1}`).join(", ") };
}

/* ================================================================ Scientific calculator (complex numbers) */
const C = (re, im = 0) => ({ re, im });
const cAdd = (a, b) => C(a.re + b.re, a.im + b.im), cSub = (a, b) => C(a.re - b.re, a.im - b.im);
const cMul = (a, b) => (a.im === 0 && b.im === 0 ? C(a.re * b.re) : C(a.re * b.re - a.im * b.im, a.re * b.im + a.im * b.re));
const cAbs = (a) => (a.im === 0 ? Math.abs(a.re) : Math.hypot(a.re, a.im));
const isZero = (a) => a.re === 0 && a.im === 0;
function cDiv(a, b) {
  if (isZero(b)) throw new Error("Division by zero");
  if (b.im === 0) return C(a.re / b.re, a.im / b.re);
  if (Math.abs(b.re) >= Math.abs(b.im)) { const r = b.im / b.re, d = b.re + b.im * r; return C((a.re + a.im * r) / d, (a.im - a.re * r) / d); }
  const r = b.re / b.im, d = b.re * r + b.im; return C((a.re * r + a.im) / d, (a.im * r - a.re) / d);
}
const cExp = (a) => (a.im === 0 ? C(Math.exp(a.re)) : C(Math.exp(a.re) * Math.cos(a.im), Math.exp(a.re) * Math.sin(a.im)));
function cLn(a) { if (isZero(a)) throw new Error("log of 0 is undefined"); return C(Math.log(cAbs(a)), Math.atan2(a.im, a.re)); }
function cSqrt(a) {
  if (a.im === 0) return a.re >= 0 ? C(Math.sqrt(a.re)) : C(0, Math.sqrt(-a.re));
  const r = cAbs(a), re = Math.sqrt((r + a.re) / 2), im = Math.sqrt((r - a.re) / 2);
  return C(re, a.im < 0 ? -im : im);
}
function cPow(a, b) {
  if (isZero(a)) { if (b.re === 0 && b.im === 0) return C(1); if (b.re > 0) return C(0); throw new Error("0 to a negative power is undefined"); }
  if (a.im === 0 && b.im === 0 && (a.re > 0 || Number.isInteger(b.re))) return C(Math.pow(a.re, b.re));
  if (b.im === 0 && Number.isInteger(b.re) && Math.abs(b.re) <= 64) {
    let r = C(1); for (let k = 0; k < Math.abs(b.re); k++) r = cMul(r, a);
    return b.re < 0 ? cDiv(C(1), r) : r;
  }
  return cExp(cMul(b, cLn(a)));
}
const cPar = (a, b) => (isZero(a) || isZero(b) ? C(0) : cDiv(cMul(a, b), cAdd(a, b)));
const cPolar = (r, deg) => { const [c, s] = trigDeg(deg); return C(r * c, r * s); };
/* cos and sin of degrees, exact at multiples of 90 */
function trigDeg(d) {
  const q = ((d % 360) + 360) % 360;
  if (q % 90 === 0) return [[1, 0], [0, 1], [-1, 0], [0, -1]][q / 90];
  const x = q * Math.PI / 180; return [Math.cos(x), Math.sin(x)];
}
/* sin(pi) should read 0, not 1.2e-16; tiny inputs keep their tiny answers. */
const snap = (v, x) => (Math.abs(x) > 0.1 && Math.abs(v) < 1e-15 * Math.max(1, Math.abs(x)) ? 0 : v);

const PREFIX = { T: 1e12, G: 1e9, M: 1e6, k: 1e3, K: 1e3, m: 1e-3, u: 1e-6, "\u00b5": 1e-6, "\u03bc": 1e-6, n: 1e-9, p: 1e-12, f: 1e-15 };
const PEXP = { T: 12, G: 9, M: 6, k: 3, K: 3, m: -3, u: -6, "\u00b5": -6, "\u03bc": -6, n: -9, p: -12, f: -15 };
const scaled = (digits, prefix) => { const [d, e = 0] = digits.split(/e/i); return Number(`${d}e${Number(e) + (prefix ? PEXP[prefix] : 0)}`); };
const CONSTANTS = { pi: Math.PI, "\u03c0": Math.PI, e: Math.E, c0: 299792458, qe: 1.602176634e-19, kB: 1.380649e-23,
  hP: 6.62607015e-34, eps0: 8.8541878188e-12, mu0: 1.25663706127e-6, g0: 9.80665, NA: 6.02214076e23, Rgas: 8.31446261815324 };
const RESERVED = new Set(["pi", "\u03c0", "e", "i", "j"]);

const real = (a, what) => { if (a.im !== 0) throw new Error(`${what} needs a real number`); return a.re; };
const whole = (a, what) => { const x = real(a, what); if (!Number.isInteger(x)) throw new Error(`${what} needs whole numbers`); return x; };
function fact(n) {
  if (!Number.isInteger(n) || n < 0) throw new Error("Factorial needs a whole number, 0 or more");
  if (n > 170) throw new Error("Factorial is too large past 170!");
  let r = 1n; for (let k = 2n; k <= BigInt(n); k++) r *= k; return Number(r);
}
function perm(n, r, div) {
  if (n < 0 || r < 0) throw new Error("nCr and nPr need numbers 0 or more");
  if (r > n) return 0;
  if (div) r = Math.min(r, n - r);
  if (r > 5000) throw new Error("Those numbers are too large");
  let a = 1n, b = 1n; for (let k = 0; k < r; k++) { a *= BigInt(n - k); if (div) b *= BigInt(k + 1); }
  return Number(a / b);
}
const gcd = (a, b) => { a = Math.abs(a); b = Math.abs(b); while (b) [a, b] = [b, a % b]; return a; };

function funcs(deg) {
  const inA = (x) => (deg ? x * Math.PI / 180 : x), outA = (x) => (deg ? x * 180 / Math.PI : x);
  const sincos = (a) => {
    if (a.im !== 0) {
      const x = inA(a.re), y = inA(a.im);
      return [C(Math.cos(x) * Math.cosh(y), -Math.sin(x) * Math.sinh(y)), C(Math.sin(x) * Math.cosh(y), Math.cos(x) * Math.sinh(y))];
    }
    if (deg) return trigDeg(a.re).map((v) => C(v));
    return [C(snap(Math.cos(a.re), a.re)), C(snap(Math.sin(a.re), a.re))];
  };
  const inv = (name, f, ok) => (a) => { const x = real(a, name); if (!ok(x)) throw new Error(`${name} is undefined for ${x}`); return C(outA(f(x))); };
  const re1 = (name, f) => (a) => { const v = f(real(a, name)); if (Number.isNaN(v)) throw new Error(`${name} is undefined there`); return C(v); };
  const tan = (a) => { const [c, s] = sincos(a); if (isZero(c)) throw new Error("tan is undefined there"); return cDiv(s, c); };
  const unit = (x) => x >= -1 && x <= 1;
  const F = {
    sin: [1, (a) => sincos(a)[1]], cos: [1, (a) => sincos(a)[0]], tan: [1, tan],
    asin: [1, inv("asin", Math.asin, unit)], acos: [1, inv("acos", Math.acos, unit)], atan: [1, inv("atan", Math.atan, () => true)],
    atan2: [2, (y, x) => C(outA(Math.atan2(real(y, "atan2"), real(x, "atan2"))))],
    sinh: [1, re1("sinh", Math.sinh)], cosh: [1, re1("cosh", Math.cosh)], tanh: [1, re1("tanh", Math.tanh)],
    asinh: [1, re1("asinh", Math.asinh)], acosh: [1, re1("acosh", Math.acosh)], atanh: [1, re1("atanh", Math.atanh)],
    exp: [1, cExp], ln: [1, cLn],
    log: [[1, 2], (a, b) => (b ? cDiv(cLn(a), cLn(b)) : a.im === 0 && a.re > 0 ? C(Math.log10(a.re)) : cDiv(cLn(a), C(Math.LN10)))],
    log2: [1, (a) => (a.im === 0 && a.re > 0 ? C(Math.log2(a.re)) : cDiv(cLn(a), C(Math.LN2)))],
    sqrt: [1, cSqrt], cbrt: [1, re1("cbrt", Math.cbrt)], abs: [1, (a) => C(cAbs(a))],
    arg: [1, (a) => C(outA(Math.atan2(a.im, a.re)))], re: [1, (a) => C(a.re)], im: [1, (a) => C(a.im)], conj: [1, (a) => C(a.re, a.im === 0 ? 0 : -a.im)],
    floor: [1, re1("floor", Math.floor)], ceil: [1, re1("ceil", Math.ceil)],
    round: [[1, 2], (a, b) => { const k = b ? whole(b, "round") : 0; return C(Number(`${Math.round(Number(`${real(a, "round")}e${k}`))}e${-k}`)); }],
    min: [[1, 99], (...v) => C(Math.min(...v.map((a) => real(a, "min"))))], max: [[1, 99], (...v) => C(Math.max(...v.map((a) => real(a, "max"))))],
    mean: [[1, 99], (...v) => cDiv(v.reduce(cAdd), C(v.length))],
    std: [[2, 99], (...v) => { const x = v.map((a) => real(a, "std")), m = x.reduce((p, q) => p + q) / x.length; return C(Math.sqrt(x.reduce((p, q) => p + (q - m) ** 2, 0) / (x.length - 1))); }],
    ncr: [2, (n, r) => C(perm(whole(n, "nCr"), whole(r, "nCr"), true))], npr: [2, (n, r) => C(perm(whole(n, "nPr"), whole(r, "nPr"), false))],
    fact: [1, (a) => C(fact(real(a, "Factorial")))],
    gcd: [[2, 99], (...v) => C(v.map((a) => whole(a, "gcd")).reduce(gcd))],
    lcm: [[2, 99], (...v) => C(v.map((a) => whole(a, "lcm")).reduce((a, b) => (a && b ? Math.abs(a / gcd(a, b) * b) : 0)))],
    mod: [2, (a, b) => { const x = real(a, "mod"), y = real(b, "mod"); if (!y) throw new Error("Division by zero"); return C(((x % y) + y) % y); }],
    hypot: [[2, 99], (...v) => C(Math.hypot(...v.map((a) => real(a, "hypot"))))],
    db: [1, (a) => { const m = cAbs(a); if (!m) throw new Error("dB of 0 is undefined"); return C(20 * Math.log10(m)); }],
    fromdb: [1, re1("fromdb", (x) => 10 ** (x / 20))],
    par: [[1, 99], (...v) => v.reduce(cPar)],
    rad: [1, re1("rad", (x) => x * Math.PI / 180)], deg: [1, re1("deg", (x) => x * 180 / Math.PI)],
  };
  return F;
}

function calcTokens(text) {
  const s = String(text).replace(/\u2212/g, "-").replace(/[\u00d7\u00b7]/g, "*").replace(/\u00f7/g, "/").replace(/\*\*/g, "^");
  const out = [];
  let i = 0;
  while (i < s.length) {
    const r = s.slice(i);
    let m;
    if ((m = /^\s+/.exec(r))) { i += m[0].length; continue; }
    if ((m = /^0(?:x[0-9a-f]+|b[01]+|o[0-7]+)(?![\w.])/i.exec(r))) out.push({ t: "num", v: C(Number(m[0])) });
    else if ((m = /^(\d+)([TGMkKmu\u00b5\u03bcnpfR])(\d+)(?![\w.])/.exec(r))) out.push({ t: "num", v: C(scaled(`${m[1]}.${m[3]}`, m[2] === "R" ? "" : m[2])) });  // 4k7
    else if ((m = /^((?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)(?:([TGMkKmu\u00b5\u03bcnpf])(?=\u03a9|$|[^\w\u00b5\u03bc\u03c0]))?\u03a9?/.exec(r))) out.push({ t: "num", v: C(scaled(m[1], m[2])) });
    else if ((m = /^[A-Za-z\u03c0_][A-Za-z0-9_]*/.exec(r))) out.push({ t: "id", v: m[0] });
    else if ((m = /^(\|\||\u2225|[-+*/^!%(),=\u2220@\u221a])/.exec(r))) out.push({ t: { "\u2225": "||", "@": "\u2220" }[m[0]] || m[0] });
    else throw new Error(`Can't read "${r[0]}"`);
    i += m[0].length;
  }
  return out;
}

/* Evaluate one line. `vars` maps names to complex values; "x = 3" returns { name: "x", value } for the caller
   to store. Precedence, loosest first: + -, then * / and modulo, then || (parallel), sign, angle, power. */
function evaluate(text, { deg = false, vars = {} } = {}) {
  const t = calcTokens(text), F = funcs(deg);
  let i = 0, depth = 0, name = null;
  if (!t.length) throw new Error("Type something to calculate");
  if (t[0].t === "id" && t[1]?.t === "=") {
    name = t[0].v; i = 2;
    if (RESERVED.has(name) || name === "ans" || Object.hasOwn(F, name.toLowerCase())) throw new Error(`"${name}" is built in, pick another name`);
  }
  const at = (k) => t[i]?.t === k, startsValue = () => t[i] && ["num", "id", "(", "\u221a"].includes(t[i].t);
  const expect = (k) => { if (!at(k)) throw new Error(t[i] ? `Expected "${k}"` : `Missing "${k}"`); i++; };
  function add() {
    if (++depth > 200) throw new Error("Too many nested brackets");
    let a = mul();
    while (at("+") || at("-")) { const op = t[i++].t, b = mul(); a = op === "+" ? cAdd(a, b) : cSub(a, b); }
    depth--;
    return a;
  }
  function mul() {
    let a = par();
    for (;;) {
      if (at("*")) { i++; a = cMul(a, par()); }
      else if (at("/")) { i++; a = cDiv(a, par()); }
      else if (at("%")) { i++; a = F.mod[1](a, par()); }
      else if (startsValue()) {
        if (t[i].t === "num" && t[i - 1].t === "num") throw new Error("Two numbers in a row, add an operator");
        a = cMul(a, par());
      } else return a;
    }
  }
  function par() { let a = unary(); while (at("||")) { i++; a = cPar(a, unary()); } return a; }
  function unary() {
    if (at("-")) { i++; const a = unary(); return C(-a.re, a.im === 0 ? 0 : -a.im); }
    if (at("+")) { i++; return unary(); }
    return angle();
  }
  function angle() {
    const a = power();
    if (!at("\u2220")) return a;
    i++;
    const sg = at("-") ? (i++, -1) : 1;
    return cPolar(real(a, "Magnitude"), sg * real(power(), "Angle"));          // phasor angles are always degrees
  }
  function power() {
    const a = postfix();
    if (!at("^")) return a;
    i++;
    const neg = at("-") ? (i++, true) : (at("+") && i++, false), b = power();
    return cPow(a, neg ? C(-b.re, b.im === 0 ? 0 : -b.im) : b);
  }
  function postfix() {
    let a = atom();
    for (;;) {
      if (at("!")) { i++; a = C(fact(real(a, "Factorial"))); }
      else if (at("%") && !["num", "id", "(", "\u221a"].includes(t[i + 1]?.t)) { i++; a = C(a.re / 100, a.im / 100); }  // 20% but 10 % 3 is modulo
      else return a;
    }
  }
  function atom() {
    const k = t[i++];
    if (!k) throw new Error("The expression ends too early");
    if (k.t === "num") return k.v;
    if (k.t === "\u221a") return cSqrt(atom());
    if (k.t === "(") { const a = add(); expect(")"); return a; }
    if (k.t !== "id") throw new Error(`Unexpected "${k.t}"`);
    const f = Object.hasOwn(F, k.v.toLowerCase()) && !Object.hasOwn(vars, k.v) ? F[k.v.toLowerCase()] : null;
    if (f) {
      if (!at("(")) throw new Error(`${k.v} needs brackets, such as ${k.v}(2)`);
      i++;
      const args = at(")") ? [] : [add()];
      while (at(",")) { i++; args.push(add()); }
      expect(")");
      const [lo, hi] = Array.isArray(f[0]) ? f[0] : [f[0], f[0]];
      if (args.length < lo || args.length > hi) throw new Error(`${k.v} takes ${lo === hi ? lo : `${lo} to ${hi}`} value${hi === 1 ? "" : "s"}`);
      return f[1](...args);
    }
    if (k.v === "i" || k.v === "j") return C(0, 1);
    if (Object.hasOwn(vars, k.v)) return vars[k.v];
    if (Object.hasOwn(CONSTANTS, k.v)) return C(CONSTANTS[k.v]);
    throw new Error(`"${k.v}" is not defined`);
  }
  const value = add();
  if (i < t.length) throw new Error(t[i].t === ")" ? "Extra )" : `Unexpected "${t[i].v ?? t[i].t}"`);
  if (!Number.isFinite(value.re) || !Number.isFinite(value.im)) throw new Error("The result is too large");
  return { name, value };
}

/* Points for y = f(x). Gaps (undefined or complex values, jumps at a pole) come back as separate segments. */
function samplePlot(text, { x0, x1, log = false, deg = false, vars = {}, n = 600 }) {
  if (!(x1 > x0) || (log && x0 <= 0)) throw new Error(log && x0 <= 0 ? "A log axis needs a start above 0" : "The end must be greater than the start");
  const at = (x) => { try { const z = tidy(evaluate(text, { deg, vars: { ...vars, x: C(x) } }).value); return z.im ? NaN : z.re; } catch { return NaN; } };
  const pos = (k) => (log ? x0 * (x1 / x0) ** (k / n) : x0 + (x1 - x0) * k / n);
  const pts = Array.from({ length: n + 1 }, (_, k) => [pos(k), at(pos(k))]), good = pts.filter((p) => !Number.isNaN(p[1]));
  if (!good.length) { evaluate(text, { deg, vars: { ...vars, x: C(pos(n / 2 + 0.37)) } }); throw new Error("No real values in that range"); }
  const ys = good.map((p) => p[1]).sort((a, b) => a - b), q = (f) => ys[Math.round(f * (ys.length - 1))], mid = q(0.95) - q(0.05);
  // Poles would flatten everything else, so the view ignores the outer 5% when it is far away.
  const lo = q(0.05) - ys[0] > 3 * mid && mid > 0 ? q(0.05) - mid / 2 : ys[0], hi = ys.at(-1) - q(0.95) > 3 * mid && mid > 0 ? q(0.95) + mid / 2 : ys.at(-1);
  const segments = [], roots = []; let seg = [];
  const cut = () => { if (seg.length) segments.push(seg); seg = []; };
  pts.forEach((p, k) => {
    if (Number.isNaN(p[1])) return cut();
    const prev = seg.at(-1);
    if (prev && Math.sign(prev[1]) !== Math.sign(p[1])) {
      let a = prev[0], b = p[0], fa = prev[1];
      if (fa !== 0 && p[1] !== 0) for (let i = 0; i < 60; i++) { const m = (a + b) / 2, fm = at(m); if (Math.sign(fm) === Math.sign(fa)) { a = m; fa = fm; } else b = m; }
      const r = p[1] === 0 ? p[0] : fa === 0 ? a : (a + b) / 2, size = Math.abs(at(b));
      if (fa === 0 && prev[1] === 0) { /* already listed */ }
      else if (size <= Math.max(Math.abs(prev[1]), Math.abs(p[1])) || p[1] === 0) roots.push(r);
      else cut();                                         // the sign flips through a pole, not a zero
    } else if (k === 0 && p[1] === 0) roots.push(p[0]);
    seg.push(p);
  });
  cut();
  return { segments, roots: roots.map((r) => (Math.abs(r) < (x1 - x0) * 1e-12 ? 0 : r)), lo, hi };
}
/* Round tick positions for an axis. */
function ticks(a, b, count = 6) {
  const raw = (b - a) / count, p = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 5, 10].find((k) => k * p >= raw * 0.999) * p, out = [];
  for (let k = Math.ceil(a / step - 1e-9); k * step <= b + step * 1e-9; k++) out.push(Number((k * step).toPrecision(12)));
  return out;
}

/* 12 significant digits hides binary noise such as 0.30000000000000004. */
function fmtNum(x, digits = 12) {
  if (!Number.isFinite(x)) return String(x);
  if (x === 0) return "0";
  if (Number.isInteger(x) && Math.abs(x) < 1e15) return String(x);
  const v = Number(x.toPrecision(digits)), a = Math.abs(v);
  if (a >= 1e15 || a < 1e-6) { const [m, e] = v.toExponential().split("e"); return `${m}e${Number(e)}`; }
  return String(v);
}
/* 4700 -> "4.7k" */
function fmtEng(x, digits = 4, unit = "") {
  if (x === 0 || !Number.isFinite(x)) return `${x}${unit ? ` ${unit}` : ""}`;
  let e = Math.floor(Math.log10(Math.abs(x)) / 3 + 1e-12) * 3;
  let m = Number((x / 10 ** e).toPrecision(digits));
  if (Math.abs(m) >= 1000) { e += 3; m = Number((x / 10 ** e).toPrecision(digits)); }
  const p = { 12: "T", 9: "G", 6: "M", 3: "k", 0: "", "-3": "m", "-6": "\u00b5", "-9": "n", "-12": "p", "-15": "f" }[e];
  if (p === undefined) return `${Number(x.toPrecision(digits)).toExponential()}${unit ? ` ${unit}` : ""}`;
  return unit ? `${m} ${p}${unit}` : `${m}${p}`;
}
/* Drop a component that is only rounding noise next to the other one. */
function tidy(z) {
  const m = cAbs(z);
  return C(Math.abs(z.re) < m * 1e-14 ? 0 : z.re, Math.abs(z.im) < m * 1e-14 ? 0 : z.im);
}
function fmtComplex(z, mode = "rect", f = fmtNum) {
  z = tidy(z);
  if (z.im === 0 && mode === "rect") return f(z.re);
  if (mode === "polar") return `${f(cAbs(z))}\u2220${fmtNum(Math.atan2(z.im, z.re) * 180 / Math.PI, 8)}\u00b0`;
  const im = Math.abs(z.im) === 1 ? "j" : `${f(Math.abs(z.im))}j`;
  return z.re === 0 ? `${z.im < 0 ? "-" : ""}${im}` : `${f(z.re)} ${z.im < 0 ? "-" : "+"} ${im}`;
}
/* "4.7k", "4k7", "10 uF", "220 ohm" to a number. Any trailing unit is ignored. */
function parseEng(text) {
  const s = String(text).trim().replace(/\u2212/g, "-").replace(/,/g, "");
  let m = /^(-?\d+)([TGMkKmu\u00b5\u03bcnpfR])(\d+)\s*(?:\u03a9|ohms?|[A-Za-z]{1,2})?$/.exec(s);
  if (m) return scaled(`${m[1]}.${m[3]}`, m[2] === "R" ? "" : m[2]);
  m = /^([+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?)\s*(meg|[TGMkKmu\u00b5\u03bcnpf])?\s*(\u03a9|ohms?|Hz|V|A|F|H|W|s|R)?$/i.exec(s);
  if (!m) throw new Error(s ? `Can't read "${s}"` : "Enter a value");
  // Prefixes are case sensitive (M is mega, m is milli); "5 F" is farads, "5f" is femto.
  if (/^meg$/i.test(m[2] || "")) return scaled(m[1], "M");
  if (m[2] && PEXP[m[2]] === undefined) { if (m[3]) throw new Error(`Can't read "${s}"`); return Number(m[1]); }
  return scaled(m[1], m[2]);
}

/* Gaussian elimination with partial pivoting; entries are complex so AC circuits work too. */
function solveLinear(A, b) {
  const n = A.length, M = A.map((r, i) => [...r, b[i]].map((v) => (typeof v === "number" ? C(v) : v)));
  const scale = Math.max(...A.flat().map((v) => (typeof v === "number" ? Math.abs(v) : cAbs(v))));
  if (!scale) throw new Error("Every coefficient is zero");
  // Scale rows first, so mixing kilohms and microsiemens doesn't look singular.
  for (const row of M) {
    const s = Math.max(...row.slice(0, n).map(cAbs));
    if (!s) throw new Error("No unique solution: one equation has no unknowns");
    row.forEach((v, k) => { row[k] = C(v.re / s, v.im / s); });
  }
  for (let c = 0; c < n; c++) {
    let p = c;
    for (let r = c + 1; r < n; r++) if (cAbs(M[r][c]) > cAbs(M[p][c])) p = r;
    if (cAbs(M[p][c]) < 1e-12) throw new Error("No unique solution: the equations are not independent");
    [M[c], M[p]] = [M[p], M[c]];
    for (let r = 0; r < n; r++) {
      if (r === c || isZero(M[r][c])) continue;
      const k = cDiv(M[r][c], M[c][c]);
      for (let j = c; j <= n; j++) M[r][j] = cSub(M[r][j], cMul(k, M[c][j]));
    }
  }
  return M.map((r, i) => cDiv(r[n], r[i]));
}

/* ================================================================ Resistors and capacitors */
const COLORS = ["black", "brown", "red", "orange", "yellow", "green", "blue", "violet", "grey", "white"];
const TOL = { brown: 1, red: 2, green: 0.5, blue: 0.25, violet: 0.1, grey: 0.05, gold: 5, silver: 10 };
const TEMPCO = { black: 250, brown: 100, red: 50, orange: 15, yellow: 25, green: 20, blue: 10, violet: 5, grey: 1 };
const multExp = (c) => (c === "gold" ? -1 : c === "silver" ? -2 : COLORS.indexOf(c));
function bandsToValue(b) {
  if (![4, 5, 6].includes(b.length)) throw new Error("Use 4, 5 or 6 bands");
  const nd = b.length === 4 ? 2 : 3, digits = b.slice(0, nd).map((c) => COLORS.indexOf(c));
  if (digits.includes(-1)) throw new Error("Gold and silver can't be digit bands");
  const e = multExp(b[nd]);
  if (e < -2 || (e === -1 && b[nd] !== "gold")) throw new Error("Unknown multiplier colour");
  if (TOL[b[nd + 1]] === undefined) throw new Error(`${b[nd + 1]} is not a tolerance colour`);
  const ohms = Number(`${digits.join("")}e${e}`), tol = TOL[b[nd + 1]];
  return { ohms, tol, min: ohms * (1 - tol / 100), max: ohms * (1 + tol / 100), ppm: b.length === 6 ? TEMPCO[b[5]] ?? null : null };
}
function valueToBands(ohms, count = 4, tolColor = null) {
  const nd = count === 4 ? 2 : 3;
  if (!(ohms > 0)) throw new Error("Enter a resistance above 0");
  let [m, e] = ohms.toExponential(nd - 1).split("e");
  const digits = m.replace(".", ""), exp = Number(e) - (nd - 1);
  if (exp < -2 || exp > 9) throw new Error("Outside the colour code range");
  const mult = exp === -1 ? "gold" : exp === -2 ? "silver" : COLORS[exp];
  const shown = Number(`${digits}e${exp}`);
  return { bands: [...[...digits].map((d) => COLORS[+d]), mult, tolColor || (count === 4 ? "gold" : "brown")], ohms: shown, exact: Math.abs(shown - ohms) <= ohms * 1e-9 };
}
const E24 = [1, 1.1, 1.2, 1.3, 1.5, 1.6, 1.8, 2, 2.2, 2.4, 2.7, 3, 3.3, 3.6, 3.9, 4.3, 4.7, 5.1, 5.6, 6.2, 6.8, 7.5, 8.2, 9.1];
const SERIES = { E6: E24.filter((_, i) => i % 4 === 0), E12: E24.filter((_, i) => i % 2 === 0), E24,
  E96: Array.from({ length: 96 }, (_, i) => Number((10 ** (i / 96)).toFixed(2))) };
function nearestStandard(ohms, series = "E24") {
  if (!(ohms > 0)) throw new Error("Enter a value above 0");
  const d = Math.floor(Math.log10(ohms));
  let best = null;
  for (let k = d - 1; k <= d + 1; k++) for (const v of SERIES[series]) {
    const x = Number(`${v}e${k}`), err = Math.abs(x - ohms) / ohms;
    if (!best || err < best.err) best = { value: x, err };
  }
  return { value: best.value, errorPct: (best.value - ohms) / ohms * 100 };
}
/* SMD markings: 103, 4702, 4R7, R010, 01C (EIA-96). */
function smdCode(code) {
  const s = String(code).trim().toUpperCase();
  let m;
  if (/^0+$/.test(s)) return { ohms: 0, kind: "jumper" };
  if ((m = /^(\d*)R(\d*)$/.exec(s)) && (m[1] || m[2])) return { ohms: Number(`${m[1] || 0}.${m[2] || 0}`), kind: "R marks the decimal point" };
  if ((m = /^(\d{2,3})(\d)$/.exec(s))) return { ohms: Number(`${m[1]}e${m[2]}`), kind: `${s.length}-digit code` };
  const EXP = { Z: -3, Y: -2, R: -2, X: -1, S: -1, A: 0, B: 1, H: 1, C: 2, D: 3, E: 4, F: 5 };
  if ((m = /^(\d\d)([A-Z])$/.exec(s)) && +m[1] >= 1 && +m[1] <= 96 && m[2] in EXP)
    return { ohms: Number(`${Math.round(SERIES.E96[+m[1] - 1] * 100)}e${EXP[m[2]]}`), kind: "EIA-96, 1%" };
  throw new Error("Not a resistor code I know (try 103, 4702, 4R7 or 01C)");
}
function capCode(code) {
  const m = /^(\d)(\d)(\d)([A-Z])?$/i.exec(String(code).trim());
  if (!m) throw new Error("Enter a 3-digit code such as 104 or 472K");
  const e = { 8: -2, 9: -1 }[m[3]] ?? Number(m[3]);
  const tol = m[4] ? { B: "\u00b10.1 pF", C: "\u00b10.25 pF", D: "\u00b10.5 pF", F: "\u00b11%", G: "\u00b12%", J: "\u00b15%", K: "\u00b110%", M: "\u00b120%", Z: "+80/-20%" }[m[4].toUpperCase()] : null;
  return { farads: Number(`${m[1]}${m[2]}e${e - 12}`), tol: tol || null };
}

/* ================================================================ Circuit formulas */
const need = (o, ...keys) => keys.forEach((k) => { if (!(o[k] > 0)) throw new Error(`${k} must be above 0`); });
/* Any two of v, i, r, p. */
function ohmsLaw(x) {
  const k = ["v", "i", "r", "p"].filter((n) => x[n] != null);
  if (k.length !== 2) throw new Error("Fill in exactly two values");
  let { v, i, r, p } = x;
  const has = (a, b) => k.includes(a) && k.includes(b);
  if ((k.includes("r") && r <= 0) || (k.includes("p") && p < 0)) throw new Error("Resistance must be above 0 and power can't be negative");
  if (has("v", "i")) { if (i === 0) throw new Error("Current can't be 0"); r = v / i; p = v * i; }
  else if (has("v", "r")) { i = v / r; p = v * i; }
  else if (has("v", "p")) { if (v === 0) throw new Error("Voltage can't be 0"); i = p / v; r = v * v / p; }
  else if (has("i", "r")) { v = i * r; p = i * v; }
  else if (has("i", "p")) { if (i === 0) throw new Error("Current can't be 0"); v = p / i; r = p / (i * i); }
  else { i = Math.sqrt(p / r); v = i * r; }
  if (![v, i, r, p].every(Number.isFinite) || r < 0) throw new Error("Those two values can't go together");
  return { v, i, r, p };
}
function divider({ vin, r1, r2, load }) {
  need({ r1, r2 }, "r1", "r2");
  const low = load ? r2 * load / (r2 + load) : r2;
  return { vout: vin * low / (r1 + low), current: vin / (r1 + low), power: vin * vin / (r1 + low), rth: r1 * r2 / (r1 + r2) };
}
/* Best standard-value pairs for a target output, keeping the total between 1k and 100k (or a chosen range). */
function dividerPairs(vin, vout, series = "E24", lo = 1e3, hi = 1e5) {
  const k = vout / vin;
  if (!(k > 0 && k < 1)) throw new Error("Vout must be between 0 and Vin");
  const vals = [];
  for (let e = Math.floor(Math.log10(lo)) - 2; e <= Math.log10(hi); e++) for (const v of SERIES[series]) vals.push(Number(`${v}e${e}`));
  const out = [], seen = new Set();
  for (const r2 of vals) {
    const { value: r1 } = nearestStandard(r2 * (1 - k) / k, series);
    if (r1 + r2 < lo || r1 + r2 > hi) continue;
    const got = r2 / (r1 + r2), ratio = (r1 / r2).toPrecision(6);
    if (seen.has(ratio)) continue;                         // 1k/2k and 10k/20k are the same answer
    seen.add(ratio);
    out.push({ r1, r2, vout: vin * got, errorPct: (got - k) / k * 100 });
  }
  return out.sort((a, b) => Math.abs(a.errorPct) - Math.abs(b.errorPct)).slice(0, 5);
}
function ledResistor({ vs, vf, i, count = 1 }) {
  need({ i }, "i");
  const drop = vs - vf * count;
  if (drop <= 0) throw new Error("The supply must be higher than the LED voltage");
  const r = drop / i;
  let std = nearestStandard(r, "E12").value;
  if (std < r * 0.9999) { const d = Math.floor(Math.log10(r)); std = [d, d + 1].flatMap((e) => SERIES.E12.map((v) => Number(`${v}e${e}`))).find((v) => v >= r); }
  return { r, standard: std, current: drop / std, power: drop * drop / std };
}
function rc({ r, c, v0 = 0, vf = null, t = null }) {
  need({ r, c }, "r", "c");
  const tau = r * c;
  return { tau, fc: 1 / (2 * Math.PI * tau), settle: 5 * tau, rise: Math.log(9) * tau, vt: vf != null && t != null ? vf + (v0 - vf) * Math.exp(-t / tau) : null };
}
function rl({ r, l }) { need({ r, l }, "r", "l"); return { tau: l / r, fc: r / (2 * Math.PI * l), settle: 5 * l / r }; }
function rlc({ r, l, c, kind = "series" }) {
  need({ r, l, c }, "r", "l", "c");
  const w0 = 1 / Math.sqrt(l * c), alpha = kind === "series" ? r / (2 * l) : 1 / (2 * r * c), zeta = alpha / w0;
  const near = Math.abs(zeta - 1) < 1e-9;
  return { w0, f0: w0 / (2 * Math.PI), alpha, zeta, q: 1 / (2 * zeta), bandwidth: alpha / Math.PI,
    damping: near ? "critically damped" : zeta < 1 ? "underdamped" : "overdamped", fd: zeta < 1 && !near ? Math.sqrt(w0 * w0 - alpha * alpha) / (2 * Math.PI) : null };
}
function reactance({ f, l, c }) {
  need({ f }, "f");
  const w = 2 * Math.PI * f;
  return { xl: l ? w * l : null, xc: c ? 1 / (w * c) : null };
}
function timer555({ r1, r2, c }) {
  need({ r1, r2, c }, "r1", "r2", "c");
  const high = Math.LN2 * (r1 + r2) * c, low = Math.LN2 * r2 * c;
  return { high, low, freq: 1 / (high + low), duty: high / (high + low) * 100 };
}
function opamp({ kind, rf, rin }) {
  need({ rin }, "rin");
  const g = kind === "inverting" ? -rf / rin : 1 + rf / rin;
  return { gain: g, db: g ? 20 * Math.log10(Math.abs(g)) : -Infinity };
}

/* ================================================================ Computer architecture */
const log2i = (n, what) => { const k = Math.log2(n); if (!Number.isInteger(k) || n < 1) throw new Error(`${what} must be a power of two`); return k; };
/* ways = 0 means fully associative. Sizes in bytes. */
function cacheLayout({ addrBits, size, block, ways }) {
  const offset = log2i(block, "Block size"), lines = size / block;
  if (!Number.isInteger(lines) || lines < 1) throw new Error("Cache size must be a multiple of the block size");
  const w = ways || lines;
  if (!Number.isInteger(w) || w < 1 || w > lines) throw new Error(`Associativity must be 1 to ${lines}`);
  const sets = lines / w, index = log2i(sets, "Number of sets"), tag = addrBits - index - offset;
  if (tag < 0) throw new Error("The address is too short for this cache");
  return { offset, index, tag, sets, lines, ways: w, overheadBits: lines * (tag + 1), totalBits: lines * (tag + 1 + 8 * block) };
}
/* Replays byte addresses. Misses are named: compulsory (first touch), else capacity if a fully associative
   LRU cache of the same size would miss too, else conflict. */
function cacheSim(cfg, addrs, policy = "LRU") {
  const L = cacheLayout(cfg), sets = Array.from({ length: L.sets }, () => []), seen = new Set(), full = [];
  let hits = 0;
  const steps = addrs.map((a) => {
    a = BigInt(a);
    if (a < 0n || a > mask(cfg.addrBits)) throw new Error(`Address ${a} does not fit in ${cfg.addrBits} bits`);
    const blockNo = a >> BigInt(L.offset), idx = Number(blockNo & mask(L.index)), tag = blockNo >> BigInt(L.index), set = sets[idx];
    const at = set.indexOf(tag), hit = at >= 0;
    const fa = full.indexOf(blockNo);
    let evicted = null, why = null;
    if (hit) { hits++; if (policy === "LRU") { set.splice(at, 1); set.push(tag); } }
    else {
      why = !seen.has(blockNo) ? "compulsory" : fa < 0 ? "capacity" : "conflict";
      if (set.length === L.ways) evicted = set.shift();
      set.push(tag);
    }
    if (fa >= 0) full.splice(fa, 1); else if (full.length === L.lines) full.shift();
    full.push(blockNo); seen.add(blockNo);
    return { addr: a, tag, index: idx, offset: Number(a & mask(L.offset)), hit, why, evicted };
  });
  return { layout: L, steps, hits, misses: addrs.length - hits, hitRate: addrs.length ? hits / addrs.length : 0 };
}
/* levels: [{ hit, missRate }] from L1 down; memory is the final penalty. */
function amat(levels, memory) {
  let t = memory;
  for (const l of [...levels].reverse()) { if (!(l.missRate >= 0 && l.missRate <= 1)) throw new Error("Miss rates are 0 to 100%"); t = l.hit + l.missRate * t; }
  return t;
}
function cpuTime({ instructions, cpi, hz }) { need({ instructions, cpi, hz }, "instructions", "cpi", "hz"); return { seconds: instructions * cpi / hz, cycles: instructions * cpi, mips: hz / cpi / 1e6 }; }
function amdahl(fraction, speedup) {
  if (!(fraction >= 0 && fraction <= 1) || !(speedup > 0)) throw new Error("Fraction is 0 to 100% and speedup above 0");
  return { overall: 1 / (1 - fraction + fraction / speedup), limit: fraction === 1 ? Infinity : 1 / (1 - fraction) };
}

/* ================================================================ Units (factor to the base unit) */
const IN = 0.0254, LB = 0.45359237, G = 9.80665, GAL = 231 * IN ** 3;
const UNITS = {
  Length: { m: 1, km: 1e3, cm: 1e-2, mm: 1e-3, "\u00b5m": 1e-6, nm: 1e-9, in: IN, ft: 12 * IN, yd: 36 * IN, mi: 63360 * IN, "mil": IN / 1000, nmi: 1852 },
  Mass: { kg: 1, g: 1e-3, mg: 1e-6, t: 1e3, lb: LB, oz: LB / 16, "short ton": 2000 * LB, slug: LB * G / (12 * IN) },
  Temperature: { "\u00b0C": null, "\u00b0F": null, K: null, "\u00b0R": null },
  Time: { s: 1, ms: 1e-3, "\u00b5s": 1e-6, ns: 1e-9, min: 60, h: 3600, day: 86400, week: 604800 },
  Speed: { "m/s": 1, "km/h": 1 / 3.6, mph: 63360 * IN / 3600, "ft/s": 12 * IN, knot: 1852 / 3600 },
  Area: { "m\u00b2": 1, "cm\u00b2": 1e-4, "mm\u00b2": 1e-6, "km\u00b2": 1e6, "in\u00b2": IN ** 2, "ft\u00b2": (12 * IN) ** 2, acre: 43560 * (12 * IN) ** 2, ha: 1e4 },
  Volume: { L: 1e-3, mL: 1e-6, "m\u00b3": 1, "in\u00b3": IN ** 3, "ft\u00b3": (12 * IN) ** 3, gal: GAL, qt: GAL / 4, cup: GAL / 16, "fl oz": GAL / 128, tbsp: GAL / 256, tsp: GAL / 768 },
  Force: { N: 1, kN: 1e3, lbf: LB * G, kgf: G, dyn: 1e-5 },
  Pressure: { Pa: 1, kPa: 1e3, MPa: 1e6, bar: 1e5, atm: 101325, psi: LB * G / IN ** 2, torr: 101325 / 760 },
  Energy: { J: 1, kJ: 1e3, eV: 1.602176634e-19, cal: 4.184, kcal: 4184, Wh: 3600, kWh: 3.6e6, BTU: 1055.05585262, "ft\u00b7lbf": LB * G * 12 * IN },
  Power: { W: 1, mW: 1e-3, kW: 1e3, MW: 1e6, hp: 550 * LB * G * 12 * IN, "BTU/h": 1055.05585262 / 3600 },
  Angle: { "\u00b0": Math.PI / 180, rad: 1, rev: 2 * Math.PI, grad: Math.PI / 200, arcmin: Math.PI / 10800, arcsec: Math.PI / 648000 },
  Frequency: { Hz: 1, kHz: 1e3, MHz: 1e6, GHz: 1e9, "rad/s": 1 / (2 * Math.PI), rpm: 1 / 60 },
  "Data size": { B: 1, bit: 1 / 8, kB: 1e3, MB: 1e6, GB: 1e9, TB: 1e12, KiB: 1024, MiB: 1024 ** 2, GiB: 1024 ** 3, TiB: 1024 ** 4, kbit: 125, Mbit: 125e3, Gbit: 125e6 },
  "Data rate": { "bit/s": 1, "kbit/s": 1e3, "Mbit/s": 1e6, "Gbit/s": 1e9, "B/s": 8, "kB/s": 8e3, "MB/s": 8e6, "GB/s": 8e9, "MiB/s": 8 * 1024 ** 2, "GiB/s": 8 * 1024 ** 3 },
};
const TO_K = { "\u00b0C": (x) => x + 273.15, "\u00b0F": (x) => (x + 459.67) * 5 / 9, K: (x) => x, "\u00b0R": (x) => x * 5 / 9 };
const FROM_K = { "\u00b0C": (x) => x - 273.15, "\u00b0F": (x) => x * 9 / 5 - 459.67, K: (x) => x, "\u00b0R": (x) => x * 9 / 5 };
function convert(kind, x, from, to) {
  const u = UNITS[kind];
  if (!u || !Object.hasOwn(u, from) || !Object.hasOwn(u, to)) throw new Error("Unknown unit");
  if (kind === "Temperature") { const k = TO_K[from](x); if (k < -1e-9) throw new Error("Below absolute zero"); return Number(FROM_K[to](k).toPrecision(13)); }
  return from === to ? x : x * u[from] / u[to];
}

/* ================================================================ Grades and GPA */
/* Quality points as the UB registrar publishes them (three decimals). S, P, W, I and similar don't count. */
const POINTS = { A: 4, "A-": 3.667, "B+": 3.333, B: 3, "B-": 2.667, "C+": 2.333, C: 2, "C-": 1.667, "D+": 1.333, D: 1, F: 0 };
/* Common cutoffs. Every syllabus can differ, so each course can store its own. */
const CUTOFFS = { A: 93, "A-": 90, "B+": 87, B: 83, "B-": 80, "C+": 77, C: 73, "C-": 70, "D+": 67, D: 60 };
function letterFor(pct, cutoffs = CUTOFFS) {
  if (pct == null) return null;
  for (const l of Object.keys(POINTS)) if (l !== "F" && cutoffs[l] != null && pct >= cutoffs[l] - 1e-9) return l;
  return "F";
}
function gpa(rows) {
  let credits = 0, points = 0;
  for (const r of rows) {
    if (r.counts === false || r.counts === 0 || POINTS[r.grade] === undefined || !(r.credits > 0)) continue;
    credits += r.credits; points += r.credits * POINTS[r.grade];
  }
  return { credits, points, gpa: credits ? points / credits : null };
}
/* Average needed over `remaining` more credits to finish at `target`. */
function gpaNeeded(rows, remaining, target) {
  const g = gpa(rows);
  if (!(remaining > 0)) throw new Error("Remaining credits must be above 0");
  const needed = (target * (g.credits + remaining) - g.points) / remaining;
  return { needed, best: (g.points + 4 * remaining) / (g.credits + remaining), reachable: needed <= 4 + 1e-9 };
}
/* Weighted course percent from [{ weight, value, category }], with "drop the lowest n" per category: the
   dropped items' weight moves to the rest of that category, so the category still counts in full. */
function weighted(items, categories = []) {
  const drops = new Map(categories.filter((c) => c.drop_lowest > 0).map((c) => [c.name.toLowerCase(), c.drop_lowest]));
  const groups = new Map();
  items.forEach((it, k) => { const key = drops.has((it.category || "").toLowerCase()) ? it.category.toLowerCase() : `#${k}`; groups.set(key, [...(groups.get(key) || []), it]); });
  let w = 0, sum = 0;
  for (const [key, list] of groups) {
    const total = list.reduce((s, it) => s + it.weight, 0);
    const drop = Math.min(drops.get(key) || 0, list.length - 1);
    const kept = [...list].sort((a, b) => a.value - b.value).slice(drop), kw = kept.reduce((s, it) => s + it.weight, 0);
    if (!kw) continue;
    w += total; sum += kept.reduce((s, it) => s + it.weight * it.value, 0) * total / kw;
  }
  return w ? sum / w : null;
}
/* One course: grade so far, projection with guesses, and the average still needed for each letter.
   items: [{ weight, score, guess, category }]. Items without a guess assume `assume`, default the current grade. */
function projectCourse(items, categories = [], cutoffs = CUTOFFS, assume = null) {
  items = items.filter((it) => it.weight > 0);
  const done = items.filter((it) => it.score != null), open = items.filter((it) => it.score == null && it.guess == null);
  const current = weighted(done.map((it) => ({ ...it, value: it.score })), categories);
  const fill = (x) => weighted(items.map((it) => ({ ...it, value: it.score ?? it.guess ?? x })), categories);
  const base = assume ?? current, needed = {};
  for (const l of Object.keys(POINTS)) {
    const goal = cutoffs[l];
    if (l === "F" || goal == null) continue;
    if (!open.length) { needed[l] = fill(0) >= goal - 1e-9 ? 0 : null; continue; }
    if (fill(0) >= goal - 1e-9) { needed[l] = 0; continue; }
    if (fill(100) < goal - 1e-9) { needed[l] = null; continue; }      // null = out of reach
    let lo = 0, hi = 100;
    for (let k = 0; k < 50; k++) { const mid = (lo + hi) / 2; if (fill(mid) >= goal) hi = mid; else lo = mid; }
    needed[l] = hi;
  }
  const projected = open.length && base == null ? null : fill(base ?? 0);
  return { current, projected, low: fill(0), high: fill(100), openWeight: open.reduce((s, it) => s + it.weight, 0),
    totalWeight: items.reduce((s, it) => s + it.weight, 0), letter: letterFor(projected, cutoffs), needed };
}

const api = { parseBase, wordViews, alu, FLOATS, parseExact, encodeFloat, decodeFloat, floatFromText, exactDecimal,
  parseBool, truthTable, minimize, analyzeLogic, kmap, compareLogic, covers, termText,
  C, evaluate, samplePlot, ticks, fmtNum, fmtEng, fmtComplex, parseEng, solveLinear, CONSTANTS,
  COLORS, TOL, TEMPCO, SERIES, bandsToValue, valueToBands, nearestStandard, smdCode, capCode,
  ohmsLaw, divider, dividerPairs, ledResistor, rc, rl, rlc, reactance, timer555, opamp,
  cacheLayout, cacheSim, amat, cpuTime, amdahl, UNITS, convert,
  POINTS, CUTOFFS, letterFor, gpa, gpaNeeded, weighted, projectCourse };
if (typeof module !== "undefined" && module.exports) module.exports = api;
root.ToolCalc = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
