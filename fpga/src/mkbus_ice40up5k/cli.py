"""mkbus_ice40up5k command line.  Run `mkbus_ice40up5k -h` (or `python -m mkbus_ice40up5k -h`)."""
from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from . import __version__, dfu, flow, project, toolchain
from .board import Board
from .flow import FlowError
from .project import ProjectError
from .toolchain import ToolError, Toolchain

TEMPLATES = Path(__file__).with_name("templates")
EMPTY = "empty"                         # not a folder: a project.toml only, the user brings the sources
EMPTY_TITLE = "project.toml only: add your own sources (they may be anywhere)"

_EMPTY_TOML = """# mkbus_ice40up5k project file.  Board pins: `mkbus_ice40up5k pins`.
[project]
name = %(name)s
top = "top"                      # top-level module: change it to yours
sources = []                     # Verilog / SystemVerilog files or globs, relative to this folder or absolute;
                                 # files outside the folder are fine: ["rtl/*.v", "../common/uart.v"]
# testbench = ["sim/tb.v"]       # optional: without a testbench the simulation is skipped
# tb_top = "tb"                  # top module of the testbench
# exclude = ["rtl/old_*.v"]      # files left out of sources / testbench (globs or folders)
# reader = "auto"                # Yosys reader: auto (slang, full SystemVerilog, when a source is .sv), slang, yosys

[program]
device = "auto"                  # "auto": the board's USB bootloader, or a USB ID "vid:pid"

%(pins_help)s[pins]
"""


def templates() -> list[tuple[str, str]]:
    """(name, title) of the project templates, the empty project first."""
    out = [(EMPTY, EMPTY_TITLE)]
    for d in sorted(TEMPLATES.iterdir()):
        if (d / "project.toml").exists():
            rd = d / "README.md"
            out.append((d.name, rd.read_text(encoding="utf-8").splitlines()[0].lstrip("# ") if rd.exists() else ""))
    return out


def _tc(args) -> Toolchain:
    return Toolchain(getattr(args, "toolchain", None))


# ---------------------------------------------------------------------------------------------
def cmd_doctor(args) -> int:
    ok = True
    print("mkbus_ice40up5k %s, Python %s, %s %s" % (__version__, platform.python_version(), platform.system(), platform.machine()))
    board = Board()
    print("board: %s rev %s, FPGA %s, %d user pins" % (board.data["board"], board.data["rev"], board.device, len(board.pins)))
    try:
        tc = _tc(args)
    except ToolError as e:
        print("toolchain: ERROR %s" % e)
        return 1
    print("toolchain: %s%s" % (tc.provider, "  (OSS CAD Suite %s in %s)" % (toolchain.OSS_CAD_DATE, tc.oss) if tc.oss else ""))
    for tool, ver in tc.versions().items():
        bad = ver.startswith("error") or ver == "not installed"
        ok &= not bad
        print("  %-10s %s%s" % (tool, ver, "   <-- problem" if bad else ""))
    print("optional programs:")
    for name, why in (("dfu-util", "programming over USB"), ("iverilog", "simulation"), ("gtkwave", "waveforms"),
                      ("surfer", "waveforms"), ("verilator", "lint"), ("iceprog", "bootloader install (pogo pads, FTDI)")):
        exe = tc.find(name)
        print("  %-15s %s" % (name, exe or "missing (%s)" % why))
    if not tc.find("dfu-util"):
        print("\nprogrammer: dfu-util is missing.")
        print("  Linux (Debian/Ubuntu): sudo apt install dfu-util   (or: mkbus_ice40up5k setup --full)")
        print("  macOS: brew install dfu-util;  Windows: mkbus_ice40up5k setup --full")
        return 0 if ok else 1
    print("\nboard on USB (bootloader %s):" % board.usb_id)
    try:
        found = [d for d in dfu.list_devices(tc) if d.usb_id == board.usb_id]
    except ToolError as e:
        print("  error: %s" % e)
        return 1
    for d in found:
        print("  %s" % d.describe())
        if not d.accessible:
            print("    " + dfu.access_hint(d.usb_id))
    if not found:
        print("  not in bootloader mode now (normal while your design runs). To program: %s." % dfu.ENTER)
        print("  Seen by the system but not here?  " + dfu.access_hint(board.usb_id))
    return 0 if ok else 1


