"""Tests of the timing constraints (SDC file): parser, checks, derived clocks, nextpnr file, build."""
import _env  # noqa: F401  (test settings: first import)
import importlib.util
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from mkbus_ice40up5k import flow, project, timing, timing_report
from mkbus_ice40up5k.board import Board
from mkbus_ice40up5k.cli import new_project
from mkbus_ice40up5k.toolchain import Toolchain

HAVE_TOOLS = bool(importlib.util.find_spec("yowasp_yosys") or shutil.which("yosys")) and \
    bool(importlib.util.find_spec("yowasp_nextpnr_ice40") or shutil.which("nextpnr-ice40"))


def b32(n):
    return format(n, "032b")


def netlist(cells=None, ports=None, nets=None):
    """A small synthesized-like iCE40 netlist: clk (bit 2) clocks q_DFF directly (synth_ice40 inserts no input
    buffer: nextpnr does); outputs led (3), data[1:0] (4, 5)."""
    ports = ports or {"clk": {"direction": "input", "bits": [2]}, "rst_n": {"direction": "input", "bits": [6]},
                      "led": {"direction": "output", "bits": [3]}, "data": {"direction": "output", "bits": [4, 5]}}
    cells = dict(cells or {})
    cells.setdefault("q_DFF", dff(2, 3))
    names = {"clk": {"hide_name": 0, "bits": [2]}, "led": {"hide_name": 0, "bits": [3]}, "data": {"hide_name": 0, "bits": [4, 5]},
             "rst_n": {"hide_name": 0, "bits": [6]}}
    names.update(nets or {})
    return {"modules": {"top": {"ports": ports, "cells": cells, "netnames": names}}}


def pll_cell(pad=2, out=20, typ="SB_PLL40_PAD", **params):
    p = {"FEEDBACK_PATH": "SIMPLE", "DIVR": b32(0), "DIVF": b32(15), "DIVQ": b32(3), "FILTER_RANGE": b32(4)}
    p.update(params)
    outs = {"PLLOUTGLOBAL": [out], "PLLOUTCORE": [], "LOCK": [22]} if typ in ("SB_PLL40_PAD", "SB_PLL40_CORE") else \
        {"PLLOUTGLOBALA": [out], "PLLOUTGLOBALB": [out + 1], "LOCK": [22]}
    inp = "PACKAGEPIN" if typ.endswith("PAD") else "REFERENCECLK"
    return {"type": typ, "parameters": p, "connections": dict(outs, **{inp: [pad]}),
            "port_directions": dict({k: "output" for k in outs}, **{inp: "input"})}


def dff(clk, q, d=None):
    return {"type": "SB_DFF", "parameters": {}, "connections": {"C": [clk], "D": [q if d is None else d], "Q": [q]},
            "port_directions": {"C": "input", "D": "input", "Q": "output"}}


def kinds(an):
    return [(n.line, n.kind) for n in an.notes]


class ParserTest(unittest.TestCase):
    def test_words(self):
        cmds = timing.parse('# comment\ncreate_clock -name "a b" -period 10 \\\n   [get_ports {clk}] ;# tail\nset_false_path -from x; set_units -time ns\n')
        self.assertEqual([c.name for c in cmds], ["create_clock", "set_false_path", "set_units"])
        c = cmds[0]
        self.assertEqual(c.line, 2)
        self.assertEqual(c.words[2], "a b")
        q = c.words[5]
        self.assertIsInstance(q, timing.Cmd)
        self.assertEqual((q.name, q.words[1]), ("get_ports", "clk"))
        self.assertIsInstance(q.words[1], timing.Brace)
        self.assertEqual(cmds[2].line, 4)

    def test_index_without_braces(self):
        c = timing.parse("set_output_delay -clock c 1 [get_ports data[0]]")[0]
        self.assertEqual(c.words[-1].words[1], "data[0]")

    def test_syntax_errors(self):
        for text in ("create_clock -period 10 [get_ports {clk]", "create_clock [get_ports clk", "a ]", "x {a}b"):
            with self.assertRaises(timing.SdcError, msg=text):
                timing.parse(text)


