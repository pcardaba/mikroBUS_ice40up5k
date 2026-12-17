"""mkbus_ice40up5k cockpit: a local web interface over the same functions as the command line.

`mkbus_ice40up5k gui` starts a small HTTP server (Python standard library only) on 127.0.0.1 and opens
the browser.  Security: the server only listens on the loopback interface, checks the Host header
(DNS rebinding) and requires a random per-session key on every API call, because the API can run
tools and write files.  The key is in the link that `gui` prints and opens: the page is only served
with it, so neither another web page nor another user of the computer can get it.
"""
from __future__ import annotations

import json
import mimetypes
import os
import secrets
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import __version__, blocks, checks, constraints, dfu, editor, flow, project, settings, sv, timing, timing_report, toolchain, views
from .board import Board
from .flow import FlowError
from .project import ProjectError
from .toolchain import ToolError, Toolchain

WEB = Path(__file__).with_name("web")
MAX_LINES = 20000


# ---------------------------------------------------------------------------------------------
# user settings (recent projects)

load_settings, save_settings = settings.load, settings.save       # (one file per user: settings.py)


def open_external(path: Path) -> None:
    """Open a file or folder with the system's default application."""
    if toolchain.IS_WINDOWS:
        os.startfile(str(path))                           # noqa: S606 (local desktop action)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# ---------------------------------------------------------------------------------------------
# background jobs (one at a time): build, sim, program, detect, setup

class Job:
    def __init__(self, jid: int, action: str):
        self.id = jid
        self.action = action
        self.lines: list[str] = []
        self.running = True
        self.ok = None
        self.error = ""
        self.result: dict = {}
        self.started = time.time()
        self.seconds = 0.0
        self.procs: list = []                 # the tools this job started (flow.track), to stop them
        self.stopped = False

    def stop(self) -> bool:
        """Stop the tool that is running (a testbench without $finish never ends by itself)."""
        live = [pr for pr in self.procs if pr.poll() is None]
        if not self.running or not live:
            return False
        self.stopped = True
        for pr in live:
            pr.terminate()

        def kill():
            for pr in live:
                if pr.poll() is None:
                    pr.kill()
        threading.Timer(3.0, kill).start()
        return True

    def log(self, line: str) -> None:
        if len(self.lines) < MAX_LINES:
            self.lines.append(line)

    def view(self, since: int) -> dict:
        return dict(id=self.id, action=self.action, running=self.running, ok=self.ok, error=self.error,
                    result=self.result, lines=self.lines[since:], total=len(self.lines),
                    can_stop=self.running and any(pr.poll() is None for pr in self.procs),
                    seconds=round(self.seconds if not self.running else time.time() - self.started, 1))