def cmd_setup(args) -> int:
    if not toolchain.web_libs_ok() or args.force:
        toolchain.install_web_libs(force=args.force)
    if args.full:
        toolchain.install_oss_cad(force=args.force)
    else:
        print("The core tools (Yosys, nextpnr-ice40, icepack) come with the Python package: nothing to do.")
        print("Add --full for the OSS CAD Suite (dfu-util to program the board, simulator, waveform viewer, native tools; "
              "download about 0.6-0.75 GB, 2.5 GB on disk).")
    return cmd_doctor(args)


def cmd_udev(args) -> int:
    board = Board()
    path = "/etc/udev/rules.d/60-mkbus-ice40up5k.rules"
    print("udev rule for the board's USB bootloader %s (Linux). Install it with:\n" % board.usb_id)
    print("  sudo tee %s >/dev/null <<'EOF'\n%sEOF" % (path, dfu.udev_rules(board)))
    print("  sudo udevadm control --reload-rules && sudo udevadm trigger")
    print("\nthen unplug / replug the board (the rule gives access to the user logged in at the computer).")
    return 0


def cmd_templates(args) -> int:
    for name, desc in templates():
        print("  %-12s %s" % (name, desc))
    return 0


def new_project(dest: Path, template: str | None, name: str | None = None) -> Path:
    """Create a project: from a template (into a new or empty folder), or empty (template None / "empty":
    project.toml only, also in a folder that already holds the design files)."""
    dest = Path(dest).expanduser()
    if template in (None, "", EMPTY):
        if (dest / project.PROJECT_FILE).exists():
            raise ProjectError("%s already has a %s: open it instead" % (dest, project.PROJECT_FILE))
        if dest.exists() and not dest.is_dir():
            raise ProjectError("%s is a file, not a folder" % dest)
        dest.mkdir(parents=True, exist_ok=True)
        text = _EMPTY_TOML % dict(name=json.dumps(name or dest.resolve().name, ensure_ascii=False),
                                  pins_help=project._PINS_HELP)
        (dest / project.PROJECT_FILE).write_text(text, encoding="utf-8")
        return dest
    src = TEMPLATES / template
    if not (src / "project.toml").exists():
        raise ProjectError("unknown template %r (see `mkbus_ice40up5k templates`)" % template)
    if dest.exists() and any(dest.iterdir()):
        raise ProjectError("%s exists and is not empty (a template needs a new folder; the empty project "
                           "can go into a folder that has files)" % dest)
    shutil.copytree(src, dest, dirs_exist_ok=True, ignore=shutil.ignore_patterns("build", "__pycache__"))
    name = name or dest.resolve().name
    toml = dest / "project.toml"
    line = "name = %s" % json.dumps(name, ensure_ascii=False)       # a function: no \1 / backslash surprises
    toml.write_text(re.sub(r'(?m)^name = ".*"$', lambda _m: line, toml.read_text(encoding="utf-8"), count=1),
                    encoding="utf-8")
    return dest


def cmd_new(args) -> int:
    dest = new_project(Path(args.dir), args.template, args.name)
    if args.template == EMPTY:
        print("created the empty project %s. Next: list your sources and the top module in %s, then\n"
              "  cd %s\n  mkbus_ice40up5k build" % (dest, dest / project.PROJECT_FILE, dest))
    else:
        print("created %s from template %s. Next:\n  cd %s\n  mkbus_ice40up5k build" % (dest, args.template, dest))
    return 0


