"""Starter formulas (LaTeX) and code snippets."""

_BY_SUBJECT = {
    "Circuits": [
        ("Ohm's law and power", r"V = IR \qquad P = VI = I^2 R = \frac{V^2}{R}", ""),
        ("Resistors in series and parallel", r"R_s = \sum R_k \qquad \frac{1}{R_p} = \sum \frac{1}{R_k}", "Capacitors are the other way round."),
        ("Voltage and current dividers", r"V_2 = V \frac{R_2}{R_1 + R_2} \qquad I_2 = I \frac{R_1}{R_1 + R_2}", "The current divider uses the other resistor on top."),
        ("Kirchhoff's laws", r"\sum I_{in} = \sum I_{out} \qquad \sum_{loop} V = 0", "KCL at a node, KVL around a loop."),
        ("Thevenin and Norton", r"V_{th} = V_{oc} \qquad R_{th} = \frac{V_{oc}}{I_{sc}} \qquad I_N = \frac{V_{th}}{R_{th}}", ""),
        ("Maximum power transfer", r"R_L = R_{th} \qquad P_{max} = \frac{V_{th}^2}{4 R_{th}}", "AC: the load is the complex conjugate of the source impedance."),
        ("Capacitor and inductor", r"i_C = C \frac{dv}{dt} \qquad v_L = L \frac{di}{dt}", "Capacitor voltage and inductor current can't jump."),
        ("Stored energy", r"W_C = \frac{1}{2} C V^2 \qquad W_L = \frac{1}{2} L I^2", ""),
        ("First-order step response", r"x(t) = x(\infty) + (x(0^+) - x(\infty)) e^{-t/\tau}", "tau = RC or L/R, with R the Thevenin resistance seen by C or L."),
        ("Second-order circuits", r"\omega_0 = \frac{1}{\sqrt{LC}} \qquad \alpha_{series} = \frac{R}{2L} \qquad \alpha_{parallel} = \frac{1}{2RC}", "alpha > w0 overdamped, equal critical, alpha < w0 underdamped."),
        ("Impedance", r"Z_R = R \qquad Z_L = j \omega L \qquad Z_C = \frac{1}{j \omega C}", ""),
        ("Resonance and Q", r"\omega_0 = \frac{1}{\sqrt{LC}} \qquad Q_{series} = \frac{\omega_0 L}{R} \qquad B = \frac{\omega_0}{Q}", ""),
        ("RMS and AC power", r"V_{rms} = \frac{V_m}{\sqrt{2}} \qquad S = V_{rms} I_{rms}^* = P + jQ", "Power factor = P / |S|. RMS factor is for sinusoids."),
        ("Ideal op-amp gains", r"A_{inv} = -\frac{R_f}{R_{in}} \qquad A_{non} = 1 + \frac{R_f}{R_{in}}", "Golden rules: no input current, V+ = V- with negative feedback."),
        ("Decibels", r"G_{dB} = 20 \log_{10} \left| \frac{V_{out}}{V_{in}} \right| = 10 \log_{10} \frac{P_{out}}{P_{in}}", "-3 dB is half power, 0.707 voltage. The two forms match at equal resistance."),
    ],
    "Electronics": [
        ("Diode equation", r"I_D = I_S (e^{V_D / (n V_T)} - 1) \qquad V_T = \frac{kT}{q}", "V_T is about 25.9 mV at 300 K."),
        ("NMOS triode", r"I_D = \mu_n C_{ox} \frac{W}{L} \left( (V_{GS} - V_t) V_{DS} - \frac{V_{DS}^2}{2} \right)", "When V_GS > V_t and V_DS < V_GS - V_t."),
        ("NMOS saturation", r"I_D = \frac{1}{2} \mu_n C_{ox} \frac{W}{L} (V_{GS} - V_t)^2 (1 + \lambda V_{DS})", "When V_DS >= V_GS - V_t."),
        ("MOSFET transconductance", r"g_m = \frac{2 I_D}{V_{GS} - V_t} = \sqrt{2 \mu_n C_{ox} \frac{W}{L} I_D}", ""),
        ("BJT active region", r"I_C = \beta I_B = I_S e^{V_{BE}/V_T} \qquad g_m = \frac{I_C}{V_T}", ""),
        ("CMOS dynamic power", r"P = \alpha C V_{DD}^2 f", "alpha is the chance of a 0 to 1 switch per cycle."),
    ],
    "Digital logic": [
        ("De Morgan", r"\overline{A + B} = \overline{A} \cdot \overline{B} \qquad \overline{A B} = \overline{A} + \overline{B}", ""),
        ("Absorption and combining", r"A + AB = A \qquad A + \overline{A} B = A + B \qquad AB + A \overline{B} = A", ""),
        ("Consensus", r"AB + \overline{A} C + BC = AB + \overline{A} C", ""),
        ("Full adder", r"S = A \oplus B \oplus C_{in} \qquad C_{out} = AB + C_{in}(A \oplus B)", ""),
        ("Carry lookahead", r"G_i = A_i B_i \qquad P_i = A_i \oplus B_i \qquad C_{i+1} = G_i + P_i C_i", ""),
        ("Two's complement range", r"-2^{n-1} \le x \le 2^{n-1} - 1", "Negate: invert every bit and add 1."),
        ("Setup time constraint", r"T_c \ge t_{pcq} + t_{pd} + t_{setup} + t_{skew}", "Fails when the clock is too fast."),
        ("Hold time constraint", r"t_{ccq} + t_{cd} \ge t_{hold} + t_{skew}", "Clock speed can't fix this one, add delay."),
        ("IEEE 754 value", r"x = (-1)^s \times 1.f \times 2^{E - bias} \qquad bias = 2^{e-1} - 1", "Single bias 127, double 1023. Subnormals use 0.f and 2^(1-bias)."),
    ],
    "Computer architecture": [
        ("CPU time", r"T = \frac{instructions \times CPI}{f_{clock}}", ""),
        ("Average CPI", r"CPI = \sum_i CPI_i \times \frac{IC_i}{IC}", ""),
        ("Amdahl's law", r"S = \frac{1}{(1 - f) + \frac{f}{s}}", "f is the share of time sped up by a factor s."),
        ("Average memory access time", r"AMAT = t_{hit} + r_{miss} \times t_{penalty}", "Nest it for L2: the L1 penalty is the L2 AMAT."),
        ("Cache address fields", r"offset = \log_2 B \qquad index = \log_2 \frac{C}{B \cdot W} \qquad tag = A - index - offset", "B block bytes, C capacity, W ways, A address bits."),
        ("CPI with memory stalls", r"CPI = CPI_{base} + \frac{accesses}{instr} \times r_{miss} \times penalty", ""),
        ("Pipeline speedup", r"S = \frac{n k}{k + n - 1} \to k", "n instructions, k equal stages, no stalls."),
    ],
    "Algorithms": [
        ("Master theorem", r"T(n) = a T(n/b) + f(n) \qquad c = \log_b a", "f smaller than n^c: n^c. Same: n^c log n. Larger and regular: f(n)."),
        ("Arithmetic and geometric sums", r"\sum_{i=1}^{n} i = \frac{n(n+1)}{2} \qquad \sum_{i=0}^{n} r^i = \frac{r^{n+1} - 1}{r - 1}", ""),
        ("Growth order", r"1 < \log n < \sqrt{n} < n < n \log n < n^2 < 2^n < n!", ""),
        ("Big O, Omega, Theta", r"f = O(g): f(n) \le c \cdot g(n) \quad for \ all \ n \ge n_0", "Omega flips the inequality, Theta is both."),
        ("Graph algorithm costs", r"BFS, DFS: O(n + m) \qquad Dijkstra: O((n + m) \log n) \qquad Bellman\text{-}Ford: O(n m)", "Dijkstra with a binary heap, no negative edges."),
    ],
    "Calculus": [
        ("Product, quotient, chain", r"(fg)' = f'g + fg' \qquad \left( \frac{f}{g} \right)' = \frac{f'g - fg'}{g^2} \qquad f(g(x))' = f'(g(x)) g'(x)", ""),
        ("Integration by parts", r"\int u \, dv = uv - \int v \, du", ""),
        ("Taylor series", r"f(x) = \sum_{n=0}^{\infty} \frac{f^{(n)}(a)}{n!} (x - a)^n", ""),
        ("Common series", r"e^x = \sum_{n=0}^{\infty} \frac{x^n}{n!} \qquad \frac{1}{1 - x} = \sum_{n=0}^{\infty} x^n", "The geometric series needs |x| < 1."),
        ("Gradient and directional derivative", r"D_u f = \nabla f \cdot u", "u is a unit vector."),
        ("Divergence theorem", r"\iint_S F \cdot dS = \iiint_V \nabla \cdot F \, dV", "S is closed with outward normal."),
    ],
    "Differential equations": [
        ("Integrating factor", r"y' + p(x) y = q(x) \qquad \mu = e^{\int p \, dx} \qquad y = \frac{1}{\mu} \int \mu q \, dx", ""),
        ("Constant coefficients", r"a r^2 + b r + c = 0", "Distinct roots: c1 e^(r1 x) + c2 e^(r2 x). Repeated: (c1 + c2 x)e^(rx). Complex a+bi: e^(ax)(c1 cos bx + c2 sin bx)."),
        ("Variation of parameters", r"y_p = -y_1 \int \frac{y_2 g}{W} dx + y_2 \int \frac{y_1 g}{W} dx", "W = y1 y2' - y2 y1', for y'' + py' + qy = g."),
        ("Laplace pairs", r"1 \to \frac{1}{s} \quad t^n \to \frac{n!}{s^{n+1}} \quad e^{at} \to \frac{1}{s - a} \quad \sin \omega t \to \frac{\omega}{s^2 + \omega^2} \quad \cos \omega t \to \frac{s}{s^2 + \omega^2}", ""),
        ("Laplace of derivatives", r"y' \to sY - y(0) \qquad y'' \to s^2 Y - s y(0) - y'(0)", ""),
    ],
    "Signals": [
        ("Euler's formula", r"e^{j\theta} = \cos \theta + j \sin \theta", ""),
        ("Fourier transform", r"X(\omega) = \int_{-\infty}^{\infty} x(t) e^{-j \omega t} dt \qquad x(t) = \frac{1}{2\pi} \int_{-\infty}^{\infty} X(\omega) e^{j \omega t} d\omega", ""),
        ("Convolution", r"(x * h)(t) = \int_{-\infty}^{\infty} x(\tau) h(t - \tau) d\tau", "Multiplication in frequency."),
        ("Nyquist sampling", r"f_s > 2 f_{max}", ""),
        ("Z-transform", r"X(z) = \sum_{n=-\infty}^{\infty} x[n] z^{-n}", ""),
    ],
    "Probability": [
        ("Bayes' rule", r"P(A|B) = \frac{P(B|A) P(A)}{P(B)}", ""),
        ("Mean and variance", r"E[X] = \sum x \, p(x) \qquad Var(X) = E[X^2] - E[X]^2", ""),
        ("Binomial", r"P(X = k) = \frac{n!}{k! (n-k)!} p^k (1 - p)^{n-k}", "Mean np, variance np(1-p)."),
        ("Poisson and exponential", r"P(X = k) = \frac{\lambda^k e^{-\lambda}}{k!} \qquad f(t) = \lambda e^{-\lambda t}", ""),
        ("Normal", r"f(x) = \frac{1}{\sigma \sqrt{2\pi}} e^{-\frac{(x - \mu)^2}{2 \sigma^2}} \qquad z = \frac{x - \mu}{\sigma}", "68% within 1 sigma, 95% within 2, 99.7% within 3."),
    ],
    "Physics": [
        ("Constant acceleration", r"v = v_0 + at \qquad x = x_0 + v_0 t + \frac{1}{2} a t^2 \qquad v^2 = v_0^2 + 2a \Delta x", ""),
        ("Energy and work", r"K = \frac{1}{2} m v^2 \qquad U = mgh \qquad W = F \cdot d", ""),
        ("Coulomb and Gauss", r"F = \frac{1}{4 \pi \epsilon_0} \frac{q_1 q_2}{r^2} \qquad \oint E \cdot dA = \frac{Q}{\epsilon_0}", ""),
        ("Magnetic force and Faraday", r"F = q v \times B \qquad \varepsilon = -\frac{d\Phi_B}{dt}", ""),
    ],
}
FORMULAS = [(subject, *row) for subject, rows in _BY_SUBJECT.items() for row in rows]

