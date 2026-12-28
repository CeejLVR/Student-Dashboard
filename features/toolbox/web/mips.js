/* MIPS32 instruction to machine code and back, with the field breakdown. Pure functions; sets globalThis.Mips. */
"use strict";
(function (root) {
const REGS = ["zero", "at", "v0", "v1", "a0", "a1", "a2", "a3", "t0", "t1", "t2", "t3", "t4", "t5", "t6", "t7",
  "s0", "s1", "s2", "s3", "s4", "s5", "s6", "s7", "t8", "t9", "k0", "k1", "gp", "sp", "fp", "ra"];
/* R-type: [funct, operand order]. I-type: [opcode, operand order, unsigned immediate]. */
const R = {
  add: [32, "d,s,t"], addu: [33, "d,s,t"], sub: [34, "d,s,t"], subu: [35, "d,s,t"], and: [36, "d,s,t"], or: [37, "d,s,t"],
  xor: [38, "d,s,t"], nor: [39, "d,s,t"], slt: [42, "d,s,t"], sltu: [43, "d,s,t"], sll: [0, "d,t,h"], srl: [2, "d,t,h"],
  sra: [3, "d,t,h"], sllv: [4, "d,t,s"], srlv: [6, "d,t,s"], srav: [7, "d,t,s"], jr: [8, "s"], mfhi: [16, "d"], mflo: [18, "d"],
  mult: [24, "s,t"], multu: [25, "s,t"], div: [26, "s,t"], divu: [27, "s,t"],
};
const I = {
  addi: [8, "t,s,i"], addiu: [9, "t,s,i"], slti: [10, "t,s,i"], sltiu: [11, "t,s,i"], andi: [12, "t,s,i", 1], ori: [13, "t,s,i", 1],
  xori: [14, "t,s,i", 1], lui: [15, "t,i", 1], lb: [32, "t,m"], lh: [33, "t,m"], lw: [35, "t,m"], lbu: [36, "t,m"], lhu: [37, "t,m"],
  sb: [40, "t,m"], sh: [41, "t,m"], sw: [43, "t,m"], beq: [4, "s,t,b"], bne: [5, "s,t,b"], blez: [6, "s,b"], bgtz: [7, "s,b"],
};
const J = { j: 2, jal: 3 };

function reg(s) {
  const m = /^\$(\w+)$/.exec(s || "");
  const n = !m ? -1 : /^\d+$/.test(m[1]) ? Number(m[1]) : m[1] === "s8" ? 30 : REGS.indexOf(m[1]);
  if (n < 0 || n > 31) throw new Error(`"${s || ""}" is not a register (try $t0 or $8)`);
  return n;
}
function int(s, lo, hi, what) {
  if (!/^[+-]?(0x[0-9a-f]+|\d+)$/i.test(s || "")) throw new Error(`${what} must be a number`);
  const v = s[0] === "-" ? -Number(s.slice(1)) : Number(s.replace("+", ""));
  if (v < lo || v > hi) throw new Error(`${what} must be ${lo} to ${hi}`);
  return v;
}
/* Branches take an offset in instructions, counted from the next one; jumps take a byte address. */
function assemble(text) {
  const parts = /^\s*([a-z]+)\s*(.*?)\s*$/i.exec(text.replace(/#.*/, ""));
  if (!parts) throw new Error("Enter an instruction such as add $t0, $t1, $t2");
  const name = parts[1].toLowerCase(), a = parts[2] ? parts[2].split(/\s*,\s*/) : [];
  if (name === "nop") return 0;
  const count = (n) => { if (a.length !== n) throw new Error(`${name} takes ${n} operand${n === 1 ? "" : "s"}`); };
  if (Object.hasOwn(J, name)) {
    count(1);
    const t = int(a[0], 0, 0xFFFFFFFF, "Target");
    if (t % 4) throw new Error("Target must be a multiple of 4");
    return J[name] * 2 ** 26 + (t / 4) % 2 ** 26;
  }
  const isR = Object.hasOwn(R, name), def = isR ? R[name] : Object.hasOwn(I, name) ? I[name] : null;
  if (!def) throw new Error(`"${name}" is not in the supported set`);
  const order = def[1].split(","), f = { s: 0, t: 0, d: 0, h: 0, i: 0 };
  count(order.length);
  order.forEach((k, n) => {
    if (k === "h") f.h = int(a[n], 0, 31, "Shift amount");
    else if (k === "i") f.i = def[2] ? int(a[n], 0, 65535, "Immediate") : int(a[n], -32768, 32767, "Immediate");
    else if (k === "b") f.i = int(a[n], -32768, 32767, "Branch offset");
    else if (k === "m") {
      const m = /^(\S*?)\s*\(\s*(\$\w+)\s*\)$/.exec(a[n]);
      if (!m) throw new Error("Write memory as 8($sp)");
      f.i = int(m[1] || "0", -32768, 32767, "Offset");
      f.s = reg(m[2]);
    } else f[k] = reg(a[n]);
  });
  const word = isR ? (f.s << 21) | (f.t << 16) | (f.d << 11) | (f.h << 6) | def[0]
    : (def[0] << 26) | (f.s << 21) | (f.t << 16) | (f.i & 0xFFFF);
  return word >>> 0;
}
function disassemble(w) {
  if (!Number.isInteger(w) || w < 0 || w > 0xFFFFFFFF) throw new Error("Enter 32 bits, such as 0x012A4020");
  const op = w >>> 26, s = (w >>> 21) & 31, t = (w >>> 16) & 31, d = (w >>> 11) & 31, h = (w >>> 6) & 31, fn = w & 63;
  const imm = w & 0xFFFF, simm = imm > 32767 ? imm - 65536 : imm, r = (n) => `$${REGS[n]}`;
  const field = (name, bits, v, note) => ({ name, bits: v.toString(2).padStart(bits, "0"), note: String(note) });
  if (op === 2 || op === 3) {
    const x = w & 0x3FFFFFF, to = `0x${(x * 4).toString(16)}`;
    return { type: "J", text: `${op === 2 ? "j" : "jal"} ${to}`, fields: [field("op", 6, op, op), field("address", 26, x, to)] };
  }
  const isR = op === 0, hit = Object.entries(isR ? R : I).find((e) => e[1][0] === (isR ? fn : op));
  if (!hit) throw new Error(`Unknown ${isR ? `funct ${fn}` : `opcode ${op}`}`);
  const def = hit[1], show = { s: r(s), t: r(t), d: r(d), h, i: def[2] ? imm : simm, b: simm, m: `${simm}(${r(s)})` };
  const text = w === 0 ? "nop" : `${hit[0]} ${def[1].split(",").map((k) => show[k]).join(", ")}`;
  const head = [field("op", 6, op, op), field("rs", 5, s, r(s)), field("rt", 5, t, r(t))];
  return { type: isR ? "R" : "I", text, fields: isR
    ? [...head, field("rd", 5, d, r(d)), field("shamt", 5, h, h), field("funct", 6, fn, fn)]
    : [...head, field("immediate", 16, imm, def[2] ? imm : simm)] };
}
root.Mips = { assemble, disassemble, REGS, names: [...Object.keys(R), ...Object.keys(I), ...Object.keys(J)] };
})(globalThis);