def cmd_pins(args) -> int:
    board = Board()
    used = {}
    if args.project:
        p = project.load(args.project)
        from . import constraints
        for a in constraints.parse(board, p.pins).assignments:
            used[a.pin.name] = a.bit
    print("%-10s %-8s %-4s %-14s %-13s %-5s %s" % ("pin", "Lattice", "pkg", "where", "silkscreen", "pull", "notes"))
    for p in board.pins:
        if args.free and p.name in used:
            continue
        notes = "; ".join(p.notes)
        if p.name in used:
            notes = "USED by %s. %s" % (used[p.name], notes)
        print("%-10s %-8s %-4d %-14s %-13s %-5s %s" % (p.name, p.io, p.fpga_pin, p.where, p.silk or "", p.default_pull, notes))
    print("\nUse any of: board name (SCK, LED_R), Lattice name (IOT_45a), connector pin (J1.4), package pin (37).")
    return 0


def cmd_build(args) -> int:
    p = project.load(args.project)
    res = flow.build(p, Board(), _tc(args), verbose=args.verbose, seed=args.seed)
    return 0 if res.ok else 1


def cmd_sim(args) -> int:
    tc = _tc(args)
    p = project.load(args.project)
    vcd = flow.simulate(p, tc)
    if vcd:
        print("waveform: %s" % p.rel(vcd))
        if args.view:
            flow.view_waves(tc, vcd)
    return 0


def cmd_program(args) -> int:
    p = project.load(args.project)
    board, tc = Board(), _tc(args)
    if not p.bitstream.exists():
        raise FlowError("no bitstream: run `mkbus_ice40up5k build` first")
    dfu.download(tc, board, p.bitstream, args.device or p.device, logfile=p.build_dir / "program.log", cwd=p.root,
                 wait=args.wait)
    return 0


def cmd_detect(args) -> int:
    return dfu.detect(_tc(args), Board(), args.device, wait=args.wait)


def cmd_pll(args) -> int:
    from . import blocks
    board = Board()
    r = blocks.pll(dict(name=args.module, mhz=args.mhz), None, args.fin or board.clock_mhz)
    out = Path(args.output or "pll_%s.v" % ("%g" % args.mhz).replace(".", "_"))
    out.write_text(r["module"], encoding="utf-8")
    print("written %s (module %s): %s" % (out, args.module, r["info"]))
    return 0


def _flashrom_cmds(exe: str, image: Path, sudo: bool) -> list[list[str]]:
    """flashrom commands that write a 4 MB image through a CH347: wake the flash, then write and verify.

    The plain probe comes first because it also sends 0xAB (release from deep power-down), which a probe limited
    to one chip does not.  -c is mandatory to write: W25Q32BV / FV / JV share the ID EF 4016 in flashrom's list.
    """
    base = (["sudo"] if sudo else []) + [exe, "-p", "ch347_spi"]
    return [base, base + ["-c", "W25Q32JV", "-w", str(image)]]


