"""Tests of the design views data: names, VCD reader, chip grid, schematic netlist (Yosys when installed)."""
import _env  # noqa: F401  (test settings: first import)
import importlib.util
import shutil
import tempfile
import unittest
from pathlib import Path

from mkbus_ice40up5k import project, views

TEMPLATES = Path(project.__file__).with_name("templates")

VCD = """$date today $end
$timescale 1ns $end
$scope module tb $end
$var wire 1 ! clk $end
$var reg 4 " cnt [3:0] $end
$scope module dut $end
$var wire 1 ! clk $end
$upscope $end
$upscope $end
$enddefinitions $end
#0
$dumpvars
0!
b0000 "
$end
#5
1!
#10
0!
b0001 "
#15
1!
#20
0!
b0010 "
#25
x!
"""


class NamesTest(unittest.TestCase):
    def test_display_name(self):
        self.assertEqual(views.display_name("$paramod\\uart_tx\\CLKS_PER_BIT=s32'00000000000000000000000011010101"),
                         "uart_tx(CLKS_PER_BIT=213)")
        self.assertEqual(views.display_name("$paramod\\m\\N=s4'1111"), "m(N=-1)")
        self.assertEqual(views.display_name("top"), "top")


class VcdTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "w.vcd"
        self.path.write_text(VCD)

    def tearDown(self):
        self.tmp.cleanup()

    def test_parse(self):
        v = views.Vcd(self.path)
        self.assertEqual(v.timescale, "1ns")
        self.assertEqual(v.end, 25)
        self.assertEqual([(s["scope"], s["name"], s["width"]) for s in v.signals],
                         [("tb", "clk", 1), ("tb", "cnt[3:0]", 4), ("tb.dut", "clk", 1)])
        times, values = v.changes[0]
        self.assertEqual((list(times), list(values)), ([0, 5, 10, 15, 20, 25], ["0", "1", "0", "1", "0", "x"]))
        self.assertIs(v.changes[2], v.changes[0])                      # same VCD id code
        self.assertEqual(list(v.changes[1][1]), ["0000", "0001", "0010"])  # as written, leading zeros kept

    def test_window_and_density(self):
        v = views.Vcd(self.path)
        w = v.window(0, 10, 20, 1000)                                  # zoomed in: every change
        self.assertEqual(w["points"], [[10, "0"], [15, "1"], [20, "0"]])
        self.assertEqual(w["dense"], [])
        w = v.window(0, 0, 25, 2)                                      # 2 pixels: changes merge
        self.assertTrue(w["dense"])
        self.assertLessEqual(len(w["points"]), 3)


    def test_reader_pieces_and_odd_values(self):
        # the file is read a piece at a time: words cut at the end of a piece, x / z, wide and real values
        from unittest import mock
        text = VCD.replace('$var reg 4 " cnt [3:0] $end', '$var reg 4 " cnt [3:0] $end\n$var wire 80 # wide [79:0] $end\n$var real 64 % r $end')
        text += "#30\nb1x0z \"\nb%s #\nr1.5 %%\n#40\nbz #\nx\"\n" % ("1" * 80)
        self.path.write_text(text)
        whole = views.Vcd(self.path)
        for size in (1, 2, 3, 7, 64):
            with mock.patch.object(views, "_CHUNK", size):
                v = views.Vcd(self.path)
            self.assertEqual(v.end, 40)
            for sid in range(len(v.signals)):
                self.assertEqual((list(v.changes[sid][0]), list(v.changes[sid][1])),
                                 (list(whole.changes[sid][0]), list(whole.changes[sid][1])), (size, sid))
        self.assertEqual(list(whole.changes[1][1])[-2:], ["1x0z", "x"])
        self.assertEqual([s["name"] for s in whole.signals[2:4]], ["wide[79:0]", "r"])
        self.assertEqual(list(whole.changes[2][1]), ["1" * 80, "z"])           # more than 64 bits: kept as text
        self.assertEqual(list(whole.changes[3][1]), ["1.5"])                   # a real number
        self.path.write_text("no definitions here")
        with self.assertRaises(views.FlowError):
            views.Vcd(self.path)

    def test_window_matches_a_plain_walk(self):
        # the window finds each pixel by bisection: same result as walking through every change
        import random

        def walk(ts, vs, t0, t1, px):
            import bisect
            lo, hi = max(bisect.bisect_right(ts, t0) - 1, 0), bisect.bisect_right(ts, t1)
            points, dense, prev = [], [], None
            bucket = max(t1 - t0, 1) / max(px, 1)
            for k in range(lo, hi):
                tk = ts[k]
                b = int((tk - t0) // bucket) if tk >= t0 else -1
                if points and b == prev and b >= 0:
                    start = points[-1][0]
                    if dense and dense[-1][1] >= start - 2 * bucket:
                        dense[-1][1] = tk
                    else:
                        dense.append([start, tk])
                    points[-1] = [tk, vs[k]]
                else:
                    points.append([tk, vs[k]])
                prev = b
            return dict(points=points, dense=dense)
        rnd = random.Random(7)
        t, lines = 0, []
        for _ in range(3000):
            t += rnd.choice((1, 1, 2, 5, 40, 700))
            lines.append("#%d\n%d!" % (t, rnd.randint(0, 1)))
        self.path.write_text("$var wire 1 ! a $end\n$enddefinitions $end\n" + "\n".join(lines) + "\n")
        v = views.Vcd(self.path)
        ts, vs = list(v.changes[0][0]), list(v.changes[0][1])
        for _ in range(300):
            t0 = rnd.randint(-50, v.end)
            t1 = t0 + rnd.choice((3, 50, 900, 20000, v.end))
            px = rnd.choice((1, 7, 100, 1000))
            self.assertEqual(v.window(0, t0, t1, px), walk(ts, vs, t0, t1, px), (t0, t1, px))


class ChipGridTest(unittest.TestCase):
    def test_up5k_grid(self):
        g = views.chip_grid()
        self.assertEqual((g["rows"], g["cols"], g["top_y"]), (32, 26, 31))
        flat = [k for row in g["kinds"] for k in row]
        self.assertEqual(flat.count("logic"), 660)                     # 660 tiles x 8 logic cells = 5280
        self.assertEqual(flat.count("ram"), 60)                        # 30 block RAMs, 2 tiles each
        self.assertEqual(flat.count("dsp"), 32)                        # 8 DSP blocks, 4 tiles each
        self.assertEqual(g["kinds"][0][1], "io")                       # row 0: the top of the chip (IOT pins)


class ResourcesTest(unittest.TestCase):
    def test_failed_build_uses_synthesis_counts(self):
        import json
        with tempfile.TemporaryDirectory() as d:
            shutil.copytree(TEMPLATES / "blinky", d, dirs_exist_ok=True)
            b = Path(d) / "build"
            b.mkdir()
            cells = {"a%d" % i: {"type": t} for i, t in enumerate(["SB_CARRY"] * 600 + ["SB_DFF"] * 500 + ["SB_LUT4"] * 650 +
                                                                   ["SB_RAM40_4K"] * 3 + ["SB_MAC16"])}
            ports = {"clk": {"direction": "input", "bits": [2]}, "led": {"direction": "output", "bits": [3]}}
            (b / "synth.json").write_text(json.dumps({"modules": {"top": {"cells": cells, "ports": ports}}}))
            (b / "nextpnr.log").write_text("Info: ...\nERROR: Unable to find legal placement for cell 'x'\n")
            p = project.load(d)
            c = views.chip_map(p)
            self.assertIn("legal placement", c["failed"])
            rows = {r["key"]: r for r in c["resources"]["rows"]}
            self.assertEqual(c["resources"]["source"], "synthesis")
            self.assertEqual((rows["alu"]["used"], rows["alu"]["total"]), (600, 5280))
            self.assertEqual(rows["logic"]["used"], 650)                       # a logic cell = a LUT + a flip-flop
            self.assertEqual(rows["alu"]["levels"], (50, 70))                  # carry chains: stricter levels
            self.assertEqual(rows["io"]["used"], 2)
            self.assertEqual((rows["icestorm_ram"]["used"], rows["icestorm_dsp"]["used"]), (3, 1))

    def test_placement_of_a_build(self):
        import json
        with tempfile.TemporaryDirectory() as d:
            shutil.copytree(TEMPLATES / "blinky", d, dirs_exist_ok=True)
            b = Path(d) / "build"
            b.mkdir()
            cells = {"c_LC": {"type": "ICESTORM_LC", "attributes": {"NEXTPNR_BEL": "X5/Y30/lc3"},
                              "parameters": {"LUT_INIT": "0110", "DFF_ENABLE": "1", "CARRY_ENABLE": "0"}},
                     "u.d_LC": {"type": "ICESTORM_LC", "attributes": {"NEXTPNR_BEL": "X5/Y30/lc4"},
                                "parameters": {"LUT_INIT": "0000", "DFF_ENABLE": "1", "CARRY_ENABLE": "1"}},
                     "led$sb_io": {"type": "SB_IO", "attributes": {"NEXTPNR_BEL": "X19/Y0/io1"}, "connections": {"PACKAGE_PIN": [3]}},
                     "$PACKER_GND": {"type": "ICESTORM_LC", "attributes": {"NEXTPNR_BEL": "X1/Y1/lc0"}, "parameters": {}}}
            ports = {"led": {"direction": "output", "bits": [3]}}
            (b / "pnr.json").write_text(json.dumps({"modules": {"top": {"cells": cells, "ports": ports}}}))
            c = views.chip_map(project.load(d))
            got = sorted((x["x"], x["y"], x["bel"], x["group"]) for x in c["cells"])
            self.assertEqual(got, [(5, 1, "ALU4", "u"), (5, 1, "DFF3", "top"), (5, 1, "DFF4", "u"), (5, 1, "LUT3", "top"),
                                   (19, 31, "IOB1", "I/O")])
            self.assertEqual([x.get("port") for x in c["cells"] if x["bel"].startswith("IOB")], ["led"])
            rows = {r["key"]: r for r in c["resources"]["rows"]}
            self.assertEqual((rows["logic"]["used"], rows["dff"]["used"], rows["alu"]["used"]), (2, 2, 1))

    def test_no_build(self):
        with tempfile.TemporaryDirectory() as d:
            shutil.copytree(TEMPLATES / "blinky", d, dirs_exist_ok=True)
            with self.assertRaises(Exception):
                views.chip_map(project.load(d))


@unittest.skipUnless(importlib.util.find_spec("yowasp_yosys") or shutil.which("yosys"), "Yosys not installed")
class SchematicTest(unittest.TestCase):
    def test_uart_and_pll(self):
        from mkbus_ice40up5k.toolchain import Toolchain
        tc = Toolchain()
        with tempfile.TemporaryDirectory() as d:
            shutil.copytree(TEMPLATES / "uart_hello", d, dirs_exist_ok=True)
            s = views.schematic(project.load(d), tc)
            self.assertEqual(s["top"], "top")
            self.assertIn("uart_tx(CLKS_PER_BIT=417)", s["children"]["top"])
            for mod in s["modules"].values():
                for cell in mod["cells"].values():
                    self.assertEqual(set(cell["port_directions"]), set(cell["connections"]))
        with tempfile.TemporaryDirectory() as d:
            shutil.copytree(TEMPLATES / "pll_clock", d, dirs_exist_ok=True)
            s = views.schematic(project.load(d), tc)
            pll = [c for c in s["modules"]["pll"]["cells"].values() if c["type"] == "SB_PLL40_PAD"][0]
            self.assertEqual(pll["port_directions"]["PLLOUTGLOBAL"], "output")   # from Yosys' iCE40 models
            self.assertNotIn("PLLOUTCORE", pll["connections"])                  # unconnected: left out


if __name__ == "__main__":
    unittest.main()
