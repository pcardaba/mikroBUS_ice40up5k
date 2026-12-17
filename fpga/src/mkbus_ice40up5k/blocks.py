"""Hard blocks of the iCE40UP5K and memory generator, for the cockpit's "Blocks" and "Memory" pages.

Memories are generated as plain, documented Verilog that Yosys maps onto the FPGA's RAM by itself
(block RAM, single-port SPRAM or flip-flops): the code simulates as it is (no vendor model needed),
Yosys picks the block configuration and cascades blocks for large memories, and the cost is measured
by synthesizing the generated module alone.

The other hard blocks (PLL, oscillators, RGB LED driver, warm boot, DSP, hard I2C / SPI, I/O
registers) are offered as ready-to-use wrapper modules or as instantiation templates read from Yosys'
own iCE40 cell definitions.  Wrappers include a simulation model (between `ifdef SYNTHESIS / `else /
`endif) when the primitive has none, so a testbench still sees a clock.
"""
from __future__ import annotations

import json
import math
import re
import tempfile
from pathlib import Path

from .flow import SYNTH, FlowError, run
from .toolchain import Toolchain

HEADER = "// mkbus_ice40up5k:%s %s\n"          # first line of generated files: kind + parameters (to edit them again)


def _ident(name: str) -> str:
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name or ""):
        raise FlowError("%r is not a valid Verilog module name (letters, digits, _; not starting with a digit)" % name)
    return name


def parse_header(text: str) -> tuple[str, dict] | None:
    m = re.match(r"// mkbus_ice40up5k:(\w+) (\{.*\})\s*$", text.splitlines()[0] if text else "")
    if not m:
        return None
    try:
        return m[1], json.loads(m[2])
    except ValueError:
        return None


# ---------------------------------------------------------------------------------------------
# memories

MEM_KINDS = {
    "sp": "single-port RAM (one address for read and write)",
    "sdp": "simple dual-port RAM (one write port, one read port)",
    "tdp": "true dual-port RAM (two read/write ports)",
    "rom": "ROM (contents from a file)",
}
# "spram": the four 256 kbit single-port RAMs of the UltraPlus (Yosys ram_style "huge")
MEM_IMPL = {"auto": None, "block": "block", "spram": "huge", "logic": "logic"}


