"""Tests of the Blocks / Memory generators (Yosys and Icarus Verilog parts run when installed)."""
import _env  # noqa: F401  (test settings: first import)
import importlib.util
import itertools
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from mkbus_ice40up5k import blockdocs, blocks, flow, project
from mkbus_ice40up5k.board import Board
from mkbus_ice40up5k.toolchain import Toolchain

HAVE_YOSYS = bool(importlib.util.find_spec("yowasp_yosys") or shutil.which("yosys"))
HAVE_IVERILOG = bool(shutil.which("iverilog") or Toolchain().find("iverilog"))
GENERATED = {"pll": "SB_PLL40_PAD", "hfosc": "SB_HFOSC", "lfosc": "SB_LFOSC", "rgb": "SB_RGBA_DRV", "warmboot": "SB_WARMBOOT"}


def module_ports(text):
    return re.findall(r"^\s*(?:input|output)\s+(?:wire|reg)\s+(?:\[[^\]]+\]\s+)?(\w+)", text, re.M)


class MemoryTest(unittest.TestCase):
    def test_header_round_trip_and_instance(self):
        g = blocks.memory(dict(name="buf", kind="sdp", depth=512, width=32, two_clocks=True, init=True))
        kind, params = blocks.parse_header(g["module"])
        self.assertEqual((kind, params["depth"], params["width"]), ("memory", 512, 32))
        self.assertEqual(sorted(g["files"]), ["mem/buf.hex", "rtl/buf.v"])
        self.assertEqual(len(g["files"]["mem/buf.hex"].split()), 512)
        inst_ports = re.findall(r"\.(\w+)\s*\(", g["instance"])
        self.assertEqual(inst_ports, module_ports(g["module"]))
        self.assertIn("no_rw_check", g["module"])                       # default: undefined collision, no extra logic

    def test_validation(self):
        for bad in (dict(name="1bad"), dict(name="x", depth=1), dict(name="x", kind="tdp", impl="block"),
                    dict(name="x", kind="sdp", impl="spram"), dict(name="x", impl="spram", init=True),
                    dict(name="x", impl="spram", write_mode="read_first"), dict(name="x", impl="lut")):
            with self.assertRaises(Exception, msg=bad):
                blocks.memory(bad)

    @unittest.skipUnless(HAVE_IVERILOG, "Icarus Verilog not installed")
    def test_all_variants_compile(self):
        iv = Toolchain().find("iverilog") or shutil.which("iverilog")
        with tempfile.TemporaryDirectory() as d:
            n = 0
            for kind, impl, ar, oreg, two, en in itertools.product(["sp", "sdp", "tdp", "rom"], ["auto", "logic"], [0, 1], [0, 1], [0, 1], [0, 1]):
                g = blocks.memory(dict(name="m%d" % n, kind=kind, depth=32, width=8, impl=impl, async_read=ar, out_reg=oreg,
                                       two_clocks=two, enable=en))
                f = Path(d) / ("m%d.v" % n)
                f.write_text(g["module"])
                r = subprocess.run([iv, "-g2012", "-t", "null", str(f)], capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, (kind, impl, ar, oreg, two, en, r.stderr))
                n += 1

    @unittest.skipUnless(HAVE_YOSYS, "Yosys not installed")
    def test_estimates(self):
        tc = Toolchain()
        for params, ebr, spram in [(dict(kind="sdp", depth=256, width=16), 1, 0),
                                   (dict(kind="sdp", depth=4096, width=16), 16, 0),
                                   (dict(kind="rom", depth=512, width=8), 1, 0),
                                   (dict(kind="sp", depth=16384, width=16, impl="spram", write_mode="no_change"), 0, 1),
                                   (dict(kind="sp", depth=32768, width=16, impl="spram", write_mode="no_change"), 0, 2)]:
            g = blocks.memory(dict(params, name="m"))
            e = blocks.estimate(g["module"], "m", tc, {k: v for k, v in g["files"].items() if k.endswith(".hex")})
            self.assertEqual((e["bsram"], e["spram"]), (ebr, spram), params)