def cmd_pogo(args) -> int:
    """Write a whole flash image (the bootloader) through the pogo pads TP1-TP6, with a jig."""
    image = Path(args.image).expanduser()
    data = image.read_bytes()
    if len(data) > 4 * 1024 * 1024:
        raise ToolError("%s is larger than the 4 MB flash" % image)
    if b"\x7e\xaa\x99\x7e" not in data[:4096]:
        raise ToolError("%s does not look like an iCE40 flash image (no synchronisation word 7EAA997E at its start)" % image)
    tc = _tc(args)
    print("Writes %s (%d bytes) at address 0 of the flash U4, through the pogo pads on the bottom of the board:\n"
          "  TP1 GND, TP2 CRST (tie it to GND on the jig: the FPGA lets go of the flash), TP3 SCK, TP4 MOSI, TP5 MISO, TP6 SS.\n"
          "  Power the board from USB (or the mikroBUS socket) meanwhile; the pads carry no supply.\n"
          "  This replaces the bootloader and the design in the flash (bootloader/README.md)." % (image, len(data)))
    if args.programmer == "iceprog":
        exe = tc.find("iceprog")
        if not exe:
            raise ToolError("iceprog not found: `mkbus_ice40up5k setup --full` (OSS CAD Suite), or `sudo apt install fpga-icestorm`")
        cmds = [[exe, str(image)]]
        print("  Programmer: FTDI FT232H / FT2232H (iceprog): ADBUS0 SCK, ADBUS1 MOSI, ADBUS2 MISO, ADBUS4 SS, GND.")
    else:
        # Debian installs it in /usr/sbin, which is not in the PATH of an ordinary user
        exe = shutil.which("flashrom") or shutil.which("flashrom", path="/usr/sbin:/usr/local/sbin")
        if not exe:
            raise ToolError("flashrom not found: `sudo apt install flashrom` (Linux)")
        padded = Path(tempfile.gettempdir()) / ("mkbus_pogo_%s.bin" % image.stem)
        padded.write_bytes(data + b"\xff" * (4 * 1024 * 1024 - len(data)))
        sudo = hasattr(os, "geteuid") and os.geteuid() != 0 and shutil.which("sudo") is not None
        cmds = _flashrom_cmds(exe, padded, sudo)
        print("  Programmer: WCH CH347 in mode 1 (e.g. Waveshare USB to UART/I2C/SPI/JTAG, flashrom ch347_spi): SCK, MOSI, "
              "MISO, CS0 -> SS, GND, 3.3 V levels.  The image is padded to 4 MB with FF.\n"
              "  The first command only wakes the flash: it may list several W25Q32 chips or an unknown one, that is normal.\n"
              "  The second one must end with VERIFIED.")
    for cmd in cmds:
        print("  $ " + shlex.join(cmd))
    if not args.yes and input("Go on? [y/N] ").strip().lower() not in ("y", "yes"):
        print("nothing written")
        return 1
    for cmd in cmds:                    # only the last one (the write) has to succeed
        rc = subprocess.run(cmd, env=tc.env()).returncode
    if rc:
        raise ToolError("the programmer failed (exit %d): check the jig (CRST to GND), the wiring and the power" % rc)
    print("done: lift the jig; the FPGA boots (press RELOAD if it does not).")
    return 0


def cmd_check(args) -> int:
    from . import checks
    tc = _tc(args)
    p = project.load(args.project)
    r = checks.Checker().run(p, tc)
    msgs = r["problems"] + [m for f in r["files"] for m in f["messages"]] + r["elab"]["messages"]
    if args.lint and not r["problems"]:
        try:
            msgs += checks.lint(p, tc, log=lambda l: None)
        except FileNotFoundError as e:
            print("lint skipped: %s" % e)
    for m in msgs:
        where = "%s:%s: " % (m["file"], m["line"]) if m["file"] and m["line"] else ("%s: " % m["file"] if m["file"] else "")
        print("%s%s: %s" % (where, m["kind"], m["text"]))
    # timing constraints: against the elaborated design when it is OK, else syntax and values only
    elab = p.build_dir / "elab.json"
    an = flow.timing_constraints(p, Board(), elab if r["elab"]["ok"] and not r["elab"]["skipped"] and elab.exists() else None)
    for n in an.notes:
        if n.kind in ("error", "warning"):
            msgs.append(dict(file=p.sdc_name, line=n.line, kind=n.kind, text=n.text))
            print("%s%s: %s" % ("%s:%s: " % (p.sdc_name, n.line) if n.line else p.sdc_name + ": ", n.kind, n.text))
    for c in an.clocks:
        print("clock %-14s %10.6g MHz  %s" % (c.name, c.mhz, c.how))
    unchecked = len(an.io_delays) + sum(n.kind == "kept" for n in an.notes)
    if unchecked:
        print("%s: %d line(s) kept but not checked by nextpnr (I/O delays, false paths, ...)" % (p.sdc_name, unchecked))
    errors = sum(m["kind"] == "error" for m in msgs)
    warnings = sum(m["kind"] == "warning" for m in msgs)
    design = ("skipped (fix the project problems first)" if r["problems"] else "skipped (fix the syntax errors first)") \
        if r["elab"]["skipped"] else (r["elab"].get("note") or "OK" if r["elab"]["ok"] else "errors")
    print("%d file(s) checked, design (top %s): %s.  %d error(s), %d warning(s)" % (len(r["files"]), p.top, design, errors, warnings))
    return 1 if errors else 0