SNIPPETS = [
    ("Verilog", "State machine template", "Moore FSM, active-low async reset", """
module fsm (input wire clk, rst_n, in, output wire out);
  localparam IDLE = 2'd0, RUN = 2'd1, DONE = 2'd2;
  reg [1:0] state, next;

  always @(posedge clk or negedge rst_n)
    if (!rst_n) state <= IDLE;
    else        state <= next;

  always @(*) begin
    next = state;              // default avoids a latch
    case (state)
      IDLE:    if (in)  next = RUN;
      RUN:     if (!in) next = DONE;
      DONE:    next = IDLE;
      default: next = IDLE;
    endcase
  end

  assign out = (state == DONE);
endmodule
"""),
    ("Verilog", "Testbench template", "Clock, reset, waveform dump", """
`timescale 1ns/1ps
module tb;
  reg clk = 0, rst_n = 0, in = 0;
  wire out;
  fsm dut (.clk(clk), .rst_n(rst_n), .in(in), .out(out));

  always #5 clk = ~clk;        // 100 MHz

  initial begin
    $dumpfile("tb.vcd");
    $dumpvars(0, tb);
    #12 rst_n = 1;
    @(negedge clk) in = 1;
    @(negedge clk) in = 0;
    repeat (3) @(negedge clk);
    $finish;
  end
endmodule
"""),
    ("Shell", "Run Verilog with Icarus", "", """
iverilog -g2012 -Wall -o sim tb.v fsm.v && vvp sim && gtkwave tb.vcd
"""),
    ("C", "Read a file line by line", "POSIX getline", """
#define _POSIX_C_SOURCE 200809L
#include <stdio.h>
#include <stdlib.h>

int main(int argc, char **argv) {
    if (argc < 2) { fprintf(stderr, "usage: %s FILE\\n", argv[0]); return 1; }
    FILE *f = fopen(argv[1], "r");
    if (!f) { perror(argv[1]); return 1; }
    char *line = NULL;
    size_t cap = 0;
    ssize_t n;
    while ((n = getline(&line, &cap, f)) != -1)
        printf("%zd: %s", n, line);
    free(line);
    fclose(f);
    return 0;
}
"""),
    ("C", "Set, clear, toggle, test a bit", "Embedded registers", """
reg |=  (1u << n);          // set
reg &= ~(1u << n);          // clear
reg ^=  (1u << n);          // toggle
if (reg & (1u << n)) { }    // test
reg = (reg & ~(mask << pos)) | ((val & mask) << pos);   // write a field
"""),
    ("Shell", "Compile C with all the checks on", "Finds most memory bugs", """
gcc -std=c17 -Wall -Wextra -g -fsanitize=address,undefined main.c -o main && ./main
"""),
    ("Shell", "gdb essentials", "", """
gdb --args ./main arg1
break main.c:42      # stop at a line
run / next / step / finish / continue
print x              # print/x for hex
backtrace            # where am I
watch x              # stop when x changes
"""),
    ("Git", "Undo things safely", "", """
git restore FILE                 # throw away edits to a file
git restore --staged FILE        # unstage, keep edits
git commit --amend               # fix the last commit (before pushing)
git revert COMMIT                # undo a pushed commit with a new one
git reflog                       # find a commit you thought you lost
"""),
    ("Python", "Plot data from a CSV", "", """
import matplotlib.pyplot as plt
import pandas as pd

df = pd.read_csv("data.csv")
fig, ax = plt.subplots(figsize=(6, 4))
ax.plot(df["time"], df["voltage"], label="Vout")
ax.set(xlabel="Time (s)", ylabel="Voltage (V)", title="Step response")
ax.grid(True)
ax.legend()
fig.savefig("plot.png", dpi=200, bbox_inches="tight")
"""),
    ("Python", "Virtual environment on Windows", "PowerShell", """
py -m venv .venv
.venv\\Scripts\\Activate.ps1
pip install -r requirements.txt
"""),
    ("Python", "Dijkstra with a heap", "graph[u] = [(v, weight), ...]", """
import heapq

def dijkstra(graph, src):
    dist = {src: 0}
    heap = [(0, src)]
    while heap:
        d, u = heapq.heappop(heap)
        if d > dist[u]:
            continue
        for v, w in graph[u]:
            if d + w < dist.get(v, float("inf")):
                dist[v] = d + w
                heapq.heappush(heap, (d + w, v))
    return dist
"""),
    ("LaTeX", "Homework template", "", """
\\documentclass[11pt]{article}
\\usepackage[margin=1in]{geometry}
\\usepackage{amsmath, amssymb, graphicx}
\\title{Homework 1}
\\author{Your name}
\\begin{document}
\\maketitle
\\section*{Problem 1}
\\begin{align*}
  V &= IR \\\\
    &= (2)(5) = 10~\\text{V}
\\end{align*}
\\end{document}
"""),
]