class HardBlocksTest(unittest.TestCase):
    def test_oscillator(self):
        g = blocks.oscillator(dict(name="osc", mhz=13))
        self.assertIn('CLKHF_DIV("0b10")', g["module"])                 # 12 MHz, nearest to 13
        self.assertIn("`ifdef SYNTHESIS", g["module"])
        self.assertEqual(blocks.osc_options(), [48.0, 24.0, 12.0, 6.0])

    def test_pll_settings_match_icepll(self):
        # values printed by IceStorm's icepll -i 48 -o <MHz>
        for mhz, want in ((25.175, (3, 66, 5, 1, 25.125)), (100, (2, 49, 3, 1, 100.0)), (36, (0, 11, 4, 4, 36.0)),
                          (16, (2, 63, 6, 1, 16.0)), (96, (0, 15, 3, 4, 96.0))):
            s = blocks.pll_settings(48.0, mhz)
            self.assertEqual((s["divr"], s["divf"], s["divq"], s["filter"], round(s["mhz"], 3)), want, mhz)
        with self.assertRaises(Exception):
            blocks.pll_settings(48.0, 300)

    def test_rgb_and_warmboot(self):
        g = blocks.rgb(dict(name="led", ma=4))
        self.assertIn('RGB0_CURRENT("0b000011")', g["module"])
        self.assertIn(".RGB0(led_g), .RGB1(led_b), .RGB2(led_r)", g["module"])      # board colours
        with self.assertRaises(Exception):
            blocks.rgb(dict(ma=30))
        g = blocks.warmboot(dict(name="rb", target="bootloader"), None)
        self.assertIn(".S1(1'b0), .S0(1'b1)", g["module"])                        # image 1: the DFU bootloader
        self.assertEqual(blocks.parse_header(g["module"])[0], "warmboot")

    @unittest.skipUnless(HAVE_YOSYS, "Yosys not installed")
    def test_templates(self):
        tc = Toolchain()
        for b in blocks.CATALOGUE:
            if b["kind"] == "template":
                t = blocks.template(b["prim"], tc)
                self.assertIn(b["prim"], t)
        self.assertNotIn("TRIM0", blocks.template("SB_HFOSC", tc))      # internal ports / parameters hidden
        self.assertIn('.CURRENT_MODE    ("0b1")', blocks.template("SB_RGBA_DRV", tc))   # board default
        g = blocks.pll(dict(name="pll", mhz=96), tc, 48.0)
        self.assertIn(".DIVF(7'd15)", g["module"])
        self.assertIn("96 MHz achieved", g["info"])