def cmd_gui(args) -> int:
    from .gui import serve
    serve(args.project, port=args.port, open_browser=not args.no_browser, toolchain_name=args.toolchain)
    return 0


def cmd_selftest(args) -> int:
    """Build (and simulate, if Icarus Verilog is available) every template in a temporary folder."""
    tc = _tc(args)
    board = Board()
    failed = []
    with tempfile.TemporaryDirectory(prefix="mkbus_selftest_") as tmp:
        for t in sorted(d.name for d in TEMPLATES.iterdir() if (d / "project.toml").exists()):
            print("=== %s" % t)
            try:
                p = project.load(new_project(Path(tmp) / t, t))
                from . import checks
                chk = checks.Checker().run(p, tc)
                print("  check: %d error(s), %d warning(s)" % (chk["errors"], chk["warnings"]))
                if chk["errors"] or chk["warnings"]:
                    failed.append(t)
                res = flow.build(p, board, tc, log=lambda l: None)
                util = ", ".join("%s %d" % (k, u) for k, (u, a) in sorted(res.utilization.items()) if u and k in ("ICESTORM_LC", "SB_IO", "ICESTORM_RAM", "ICESTORM_SPRAM", "ICESTORM_DSP", "ICESTORM_PLL"))
                fm = ", ".join("%.0f MHz" % g for g, w in res.fmax.values())
                print("  build OK (%.0f s): %s; fmax %s%s" % (res.seconds, util, fm, "; " + "; ".join(res.warnings) if res.warnings else ""))
                if res.warnings:
                    failed.append(t)
                if p.testbench and tc.find("iverilog"):
                    lines = []
                    flow.simulate(p, tc, log=lines.append)
                    verdict = [l for l in lines if "PASS" in l or "FAIL" in l or "SKIPPED" in l]     # (SKIPPED: not a failure)
                    print("  sim: %s" % (verdict[-1].strip() if verdict else "ran (no PASS/FAIL line)"))
                    if not verdict or "FAIL" in verdict[-1]:
                        failed.append(t)
            except (FlowError, ProjectError, ToolError) as e:
                print("  FAILED: %s" % e)
                failed.append(t)
    print("\nselftest: %s" % ("all OK" if not failed else "FAILED: " + ", ".join(sorted(set(failed)))))
    return 1 if failed else 0