class App:
    def __init__(self, project_dir: str | None = None, toolchain_name: str | None = None):
        self.token = secrets.token_urlsafe(24)
        self.board = Board()
        self.toolchain_name = toolchain_name
        self.settings = load_settings()
        self.project: project.Project | None = None
        self.job: Job | None = None
        self.lock = threading.Lock()
        self._next = 1
        self.checker = checks.Checker()
        self.check = dict(stamp=0, checking=False, result=None, error="", root=None)
        if project_dir:
            self.open_project(project_dir)
        else:
            for r in self.settings.get("recent", []):
                try:
                    self.open_project(r)
                    break
                except (ProjectError, OSError, ValueError):      # moved, unreadable, damaged: try the next one
                    continue

    # -- helpers ---------------------------------------------------------------------------------
    def tc(self) -> Toolchain:
        return Toolchain(self.toolchain_name)

    def need_project(self) -> project.Project:
        if not self.project:
            raise ProjectError("no project open")
        # reload: the user may have edited project.toml or added files
        self.project = project.load(self.project.root)
        return self.project

    # -- source watcher --------------------------------------------------------------------------
    def start_watcher(self, period: float = 1.0) -> None:
        """Check the sources again whenever a file is added, removed or saved."""
        def loop():
            while True:
                try:
                    self.check_once()
                except Exception as e:                       # never let the watcher die
                    self.check.update(error="checker: %s" % e, checking=False)
                time.sleep(period)
        threading.Thread(target=loop, daemon=True).start()

    def check_once(self) -> None:
        if not self.project:
            return
        root = self.project.root
        try:
            p = project.load(root)
        except ProjectError as e:
            if self.check.get("error") != str(e):
                self.check.update(error=str(e), result=None, stamp=self.check["stamp"] + 1)
            return
        if self.check.get("root") != str(root):
            self.checker = checks.Checker()
            self.check.update(root=str(root), result=None)
        try:
            tools = self.tc().provider
        except ToolError:
            tools = ""
        if self.checker.signature == self.checker.signature_of(p, tools) and not self.check.get("error"):
            return
        self.check.update(checking=True)
        result = self.checker.run(p, self.tc())
        if self.project and self.project.root == root:
            self.check.update(result=result, checking=False, error="", stamp=self.check["stamp"] + 1)

    def open_project(self, path) -> project.Project:
        self.project = project.load(Path(path).expanduser())
        recent = [str(self.project.root)] + [r for r in self.settings.get("recent", []) if r != str(self.project.root)]
        self.settings["recent"] = recent[:10]
        save_settings(self.settings)
        return self.project

    def project_view(self) -> dict | None:
        p = self.project
        if not p:
            return None
        raw = p.raw.get("project", {})
        files = sorted({p.rel(f) for f in p.sources + p.vhdl + p.testbench})
        last = flow.last_result(p) if p.bitstream.exists() else {}
        timing_ok = last.get("timing_ok")
        return dict(root=str(p.root), name=p.name, top=p.top, sources=raw.get("sources", []),
                    vhdl=[p.rel(f) for f in p.vhdl],
                    testbench=raw.get("testbench", []), exclude=raw.get("exclude", []),
                    excluded=[dict(file=f, pattern=pat) for f, pat in sorted(p.excluded.items())],
                    problems=p.problems, warnings=p.warnings, tb_top=p.tb_top, clock_mhz=p.clock_mhz, sdc=p.sdc_name, device=p.device,
                    reader=p.reader, reader_used=sv.reader(p), oss_options=p.oss_options, tools=self.tools_view(p),
                    files=files, pins=p.pins, bitstream=p.rel(p.bitstream) if p.bitstream.exists() else None, timing_ok=timing_ok,
                    waves=[p.rel(w) for w in sorted(p.build_dir.glob("*.vcd"))] if p.build_dir.exists() else [])

    def tools_view(self, p: project.Project) -> list:
        """The open-source tools and the options the build gives them (Tool options of the Build page)."""
        try:
            given = flow.tool_commands(p, self.board)
        except Exception:                         # (only text for the page: never stop the project from opening)
            given = {}
        return [dict(key=k, label=t["label"], step=t["step"], example=t["example"], given=given.get(k, ""))
                for k, t in flow.TOOLS.items()]

    def timing_view(self, text: str | None = None) -> dict:
        """The SDC file (or a draft of it) checked against the design of the last source check."""
        p = self.need_project()
        saved = p.sdc.read_text(encoding="utf-8", errors="replace") if p.sdc.exists() else None
        port = flow.board_clock_port(self.board, p.pins)
        if text is None:
            text = saved if saved is not None else timing.starter(port, self.board.clock_mhz)
        design, state = None, "names not checked yet: the design is checked once the sources have no error"
        r = self.check.get("result") if self.check.get("root") == str(p.root) else None
        elab = p.build_dir / "elab.json"
        if r and r["elab"]["ok"] and not r["elab"]["skipped"] and elab.exists():
            try:
                design = timing.Design(json.loads(elab.read_text()), p.top)
                state = ""
            except (ValueError, KeyError) as e:
                state = "names not checked: %s" % e
        an = timing.analyse(text, design, (port, self.board.clock_mhz) if port else None)
        given = an.nextpnr_sdc(p.name) if design else ""
        return dict(path=p.sdc_name, exists=saved is not None, saved=saved, text=text, analysis=an.to_dict(),
                    design=state, nextpnr=given, legacy_mhz=p.clock_mhz,
                    board_port=port, board_mhz=self.board.clock_mhz)

    def save_timing(self, text: str) -> dict:
        """Write the SDC file as typed: errors are saved too (shown on the page, they stop the build)."""
        p = self.need_project()
        p.sdc.parent.mkdir(parents=True, exist_ok=True)
        p.sdc.write_text(text if text.endswith("\n") or not text else text + "\n", encoding="utf-8")
        return self.timing_view()

    def toggle_file(self, f: str, exclude: bool, expand: bool = False) -> dict:
        """Exclude a file, or include it again.  A file excluded by a pattern (rtl/old_*.v) is included by
        replacing the pattern with the files it matches today, except this one (only with expand=True)."""
        p = self.need_project()
        data = json.loads(json.dumps(p.raw))
        excl = list(data.get("project", {}).get("exclude", []))
        if exclude:
            if f not in p.excluded:
                excl.append(f)
        else:
            if f in excl:
                excl.remove(f)
            target = (p.root / f).resolve()
            for pat in list(excl):
                if target not in project.pattern_files(p.root, pat):
                    continue
                if not expand:
                    raise ProjectError("%s is excluded by the pattern %r" % (f, pat))
                matched = project.pattern_files(p.root, pat)
                others = [x for x in sorted(p.excluded) if x != f and (p.root / x).resolve() in matched]
                i = excl.index(pat)
                excl[i:i + 1] = [o for o in others if o not in excl]
        data.setdefault("project", {})["exclude"] = excl
        self.project = project.save(p.root, data, self.pin_comments(data.get("pins", {})))
        return self.project_view()

    def add_files(self, files: dict, overwrite: bool) -> dict:
        """Write generated files into the project; Verilog files not covered by the sources are added to them."""
        p = self.need_project()
        root = p.root.resolve()
        targets = {}
        for rel, text in files.items():
            t = (p.root / rel).resolve()
            if root not in t.parents:
                raise ProjectError("refusing to write outside the project: %s" % rel)
            targets[rel] = t
        exists = [rel for rel, t in targets.items() if t.exists()]
        if exists and not overwrite:
            return dict(exists=exists)
        for rel, t in targets.items():
            t.parent.mkdir(parents=True, exist_ok=True)
            t.write_text(files[rel], encoding="utf-8")
        p = project.load(p.root)
        covered = {f.resolve() for f in p.sources}
        missing = [rel for rel, t in targets.items() if rel.endswith((".v", ".sv")) and t not in covered]
        if missing:
            data = json.loads(json.dumps(p.raw))
            data["project"]["sources"] = list(data["project"].get("sources", [])) + missing
            p = project.save(p.root, data, self.pin_comments(data.get("pins", {})))
        self.project = p
        return dict(written=sorted(targets), added_to_sources=missing, project=self.project_view())

    @staticmethod
    def _project_file(p, rel: str) -> Path:
        target = (p.root / rel).resolve()
        if p.root.resolve() not in target.parents or not target.is_file():
            raise ProjectError("no such file in the project: %s" % rel)
        return target

    def pin_comments(self, pins: dict) -> dict:
        out = {}
        res = constraints.parse(self.board, pins)
        for a in res.assignments:
            key = a.bus if a.bus else a.bit
            if key not in out:
                out[key] = "%s %s" % (a.pin.where, a.pin.io) if a.pin.connector else "%s (%s)" % (a.pin.where, a.pin.io)
        for t in res.ties:
            if not t.bus:
                out[t.bit] = "no pin: input fixed at logic %d" % t.value
        return out

    # -- jobs ------------------------------------------------------------------------------------
    def start(self, action: str, func) -> Job:
        with self.lock:
            if self.job and self.job.running:
                raise FlowError("%s is still running" % self.job.action)
            job = Job(self._next, action)
            self._next += 1
            self.job = job

        def work():
            flow.track(job.procs)
            try:
                job.result = func(job.log) or {}
                job.ok = not job.stopped
                if job.stopped:
                    job.error = "stopped"
                    job.log("stopped by the user")
            except (FlowError, ProjectError, ToolError) as e:
                job.ok = False
                job.error = "stopped" if job.stopped else str(e)
                job.log("stopped by the user" if job.stopped else "error: %s" % e)
            except Exception as e:                       # bug: keep the cockpit alive, show the trace
                job.ok = False
                job.error = "internal error: %s" % e
                for l in traceback.format_exc().splitlines():
                    job.log(l)
            finally:
                job.seconds = time.time() - job.started
                job.running = False
        threading.Thread(target=work, daemon=True).start()
        return job

    def run_action(self, action: str, args: dict) -> Job:
        if action == "weblibs":
            return self.start(action, lambda log: (toolchain.install_web_libs(log=log), None)[1])
        if action == "setup_full":                               # (before tc(): it must work with no usable toolchain)
            return self.start(action, lambda log: (toolchain.install_oss_cad(log=log), None)[1])
        tc = self.tc()
        if action in ("build", "sim", "lint"):
            self.need_project().require_sources()            # refuse at once, with the reason
        if action == "build":
            p = self.need_project()
            seed = args.get("seed")

            def f(log):
                r = flow.build(p, self.board, tc, log=log, seed=int(seed) if seed not in (None, "") else None)
                return dict(utilization=r.utilization, fmax=r.fmax, warnings=r.warnings, unconstrained=r.unconstrained,
                            timing_ok=r.timing_ok, seed=r.seed,
                            clocks=[dict(name=c.name, mhz=c.mhz, source=c.source, how=c.how) for c in r.clocks],
                            bitstream=p.rel(r.bitstream), seconds=round(r.seconds, 1))
            return self.start(action, f)
        if action == "sim":
            p = self.need_project()

            def f(log):
                lines = []

                def both(l):
                    lines.append(l)
                    log(l)
                vcd = flow.simulate(p, tc, log=both)
                verdict = [l.strip() for l in lines if "PASS" in l or "FAIL" in l or "SKIPPED" in l]
                return dict(vcd=p.rel(vcd) if vcd else None, verdict=verdict[-1] if verdict else "")
            return self.start(action, f)
        if action == "program":
            p = self.need_project()
            device = args.get("device") or None
            wait = float(args.get("wait") or 0)
            if not p.bitstream.exists():
                raise FlowError("no bitstream: build the design first")
            return self.start(action, lambda log: dfu.download(tc, self.board, p.bitstream, device or p.device, log=log,
                                                               logfile=p.build_dir / "program.log", cwd=p.root, wait=wait))
        if action == "detect":
            device = args.get("device") or None
            wait = float(args.get("wait") or 0)
            return self.start(action, lambda log: (dfu.detect(tc, self.board, device, log=log, wait=wait), None)[1])
        if action == "toolhelp":
            tool = args.get("tool", "")
            return self.start(action, lambda log: (flow.tool_help(tc, self.board, tool, log=log), None)[1])
        if action == "lint":
            p = self.need_project()

            def f(log):
                try:
                    return dict(messages=checks.lint(p, tc, log=log))
                except FileNotFoundError as e:
                    raise ToolError(str(e))
            return self.start(action, f)
        raise FlowError("unknown action %r" % action)

    # -- API -------------------------------------------------------------------------------------
    def api(self, method: str, path: str, q: dict, body: dict):
        if path == "/api/state":
            feats = {p.name: {k: list(v) for k, v in constraints.io_features(p).items()} for p in self.board.pins}
            board = dict(self.board.data, features=constraints.FEATURES,
                         pins=[dict(p, features=feats.get(p["name"], {})) for p in self.board.data["pins"]])
            return dict(version=__version__, board=board, project=self.project_view(),
                        recent=self.settings.get("recent", []), job=self.job.view(10**9) if self.job else None,
                        platform=sys.platform, toolchain=self.toolchain_name or "auto")
        if path == "/api/stop" and method == "POST":
            if not (self.job and self.job.stop()):
                raise FlowError("nothing to stop (a download cannot be stopped: let it finish)")
            return {}
        if path == "/api/doctor":
            return self.doctor()
        if path == "/api/templates":
            from .cli import templates
            return [dict(name=n, title=t) for n, t in templates()]
        if path == "/api/browse":
            return self.browse(q.get("path", [""])[0], q.get("files", [""])[0] == "1")
        if path == "/api/project/open" and method == "POST":
            self.open_project(body["path"])
            return self.project_view()
        if path == "/api/project/new" and method == "POST":
            from .cli import new_project
            dest = Path(body["path"]).expanduser()
            new_project(dest, body.get("template") or None, body.get("name") or None)
            self.open_project(dest)
            return self.project_view()
        if path == "/api/project/save" and method == "POST":
            p = self.need_project()
            data = json.loads(json.dumps(p.raw))
            for k in ("name", "top", "sources", "testbench", "exclude", "tb_top", "reader"):
                if k in body:
                    data.setdefault("project", {})[k] = body[k]
            if "oss_options" in body:                  # Tool options of the Build page, checked before they are written
                opts = {k: str(v).strip() for k, v in (body["oss_options"] or {}).items() if str(v).strip()}
                flow.tool_options(opts)
                data["oss"] = opts
            if "clock_mhz" in body and body["clock_mhz"] is None:       # remove the old [clock] mhz
                data.pop("clock", None)
            if "device" in body:
                data.setdefault("program", {})["device"] = (body["device"] or dfu.AUTO).strip().lower()
            if "pins" in body:
                res = constraints.parse(self.board, body["pins"])
                if res.errors:
                    raise ProjectError("; ".join(res.errors))
                data["pins"] = body["pins"]
            self.project = project.save(p.root, data, self.pin_comments(data.get("pins", {})))
            return self.project_view()
        if path == "/api/timing":
            return self.timing_view()
        if path == "/api/timing/check" and method == "POST":
            return self.timing_view(str(body.get("text", "")))
        if path == "/api/timing/report":
            return timing_report.load(self.need_project(), self.board)
        if path == "/api/timing/save" and method == "POST":
            return self.save_timing(str(body["text"]))
        if path == "/api/project/exclude" and method == "POST":
            return self.toggle_file(body["file"], bool(body.get("exclude", True)), bool(body.get("expand")))
        if path == "/api/ports":
            p = self.need_project()
            log = []
            return dict(bits=flow.ports(p, self.tc(), log=log.append))
        if path == "/api/pins/check" and method == "POST":
            res = constraints.check(self.board, body.get("pins", {}), body.get("bits", {})) if body.get("bits") \
                else constraints.parse(self.board, body.get("pins", {}))
            return dict(errors=res.errors, warnings=res.warnings,
                        assignments=[dict(bit=a.bit, pin=a.pin.name, options=a.options, direction=a.direction)
                                     for a in res.assignments],
                        ties=[dict(bit=t.bit, value=t.value) for t in res.ties], unconnected=res.unconnected,
                        pcf=constraints.pcf_text(self.board, res) if not res.errors else "")
        if path == "/api/run" and method == "POST":
            return self.run_action(body["action"], body).view(0)
        if path == "/api/job":
            since = int(q.get("since", ["0"])[0])
            return self.job.view(since) if self.job else None
        if path == "/api/usb":
            tc = self.tc()
            found = dfu.list_devices(tc)
            return dict(found=[dict(usb_id=d.usb_id, describe=d.describe(), accessible=d.accessible, board=d.usb_id == self.board.usb_id,
                                    hint="" if d.accessible else dfu.access_hint(d.usb_id)) for d in found],
                        board_id=self.board.usb_id, test_id=bool(self.board.usb.get("test_id")), enter=dfu.ENTER,
                        udev=dfu.udev_rules(self.board) if sys.platform.startswith("linux") else "",
                        hint=dfu.access_hint(self.board.usb_id), flash_map=self.board.data.get("flash_map", []))
        if path == "/api/open" and method == "POST":
            p = self.need_project()
            target = (p.root / body.get("path", ".")).resolve()
            if not p.owns(target):              # the project folder, and the files it lists (sources may be elsewhere)
                raise ProjectError("can only open files of the project")
            if body.get("waves"):
                flow.view_waves(self.tc(), target)
                return dict(opened="waveform viewer")
            if body.get("external") and target.is_file():     # reports in HTML: the system's browser
                open_external(target)
                return dict(opened="the default application")
            if target.is_file():
                line = body.get("line")
                return dict(opened=editor.open_in_editor(target, self.settings.get("editor"),
                                                         int(line) if line else None))
            open_external(target)                         # folders: the file manager
            return dict(opened="file manager")
        if path == "/api/check":
            c = self.check
            return dict(stamp=c["stamp"], checking=c["checking"], error=c.get("error", ""), result=c["result"],
                        lint_available=bool(self.tc().find("verilator")))
        if path == "/api/schematic":
            if not toolchain.web_libs_ok():
                return dict(missing_libs=True)
            return views.schematic(self.need_project(), self.tc())
        if path == "/api/chip":
            p = self.need_project()
            data = views.chip_map(p, self.board.family)
            pins = {}
            for a in constraints.parse(self.board, p.pins).assignments:
                pins[a.bit] = dict(pin=a.pin.name, where=a.pin.where, io=a.pin.io)
            data["pins"] = pins
            return data
        if path == "/api/waves/list":
            p = self.need_project()
            files = [p.rel(w) for w in sorted(p.build_dir.glob("*.vcd"))] if p.build_dir.exists() else []
            if not files:
                return dict(files=[], signals=[])
            f = q.get("file", [files[-1]])[0]
            v = views.vcd(self._project_file(p, f))
            return dict(files=files, file=f, timescale=v.timescale, end=v.end, tb_top=p.tb_top,
                        signals=[dict(id=s["id"], name=s["name"], scope=s["scope"], width=s["width"]) for s in v.signals])
        if path == "/api/waves/data":
            p = self.need_project()
            v = views.vcd(self._project_file(p, q["file"][0]))
            t0, t1, px = int(float(q["t0"][0])), int(float(q["t1"][0])), int(q.get("px", ["1000"])[0])
            ids = [int(i) for i in q["ids"][0].split(",") if i]
            return {str(i): v.window(i, t0, t1, px) for i in ids}
        if path == "/api/blocks":
            p = self.need_project()
            used = views.hard_usage(p)
            out = []
            for b in blocks.CATALOGUE:
                d = blocks.doc(b["id"], self.board)
                e = dict(b, used=used.get(b["usage"], 0), doc=d)
                if "board_count" in d:                                   # I/O blocks: pins of this board, not of the chip
                    e.update(available=d["board_count"], available_what="pins of this board")
                out.append(e)
            return dict(blocks=out,
                        osc_options=blocks.osc_options(), fin=self.board.clock_mhz, built=bool(used))
        if path == "/api/blocks/generate" and method == "POST":
            return blocks.generate(body["id"], body.get("params", {}), self.tc(), self.board.clock_mhz)
        if path == "/api/memory/generate" and method == "POST":
            return blocks.memory(body.get("params", {}))
        if path == "/api/memory/estimate" and method == "POST":
            g = blocks.memory(body.get("params", {}))
            name = body["params"].get("name", "ram")
            est = blocks.estimate(g["module"], name, self.tc(), {k: v for k, v in g["files"].items() if k.endswith(".hex")})
            used = views.hard_usage(self.need_project())
            return dict(est, used_bsram=used.get("ICESTORM_RAM", 0), used_spram=used.get("ICESTORM_SPRAM", 0),
                        total_bsram=views.UP5K_AVAILABLE["ICESTORM_RAM"], total_spram=views.UP5K_AVAILABLE["ICESTORM_SPRAM"])
        if path == "/api/memory/list":
            p = self.need_project()
            out = []
            for f in p.sources:
                try:
                    head = f.read_text(encoding="utf-8", errors="replace")[:4000]
                except OSError:
                    continue
                h = blocks.parse_header(head)
                if h and h[0] in ("memory", "pll", "osc", "lfosc", "rgb", "warmboot"):
                    out.append(dict(file=p.rel(f), kind=h[0], params=h[1]))
            return out
        if path == "/api/project/addfiles" and method == "POST":
            return self.add_files(body["files"], bool(body.get("overwrite")))
        if path == "/api/editors":
            return dict(current=self.settings.get("editor") or {}, automatic=editor.automatic(),
                        options=editor.available())
        if path == "/api/editor" and method == "POST":
            if body.get("custom"):
                argv = editor.split_command(body["custom"])
                if not argv or not editor._resolve(argv):
                    raise ProjectError("command not found: %s" % body["custom"])
                choice = dict(argv=argv, label=body["custom"].strip())
            elif body.get("argv"):
                choice = dict(argv=list(body["argv"]), label=body.get("label") or body["argv"][0])
            else:
                choice = None                                # automatic
            if choice:
                editor.editor_command(Path("check.v"), choice=choice)   # raises if it cannot start
                self.settings["editor"] = choice
            else:
                self.settings.pop("editor", None)
            save_settings(self.settings)
            return dict(current=self.settings.get("editor") or {})
        if path == "/api/shutdown" and method == "POST":
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return {}
        raise KeyError(path)

    def doctor(self) -> dict:
        out = dict(version=__version__, python=sys.version.split()[0], platform=sys.platform,
                   oss_cad_date=toolchain.OSS_CAD_DATE, tools={}, programs={}, error="")
        try:
            tc = self.tc()
        except ToolError as e:
            out["error"] = str(e)
            return out
        out["provider"] = tc.provider
        out["oss"] = str(tc.oss) if tc.oss else None
        out["tools"] = tc.versions()
        out["programs"] = {n: tc.find(n) for n in ("dfu-util", "iverilog", "gtkwave", "surfer", "verilator", "iceprog")}
        return out

    def browse(self, path: str, files: bool = False) -> dict:
        """Sub-folders of a folder (and its files, to choose a source file)."""
        d = Path(path).expanduser() if path else (self.project.root.parent if self.project and not files else Path.home())
        d = d.resolve()
        if not d.is_dir():
            d = d.parent
        entries = []
        try:
            for e in sorted(d.iterdir(), key=lambda x: x.name.lower()):
                if e.is_dir() and not e.name.startswith("."):
                    entries.append(dict(name=e.name, path=str(e), project=(e / project.PROJECT_FILE).exists()))
                elif files and e.is_file() and not e.name.startswith(".") and not e.name.endswith("~"):
                    entries.append(dict(name=e.name, path=str(e), file=True,     # ref: as written in project.toml
                                        ref=project.ref_path(self.project.root, e) if self.project else str(e)))
        except OSError:
            pass
        roots = [str(Path.home())]
        if toolchain.IS_WINDOWS:
            roots += ["%s:\\" % c for c in "CDEFGH" if Path("%s:\\" % c).exists()]
        return dict(path=str(d), parent=str(d.parent), is_project=(d / project.PROJECT_FILE).exists(),
                    ref=(project.ref_path(self.project.root, d) if self.project else str(d)) if files else None,
                    entries=entries, roots=roots)