class AnalyseTest(unittest.TestCase):
    def test_without_design(self):
        an = timing.analyse("set p 20\ncreate_clock -name clk -period $p [get_ports clk]\n"
                            "create_clock -name vclk -period 10\n"
                            "set_input_delay -clock vclk -max 3 [get_ports din]\n"
                            "set_multicycle_path 2 -to x\nset_false_path -from a -to b\nreport_timing\n")
        self.assertFalse(an.errors, an.notes)
        self.assertEqual({c.name: (c.source, round(c.mhz, 3)) for c in an.clocks}, {"clk": ("sdc", 50.0), "vclk": ("virtual", 100.0)})
        self.assertEqual(len(an.io_delays), 1)
        self.assertEqual(an.io_delays[0].which, "max")
        self.assertEqual([k for _, k in kinds(an)].count("kept"), 3)
        self.assertEqual(an.emit, [])                      # nothing for nextpnr without a design

    def test_errors_have_lines(self):
        an = timing.analyse("create_clok -period 10 [get_ports clk]\ncreate_clock [get_ports clk]\n"
                            "create_clock -period -5 [get_ports clk]\nset_units -time ps\ncreate_clock -per 10 -foo 1 [get_ports a]\n"
                            "create_clock -period 10 -waveform {0 2} [get_ports clk]\nget_ports x\n")
        errs = {n.line: n.text for n in an.errors}
        self.assertIn("did you mean create_clock", errs[1])
        self.assertEqual(sorted(errs), [1, 2, 3, 4, 5, 7])
        self.assertIn((6, "warning"), kinds(an))           # duty cycle != 50 %: nextpnr ignores it

    def test_design_names(self):
        d = timing.Design(netlist(), "top")
        an = timing.analyse("create_clock -period 10 [get_ports clck]\ncreate_clock -period 10 [get_ports led]\n"
                            "set_output_delay -clock clk 2 [get_ports rst_n]\nset_output_delay -clock clk 2 [get_ports data]\n"
                            "create_clock -period 10 [get_ports clk]\n", d)
        errs = {n.line: n.text for n in an.errors}
        self.assertIn("Did you mean: clk", errs[1])
        self.assertIn("output port", errs[2])
        self.assertIn("input port", errs[3])               # output delay on an input (clock defined later: accepted)
        self.assertNotIn(4, errs)                          # bus name: every bit
        self.assertEqual(an.io_delays[-1].ports, ["data[0]", "data[1]"])

    def test_port_clock_stays_on_the_port(self):
        d = timing.Design(netlist(), "top")
        an = timing.analyse("create_clock -name sys -period 40 [get_ports clk]\n", d)
        self.assertEqual([(c.name, k, o) for c, k, o in an.emit], [("sys", "get_ports", "clk")])
        self.assertIn("create_clock -name {sys} -period 40.000000 [get_ports {clk}]", an.nextpnr_sdc())

    def test_global_buffer_passes_the_clock(self):
        cells = {"gb": {"type": "SB_GB", "parameters": {}, "connections": {"USER_SIGNAL_TO_GLOBAL_BUFFER": [2],
                                                                            "GLOBAL_BUFFER_OUTPUT": [10]}},
                 "q_DFF": dff(10, 3)}
        an = timing.analyse("", timing.Design(netlist(cells), "top"), ("clk", 48.0))
        self.assertEqual(an.unclocked, [])
        self.assertEqual(an.clock_of.get(10), "clk")

    def test_board_clock_automatic(self):
        d = timing.Design(netlist(), "top")
        an = timing.analyse("", d, ("clk", 48.0))
        self.assertEqual([(c.name, c.source, round(c.mhz, 3)) for c in an.clocks], [("clk", "board", 48.0)])
        an = timing.analyse("create_clock -period 10 [get_ports clk]\n", d, ("clk", 48.0))
        self.assertEqual([c.source for c in an.clocks], ["sdc"])
        self.assertIn((1, "warning"), kinds(an))           # differs from the oscillator

    def test_pll_derived(self):
        cells = {"u_pll": pll_cell(), "a": dff(20, 30)}
        d = timing.Design(netlist(cells, nets={"fast": {"hide_name": 0, "bits": [20]}}), "top")
        an = timing.analyse("", d, ("clk", 48.0))
        self.assertEqual({c.name: round(c.mhz, 3) for c in an.clocks}, {"clk": 48.0, "fast": 96.0})
        self.assertEqual([o for _, _, o in an.emit], ["clk"])      # nextpnr derives the PLL clock itself
        # a user clock on the PLL output wins, with a warning when the settings disagree
        an = timing.analyse("create_clock -name f -period 5 [get_nets fast]\n", d, ("clk", 48.0))
        self.assertEqual({c.name: round(c.mhz, 3) for c in an.clocks}["f"], 200.0)
        self.assertIn((1, "warning"), kinds(an))
        # generated clock: computed from its source, checked against the settings
        an = timing.analyse("create_generated_clock -name g -source [get_ports clk] -multiply_by 2 [get_nets fast]\n", d, ("clk", 48.0))
        self.assertEqual({c.name: round(c.mhz, 3) for c in an.clocks}["g"], 96.0)
        self.assertFalse(an.warnings, an.notes)

    def test_pll_outputs(self):
        mhz = lambda t, **p: {k: round(v[0], 3) for k, v in timing.pll_output_mhz(t, p, 48.0).items()}   # noqa: E731
        base = dict(DIVR=b32(0), DIVF=b32(15), DIVQ=b32(3))
        self.assertEqual(mhz("SB_PLL40_PAD", **base)["PLLOUTGLOBAL"], 96.0)
        self.assertEqual(mhz("SB_PLL40_PAD", PLLOUT_SELECT="GENCLK_HALF", **base)["PLLOUTCORE"], 48.0)
        two = mhz("SB_PLL40_2_PAD", PLLOUT_SELECT_PORTB="GENCLK_HALF", **base)
        self.assertEqual((two["PLLOUTGLOBALA"], two["PLLOUTGLOBALB"]), (48.0, 48.0))     # A: the pad's own clock
        self.assertEqual(mhz("SB_PLL40_2F_PAD", PLLOUT_SELECT_PORTB="GENCLK_HALF", **base)["PLLOUTGLOBALB"], 48.0)
        self.assertEqual(mhz("SB_PLL40_PAD", FEEDBACK_PATH="DELAY", DIVR=b32(0), DIVF=b32(1), DIVQ=b32(3))["PLLOUTGLOBAL"], 96.0)

    def test_pll_warnings(self):
        d = timing.Design(netlist({"u_pll": pll_cell(DIVF=b32(40)), "a": dff(20, 30)}), "top")      # VCO 1968 MHz
        an = timing.analyse("", d, ("clk", 48.0))
        self.assertTrue(any("VCO" in n.text for n in an.warnings), an.notes)

    def test_oscillators(self):
        cells = {"osc": {"type": "SB_HFOSC", "parameters": {"CLKHF_DIV": "0b10"}, "connections": {"CLKHFEN": ["1"], "CLKHF": [40]}},
                 "lf": {"type": "SB_LFOSC", "parameters": {}, "connections": {"CLKLF": [41]}},
                 "a": dff(40, 30), "b": dff(41, 31)}
        d = timing.Design(netlist(cells), "top")                 # no port_directions: elaborated netlist
        mhz = sorted(round(c.mhz, 4) for c in timing.analyse("", d).clocks)
        self.assertEqual(mhz, [0.01, 12.0])

    def test_unclocked(self):
        d = timing.Design(netlist({"a": dff(3, 30), "b": dff(3, 31)}), "top")     # led (bit 3, a flip-flop output) clocks a, b
        an = timing.analyse("", d, ("clk", 48.0))
        self.assertEqual(an.unclocked, [("led", 2)])
        self.assertTrue(an.warnings)
        an = timing.analyse("create_clock -period 100 [get_nets led]\n", d, ("clk", 48.0))
        self.assertEqual(an.unclocked, [])
        self.assertEqual(timing.analyse("", d).unclocked, [("clk", 1), ("led", 2)])    # no board clock

    def test_mac16_c_input_is_no_clock(self):
        mac = {"type": "SB_MAC16", "parameters": {}, "connections": {"CLK": [2], "C": [3]}}
        an = timing.analyse("", timing.Design(netlist({"m": mac}), "top"), ("clk", 48.0))
        self.assertEqual(an.unclocked, [])

    def test_starter_is_clean(self):
        an = timing.analyse(timing.starter("clk", 48.0), timing.Design(netlist(), "top"), ("clk", 48.0))
        self.assertFalse(an.errors or an.warnings, an.notes)
        self.assertEqual([c.source for c in an.clocks], ["sdc"])


