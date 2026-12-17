"""Design flow: synthesis -> pin check -> place and route -> bitstream, simulation, programming.

Every step writes its log into <project>/build/ and passes each output line to a `log` callback, so
the same functions serve the command line and the cockpit GUI.
"""
from __future__ import annotations

import json
import re
import shlex
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import constraints, sv, timing
from .board import Board
from .project import Project
from .toolchain import Toolchain, ToolError


# -device u: timing of the UltraPlus for ABC; -dsp: multipliers on the 8 SB_MAC16 DSP blocks of the UP5K;
# -spram: large single-port memories (and ram_style "huge", Memory page) on the four 256 kbit SPRAMs.
SYNTH = "synth_ice40 -device u -dsp -spram"

# Resources nextpnr lists that are not worth reporting when unused (shown when used).
INFRASTRUCTURE = set()

# nextpnr-ice40 names a clock after the net that reaches the global buffer: clk$SB_IO_IN_$glb_clk
_CLOCK_SUFFIX = re.compile(r"(\$SB_IO_IN)?(_\$glb_clk|\$glb_clk)?$")


class FlowError(Exception):
    pass


@dataclass
class BuildResult:
    ok: bool = False
    bitstream: Path | None = None
    utilization: dict = field(default_factory=dict)   # resource -> (used, available)
    fmax: dict = field(default_factory=dict)          # clock -> (achieved MHz, constraint MHz; 0: no constraint)
    unconstrained: list = field(default_factory=list) # clocks no constraint reached (nextpnr net names)
    timing_ok: bool = True                            # every constrained clock reaches its frequency
    seed: int | None = None                           # placement seed (None: nextpnr's default)
    clocks: list = field(default_factory=list)        # the clocks of the constraints (timing.Clock)
    warnings: list = field(default_factory=list)
    seconds: float = 0.0


# The cockpit runs each job in a thread and may stop it: the tools started by that thread are
# recorded in the list the thread registered with track().
_local = threading.local()


def track(procs: list | None) -> None:
    """Record in `procs` the tools started by this thread from now on (None: stop recording)."""
    _local.procs = procs


def run(cmd: list[str], cwd: Path, logfile: Path, env: dict | None = None, log=print) -> int:
    """Run a tool, stream its output to `log` and to `logfile`; return the exit code."""
    logfile.parent.mkdir(parents=True, exist_ok=True)
    with open(logfile, "w", encoding="utf-8") as f:
        f.write("$ " + " ".join(cmd) + "\n")
        try:
            proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    text=True, encoding="utf-8", errors="replace", bufsize=1)
        except OSError as e:
            raise FlowError("cannot start %s: %s" % (cmd[0], e))
        procs = getattr(_local, "procs", None)
        if procs is not None:
            procs.append(proc)
        with proc:
            for line in proc.stdout:
                f.write(line)
                line = line.rstrip("\n")
                if line.startswith("Preparing to run"):          # YoWASP: first-run WebAssembly compile
                    log("  (first run: compiling the WebAssembly tool, this takes a minute once)")
                    continue
                log(line)
            return proc.wait()


def _quiet(log, errors: list | None = None):
    """Keep tool chatter out of the main log: only warnings / errors pass (errors also kept in `errors`)."""
    def f(line):
        low = line.lower()
        if "error" in low or "warning" in low or line.startswith("  (first run"):
            log(line)
        if errors is not None and "ERROR" in line:
            errors.append(line.strip())
    return f


def _keep(log, errors: list):
    """Pass every line, and keep the error lines."""
    def f(line):
        log(line)
        if "ERROR" in line:
            errors.append(line.strip())
    return f


RESULT_FILE = "build.json"                 # summary of the last build, whichever flow made it


def clean_results(p: Project) -> None:
    """Remove the results of an older build (of either flow), so no page shows them as the new ones."""
    for stale in (RESULT_FILE, "synth.json", "pnr.json", "report.json", "clocks.json", p.name + ".sdc", p.name + ".pcf",
                  p.name + ".asc"):
        (p.build_dir / stale).unlink(missing_ok=True)
    if p.bitstream.exists():
        p.bitstream.unlink()