# ---------------------------------------------------------------------------------------------
# HTTP

class Handler(BaseHTTPRequestHandler):
    app: App = None                                       # set by serve()
    server_version = "mkbus_ice40up5k"

    def log_message(self, fmt, *args):                    # quiet console
        pass

    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").split(":")[0]
        return host in ("127.0.0.1", "localhost")

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj) -> None:
        self._send(code, json.dumps(obj, default=str).encode(), "application/json")

    def _handle(self, method: str) -> None:
        if not self._host_ok():
            return self._send(403, b"forbidden", "text/plain")
        url = urlparse(self.path)
        if url.path.startswith("/api/"):
            if not secrets.compare_digest(self.headers.get("X-Token", ""), self.app.token):
                return self._json(403, dict(error="bad token: reload the page"))
            body = {}
            if method == "POST":
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    body = json.loads(self.rfile.read(n) or b"{}")
                except ValueError:
                    return self._json(400, dict(error="bad JSON"))
                if not isinstance(body, dict):
                    return self._json(400, dict(error="a JSON object is expected"))
            try:
                return self._json(200, self.app.api(method, url.path, parse_qs(url.query), body))
            except KeyError as e:
                if e.args and e.args[0] == url.path:
                    return self._json(404, dict(error="unknown API %s" % url.path))
                return self._json(400, dict(error="missing field %s" % e))
            except (FlowError, ProjectError, ToolError, editor.EditorError, ValueError, OSError) as e:
                return self._json(400, dict(error=str(e)))
            except Exception as e:                            # a bug: say so in the page instead of dropping the connection
                traceback.print_exc()
                return self._json(500, dict(error="internal error: %s: %s (details in the terminal)" % (type(e).__name__, e)))
        if method != "GET":
            return self._send(405, b"", "text/plain")
        name = "index.html" if url.path in ("/", "/index.html") else url.path.lstrip("/")
        base = WEB
        if name.startswith("lib/"):                       # netlistsvg / elkjs, downloaded by setup
            base, name = toolchain.web_libs_dir(), name[4:]
        f = (base / name).resolve()
        if base.resolve() not in f.parents or not f.is_file():
            return self._send(404, b"not found", "text/plain")
        data = f.read_bytes()
        if name == "index.html":
            # the page carries the key of the API: only for the link printed by `gui` (not for whoever finds the port)
            given = parse_qs(url.query).get("k", [""])[0]
            if not secrets.compare_digest(given.encode(), self.app.token.encode()):
                return self._send(403, b"<!DOCTYPE html><title>mkbus_ice40up5k</title><p>Open the cockpit with the link printed by "
                                       b"<code>mkbus_ice40up5k gui</code> (it carries the key of this session).</p>",
                                  "text/html; charset=utf-8")
            data = data.replace(b"__TOKEN__", self.app.token.encode())
        ctype = mimetypes.guess_type(str(f))[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype.endswith("javascript"):
            ctype += "; charset=utf-8"
        self._send(200, data, ctype)

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")


def serve(project_dir: str | None = None, port: int = 0, open_browser: bool = True, toolchain_name: str | None = None) -> None:
    app = App(project_dir, toolchain_name)
    app.start_watcher()
    Handler.app = app
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    app.server = server
    url = "http://127.0.0.1:%d/?k=%s" % (server.server_address[1], app.token)
    print("mkbus_ice40up5k cockpit: %s   (Ctrl+C to stop)" % url, flush=True)
    if open_browser:
        threading.Timer(0.3, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