def dffs(name, clk, d, q):
    c = dff(clk, q, d)
    c["attributes"] = {"src": "rtl/top.v:9.1-9.9"}
    return {name: c}


def lut(i, o):
    return {"type": "SB_LUT4", "parameters": {}, "connections": {"I0": i, "O": [o]},
            "port_directions": {"I0": "input", "O": "output"}}


class CrossingTest(unittest.TestCase):
    """clk (bit 2) and a PLL clock (bit 20); registers named by their Q nets."""

    def design(self, cells, nets):
        cells = dict(cells, u_pll=pll_cell())
        base = {"r[0]": [100], "s1": [101], "s2": [102], "w": [110, 111], "w_f": [112, 113], "x": [120], "g": [121],
                "g_f": [122], "in_s": [130]}
        base.update(nets)
        return timing.Design(netlist(cells, nets={k: {"hide_name": 0, "bits": v} for k, v in base.items()}), "top")

    def check(self, cells, nets=None):
        d = self.design(cells, nets or {})
        an = timing.analyse("", d, ("clk", 48.0))
        return {(g["register"], g["level"]): g for g in timing.crossings(d, an.clock_of)}

    def test_synchronizer_and_single_flop(self):
        cells = {}
        cells.update(dffs("r0", 2, 100, 100))                  # source in clk
        cells.update(dffs("s1", 20, 100, 101))                 # 2 flip-flops in the PLL domain
        cells.update(dffs("s2", 20, 101, 102))
        g = self.check(cells)
        self.assertEqual(list(g), [("s1", "ok")])
        cells["s2"]["connections"]["D"] = [999]                # s1 now feeds nothing: no second stage
        cells["lut"] = lut([101], 998)
        self.assertEqual(list(self.check(cells)), [("s1", "bad")])

    def test_bus_and_logic(self):
        cells = {}
        for i in range(2):
            cells.update(dffs("w%d" % i, 2, 110 + i, 110 + i))
            cells.update(dffs("wf%d" % i, 20, 110 + i, 112 + i))
        cells.update(dffs("x0", 2, 120, 120))
        cells["and"] = {"type": "SB_LUT4", "parameters": {}, "connections": {"I0": [120], "I1": [100], "O": [140]},
                        "port_directions": {"I0": "input", "I1": "input", "O": "output"}}
        cells.update(dffs("g0", 20, 140, 122))
        g = self.check(cells)
        self.assertIn("bus of 2 bits", g[("w_f", "bad")]["verdict"])
        self.assertIn("logic between", g[("g_f", "bad")]["verdict"])
        self.assertEqual(g[("w_f", "bad")]["bits"], ["w_f[0]", "w_f[1]"])

    def test_input_pin(self):
        cells = dffs("i1", 2, 6, 130)                           # rst_n sampled once by clk
        self.assertEqual(list(self.check(cells)), [("in_s", "info")])