class PllTest(unittest.TestCase):
    """The PLL wrapper with every option: ports, simulation model, and a real build."""
    ALL = dict(name="pll", mhz=72, lock=True, reset=True, half=True)

    def test_variants(self):
        for i, opts in enumerate([{}, dict(lock=False), self.ALL, dict(half=True)]):
            g = blocks.pll(dict(opts, name="p%d" % i), None, 48.0)
            self.assertEqual(re.findall(r"\.(\w+)\s*\(", g["instance"]), module_ports(g["module"]), opts)
            kind, params = blocks.parse_header(g["module"])
            self.assertEqual(blocks.pll(params, None, 48.0)["module"], g["module"])      # edit again: same module
        self.assertIn("SB_PLL40_2F_PAD", blocks.pll(self.ALL, None, 48.0)["module"])

    @unittest.skipUnless(HAVE_IVERILOG, "Icarus Verilog not installed")
    def test_simulation_model(self):
        tc = Toolchain()
        g = blocks.pll(self.ALL, None, 48.0)
        tb = """`timescale 1ns / 1ps
module tb;
    reg clk = 1'b0;
    always #10.4167 clk = ~clk;                      // 48 MHz
    reg rst = 1'b0;
    wire co, ch, lk;
    pll u (.clock_pin(clk), .reset(rst), .clock_out(co), .clock_half(ch), .locked(lk));
    realtime last = 0, p = 0, lasth = 0, ph = 0;
    always @(posedge co) begin if (last > 0) p = $realtime - last; last = $realtime; end
    always @(posedge ch) begin if (lasth > 0) ph = $realtime - lasth; lasth = $realtime; end
    initial begin
        wait (lk);
        #3000;
        $display("RESULT %f %f", p, ph);
        rst = 1'b1;
        #200;
        $display("STOPPED %b %b", lk, co);
        $finish;
    end
endmodule
"""
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "pll.v").write_text(g["module"])
            (Path(d) / "tb.v").write_text(tb)
            iv, vvp = tc.find("iverilog") or shutil.which("iverilog"), tc.find("vvp") or shutil.which("vvp")
            r = subprocess.run([iv, "-g2012", "-o", "sim", "tb.v", "pll.v"], cwd=d, capture_output=True, text=True, env=tc.env())
            self.assertEqual(r.returncode, 0, r.stderr)
            r = subprocess.run([vvp, "-n", "sim"], cwd=d, capture_output=True, text=True, env=tc.env())
            out = r.stdout
        res = [float(x) for x in re.search(r"RESULT (.*)", out)[1].split()]
        period = 1000 / 72
        self.assertAlmostEqual(res[0], period, delta=0.01, msg=out)
        self.assertAlmostEqual(res[1], 2 * period, delta=0.01, msg=out)
        self.assertIn("STOPPED 0 0", out)

    @unittest.skipUnless(HAVE_YOSYS, "Yosys not installed")
    def test_every_option_builds(self):
        tc = Toolchain()
        g = blocks.pll(dict(self.ALL, mhz=60), tc, 48.0)
        top = """module top(input clk, input rst_n, output reg a = 0, output reg b = 0, output f);
    wire co, ch;
    pll u (.clock_pin(clk), .reset(~rst_n), .clock_out(co), .clock_half(ch), .locked(f));
    always @(posedge co) a <= ~a;
    always @(posedge ch) b <= ~b;
endmodule
"""
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "rtl").mkdir()
            (Path(d) / "rtl" / "pll.v").write_text(g["module"])
            (Path(d) / "rtl" / "top.v").write_text(top)
            (Path(d) / "project.toml").write_text('[project]\nname = "t"\ntop = "top"\nsources = ["rtl/*.v"]\n'
                                                  '[pins]\nclk = "CLK"\nrst_n = "RESET"\na = "J3.1"\nb = "J3.2"\nf = "J3.3"\n')
            res = flow.build(project.load(d), Board(), tc, log=lambda _l: None)
            self.assertTrue(res.bitstream.exists())
            self.assertEqual(round(res.utilization["ICESTORM_PLL"][0]), 1)


class DocsTest(unittest.TestCase):
    def test_every_block_documented(self):
        for b in blocks.CATALOGUE:
            d = blockdocs.DOCS.get(b["id"])
            self.assertTrue(d and d["what"] and d["links"], b["id"])
            for label, url in d["links"]:
                self.assertTrue(url.startswith(("https://www.latticesemi.com/", "https://prjicestorm.readthedocs.io/", "../")), url)

    def test_every_pin_has_timing_rules(self):
        for bid, d in blockdocs.DOCS.items():
            for n, (kind, clk, note) in d.get("timing", {}).items():
                self.assertIn(n, [x for x, _, _ in d["pins"]], (bid, n))
                self.assertIn(kind, blockdocs.TIMING_KINDS, (bid, n))
                self.assertTrue(note, (bid, n))
                if kind == "sync":
                    self.assertTrue(any(k == "clock" and x == clk for x, (k, _, _) in d["timing"].items()), (bid, n))
            if d.get("timing"):
                self.assertTrue(d.get("rules"), bid)

    @unittest.skipUnless(HAVE_YOSYS, "Yosys not installed")
    def test_every_port_documented(self):
        tc = Toolchain()
        prims = {b["id"]: b.get("prim") for b in blocks.CATALOGUE}
        prims.update(GENERATED, memory=None)
        for bid, prim in prims.items():
            if prim:
                ports = {p["name"] for p in blocks.primitive(prim, tc)["ports"]} - set(blocks._INTERNAL_PORTS.get(prim, ()))
                documented = set(blockdocs.pin_names(blockdocs.DOCS[bid]))
                self.assertEqual(documented - set(blocks._INTERNAL_PORTS.get(prim, ())), ports, bid)

    def test_board_pins(self):
        d = blocks.doc("SB_IO", Board())
        self.assertEqual(d["board_count"], 36)                           # every user pin but the 3 LED pins
        self.assertIn("LED_R (RGB2)", d["board_pins_not"])
        self.assertEqual(blocks.doc("SB_IO_I3C", Board())["board_count"], 2)


if __name__ == "__main__":
    unittest.main()