# ---------------------------------------------------------------------------------------------
def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="mkbus_ice40up5k", description="FPGA design flow for the mikroBUS_ice40up5k board "
                                 "(iCE40UP5K FPGA, programmed over USB): open-source tools.")
    ap.add_argument("--version", action="version", version=__version__)
    ap.add_argument("--toolchain", choices=("yowasp", "oss-cad-suite"),
                    help="open-source tools for synthesis / place and route / pack (default: OSS CAD Suite if installed, else YoWASP)")
    sub = ap.add_subparsers(dest="cmd", required=True, metavar="command")

    def add(name, func, help_):
        s = sub.add_parser(name, help=help_, description=help_)
        s.set_defaults(func=func)
        return s

    add("doctor", cmd_doctor, "check the tools and look for the board on USB")
    s = add("setup", cmd_setup, "install optional tools")
    s.add_argument("--full", action="store_true", help="download the OSS CAD Suite %s (dfu-util, simulator, viewers)" % toolchain.OSS_CAD_DATE)
    s.add_argument("--force", action="store_true", help="download again")
    add("udev", cmd_udev, "print the Linux udev rule giving access to the board's USB bootloader")
    add("templates", cmd_templates, "list project templates")
    s = add("new", cmd_new, "create a project (from a template, or empty)")
    s.add_argument("dir")
    s.add_argument("-t", "--template", default="blinky",
                   help="template name (mkbus_ice40up5k templates), or \"empty\": project.toml only (default: blinky)")
    s.add_argument("--name", help="project name (default: folder name)")
    s = add("pins", cmd_pins, "list the board pins usable in [pins]")
    s.add_argument("-p", "--project", help="mark the pins used by this project")
    s.add_argument("--free", action="store_true", help="only pins not used by --project")
    s = add("build", cmd_build, "synthesize, place and route, generate the bitstream")
    s.add_argument("project", nargs="?", default=".")
    s.add_argument("-v", "--verbose", action="store_true", help="show the full tool output")
    s.add_argument("--seed", type=int, help="placement seed (try another one if timing fails)")
    s = add("sim", cmd_sim, "run the testbench with Icarus Verilog")
    s.add_argument("project", nargs="?", default=".")
    s.add_argument("--view", action="store_true", help="open the waveform in GTKWave / Surfer")
    s = add("program", cmd_program, "write the bitstream into the board over USB (bootloader) and start it")
    s.add_argument("project", nargs="?", default=".")
    s.add_argument("-d", "--device", help="USB ID vid:pid (default: [program] device of project.toml, \"auto\" = the board's bootloader)")
    s.add_argument("-w", "--wait", type=float, default=0, metavar="SECONDS",
                   help="wait for the bootloader this long (time to press RESET + RELOAD)")
    s = add("detect", cmd_detect, "look for the board's bootloader on USB")
    s.add_argument("-d", "--device", help="USB ID vid:pid (default: the board's bootloader)")
    s.add_argument("-w", "--wait", type=float, default=0, metavar="SECONDS", help="wait for it this long")
    s = add("pll", cmd_pll, "write a Verilog PLL module (SB_PLL40_PAD on pin CLK) for an output frequency")
    s.add_argument("mhz", type=float, help="output frequency in MHz (16..275)")
    s.add_argument("-o", "--output", help="Verilog file (default pll_<mhz>.v)")
    s.add_argument("-m", "--module", default="pll")
    s.add_argument("--fin", type=float, help="input frequency (default: the 48 MHz oscillator)")
    s = add("pogo", cmd_pogo, "write a flash image (the bootloader) through the pogo pads TP1-TP6 (once per board, or to recover one)")
    s.add_argument("image", help="flash image, e.g. build/no2bootloader-mikrobus-ice40up5k.bin (bootloader/build.sh)")
    s.add_argument("--programmer", choices=("iceprog", "ch347"), default="iceprog",
                   help="iceprog: FTDI FT232H / FT2232H; ch347: WCH CH347 with flashrom (default iceprog)")
    s.add_argument("-y", "--yes", action="store_true", help="do not ask for confirmation")
    s = add("check", cmd_check, "check the sources (syntax of each file, then the design) and the timing constraints (no synthesis)")
    s.add_argument("project", nargs="?", default=".")
    s.add_argument("--lint", action="store_true", help="also run the Verilator lint (more thorough)")
    s = add("gui", cmd_gui, "open the cockpit (graphical interface in the web browser)")
    s.add_argument("project", nargs="?", help="project folder to open (default: the last one)")
    s.add_argument("--port", type=int, default=0, help="local port (default: any free port)")
    s.add_argument("--no-browser", action="store_true", help="do not open the browser")
    add("selftest", cmd_selftest, "build every template (checks the installation)")
    return ap


def main(argv=None) -> int:
    args = parser().parse_args(argv)
    try:
        return args.func(args)
    except (FlowError, ProjectError, ToolError) as e:
        sys.stdout.flush()
        print("error: %s" % e, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