def memory(params: dict) -> dict:
    """Verilog for a memory: {module, instance, files: {path: text}, summary}."""
    p = dict(params)
    name = _ident(p.get("name", "ram"))
    kind = p.get("kind", "sp")
    if kind not in MEM_KINDS:
        raise FlowError("unknown memory kind %r" % kind)
    depth, width = int(p.get("depth", 1024)), int(p.get("width", 8))
    if not (2 <= depth <= 65536) or not (1 <= width <= 256):
        raise FlowError("depth must be 2..65536 words and width 1..256 bits")
    impl = p.get("impl", "auto")
    if impl not in MEM_IMPL:
        raise FlowError("unknown implementation %r" % impl)
    if kind == "tdp" and impl in ("block", "spram"):
        raise FlowError("the iCE40 RAM blocks have one write port and one read port: a true dual-port memory is built "
                        "from flip-flops (choose logic or automatic), or use two simple dual-port memories")
    if impl == "spram" and (kind != "sp" or p.get("init") or p.get("two_clocks")):
        raise FlowError("SPRAM is a single-port RAM with no initial contents: choose single-port, without initial contents")
    if impl == "spram" and p.get("write_mode", "read_first") == "read_first":
        raise FlowError("SPRAM cannot return the old data during a write: choose no-change (what the SPRAM does) or "
                        "write-first (costs a little logic)")
    async_read = bool(p.get("async_read")) and impl == "logic" and kind in ("sp", "sdp", "rom")
    out_reg = bool(p.get("out_reg")) and not async_read
    mode = p.get("write_mode", "write_first" if kind == "tdp" else "read_first")
    # reading an address while it is written (same clock, other port): defined result costs logic
    rw_check = bool(p.get("rw_check")) and kind in ("sdp", "tdp")
    two_clocks = bool(p.get("two_clocks")) and kind in ("sdp", "tdp")
    enable = bool(p.get("enable"))
    init = bool(p.get("init")) or kind == "rom"
    aw = max(1, math.ceil(math.log2(depth)))
    hexfile = "mem/%s.hex" % name
    latency = 0 if async_read else (2 if out_reg else 1)
    p.update(name=name, kind=kind, depth=depth, width=width, impl=impl, async_read=async_read, out_reg=out_reg,
             write_mode=mode, two_clocks=two_clocks, enable=enable, init=init, rw_check=rw_check)

    style = MEM_IMPL[impl]
    attrs = []
    if style:
        attrs.append('%s = "%s"' % ("rom_style" if kind == "rom" else "ram_style", style))
    if kind in ("sdp", "tdp") and not rw_check:
        attrs.append("no_rw_check")        # read and write of one address in the same cycle: result undefined
    attr = "(* %s *) " % ", ".join(attrs) if attrs else ""
    ports: list[tuple] = []            # (direction, width, name, comment)
    body: list[str] = []
    dout_names: list[str] = []
    q = "_q" if out_reg else ""        # with an output register the memory reads into <dout>_q

    def clocked(clock, lines, enable_sig=None):
        out = ["    always @(posedge %s) begin" % clock]
        if enable_sig:
            out += ["        if (%s) begin" % enable_sig] + ["    " + l for l in lines] + ["        end"]
        else:
            out += lines
        return out + ["    end"]

    def read_write(clock, we, addr, din, dout, enable_sig):
        if mode == "write_first":
            lines = ["        if (%s) begin" % we, "            mem[%s] <= %s;" % (addr, din),
                     "            %s <= %s;   // write-first: new data on the output" % (dout, din),
                     "        end else begin", "            %s <= mem[%s];" % (dout, addr), "        end"]
        elif mode == "no_change":
            lines = ["        if (%s) mem[%s] <= %s;" % (we, addr, din),
                     "        else %s <= mem[%s];   // no-change: output kept while writing" % (dout, addr)]
        else:
            lines = ["        if (%s) mem[%s] <= %s;" % (we, addr, din),
                     "        %s <= mem[%s];   // read-first: old data during a write" % (dout, addr)]
        return clocked(clock, lines, enable_sig)

    lat = "combinational" if async_read else "%d clock%s after the address" % (latency, "s" if latency > 1 else "")
    if kind in ("sp", "rom"):
        if not (async_read and kind == "rom"):
            ports.append(("input", 1, "clk", "clock"))
        if enable:
            ports.append(("input", 1, "en", "clock enable"))
        if kind == "sp":
            ports += [("input", 1, "we", "write enable"), ("input", aw, "addr", "word address"), ("input", width, "din", "data to write")]
        else:
            ports.append(("input", aw, "addr", "word address"))
        ports.append(("output", width, "dout", "read data, " + lat))
        dout_names = ["dout"]
        en = "en" if enable else None
        if kind == "sp" and async_read:
            body += clocked("clk", ["        if (we) mem[addr] <= din;"], en) + ["    assign dout = mem[addr];"]
        elif kind == "sp":
            body += read_write("clk", "we", "addr", "din", "dout" + q, en)
        elif async_read:
            body += ["    assign dout = mem[addr];"]
        else:
            body += clocked("clk", ["        dout%s <= mem[addr];" % q], en)
    elif kind == "sdp":
        wclk, rclk = ("clk_w", "clk_r") if two_clocks else ("clk", "clk")
        ports.append(("input", 1, wclk, "write clock" if two_clocks else "clock"))
        if two_clocks and not async_read:
            ports.append(("input", 1, rclk, "read clock"))
        if enable:
            ports.append(("input", 1, "en", "clock enable"))
        ports += [("input", 1, "we", "write enable"), ("input", aw, "waddr", "write address"), ("input", width, "din", "data to write"),
                  ("input", aw, "raddr", "read address"), ("output", width, "dout", "read data, " + lat.replace("address", "read address"))]
        dout_names = ["dout"]
        en = "en" if enable else None
        body += clocked(wclk, ["        if (we) mem[waddr] <= din;"], en)
        body += ["    assign dout = mem[raddr];"] if async_read else clocked(rclk, ["        dout%s <= mem[raddr];" % q], en)
    else:  # tdp
        for s_ in ("a", "b"):
            clock = "clk_" + s_ if two_clocks else "clk"
            if two_clocks or s_ == "a":
                ports.append(("input", 1, clock, "port %s clock" % s_.upper() if two_clocks else "clock"))
            if enable:
                ports.append(("input", 1, "en_" + s_, "port %s clock enable" % s_.upper()))
            ports += [("input", 1, "we_" + s_, "port %s write enable" % s_.upper()), ("input", aw, "addr_" + s_, "port %s address" % s_.upper()),
                      ("input", width, "din_" + s_, "port %s data to write" % s_.upper()),
                      ("output", width, "dout_" + s_, "port %s read data, %s" % (s_.upper(), lat))]
            dout_names.append("dout_" + s_)
            body += read_write(clock, "we_" + s_, "addr_" + s_, "din_" + s_, "dout_%s%s" % (s_, q), ("en_" + s_) if enable else None)
    if out_reg:
        regs = []
        for dn in dout_names:
            clock = ("clk_r" if kind == "sdp" else "clk_" + dn[-1]) if two_clocks else "clk"
            regs.append("    reg [%d:0] %s_q;" % (width - 1, dn) if width > 1 else "    reg %s_q;" % dn)
            body += ["    always @(posedge %s) %s <= %s_q;   // output register: one more clock, better timing" % (clock, dn, dn)]
        body = regs + body
    port_lines = []
    for i, (d, w, n, c) in enumerate(ports):
        typ = "wire" if d == "input" or async_read else "reg"
        decl = "%s %s %s%s" % (d, typ, "[%d:0] " % (w - 1) if w > 1 else "", n)
        port_lines.append("    %-34s// %s" % (decl + ("," if i < len(ports) - 1 else ""), c))
    head = HEADER % ("memory", json.dumps(p, sort_keys=True))
    doc = ["// %s: %s, %d words x %d bits (%d bits)" % (name, MEM_KINDS[kind], depth, width, depth * width),
           "// Generated by the mkbus_ice40up5k cockpit (Memory page).  Plain Verilog: Yosys maps it onto the FPGA's",
           "// %s; it simulates as it is.  Read latency: %s." % (
               {"auto": "RAM (block RAM, SPRAM or flip-flops, its choice)", "block": "block RAM (EBR, 4 kbit blocks)",
                "spram": "single-port RAM (SPRAM, 256 kbit blocks)", "logic": "flip-flops"}[impl],
               "combinational" if async_read else "%d clock cycle%s" % (latency, "s" if latency > 1 else ""))]
    if init:
        doc.append("// Initial contents: INIT_FILE, one hexadecimal word per line (%s by default)." % hexfile)
    if kind in ("sdp", "tdp") and not rw_check:
        doc.append("// Reading an address in the cycle it is written (from the other port) returns undefined data.")
    lines = [head.rstrip("\n")] + doc + ["module %s #(" % name,
             "    parameter INIT_FILE = \"%s\"" % (hexfile if init else ""),
             ") ("] + port_lines + [");", "    %sreg [%d:0] mem [0:%d];" % (attr, width - 1, depth - 1)]
    if init:
        lines += ["    initial if (INIT_FILE != \"\") $readmemh(INIT_FILE, mem);"]
    lines += body + ["endmodule", ""]
    module = "\n".join(lines)
    # instance
    names = [n for _, _, n, _ in ports]
    inst = ["%s u_%s (" % (name, name)] + ["    .%-8s(%s)%s" % (n, n, "," if i < len(names) - 1 else "")
                                           for i, n in enumerate(names)] + [");"]
    files = {"rtl/%s.v" % name: module}
    if init:
        files[hexfile] = "\n".join(["%0*x" % (math.ceil(width / 4), 0)] * depth) + "\n"
    return dict(module=module, instance="\n".join(inst), files=files, latency=latency,
                summary="%s, %d x %d bits" % (MEM_KINDS[kind], depth, width))