def save_result(p: Project, res: BuildResult, **extra) -> None:
    (p.build_dir / RESULT_FILE).write_text(json.dumps(dict(
        ok=res.ok, timing_ok=res.timing_ok, time=time.time(), seed=res.seed, seconds=round(res.seconds, 1),
        utilization=res.utilization, fmax=res.fmax, warnings=res.warnings, **extra), indent=1), encoding="utf-8")


def last_result(p: Project) -> dict:
    """The summary of the last successful build ({}: none)."""
    try:
        return json.loads((p.build_dir / RESULT_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    try:
        old = json.loads((p.build_dir / "clocks.json").read_text(encoding="utf-8"))
        return dict(timing_ok=old.get("timing_ok"), time=old.get("time"), seed=old.get("seed"))
    except (OSError, ValueError):
        return {}


def _synth_command(p: Project, extra: list[str] = ()) -> str:
    """The synth_ice40 command of the build's Yosys script (extra: [oss] synth_ice40 options)."""
    return " ".join([SYNTH] + list(extra) + ["-top", p.top, "-json", p.rel(p.build_dir / "synth.json")])


def synth(p: Project, tc: Toolchain, log=print, verbose=False, trim: list[str] | None = None,
          extra: list[str] = ()) -> Path:
    """Yosys synthesis -> build/synth.json.  trim: commands that change the top level first (ports
    without a pin removed, inputs tied: constraints.yosys_trim).  extra: options added to synth_ice40."""
    out = p.build_dir / "synth.json"
    pre = "hierarchy -top %s; proc; %s; " % (p.top, "; ".join(trim)) if trim else ""
    script = "%s; %s%s" % (sv.read_script(p, tc, top=p.top), pre, _synth_command(p, extra))
    log("[1/4] synthesis (Yosys%s): top module %s, %d source file(s)" % (", SystemVerilog reader slang" if sv.reader(p) == "slang" else "",
                                                                       p.top, len(p.sources)))
    _log_extra(log, "synth_ice40", extra)
    errors = []
    rc = run(tc.yosys() + ["-q" if not verbose else "-v1", "-l", p.rel(p.build_dir / "yosys.log"), "-p", script],
             p.root, p.build_dir / "yosys.out", tc.env(), _quiet(log, errors) if not verbose else _keep(log, errors))
    if rc or not out.exists():
        raise FlowError("synthesis failed: %s" % (errors[0] if errors else "see build/yosys.log"))
    if trim:
        net = json.loads(out.read_text())
        if constraints.fix_split_ports(net, p.top):
            out.write_text(json.dumps(net))
    return out


def ports(p: Project, tc: Toolchain, log=print) -> dict:
    """{port bit: direction} of the top module, read without synthesis (fast; for the pin editor)."""
    p.require_sources()
    return constraints.port_bits(elaborate(p, tc, log), p.top)


def elaborate(p: Project, tc: Toolchain, log=print) -> dict:
    """The design read and elaborated by Yosys, not synthesized (JSON netlist): its top-level ports."""
    p.require_verilog("Yosys")
    p.build_dir.mkdir(parents=True, exist_ok=True)
    out = p.build_dir / "ports.json"
    if out.exists():
        out.unlink()
    script = "%s; hierarchy -top %s; proc; write_json %s" % (sv.read_script(p, tc, top=p.top), p.top, p.rel(out))
    lines = []
    rc = run(tc.yosys() + ["-q", "-p", script], p.root, p.build_dir / "ports.log", tc.env(), lines.append)
    if rc or not out.exists():
        for l in lines:
            if "error" in l.lower():
                log(l)
        raise FlowError("cannot read the ports of %s: %s" % (p.top, next((l for l in lines if "ERROR" in l), "see build/ports.log")))
    net = json.loads(out.read_text())
    if p.top not in net.get("modules", {}):
        raise FlowError("cannot read the ports of %s: no such module after elaboration (see build/ports.log)" % p.top)
    return net


def check_pins(p: Project, board: Board, bits: dict, log=print) -> constraints.Result:
    """The [pins] table checked against the ports of the design; FlowError on errors."""
    res = constraints.check(board, p.pins, bits)
    if res.errors:
        log("  pin map (%d entries):" % len(p.pins))
        for w in res.warnings:
            log("  warning: " + w)
        for e in res.errors:
            log("  error: " + e)
        raise FlowError("pin check failed (fix [pins] in project.toml)")
    return res


def log_pin_map(res: constraints.Result, log=print) -> None:
    for a in res.assignments:
        log("  %-12s %-6s -> %-8s %-8s %s" % (a.bit, a.direction, a.pin.name, a.pin.where,
                                             " ".join("%s=%s" % kv for kv in a.options.items())))
    for t in res.ties:
        log("  %-12s %-6s -> tied to %d" % (t.bit, t.direction, t.value))
    for b in res.unconnected:
        log("  %-12s %-6s -> not connected (removed)" % (b, ""))


def pins(p: Project, board: Board, netlist: Path, res: constraints.Result, log=print) -> Path:
    """Constraints step: res (check_pins, on the elaborated design) checked against the synthesized
    netlist for the rules of the board (LED drivers, PLL pins), the .pcf file written."""
    log("[2/4] constraints: %d board pin entries" % len(p.pins))
    net = json.loads(netlist.read_text())
    constraints.check_board_rules(board, res, net, p.top)
    for w in res.warnings:
        log("  warning: " + w)
    if res.errors:
        for e in res.errors:
            log("  error: " + e)
        raise FlowError("pin check failed (fix [pins] in project.toml)")
    pcf = p.build_dir / (p.name + ".pcf")
    pcf.write_text(constraints.pcf_text(board, res, p.name))
    log_pin_map(res, log)
    return pcf


def board_clock_port(board: Board, pins: dict) -> str | None:
    """The top-level port placed on the oscillator pin (CLK), if any."""
    for a in constraints.parse(board, pins).assignments:
        if a.pin.name == timing.BOARD_CLOCK_PIN:
            return a.bit
    return None


def timing_constraints(p: Project, board: Board, netlist: Path | dict | None, log=print) -> timing.Analysis:
    """Check the project's SDC file against a netlist (synthesized or elaborated); no file: the board clock only."""
    text = p.sdc.read_text(encoding="utf-8", errors="replace") if p.sdc.exists() else ""
    design = None
    if netlist is not None:
        net = json.loads(Path(netlist).read_text()) if not isinstance(netlist, dict) else netlist
        design = timing.Design(net, p.top)
    port = board_clock_port(board, p.pins)
    return timing.analyse(text, design, (port, board.clock_mhz) if port else None)


def sdc(p: Project, board: Board, netlist: Path, log=print) -> tuple[Path, timing.Analysis]:
    """Timing constraints step: check the SDC file, write the clocks for nextpnr."""
    an = timing_constraints(p, board, netlist, log)
    src = p.sdc_name if p.sdc.exists() else "no %s: board clock only" % p.sdc_name
    log("  timing constraints (%s): %d clock(s)" % (src, len([c for c in an.clocks if c.source != "virtual"])))
    for n in an.notes:
        if n.kind in ("error", "warning"):
            log("  %s: %s%s" % (n.kind, "%s:%d: " % (p.sdc_name, n.line) if n.line else "", n.text))
    if an.errors:
        raise FlowError("timing constraints: %d error(s) in %s (Constraints page)" % (len(an.errors), p.sdc_name))
    for c in an.clocks:
        log("  clock %-14s %10.6g MHz  %s" % (c.name, c.mhz, c.how))
    io = len(an.io_delays)
    kept = len([n for n in an.notes if n.kind == "kept"])
    if io or kept:
        log("  not checked by nextpnr: %s" % ", ".join(x for x in (
            "%d I/O delay(s)" % io if io else "", "%d other command(s)" % kept if kept else "") if x))
    out = p.build_dir / (p.name + ".sdc")
    out.write_text(an.nextpnr_sdc(p.name), encoding="utf-8")
    return out, an


def _asc(p: Project) -> Path:
    return p.build_dir / (p.name + ".asc")


def _pnr_args(p: Project, board: Board, netlist: Path, pcf: Path, seed: int | None, sdc_file: Path | None) -> list[str]:
    """The options the build gives nextpnr (the [oss] nextpnr options come after them)."""
    args = list(board.nextpnr_args) + [
        "--json", p.rel(netlist), "--pcf", p.rel(pcf), "--asc", p.rel(_asc(p)),
        "--write", p.rel(p.build_dir / "pnr.json"), "--report", p.rel(p.build_dir / "report.json"),
        "--timing-allow-fail"]                  # a design too slow still gets its timing report (Timing page)
    if sdc_file is not None:
        args += ["--sdc", p.rel(sdc_file)]
    if p.clock_mhz is not None:                 # old [clock] mhz: target of the clocks without constraint
        args += ["--freq", "%g" % p.clock_mhz]
    if seed is not None:
        args += ["--seed", str(seed)]
    return args


def pnr(p: Project, board: Board, tc: Toolchain, netlist: Path, pcf: Path, log=print, verbose=False,
        seed: int | None = None, sdc_file: Path | None = None, extra: list[str] = ()) -> Path:
    out = _asc(p)
    log("[3/4] place and route (nextpnr-ice40): %s" % board.device)
    _log_extra(log, "nextpnr", extra)
    cmd = tc.nextpnr() + _pnr_args(p, board, netlist, pcf, seed, sdc_file) + list(extra)
    errors = []                                 # (no -q: build/nextpnr.log keeps the timing reports)
    rc = run(cmd, p.root, p.build_dir / "nextpnr.log", tc.env(), _quiet(log, errors) if not verbose else _keep(log, errors))
    if rc or not out.exists():
        raise FlowError("place and route failed: %s" % (errors[0] if errors else "see build/nextpnr.log"))
    return out


# icepack -s: the FPGA does not send the flash to deep power-down after loading the bitstream, so a design can read
# its data from the flash at once, and a flash programmer (pogo pads) finds the flash awake.
PACK_OPTIONS = ["-s"]


def _pack_args(p: Project, routed: Path, extra: list[str] = ()) -> list[str]:
    """The arguments of icepack: the build's options, the [oss] icepack options, the input, the output."""
    return PACK_OPTIONS + list(extra) + [p.rel(routed), p.rel(p.bitstream)]


def pack(p: Project, board: Board, tc: Toolchain, routed: Path, log=print, extra: list[str] = ()) -> Path:
    log("[4/4] bitstream (IceStorm icepack)")
    _log_extra(log, "icepack", extra)
    cmd = tc.icepack() + _pack_args(p, routed, extra)
    rc = run(cmd, p.root, p.build_dir / "pack.log", tc.env(), log)
    if rc or not p.bitstream.exists():
        raise FlowError("bitstream generation failed, see build/pack.log")
    return p.bitstream


def read_report(path: Path, log_text: str | None = None, an: timing.Analysis | None = None,
                fallback: bool = False) -> tuple[dict, dict, list]:
    """(utilization, {clock: (achieved MHz, constraint MHz; 0 = none)}, clocks without constraint).
    nextpnr names a clock after its net: the lines "constraining clock net" of its log, in the order
    of the generated SDC, give back the names of the constraints; nextpnr-ice40 constrains the outputs
    of the PLL and of the oscillators itself ("Derived frequency constraint").  fallback: --freq was given
    (old [clock] mhz), so every clock has a target.  Without log / analysis: the names saved by the
    build in build/clocks.json."""
    if not path.exists():
        return {}, {}, []
    r = json.loads(path.read_text())
    util = {k: (v.get("used", 0), v.get("available", 0)) for k, v in r.get("utilization", {}).items()}
    raw = {_CLOCK_SUFFIX.sub("", k): (v.get("achieved", 0.0), v.get("constraint", 0.0)) for k, v in r.get("fmax", {}).items()}
    saved = path.parent / "clocks.json"
    if an is None and log_text is None and saved.exists():
        try:
            m = json.loads(saved.read_text())
            names, free = m.get("names", {}), set(m.get("unconstrained", []))
        except ValueError:
            names, free = {}, set()
    else:
        nets = list(timing.constrained_nets(log_text or ""))
        names = {n: e[0].name for n, e in zip(nets, an.emit)} if an is not None and len(nets) == len(an.emit) else {}
        derived = timing.derived_nets(log_text or "")
        free = {k for k in raw if an is not None and k not in nets and k not in derived and not fallback}
    fmax = {}
    for k, (got, want) in raw.items():
        name = names.get(k, k)
        fmax[name] = (got, 0.0 if k in free else want)
    return util, fmax, sorted(free)


def build(p: Project, board: Board, tc: Toolchain, log=print, verbose=False, seed=None) -> BuildResult:
    """Synthesis (Yosys), pin check, place and route (nextpnr-ice40), bitstream (icepack)."""
    p.require_sources()
    p.build_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    extra = tool_options(p.oss_options)        # [oss]: checked before anything runs
    res = BuildResult(seed=seed)
    clean_results(p)
    elab = elaborate(p, tc, log)               # the ports first: the pin map decides how the top level is synthesized
    pres = check_pins(p, board, constraints.port_bits(elab, p.top), log)
    netlist = synth(p, tc, log, verbose, constraints.yosys_trim(pres, elab, p.top), extra.get("synth_ice40", []))
    pcf = pins(p, board, netlist, pres, log)
    sdc_file, an = sdc(p, board, netlist, log)
    if p.clock_mhz is not None:
        log("  warning: [clock] mhz = %g in project.toml is an old setting: it is the target of the clocks without "
            "constraint (remove it on the Constraints page)" % p.clock_mhz)
    routed = pnr(p, board, tc, netlist, pcf, log, verbose, seed, sdc_file, extra.get("nextpnr", []))
    res.bitstream = pack(p, board, tc, routed, log, extra.get("icepack", []))
    nlog = p.build_dir / "nextpnr.log"
    log_text = nlog.read_text(encoding="utf-8", errors="replace") if nlog.exists() else ""
    res.utilization, res.fmax, res.unconstrained = read_report(p.build_dir / "report.json", log_text, an,
                                                               fallback=p.clock_mhz is not None)
    res.clocks = an.clocks
    for net, k in an.unclocked:                  # nextpnr does not even report these domains
        if p.clock_mhz is None and net not in res.unconstrained:
            res.unconstrained.append(net)
            res.warnings.append("clock %s (%d clock pin(s)) has no timing constraint: nextpnr does not time it; add a "
                                "create_clock for it, or use a clock enable (Constraints page)" % (net, k))
    nets = list(timing.constrained_nets(log_text))
    if len(nets) != len(an.emit):
        res.warnings.append("nextpnr took %d of the %d clock constraints: see build/nextpnr.log" % (len(nets), len(an.emit)))
    res.seconds = time.time() - t0
    res.ok = True
    log("")
    log("resources used:")
    for k, (used, avail) in sorted(res.utilization.items()):
        if used and k not in INFRASTRUCTURE:
            log("  %-12s %5d / %-5d (%d %%)" % (k, used, avail, 100 * used // avail if avail else 0))
    for clk, (got, want) in res.fmax.items():
        if not want:
            log("timing: clock %s  max %.1f MHz, NO CONSTRAINT: add a create_clock for it (Constraints page)" % (clk, got))
            if not any(w.startswith("clock %s " % clk) for w in res.warnings):
                res.warnings.append("clock %s has no timing constraint: nextpnr checked it against its %g MHz default only; "
                                    "add a create_clock for it (Constraints page)" % (clk, timing.NEXTPNR_DEFAULT_MHZ))
            continue
        status = "OK" if got >= want else "FAILED: too slow (Timing page: critical path)"
        log("timing: clock %s  max %.1f MHz, needed %.3f MHz  %s" % (clk, got, want, status))
        if got < want:
            res.timing_ok = False
            res.warnings.append("clock %s misses timing (%.1f < %.3f MHz): the bitstream may not work; see the Timing page" % (clk, got, want))
    for net in res.unconstrained:
        if net not in res.fmax:
            log("timing: clock %s  NOT TIMED: no constraint (Constraints page)" % net)
    (p.build_dir / "clocks.json").write_text(json.dumps(dict(
        names={n: e[0].name for n, e in zip(nets, an.emit)} if len(nets) == len(an.emit) else {},
        unconstrained=res.unconstrained, timing_ok=res.timing_ok, seed=seed, time=time.time(),
        clocks=[dict(name=c.name, mhz=c.mhz, source=c.source, target=c.target, how=c.how, line=c.line) for c in an.clocks]),
        indent=1), encoding="utf-8")
    save_result(p, res, options=p.oss_options)
    if not res.timing_ok:
        log("TIMING FAILED: the bitstream is written, but the design may not work at this clock frequency")
    log("bitstream: %s  (%.1f s)" % (p.rel(res.bitstream), res.seconds))
    return res


# ---------------------------------------------------------------------------------------------
# extra options of the open-source tools ([oss] in project.toml, Tool options on the Build page)
#
# They are added to the options the build gives each tool.  The options that the build sets itself, that
# another setting owns, or that would leave no bitstream / disable a function the board is wired for, are
# refused with the reason (the rest is passed as written: the user knows the tool).

_BUILD = "set by the build"
_HELP = "not a build option (the Options button shows the help of the tool)"
_ROUTED = "the build needs a placed and routed design to make the bitstream"

TOOLS = {
    "synth_ice40": dict(
        label="Yosys synth_ice40", step="synthesis", example="-abc9 -spram -nocarry",
        doc="options of the synth_ice40 command (yosys -p \"help synth_ice40\")",
        reserved={"-top": "the top module is set in the Project tab", "-json": _BUILD + " (build/synth.json)",
                  "-blif": _BUILD + " (build/synth.json)", "-edif": _BUILD + " (build/synth.json)",
                  "-device": _BUILD + " (u: the UltraPlus of the board)", "-vpr": "the build needs the JSON netlist for nextpnr",
                  "-run": "the build needs the whole synthesis script"}),
    "nextpnr": dict(
        label="nextpnr-ice40", step="place and route", example="--placer-heap-alpha 0.2 --tmg-ripup",
        doc="command-line options of nextpnr-ice40",
        reserved={"--json": _BUILD, "--write": _BUILD, "--report": _BUILD + " (Timing page)", "--top": _BUILD,
                  "--asc": _BUILD + " (build/<name>.asc, packed into the bitstream)", "--read": _BUILD,
                  "--up5k": _BUILD + " (the FPGA of the board)", "--package": _BUILD + " (the FPGA of the board)",
                  "--lp384": _BUILD + " (the FPGA of the board)", "--lp1k": _BUILD + " (the FPGA of the board)",
                  "--lp4k": _BUILD + " (the FPGA of the board)", "--lp8k": _BUILD + " (the FPGA of the board)",
                  "--hx1k": _BUILD + " (the FPGA of the board)", "--hx4k": _BUILD + " (the FPGA of the board)",
                  "--hx8k": _BUILD + " (the FPGA of the board)", "--u1k": _BUILD + " (the FPGA of the board)",
                  "--u2k": _BUILD + " (the FPGA of the board)", "--u4k": _BUILD + " (the FPGA of the board)",
                  "--chipdb": _BUILD + " (the FPGA of the board)",
                  "--pcf": "pins are set on the Pins page", "--pcf-allow-unconstrained": "ports without a pin are taken out "
                  "by the build; with this option nextpnr would put them on pins of its own choice",
                  "--sdc": "clocks are set on the Constraints page (SDC file)",
                  "--freq": "clocks are set on the Constraints page (SDC file)",
                  "--seed": "type the seed in the seed field next to the Build button",
                  "--timing-allow-fail": "already given by the build (a design too slow still gets its timing report)",
                  "--quiet": "the build reads the messages of nextpnr (clock names, timing)",
                  "--pack-only": _ROUTED, "--no-place": _ROUTED, "--no-route": _ROUTED,
                  "--randomize-seed": "type the seed in the seed field next to the Build button",
                  "--help": _HELP, "--version": _HELP, "--test": _HELP},
        short={"q": "--quiet", "h": "--help", "V": "--version", "r": "--randomize-seed"}, valued="l"),
    "icepack": dict(
        label="IceStorm icepack", step="bitstream", example="-v",
        doc="options of icepack",
        reserved={"-u": "unpack mode: the build makes a bitstream", "-h": _HELP,
                  "-s": "already given by the build (the flash stays awake after configuration)",
                  "-b": "writes a picture instead of the bitstream", "-f": "writes a picture instead of the bitstream",
                  "-c": "writes a picture instead of the bitstream", "-r": "writes a picture instead of the bitstream"}),
}


def _log_extra(log, tool: str, extra) -> None:
    if extra:
        log("  extra %s options ([oss] in project.toml): %s" % (tool, " ".join(shlex.quote(x) for x in extra)))


def _split(tool: str, text: str) -> list[str]:
    try:
        return shlex.split(text)
    except ValueError as e:                          # "No closing quotation"
        raise FlowError("[oss] %s: %s in %r" % (tool, str(e).lower(), text))


def _refused(tool: str, args: list[str]) -> list[str]:
    """The problems of the extra options of one tool (empty: fine)."""
    t = TOOLS[tool]
    reserved, short, valued = t["reserved"], t.get("short", {}), t.get("valued", "")
    errors = []

    def bad(opt, why):
        errors.append("[oss] %s: %s: %s" % (tool, opt, why))

    if tool == "icepack":                            # single-letter options, possibly grouped (-sn)
        for a in args:
            if a.startswith("-") and len(a) > 1:
                for c in a[1:]:
                    if "-" + c in reserved:
                        bad(a, reserved["-" + c])
                        break
        return errors
    if tool == "synth_ice40":                        # one command of a Yosys script: no separators, no quoting
        for a in args:
            if re.search(r"""[\s;#"'\\]""", a) or a.startswith("!"):
                bad(a, "a synth_ice40 option cannot hold spaces, quotes, ; or # (they would end the command)")
            elif a in reserved:
                bad(a, reserved[a])
        return errors
    for a in args:
        if a.startswith("--") and len(a) > 2:
            name = a.split("=", 1)[0]
            # nextpnr accepts an unambiguous beginning of a long option (--pcf-allow for --pcf-allow-unconstrained)
            hit = next((r for r in reserved if r == name or (len(name) >= 4 and r.startswith(name))), None)
            if hit:
                bad(a, reserved[hit])
        elif a.startswith("-") and len(a) > 1 and not re.fullmatch(r"-[\d.]+", a):   # (not a negative number)
            for c in a[1:]:                          # short options, possibly grouped (-qv)
                if c in short:
                    bad(a, reserved[short[c]])
                    break
                if c in valued:                      # the rest (or the next argument) is its value
                    break
    return errors


def tool_options(opts: dict) -> dict[str, list[str]]:
    """{tool: [arguments]} of the [oss] options ({tool: string}); FlowError listing every refused option."""
    out, errors = {}, []
    for tool, text in opts.items():
        if tool not in TOOLS:
            raise FlowError("[oss]: unknown tool %r (known: %s)" % (tool, ", ".join(TOOLS)))
        args = _split(tool, text) if isinstance(text, str) else list(text)
        errors += _refused(tool, args)
        if args:
            out[tool] = args
    if errors:
        raise FlowError("; ".join(errors))
    return out


def tool_commands(p: Project, board: Board, seed: int | None = None) -> dict[str, str]:
    """{tool: the arguments the build gives it}, as the build runs them (for the Build page)."""
    pcf, sdc_file, netlist = p.build_dir / (p.name + ".pcf"), p.build_dir / (p.name + ".sdc"), p.build_dir / "synth.json"
    q = lambda args: " ".join(shlex.quote(a) for a in args)
    return {"synth_ice40": _synth_command(p),
            "nextpnr": "nextpnr-ice40 " + q(_pnr_args(p, board, netlist, pcf, seed, sdc_file)),
            "icepack": "icepack " + q(_pack_args(p, _asc(p)))}


def tool_help(tc: Toolchain, board: Board, tool: str, log=print) -> None:
    """Print the options a tool accepts (Options button of the Build page)."""
    if tool == "synth_ice40":
        cmds = [tc.yosys() + ["-Q", "-p", "help synth_ice40"]]
    elif tool == "nextpnr":
        cmds = [tc.nextpnr() + ["--help"]]
    elif tool == "icepack":
        cmds = [tc.icepack() + ["-h"]]
    else:
        raise FlowError("unknown tool %r (known: %s)" % (tool, ", ".join(TOOLS)))
    log("%s: %s" % (TOOLS[tool]["label"], TOOLS[tool]["doc"]))
    for cmd in cmds:
        run(cmd, Path.cwd(), Path(_tmp_log("toolhelp.log")), tc.env(), log)   # (help may exit non-zero: not an error)
    refused = sorted(TOOLS[tool]["reserved"])
    log("refused in [oss] %s (set by the build, owned by another setting, or unsafe for the board): %s"
        % (tool, ", ".join(refused)))


# ---------------------------------------------------------------------------------------------
# simulation

def sim_library(tc: Toolchain, build_dir: Path | None = None) -> dict:
    """Models of the FPGA primitives for Icarus Verilog: {kind, label, files, roots}: Yosys' iCE40 cell
    library (SB_LUT4, SB_DFF*, SB_RAM40_4K, SB_SPRAM256KA, SB_MAC16, SB_IO...; the PLL, the oscillators and
    the hard I2C / SPI / LED blocks have no behaviour there, so their outputs stay undefined: the wrappers of
    the Blocks page carry their own model)."""
    cells = tc.cells_sim()
    return dict(kind="yosys", label="open-source models (Yosys)", files=[cells.as_posix()] if cells else [], roots=[],
                defines=["NO_ICE40_DEFAULT_ASSIGNMENTS"])


def simulate(p: Project, tc: Toolchain, log=print) -> Path | None:
    """Icarus Verilog run of the project testbench; returns the waveform file if one was written.
    A project without a testbench is not an error: the simulation is skipped (None)."""
    p.require_sources()
    if not p.testbench:
        why = "; ".join(p.warnings) if p.warnings else "the project has no testbench (to simulate, list one in the " \
            "Project tab or as testbench = [\"sim/tb.v\"] in [project] of project.toml)"
        log("simulation SKIPPED: %s" % why)
        return None
    iverilog, vvp = tc.find("iverilog"), tc.find("vvp")
    if not iverilog or not vvp:
        raise FlowError("Icarus Verilog not found: run `mkbus_ice40up5k setup --full` (or install iverilog)")
    p.build_dir.mkdir(parents=True, exist_ok=True)
    lib = sim_library(tc, p.build_dir)
    files = [p.rel(f) for f in sv.package_order(p.testbench + p.sources)] + lib["files"]
    simbin = p.build_dir / "sim.vvp"
    started = time.time()
    log("simulation (Icarus Verilog): %s, primitives: %s" % (p.tb_top, lib["label"]))
    rc = run([iverilog, "-g2012"] + ["-D" + d for d in lib.get("defines", [])] + ["-s", p.tb_top] + [x for r in lib["roots"] for x in ("-s", r)] + ["-o", p.rel(simbin)] + files,
             p.root, p.build_dir / "iverilog.log", tc.env(), log)
    if rc:
        raise FlowError("testbench compilation failed, see build/iverilog.log")
    rc = run([vvp, "-n", p.rel(simbin)], p.root, p.build_dir / "sim.log", tc.env(), log)
    if rc:
        raise FlowError("simulation failed, see build/sim.log")
    # the waveform file of this run (not one left by an older testbench)
    waves = sorted((f for f in p.build_dir.glob("*.vcd") if f.stat().st_mtime >= started - 2), key=lambda f: f.stat().st_mtime)
    return waves[-1] if waves else None


def view_waves(tc: Toolchain, vcd: Path) -> None:
    for viewer in ("gtkwave", "surfer"):
        exe = tc.find(viewer)
        if exe:
            subprocess.Popen([exe, str(vcd)], env=tc.env())
            return
    raise FlowError("no waveform viewer found (GTKWave or Surfer): run `mkbus_ice40up5k setup --full`")


# ---------------------------------------------------------------------------------------------
# programming: over USB, through the board's bootloader (DFU), see dfu.py

def program(p: Project, board: Board, tc: Toolchain, device: str | None = None, log=print) -> None:
    """Write the bitstream into the flash through the USB bootloader, then start it."""
    if not p.bitstream.exists():
        raise FlowError("no bitstream: run `mkbus_ice40up5k build` first")
    from . import dfu
    dfu.download(tc, board, p.bitstream, device or p.device, log=log, logfile=p.build_dir / "program.log", cwd=p.root)


def detect(tc: Toolchain, board: Board, device: str | None = None, log=print) -> int:
    """Look for the board's bootloader on USB (0: found)."""
    from . import dfu
    return dfu.detect(tc, board, device, log)


def _tmp_log(name: str) -> str:
    """A log file for commands without a project (one per user: the temporary folder is shared)."""
    import getpass
    import tempfile
    try:
        user = re.sub(r"\W", "_", getpass.getuser())
    except Exception:                         # no user name (containers): still a usable file name
        user = "user"
    return str(Path(tempfile.gettempdir()) / ("mkbus_ice40up5k_%s_%s" % (user, name)))