class ReportPageTest(unittest.TestCase):
    def test_histogram_and_sources(self):
        log = ("Info: Slack histogram:\nInfo: [ -1539,    420) |****\nInfo: [  420,  2379) |+\n"
               "Info: Slack histogram:\nInfo:  legend: * represents 1 endpoint(s)\nInfo: [ -500,  1000) |**\n"
               "Info: [  1000,  2500) | \nInfo: Checksum\n")
        self.assertEqual(timing_report.histogram(log), [dict(lo=-0.5, hi=1.0, count=2), dict(lo=1.0, hi=2.5, count=0)])
        with tempfile.TemporaryDirectory() as d:
            root = new_project(Path(d) / "p", "blinky")
            p = project.load(root)
            self.assertEqual(timing_report.sources(p, "rtl/top.v:12.5-12.9|/share/ice40/cells_map.v:13.6-13.47|rtl/nope.v:3.1-3.2"),
                             [dict(file="rtl/top.v", line=12)])
            self.assertEqual(timing_report.load(p, Board())["built"], False)


class ProjectFileTest(unittest.TestCase):
    def test_timing_section_and_old_clock(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "rtl").mkdir()
            (Path(d) / "rtl" / "top.v").write_text("module top; endmodule\n")
            (Path(d) / "project.toml").write_text('[project]\nsources = ["rtl/*.v"]\n[clock]\nmhz = 50\n[timing]\nsdc = "c/t.sdc"\n')
            p = project.load(d)
            self.assertEqual((p.clock_mhz, p.sdc.relative_to(p.root).as_posix()), (50.0, "c/t.sdc"))
            text = project.dumps(p.raw)
            self.assertIn('sdc = "c/t.sdc"', text)
            self.assertIn("mhz = 50.0", text)
            raw = dict(p.raw)
            raw.pop("clock")
            p = project.save(d, raw)
            self.assertIsNone(p.clock_mhz)
            (Path(d) / "project.toml").write_text('[project]\nsources = ["rtl/*.v"]\n[timing]\nsdc = "../x.sdc"\n')
            with self.assertRaises(project.ProjectError):
                project.load(d)

    def test_templates_have_clean_constraints(self):
        for t in sorted(p.name for p in (Path(flow.__file__).parent / "templates").iterdir() if p.is_dir()):
            with tempfile.TemporaryDirectory() as d:
                p = project.load(new_project(Path(d) / t, t))
                self.assertIsNone(p.clock_mhz, t)
                self.assertTrue(p.sdc.exists(), t)
                an = flow.timing_constraints(p, Board(), None)
                self.assertFalse(an.errors or an.warnings, (t, an.notes))