def estimate(text: str, top: str, tc: Toolchain, extra_files: dict | None = None) -> dict:
    """Synthesize one generated module alone: FPGA cells it needs (SB_RAM40_4K, SB_SPRAM256KA, SB_LUT4, SB_DFF...)."""
    with tempfile.TemporaryDirectory(prefix="mkbus_est_", dir=None) as d:
        d = Path(d)
        (d / "m.v").write_text(text)
        for rel, content in (extra_files or {}).items():
            (d / rel).parent.mkdir(parents=True, exist_ok=True)
            if rel.endswith(".hex"):          # an all-zero ROM would be optimized away: use varied contents
                words = content.split()
                digits = len(words[0]) if words else 1
                content = "\n".join("%0*x" % (digits, (i * 2654435761 >> 7) % (16 ** digits)) for i in range(len(words))) + "\n"
            (d / rel).write_text(content)
        lines: list[str] = []
        rc = run(tc.yosys() + ["-q", "-p", "read_verilog -sv m.v; %s -top %s -json out.json" % (SYNTH, top)],
                 d, d / "est.log", tc.env(), lines.append)
        if rc or not (d / "out.json").exists():
            raise FlowError("estimate failed: %s" % next((l for l in lines if "ERROR" in l), "see the log"))
        net = json.loads((d / "out.json").read_text())
    cells = {}
    for c in net["modules"][top]["cells"].values():
        cells[c["type"]] = cells.get(c["type"], 0) + 1
    ebr = sum(v for k, v in cells.items() if k.startswith("SB_RAM40_4K"))
    spram = cells.get("SB_SPRAM256KA", 0)
    luts = cells.get("SB_LUT4", 0)
    dffs = sum(v for k, v in cells.items() if k.startswith("SB_DFF"))
    return dict(cells=cells, bsram=ebr, spram=spram, lutram=0, luts=luts, dffs=dffs)


# ---------------------------------------------------------------------------------------------
# hard blocks

def primitive(name: str, tc: Toolchain) -> dict:
    """Ports and parameters of an iCE40 primitive, from Yosys' cell definitions."""
    from . import sv
    if tc.cells_sim() is None:
        raise FlowError("Yosys' iCE40 cell library was not found")
    lib = sv.library(tc)
    if name not in lib:
        raise FlowError("primitive %s not found in the Yosys iCE40 library" % name)
    return dict(name=name, ports=list(lib[name]["ports"]), params=list(lib[name]["params"]))


# parameters of Yosys' models that are not settings of the block (test modes, initial contents)
_INTERNAL_PARAMS = {"SB_PLL40_PAD": {"TEST_MODE", "EXTERNAL_DIVIDE_FACTOR"}, "SB_PLL40_2F_PAD": {"TEST_MODE", "EXTERNAL_DIVIDE_FACTOR"},
                    "SB_HFOSC": {"TRIM_EN"}, "SB_RAM40_4K": {"INIT_%X" % i for i in range(16)}}
_INTERNAL_PORTS = {"SB_HFOSC": {"TRIM%d" % i for i in range(10)}}
# defaults of this board instead of the generic ones of the cell library
_BOARD_PARAMS = {"SB_RGBA_DRV": {"CURRENT_MODE": '"0b1"', "RGB0_CURRENT": '"0b000001"', "RGB1_CURRENT": '"0b000001"',
                                 "RGB2_CURRENT": '"0b000001"'},
                 "SB_IO": {"PIN_TYPE": "6'b0101_00"}}


def template(name: str, tc: Toolchain) -> str:
    """Instantiation template of a primitive, ready to copy, every port commented from blockdocs."""
    from .blockdocs import DOCS, pin_docs
    pr = primitive(name, tc)
    pr["params"] = [p for p in pr["params"] if p["name"] not in _INTERNAL_PARAMS.get(name, ())]
    pr["ports"] = [p for p in pr["ports"] if p["name"] not in _INTERNAL_PORTS.get(name, ())]
    doc = DOCS.get(_DOC_OF.get(name, name), {})
    pins, sets = pin_docs(doc), {}
    for keys, values, _ in doc.get("settings", []):
        for k in keys.split(","):
            sets[k.strip()] = values
    out = ["// %s %s" % ("Wiring rules:" if i == 0 else "             ", r) for i, r in enumerate(doc.get("rules", []))]
    if pr["params"]:
        out.append("%s #(" % name)
        for i, p in enumerate(pr["params"]):
            value = _BOARD_PARAMS.get(name, {}).get(p["name"], p["default"])
            line = "    .%-16s(%s)%s" % (p["name"], value, "," if i < len(pr["params"]) - 1 else "")
            out.append(line.ljust(40) + ("  // " + sets[p["name"]] if sets.get(p["name"]) else ""))
        out.append(") u_%s (" % name.lower())
    else:
        out.append("%s u_%s (" % (name, name.lower()))
    for i, p in enumerate(pr["ports"]):
        line = "    .%-16s()%s" % (p["name"], "," if i < len(pr["ports"]) - 1 else " ")
        desc = pins.get(p["name"], "")
        out.append(line.ljust(40) + "  // %s%s%s" % (p["dir"], " " + p["range"] if p["range"] else "", ": " + desc if desc else ""))
    out.append(");")
    return "\n".join(out)


