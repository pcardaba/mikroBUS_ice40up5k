"""Extra command-line options of the open-source tools ([oss] in project.toml, Tool options of the Build
page): checked (options the build owns are refused), written back by the cockpit, and given to the tools.

Run:  python -m unittest discover fpga/tests
"""
import _env  # noqa: F401  (test settings: first import)
import tempfile
import unittest
from pathlib import Path

from mkbus_ice40up5k import cli, flow, project
from mkbus_ice40up5k.board import Board
from mkbus_ice40up5k.gui import App
from mkbus_ice40up5k.project import ProjectError
from mkbus_ice40up5k.toolchain import Toolchain, ToolError


class TestCheck(unittest.TestCase):
    def test_accepted(self):
        got = flow.tool_options({"synth_ice40": "-abc9 -nocarry",
                                 "nextpnr": "--placer-heap-alpha 0.2 --tmg-ripup --placer-heap-alpha -0.1 --router router2",
                                 "icepack": "-v"})
        self.assertEqual(got["synth_ice40"], ["-abc9", "-nocarry"])
        self.assertEqual(got["nextpnr"][-2:], ["--router", "router2"])
        self.assertEqual(flow.tool_options({"nextpnr": ""}), {})

    def test_refused(self):
        for tool, text, why in [
                ("nextpnr", "--seed 3", "seed field"), ("nextpnr", "--see=3", "seed field"),   # unambiguous beginning
                ("nextpnr", "-qv", "messages"), ("nextpnr", "-r", "seed field"), ("nextpnr", "--sdc x.sdc", "Constraints"),
                ("nextpnr", "--pcf x.pcf", "Pins"), ("nextpnr", "--pcf-allow-unconstrained", "pins of its own choice"),
                ("nextpnr", "--hx8k", "FPGA"), ("nextpnr", "--package cm81", "FPGA"), ("nextpnr", "--asc x.asc", "build"),
                ("nextpnr", "--no-route", "routed"), ("nextpnr", '"open', "quotation"),
                ("icepack", "-s", "already given"), ("icepack", "-vu", "unpack"), ("icepack", "-b", "picture"),
                ("synth_ice40", "-top other", "Project"), ("synth_ice40", "-device hx", "UltraPlus"),
                ("synth_ice40", "'-abc9; shell'", "end the command"), ("synth_ice40", "-abc9;tee", "end the command")]:
            with self.subTest(tool=tool, text=text):
                with self.assertRaises(flow.FlowError) as e:
                    flow.tool_options({tool: text})
                self.assertIn(why, str(e.exception))

    def test_all_problems_listed(self):
        with self.assertRaises(flow.FlowError) as e:
            flow.tool_options({"nextpnr": "--seed 1 --freq 50", "icepack": "-u"})
        self.assertEqual(str(e.exception).count("[oss]"), 3)


class TestProjectFile(unittest.TestCase):
    def test_read_write(self):
        with tempfile.TemporaryDirectory() as d:
            root = cli.new_project(Path(d) / "p", "blinky")
            p = project.load(root)
            self.assertEqual(p.oss_options, {})
            data = dict(p.raw, oss={"nextpnr": "--tmg-ripup", "synth_ice40": ["-abc9", "-nocarry"], "icepack": ""})
            p = project.save(root, data)
            self.assertEqual(p.oss_options, {"nextpnr": "--tmg-ripup", "synth_ice40": "-abc9 -nocarry"})
            text = (root / project.PROJECT_FILE).read_text()
            self.assertIn("[oss]", text)
            self.assertNotIn("icepack", text.split("[oss]")[1].split("[pins]")[0])
            with self.assertRaises(ProjectError):
                project.save(root, dict(p.raw, oss={"nextpnr": 3}))
            self.assertEqual(project.load(root).oss_options["nextpnr"], "--tmg-ripup")   # the last valid file is kept
            (root / project.PROJECT_FILE).write_text(text.replace("[oss]", '[oss]\nyosys = "-q"'))
            with self.assertRaises(ProjectError) as e:
                project.load(root)
            self.assertIn("yosys", str(e.exception))

    def test_cockpit_save(self):
        with tempfile.TemporaryDirectory() as d:
            root = cli.new_project(Path(d) / "p", "blinky")
            app = App(str(root))
            view = app.api("POST", "/api/project/save", {}, {"oss_options": {"nextpnr": " --tmg-ripup ", "icepack": ""}})
            self.assertEqual(view["oss_options"], {"nextpnr": "--tmg-ripup"})
            tools = {t["key"]: t for t in view["tools"]}
            self.assertIn("--timing-allow-fail", tools["nextpnr"]["given"])
            self.assertIn("-top top", tools["synth_ice40"]["given"])
            self.assertIn("-s", tools["icepack"]["given"])
            with self.assertRaises(flow.FlowError):
                app.api("POST", "/api/project/save", {}, {"oss_options": {"nextpnr": "--seed 2"}})
            self.assertEqual(project.load(root).oss_options, {"nextpnr": "--tmg-ripup"})
            view = app.api("POST", "/api/project/save", {}, {"oss_options": {}})
            self.assertEqual(view["oss_options"], {})
            self.assertNotIn("[oss]", (root / project.PROJECT_FILE).read_text())


class TestBuild(unittest.TestCase):
    """The options reach the tools (real open-source tools of the core install)."""

    def test_build(self):
        try:
            tc = Toolchain()
            tc.yosys()
        except ToolError as e:
            self.skipTest(str(e))
        with tempfile.TemporaryDirectory() as d:
            root = cli.new_project(Path(d) / "p", "blinky")
            p = project.load(root)
            project.save(root, dict(p.raw, oss={"synth_ice40": "-nocarry", "nextpnr": "--placer-heap-alpha 0.15",
                                                "icepack": "-v"}))
            p = project.load(root)
            log = []
            res = flow.build(p, Board(), tc, log=log.append)
            self.assertTrue(res.ok)
            import json
            cells = json.loads((p.build_dir / "synth.json").read_text())["modules"]["top"]["cells"].values()
            self.assertFalse([c for c in cells if c["type"] == "SB_CARRY"], "synth_ice40 -nocarry: no carry cell")
            self.assertIn("--placer-heap-alpha 0.15", (p.build_dir / "nextpnr.log").read_text().splitlines()[0])
            self.assertIn(" -s -v ", (p.build_dir / "pack.log").read_text().splitlines()[0])
            self.assertTrue(any("extra nextpnr options" in l for l in log))
            self.assertEqual(flow.last_result(p)["options"]["icepack"], "-v")
            # an option the build owns stops the build before any tool runs
            (root / project.PROJECT_FILE).write_text((root / project.PROJECT_FILE).read_text()
                                                     .replace('icepack = "-v"', 'icepack = "-u"'))
            with self.assertRaises(flow.FlowError):
                flow.build(project.load(root), Board(), tc, log=log.append)


if __name__ == "__main__":
    unittest.main()