class ReportTest(unittest.TestCase):
    def test_names_and_unconstrained(self):
        with tempfile.TemporaryDirectory() as d:
            rep = Path(d) / "report.json"
            rep.write_text(json.dumps({"utilization": {}, "fmax": {"clk$SB_IO_IN_$glb_clk": {"achieved": 200.0, "constraint": 48.0},
                                                                   "div_q": {"achieved": 300.0, "constraint": 12.0},
                                                                   "pllclk": {"achieved": 90.0, "constraint": 96.0}}}))
            an = timing.analyse("create_clock -name sys -period 20.833 [get_ports clk]\n", timing.Design(netlist(), "top"))
            log = ("Info: constraining clock net 'clk' to 48.00 MHz\n"
                   "Info:     Derived frequency constraint of 96.0 MHz for net pllclk\n")
            _, fmax, free = flow.read_report(rep, log, an)
            self.assertEqual(fmax, {"sys": (200.0, 48.0), "div_q": (300.0, 0.0), "pllclk": (90.0, 96.0)})
            self.assertEqual(free, ["div_q"])
            _, fmax, free = flow.read_report(rep, log, an, fallback=True)       # old [clock] mhz: every clock has a target
            self.assertEqual(free, [])


@unittest.skipUnless(HAVE_TOOLS, "Yosys / nextpnr not installed")
class BuildTest(unittest.TestCase):
    def build(self, template, top_v=None, sdc=None):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        root = new_project(Path(d) / "p", template)
        if top_v:
            (root / "rtl" / "top.v").write_text(top_v)
        if sdc is not None:
            (root / "timing.sdc").write_text(sdc)
        return flow.build(project.load(root), Board(), Toolchain(), log=lambda _l: None)

    def test_pll_template(self):
        res = self.build("pll_clock")
        # clk only feeds the PLL pad: no path of its own to time
        self.assertEqual({k: round(w, 1) for k, (_, w) in res.fmax.items()}, {"fast_clk": 60.0})
        self.assertEqual(res.unconstrained, [])
        self.assertTrue(res.timing_ok)

    def test_board_clock_without_sdc_and_unconstrained_clock(self):
        top = """module top (input wire clk, output reg led = 1'b0);
    reg [3:0] n = 0;
    always @(posedge clk) n <= n + 1'b1;
    always @(posedge n[3]) led <= ~led;           // a clock made by logic
endmodule
"""
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        root = new_project(Path(d) / "p", "blinky")
        for f in (root / "rtl").iterdir():
            f.unlink()
        (root / "rtl" / "top.v").write_text(top)
        (root / "timing.sdc").unlink()
        (root / "project.toml").write_text('[project]\nname = "p"\ntop = "top"\nsources = ["rtl/top.v"]\n'
                                           '[pins]\nclk = "CLK"\nled = "J3.1"\n')
        res = flow.build(project.load(root), Board(), Toolchain(), log=lambda _l: None)
        self.assertEqual(round(res.fmax["clk"][1], 2), 48.0)
        self.assertEqual(len(res.unconstrained), 1)
        self.assertTrue(any("no timing constraint" in w for w in res.warnings))
        names = json.loads((root / "build" / "clocks.json").read_text())["names"]
        self.assertIn("clk", names.values())

    def test_failing_timing_keeps_the_report(self):
        top = """module top (input wire clk, output reg [7:0] out = 0, output wire locked);
    wire fast;
    pll u_pll (.clock_pin(clk), .clock_out(fast), .locked(locked));
    reg [31:0] a = 0, b = 0, af = 0, bf = 0, s = 0;
    always @(posedge fast) a <= a + 32'd3;
    always @(posedge fast) b <= b ^ {b[30:0], a[31]};
    always @(posedge fast) begin af <= a; bf <= b; s <= af + bf + (af >> 3) + (bf << 5); out <= s[31:24] ^ s[7:0]; end
endmodule
"""
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        root = new_project(Path(d) / "p", "pll_clock")
        (root / "rtl" / "top.v").write_text(top)
        from mkbus_ice40up5k import blocks
        (root / "rtl" / "pll.v").write_text(blocks.pll(dict(name="pll", mhz=150), None, 48.0)["module"])
        text = (root / "project.toml").read_text()
        (root / "project.toml").write_text(text[:text.index("[pins]")] + '[pins]\nclk = "CLK"\nlocked = "J4.3"\n'
                                           'out = ["J3.1", "J3.2", "J3.3", "J3.4", "J3.5", "J3.6", "J3.7", "J3.8"]\n')
        p = project.load(root)
        res = flow.build(p, Board(), Toolchain(), log=lambda _l: None)
        self.assertTrue(res.bitstream.exists())
        self.assertFalse(res.timing_ok)
        r = timing_report.load(p, Board())
        self.assertFalse(r["timing_ok"])
        fast = [c for c in r["clocks"] if c["name"] == "fast"][0]
        self.assertLess(fast["slack"], 0)
        self.assertAlmostEqual(fast["need_mhz"], 150.0, delta=0.5)       # nextpnr's PLL model: 150.06
        worst = r["paths"][0]
        self.assertEqual(worst["to_clock"], "fast")
        self.assertTrue(any(x["file"] == "rtl/top.v" for x in worst["lines"]), worst["lines"])
        self.assertTrue(worst["advice"])
        self.assertTrue(r["histogram"])

    def test_cut_carry_chain_advice(self):
        top = """module top (input wire clk, input wire rx, output reg tick = 1'b0);
    // a bit timer loaded with a constant other than 0: set and reset flip-flops mixed, carry chain cut
    reg [9:0] cnt = 0;
    reg run = 0;
    always @(posedge clk) begin
        run <= rx ? 1'b1 : run;
        if (!run) cnt <= 10'd208;
        else if (cnt == 10'd416) cnt <= 10'd0;
        else cnt <= cnt + 1'b1;
        tick <= cnt == 10'd416;
    end
endmodule
"""
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        root = new_project(Path(d) / "p", "blinky")
        for f in (root / "rtl").iterdir():
            f.unlink()
        (root / "rtl" / "top.v").write_text(top)
        (root / "timing.sdc").write_text("create_clock -period 8 [get_ports clk]\n")         # 125 MHz: fails
        (root / "project.toml").write_text('[project]\nname = "p"\ntop = "top"\nsources = ["rtl/top.v"]\n'
                                           '[pins]\nclk = "CLK"\nrx = "RX"\ntick = "TX"\n')
        p = project.load(root)
        flow.build(p, Board(), Toolchain(), log=lambda _l: None)
        r = timing_report.load(p, Board())
        advice = " ".join(a for path in r["paths"] for a in path["advice"])
        self.assertIn("carry chain is cut", advice)

    def test_sdc_error_stops_the_build(self):
        with self.assertRaises(flow.FlowError):
            self.build("blinky", sdc="create_clock -period 10 [get_nets nope]\n")


if __name__ == "__main__":
    unittest.main()