_DOC_OF = {"SB_PLL40_PAD": "pll", "SB_HFOSC": "hfosc", "SB_LFOSC": "lfosc", "SB_RGBA_DRV": "rgb", "SB_WARMBOOT": "warmboot"}


# -- PLL --------------------------------------------------------------------------------------
# The iCE40 sysCLOCK PLL (one on the UP5K), as IceStorm's icepll computes it for SIMPLE feedback:
#   PFD = fin / (DIVR+1) in 10..133 MHz, VCO = PFD x (DIVF+1) in 533..1066 MHz, fout = VCO / 2^DIVQ (DIVQ 1..6),
#   FILTER_RANGE from the PFD frequency.

def pll_settings(fin: float, fout: float) -> dict:
    """Best DIVR / DIVF / DIVQ for fout (icepll's search, SIMPLE feedback); FlowError when out of range."""
    if not 16 <= fout <= 275:
        raise FlowError("PLL output %g MHz: the iCE40 PLL gives 16..275 MHz (SIMPLE feedback)" % fout)
    best = None
    for divr in range(16):
        pfd = fin / (divr + 1)
        if not 10 <= pfd <= 133:
            continue
        for divf in range(128):
            vco = pfd * (divf + 1)
            if not 533 <= vco <= 1066:
                continue
            for divq in range(1, 7):
                f = vco / (1 << divq)
                if best is None or abs(f - fout) < abs(best["mhz"] - fout) - 1e-9:
                    best = dict(divr=divr, divf=divf, divq=divq, mhz=f, vco=vco, pfd=pfd)
    if best is None:
        raise FlowError("no PLL setting for %g MHz from %g MHz" % (fout, fin))
    pfd = best["pfd"]
    best["filter"] = 1 if pfd < 17 else 2 if pfd < 26 else 3 if pfd < 44 else 4 if pfd < 66 else 5 if pfd < 101 else 6
    return best


PLL_DEFAULTS = dict(name="pll", mhz=96.0, lock=True, reset=False, half=False)


def _pll_params(params: dict) -> dict:
    p = dict(PLL_DEFAULTS)
    p.update({k: v for k, v in params.items() if k in PLL_DEFAULTS})
    p["name"] = _ident(p["name"])
    try:
        p["mhz"] = float(p["mhz"])
    except (TypeError, ValueError):
        raise FlowError("the PLL frequency must be a number (MHz)")
    for k in ("lock", "reset", "half"):
        p[k] = bool(p[k]) and str(p[k]).lower() not in ("0", "false", "off")
    return p


def pll(params: dict, tc: Toolchain | None, fin: float) -> dict:
    """PLL wrapper on the board clock pin: SB_PLL40_PAD (or SB_PLL40_2F_PAD with a half-frequency second output),
    dividers from pll_settings(), the outputs and control inputs asked for, and a simulation model."""
    p = _pll_params(params)
    name, fout = p["name"], p["mhz"]
    st = pll_settings(fin, fout)
    achieved = st["mhz"]
    prim = "SB_PLL40_2F_PAD" if p["half"] else "SB_PLL40_PAD"
    ports = [("input", "", "clock_pin", "the %g MHz oscillator: connect to the top-level port on pin CLK (the PLL input pad)" % fin, "clk")]
    if p["reset"]:
        ports.append(("input", "", "reset", "1: PLL stopped and reset (asynchronous: any source)", "1'b0"))
    ports.append(("output", "", "clock_out", "%.6g MHz (global clock network)" % achieved, "clk_fast"))
    if p["half"]:
        ports.append(("output", "", "clock_half", "%.6g MHz, in step with clock_out (output B: pin SCK can then not be an input)"
                      % (achieved / 2), "clk_half"))
    if p["lock"]:
        ports.append(("output", "", "locked", "1 when locked; asynchronous: synchronize it (2 flip-flops) before use", "locked"))
    has = {x[2] for x in ports}
    decl = [("    %-6s wire %s%s%s" % (d, rng, n, "," if i < len(ports) - 1 else "")).ljust(36) + " // " + c
            for i, (d, rng, n, c, _) in enumerate(ports)]
    prm = ['.FEEDBACK_PATH("SIMPLE")', ".DIVR(4'd%d)" % st["divr"], ".DIVF(7'd%d)" % st["divf"], ".DIVQ(3'd%d)" % st["divq"],
           ".FILTER_RANGE(3'd%d)" % st["filter"]]
    if p["half"]:
        prm += ['.PLLOUT_SELECT_PORTA("GENCLK")', '.PLLOUT_SELECT_PORTB("GENCLK_HALF")']
    else:
        prm.append('.PLLOUT_SELECT("GENCLK")')
    out_a = ".PLLOUTGLOBALA(clock_out), .PLLOUTGLOBALB(clock_half)" if p["half"] else ".PLLOUTGLOBAL(clock_out)"
    conn = [".PACKAGEPIN(clock_pin), %s," % out_a,
            ".RESETB(%s), .BYPASS(1'b0)%s" % ("~reset" if p["reset"] else "1'b1", ", .LOCK(locked)" if p["lock"] else "")]
    sim = ["    // simulation model (the PLL has none in the open-source library): ideal clocks, locked 100 input clocks",
           "    // after start / reset",
           "    wire stop = %s;" % ("reset" if "reset" in has else "1'b0"),
           "    reg lock = 1'b0;",
           "    integer n = 0;",
           "    always @(posedge clock_pin or posedge stop)",
           "        if (stop) begin n <= 0; lock <= 1'b0; end",
           "        else if (n < 100) n <= n + 1;",
           "        else lock <= 1'b1;",
           "    real half = %.6f;   // half period of clock_out in ns (timescale 1ns)" % (500.0 / achieved),
           "    reg clk = 1'b0;",
           "    always #(half) clk = ~clk;",
           "    assign clock_out = clk & lock;"]
    if p["half"]:
        sim += ["    reg clkh = 1'b0;",
                "    always @(posedge clk) clkh <= lock ? ~clkh : 1'b0;",
                "    assign clock_half = clkh & lock;"]
    if p["lock"]:
        sim.append("    assign locked = lock;")
    summary = ["// %s: iCE40 PLL (%s), %g MHz in -> %.6g MHz out (asked %g MHz), VCO %.6g MHz." % (name, prim, fin, achieved, fout, st["vco"]),
               "// fout = fin x (DIVF+1) / ((DIVR+1) x 2^DIVQ) = %g x %d / (%d x %d)  (dividers: IceStorm's icepll method)."
               % (fin, st["divf"] + 1, st["divr"] + 1, 1 << st["divq"]),
               "// clock_pin must be the top-level port on pin CLK: the PLL takes its clock straight from that pad.",
               "// Generated by the mkbus_ice40up5k cockpit (Blocks page)."]
    module = "\n".join([(HEADER % ("pll", json.dumps(p, sort_keys=True))).rstrip(), "`timescale 1ns / 1ps"] + summary + [
        "module %s (" % name] + decl + [");",
        "`ifdef SYNTHESIS",
        "    %s #(" % prim,
        "        " + ",\n        ".join(prm),
        "    ) u_pll (",
        "        " + "\n        ".join(conn),
        "    );",
        "`else"] + sim + ["`endif", "endmodule", ""])
    inst = ["%s u_%s (" % (name, name)]
    for i, (d, rng, n, c, sig) in enumerate(ports):
        inst.append(("    .%-12s(%s)%s" % (n, sig, "," if i < len(ports) - 1 else "")).ljust(36) + " // " + c)
    inst.append(");")
    info = ["%.6g MHz achieved (asked %g MHz, %+.3f %%), VCO %.6g MHz, DIVR %d, DIVF %d, DIVQ %d, FILTER_RANGE %d." % (
        achieved, fout, 100.0 * (achieved - fout) / fout, st["vco"], st["divr"], st["divf"], st["divq"], st["filter"])]
    if p["half"]:
        info.append("clock_half: %.6g MHz. The second PLL output takes pin SCK's input path: SCK can only be an output then." % (achieved / 2))
    info.append("The PLL takes its clock from pin CLK directly: connect clock_pin to the top-level port on CLK, and use "
                "that port for nothing else. Timing: nextpnr works out the PLL clocks itself (Constraints page): no SDC line needed.")
    return dict(module=module, instance="\n".join(inst), files={"rtl/%s.v" % name: module}, info=" ".join(info),
                primitive=template(prim, tc) if tc else None,
                freqs=dict(clock_out=achieved, clock_half=achieved / 2, vco=st["vco"]), settings=st)


# -- oscillators --------------------------------------------------------------------------------

HFOSC_DIV = {48.0: "0b00", 24.0: "0b01", 12.0: "0b10", 6.0: "0b11"}


def osc_options() -> list[float]:
    return sorted(HFOSC_DIV, reverse=True)


def oscillator(params: dict, tc: Toolchain | None = None) -> dict:
    """SB_HFOSC wrapper: 48 / 24 / 12 / 6 MHz, +-10 %, with a simulation model."""
    name = _ident(params.get("name", "osc"))
    try:
        want = float(params.get("mhz", 12))
    except (TypeError, ValueError):
        raise FlowError("the oscillator frequency must be a number (MHz)")
    f = min(HFOSC_DIV, key=lambda x: abs(x - want))
    enable = bool(params.get("enable"))
    p = dict(name=name, mhz=want, enable=enable)
    module = "\n".join([
        (HEADER % ("osc", json.dumps(p, sort_keys=True))).rstrip(),
        "`timescale 1ns / 1ps",
        "// %s: internal oscillator SB_HFOSC, %g MHz (48 MHz%s), accuracy +-10 %%: fine for timers, LEDs," % (
            name, f, "" if f == 48 else " / %d" % round(48 / f)),
        "// low-power designs; use the 48 MHz oscillator of the board (pin CLK) when the frequency matters (UART, USB).",
        "// The output starts about 100 us after power-up / enable (data sheet: tCLKHF_PU).",
        "// Generated by the mkbus_ice40up5k cockpit (Blocks page).",
        "module %s (" % name,
        ("    input  wire enable,       // 1: running, 0: stopped (saves power)\n" if enable else "") +
        "    output wire clk           // %g MHz" % f,
        ");",
        "`ifdef SYNTHESIS",
        '    SB_HFOSC #(.CLKHF_DIV("%s")) u_osc (.CLKHFPU(1\'b1), .CLKHFEN(%s), .CLKHF(clk));' % (HFOSC_DIV[f], "enable" if enable else "1'b1"),
        "`else",
        "    // simulation model (SB_HFOSC has none): ideal clock",
        "    reg c = 1'b0;",
        "    always #(%.6f) c = %s;   // half period in ns (timescale 1ns)" % (500.0 / f, "enable ? ~c : 1'b0" if enable else "~c"),
        "    assign clk = c;",
        "`endif",
        "endmodule", ""])
    instance = "%s u_%s (\n%s    .clk(clk_osc)\n);" % (name, name, "    .enable(1'b1),\n" if enable else "")
    return dict(module=module, instance=instance, files={"rtl/%s.v" % name: module}, primitive=tc and template("SB_HFOSC", tc),
                info="%g MHz (CLKHF_DIV = \"%s\"), +-10 %%. Timing: nextpnr constrains this clock itself (Constraints page)."
                % (f, HFOSC_DIV[f]))


def lf_oscillator(params: dict, tc: Toolchain | None = None) -> dict:
    """SB_LFOSC wrapper: 10 kHz, with a simulation model."""
    name = _ident(params.get("name", "lfosc"))
    p = dict(name=name)
    module = "\n".join([
        (HEADER % ("lfosc", json.dumps(p, sort_keys=True))).rstrip(),
        "`timescale 1ns / 1ps",
        "// %s: low-power internal oscillator SB_LFOSC, 10 kHz (wide tolerance): slow timers, power-saving states." % name,
        "// Generated by the mkbus_ice40up5k cockpit (Blocks page).",
        "module %s (" % name,
        "    output wire clk           // 10 kHz",
        ");",
        "`ifdef SYNTHESIS",
        "    SB_LFOSC u_osc (.CLKLFPU(1'b1), .CLKLFEN(1'b1), .CLKLF(clk));",
        "`else",
        "    reg c = 1'b0;",
        "    always #(50000.0) c = ~c;   // half period in ns: 10 kHz",
        "    assign clk = c;",
        "`endif",
        "endmodule", ""])
    instance = "%s u_%s (\n    .clk(clk_10k)\n);" % (name, name)
    return dict(module=module, instance=instance, files={"rtl/%s.v" % name: module}, primitive=tc and template("SB_LFOSC", tc),
                info="10 kHz. Timing: nextpnr constrains this clock itself.")


# -- RGB LED ------------------------------------------------------------------------------------
# SB_RGBA_DRV: three constant-current sinks.  RGBx_CURRENT is a thermometer code of up to 6 ones; each one adds
# 4 mA (full-current mode) or 2 mA (CURRENT_MODE "0b1", half-current mode).  Board: RGB0 green, RGB1 blue, RGB2 red.
RGB_OF_COLOUR = {"red": "RGB2", "green": "RGB0", "blue": "RGB1"}


def _rgb_code(ma: float, half: bool) -> tuple[str, float]:
    step = 2.0 if half else 4.0
    n = max(0, min(6, int(round(ma / step))))
    return "0b" + "0" * (6 - n) + "1" * n, n * step


def rgb(params: dict, tc: Toolchain | None = None) -> dict:
    """Wrapper of the RGB LED driver for the LED D5 of the board: colour names, current in mA, PWM inputs."""
    name = _ident(params.get("name", "rgb_led"))
    try:
        ma = float(params.get("ma", 2))
    except (TypeError, ValueError):
        raise FlowError("the LED current must be a number (mA)")
    if not 0 < ma <= 12:
        raise FlowError("LED current: 2 to 12 mA in half-current mode (the LED takes 25 mA at most; 2-4 mA is bright enough)")
    code, real = _rgb_code(ma, True)
    p = dict(name=name, ma=ma)
    module = "\n".join([
        (HEADER % ("rgb", json.dumps(p, sort_keys=True))).rstrip(),
        "`timescale 1ns / 1ps",
        "// %s: the user RGB LED D5 of the board on the constant-current driver SB_RGBA_DRV, %g mA per colour" % (name, real),
        "// (half-current mode, RGBx_CURRENT = \"%s\").  The LED has no series resistor: drive it only like this." % code,
        "// red / green / blue = 1: that colour on (use a PWM signal for dimming and mixing).",
        "// The outputs led_r / led_g / led_b must be top-level ports on pins LED_R, LED_G, LED_B (Pins page).",
        "// Generated by the mkbus_ice40up5k cockpit (Blocks page).",
        "module %s (" % name,
        "    input  wire red,          // 1: red on",
        "    input  wire green,        // 1: green on",
        "    input  wire blue,         // 1: blue on",
        "    output wire led_r,        // to the top-level port on pin LED_R (RGB2)",
        "    output wire led_g,        // to the top-level port on pin LED_G (RGB0)",
        "    output wire led_b         // to the top-level port on pin LED_B (RGB1)",
        ");",
        "`ifdef SYNTHESIS",
        "    SB_RGBA_DRV #(",
        '        .CURRENT_MODE("0b1"),',
        '        .RGB0_CURRENT("%s"), .RGB1_CURRENT("%s"), .RGB2_CURRENT("%s")' % (code, code, code),
        "    ) u_drv (",
        "        .CURREN(1'b1), .RGBLEDEN(1'b1),",
        "        .RGB0PWM(green), .RGB1PWM(blue), .RGB2PWM(red),",
        "        .RGB0(led_g), .RGB1(led_b), .RGB2(led_r)",
        "    );",
        "`else",
        "    // simulation model: the driver sinks current (pin low) while the colour is on",
        "    assign led_r = red ? 1'b0 : 1'bz;",
        "    assign led_g = green ? 1'b0 : 1'bz;",
        "    assign led_b = blue ? 1'b0 : 1'bz;",
        "`endif",
        "endmodule", ""])
    instance = "%s u_%s (\n    .red(r_on), .green(g_on), .blue(b_on),\n    .led_r(led_r), .led_g(led_g), .led_b(led_b)\n);" % (name, name)
    return dict(module=module, instance=instance, files={"rtl/%s.v" % name: module}, primitive=tc and template("SB_RGBA_DRV", tc),
                info="%g mA per colour (RGBx_CURRENT = \"%s\", half-current mode). Pins: led_r on LED_R, led_g on LED_G, "
                     "led_b on LED_B (the build refuses anything else on these pins)." % (real, code))


# -- warm boot ------------------------------------------------------------------------------------
# no2bootloader's multiboot image (bootloader/README.md): image 0 boot stub, image 1 USB DFU bootloader, image 2 the user
# design (0x080000), image 3 the second user slot (0x0c0000).  SB_WARMBOOT reloads the FPGA from one of them.
WARMBOOT_IMAGES = {"bootloader": (0, 1), "design": (1, 0), "slot2": (1, 1), "stub": (0, 0)}


def warmboot(params: dict, tc: Toolchain | None = None) -> dict:
    """Wrapper of SB_WARMBOOT: reboot into the USB bootloader (or another image) from the design."""
    name = _ident(params.get("name", "reboot"))
    target = params.get("target", "bootloader")
    if target not in WARMBOOT_IMAGES:
        raise FlowError("warm boot target: %s" % ", ".join(WARMBOOT_IMAGES))
    s1, s0 = WARMBOOT_IMAGES[target]
    what = {"bootloader": "the USB bootloader (DFU: ready for `mkbus_ice40up5k program`, no button needed)",
            "design": "this design again (a full reconfiguration)", "slot2": "the second user design slot (0x0c0000)",
            "stub": "the boot stub (as at power-up: it reads the RESET button)"}[target]
    p = dict(name=name, target=target)
    module = "\n".join([
        (HEADER % ("warmboot", json.dumps(p, sort_keys=True))).rstrip(),
        "// %s: on a rising edge of `go` the FPGA reloads itself from the flash and starts %s." % (name, what),
        "// SB_WARMBOOT image %d (S1 = %d, S0 = %d) of the bootloader's multiboot layout.  Drive `go` from a flip-flop" % (2 * s1 + s0, s1, s0),
        "// (a clean level): the reload starts at once and the whole design stops." ,
        "// Generated by the mkbus_ice40up5k cockpit (Blocks page).",
        "module %s (" % name,
        "    input wire clk,           // any clock of the design",
        "    input wire go             // 1: reboot (e.g. a long press of a button, or a command received on USB / UART)",
        ");",
        "    reg boot = 1'b0;",
        "    always @(posedge clk) boot <= go;",
        "`ifdef SYNTHESIS",
        "    SB_WARMBOOT u_warmboot (.BOOT(boot), .S1(1'b%d), .S0(1'b%d));" % (s1, s0),
        "`else",
        "    always @(posedge boot) $display(\"%%t: %s: warm boot to image %d (%s)\", $time);" % (name, 2 * s1 + s0, target),
        "`endif",
        "endmodule", ""])
    instance = "%s u_%s (\n    .clk(clk),\n    .go(reboot_request)\n);" % (name, name)
    return dict(module=module, instance=instance, files={"rtl/%s.v" % name: module}, primitive=tc and template("SB_WARMBOOT", tc),
                info="Starts %s. The bootloader is image 1, your design image 2 (bootloader/README.md)." % what)


# The catalogue shown on the Blocks page.  usage: key in nextpnr's report; available: iCE40UP5K count.
CATALOGUE = [
    dict(id="pll", short="Multiplies or divides the 48 MHz clock (16 to 275 MHz).", group="Clocks", title="PLL (SB_PLL40_PAD)",
         usage="ICESTORM_PLL", available=1, kind="generator",
         text="Makes a new clock from the 48 MHz oscillator: e.g. 96 MHz for fast logic, 25.125 MHz for VGA. Wrapper with a "
              "simulation model; the dividers are computed for the frequency you ask."),
    dict(id="hfosc", short="On-chip clock, 48 / 24 / 12 / 6 MHz, no pin needed.", group="Clocks", title="48 MHz oscillator (SB_HFOSC)",
         usage="ICESTORM_HFOSC", available=1, kind="generator",
         text="On-chip clock, 48 MHz divided by 1, 2, 4 or 8, +-10 %: no pin needed; can be stopped to save power."),
    dict(id="lfosc", short="On-chip 10 kHz clock for slow, low-power timers.", group="Clocks", title="10 kHz oscillator (SB_LFOSC)",
         usage="ICESTORM_LFOSC", available=1, kind="generator",
         text="On-chip 10 kHz clock: slow timers, wake-up and power-saving logic."),
    dict(id="SB_GB", short="Puts a signal on a global network.", group="Clocks", title="Global buffer (SB_GB)", usage="SB_GB",
         available=8, kind="template", prim="SB_GB",
         text="Drives a clock or a high fan-out signal (reset, enable) on one of the 8 global networks. nextpnr inserts global "
              "buffers for clocks by itself: use it for a reset or enable with thousands of loads."),
    dict(id="rgb", short="The RGB LED D5 of the board, constant current.", group="Board", title="RGB LED driver (SB_RGBA_DRV)",
         usage="SB_RGBA_DRV", available=1, kind="generator",
         text="Drives the board's RGB LED D5 with a set current (no resistor on the board): red / green / blue inputs, "
              "PWM for dimming and colour mixing."),
    dict(id="warmboot", short="Reboot into the USB bootloader from your design.", group="Board", title="Warm boot (SB_WARMBOOT)",
         usage="SB_WARMBOOT", available=1, kind="generator",
         text="Reloads the FPGA from the flash: into the USB bootloader (to program the next design without the buttons), "
              "or another image of the flash."),
    dict(id="memory", short="120 kbit block RAM + 1 Mbit SPRAM: Memory page.", group="Storage", title="Block RAM and SPRAM",
         usage="ICESTORM_RAM", available=30, kind="link",
         text="30 blocks of 4 kbit (120 kbit) and 4 single-port RAMs of 256 kbit (1 Mbit): configure them on the Memory page."),
    dict(id="SB_SPRAM256KA", short="16 k x 16 single-port RAM, 4 of them.", group="Storage", title="Single-port RAM (SB_SPRAM256KA)",
         usage="ICESTORM_SPRAM", available=4, kind="template", prim="SB_SPRAM256KA",
         text="256 kbit (16384 words of 16 bits) single-port RAM with per-nibble write mask and power-saving modes. The "
              "Memory page generates it for you (SPRAM)."),
    dict(id="SB_MAC16", short="16 x 16 multiply-accumulate, 8 of them.", group="Arithmetic", title="DSP block (SB_MAC16)",
         usage="ICESTORM_DSP", available=8, kind="template", prim="SB_MAC16",
         text="Multiplier 16 x 16 (or two 8 x 8) with a 32-bit accumulator. Yosys puts the multiplications of your Verilog "
              "(a * b) into these blocks by itself; instantiate it only for the accumulator or pipeline modes."),
    dict(id="SB_IO", short="Registered and DDR I/O on a pin.", group="I/O", title="I/O cell (SB_IO)", usage="SB_IO", available=39,
         kind="template", prim="SB_IO",
         text="The I/O cell of a pin, with its input / output / enable registers: DDR (two bits per clock), registers at the "
              "pin for tight timing, tri-state."),
    dict(id="SB_IO_I3C", short="I/O with switchable pull-ups (J3.4, J3.5).", group="I/O", title="I3C pad (SB_IO_I3C)",
         usage="IO_I3C", available=2, kind="template", prim="SB_IO_I3C",
         text="Like SB_IO, with on-chip pull-ups the design can switch on and off (an I2C / I3C bus without resistors)."),
    dict(id="SB_I2C", short="Hard I2C controller / target (2).", group="Interfaces", title="I2C controller (SB_I2C)", usage="SB_I2C",
         available=2, kind="template", prim="SB_I2C",
         text="Hard I2C block programmed through a small system bus (registers): controller or target, 7 / 10-bit addresses."),
    dict(id="SB_SPI", short="Hard SPI controller / target (2).", group="Interfaces", title="SPI controller (SB_SPI)", usage="SB_SPI",
         available=2, kind="template", prim="SB_SPI",
         text="Hard SPI block programmed through a small system bus (registers): controller (up to 4 chip selects) or target."),
    dict(id="SB_LEDDA_IP", short="Breathing / blinking LED controller.", group="Interfaces", title="LED PWM controller (SB_LEDDA_IP)",
         usage="SB_LEDDA_IP", available=1, kind="template", prim="SB_LEDDA_IP",
         text="Makes the PWM signals of the RGB driver by itself: blinking, breathing, colour (as the bootloader's LED)."),
]


def doc(block_id: str, board=None) -> dict:
    """Documentation of a block (blockdocs), with the board pins that can take it for I/O blocks."""
    from . import constraints
    from .blockdocs import DOCS
    d = dict(DOCS.get(block_id, {}))
    kind = d.pop("pinsets", None)
    if kind and board is not None:
        feat = {"sbio": "ddr", "i3c": "i3c"}[kind]
        ok = lambda p: constraints.io_features(p)[feat][0]                              # noqa: E731
        d["board_pins"] = ["%s (%s)" % (p.name, ", ".join([p.io] + ([p.where] if p.connector else []) + (["input only"] if p.direction == "in" else [])))
                           for p in board.pins if ok(p)]
        d["board_pins_not"] = ["%s (%s)" % (p.name, p.io) for p in board.pins if not ok(p)]
        d["board_count"] = len(d["board_pins"])
        d["feature"] = feat                                                               # Pins page highlight
        d["board_summary"] = ("On this board: %d pins can take it%s. The build checks it." % (
            len(d["board_pins"]), "; not the LED driver pins LED_R / LED_G / LED_B" if kind == "sbio" else ""))
    return d


def generate(block_id: str, params: dict, tc: Toolchain, fin: float) -> dict:
    entry = next((b for b in CATALOGUE if b["id"] == block_id), None)
    if not entry:
        raise FlowError("unknown block %r" % block_id)
    if block_id == "pll":
        return pll(params, tc, fin)
    if block_id == "hfosc":
        return oscillator(params, tc)
    if block_id == "lfosc":
        return lf_oscillator(params, tc)
    if block_id == "rgb":
        return rgb(params, tc)
    if block_id == "warmboot":
        return warmboot(params, tc)
    if entry["kind"] == "template":
        return dict(module=None, instance=template(entry["prim"], tc), files={}, info="")
    raise FlowError("%s is configured on its own page" % entry["title"])
