"""Pin map of a project -> checked .pcf file for nextpnr-ice40.

The [pins] table of project.toml maps top-level ports to board pins:

    clk   = "CLK"                                   # board name
    btn   = { pin = "IOB_29b", pullup = "10k" }     # with I/O options
    leds  = ["J3.1", "J3.2", "J3.3"]                # bus: bit 0, 1, 2 (from the port's LSB)
    "bus[3]" = "IOT_37a"                            # one bit of a bus
    rst_n = { tie = 1 }                             # input without a pin: fixed logic 0 or 1
    sel   = ["J3.2", { tie = 0 }]                   # bus: bit 0 on a pin, bit 1 tied to 0

A top-level output (or inout) that has no entry is not connected: the build takes it out of the design,
and the logic that only drives it is removed.  An input needs a pin or a tie (else its value is unknown).

I/O options (all pins are LVCMOS33, banks at 3.3 V).  The iCE40 I/O has no drive strength, slew rate,
pull-down or hysteresis setting: only its pull-up (each option was checked to change the bitstream):
    pull        = "up" | "none"                       (default: board default, up on the user pins)
    pullup      = "3.3k" | "6.8k" | "10k" | "100k"    (strength of the pull-up; default 100k)
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .board import Board, Pin

OPTIONS = {
    #  key        allowed values                       applies to
    "pull":     (("up", "none"),                       "any"),
    "pullup":   (("3.3k", "6.8k", "10k", "100k"),      "any"),
}
PULLUP_PCF = {"3.3k": "3P3K", "6.8k": "6P8K", "10k": "10K", "100k": "100K"}


@dataclass
class Assignment:
    bit: str                 # port bit name as in the netlist / .pcf: "led" or "leds[2]"
    pin: Pin
    options: dict            # validated options, without defaults
    direction: str = ""      # input / output / inout, once known from the synthesized netlist
    bus: str | None = None   # list entries: port name and position in the list
    index: int = 0


@dataclass
class Tie:
    bit: str                 # input port bit given a fixed value instead of a pin
    value: int               # 0 or 1
    bus: str | None = None
    index: int = 0
    direction: str = ""


@dataclass
class Result:
    assignments: list = field(default_factory=list)
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    twice: set = field(default_factory=set)      # port bits already reported as assigned to two pins
    ties: list = field(default_factory=list)         # Tie: inputs with a fixed value
    unconnected: list = field(default_factory=list)  # output / inout bits without an entry (known after check())

    @property
    def trimmed(self) -> bool:
        """The design is changed at its top level for the build (ports removed or tied)."""
        return bool(self.ties or self.unconnected)


def _norm_value(key, value):
    if isinstance(value, str):
        value = value.strip().lower().replace(" ", "")
        if key == "pullup":
            value = {"3p3k": "3.3k", "6p8k": "6.8k", "3k3": "3.3k", "6k8": "6.8k"}.get(value, value)
            if value.endswith("ohm"):
                value = value[:-3]
    return value


def _parse_tie(bit: str, entry: dict, res: Result):
    if "pin" in entry or len(entry) > 1:
        res.errors.append("pin %s: tie = ... is instead of a pin and takes no I/O option (got %s)"
                          % (bit, ", ".join(sorted(entry))))
        return None
    v = entry["tie"]
    if isinstance(v, bool) or v not in (0, 1):
        res.errors.append("pin %s: tie = %r not allowed (allowed: 0, 1)" % (bit, v))
        return None
    return Tie(bit, int(v))


def _parse_entry(board: Board, bit: str, entry, res: Result):
    if isinstance(entry, dict) and "tie" in entry:
        return _parse_tie(bit, entry, res)
    if isinstance(entry, (str, int)):
        ref, opts = entry, {}
    elif isinstance(entry, dict):
        opts = dict(entry)
        if "pin" not in opts:
            res.errors.append("pin %s: missing pin = \"...\"" % bit)
            return None
        ref = opts.pop("pin")
    else:
        res.errors.append("pin %s: expected a pin name or a table, got %r" % (bit, entry))
        return None
    try:
        pin = board.pin(ref)
    except KeyError as e:
        res.errors.append("pin %s: %s" % (bit, e.args[0]))
        return None
    clean = {}
    for k, v in opts.items():
        if k not in OPTIONS:
            res.errors.append("pin %s: unknown option %r (known: %s)" % (bit, k, ", ".join(OPTIONS)))
            continue
        v = _norm_value(k, v)
        allowed = OPTIONS[k][0]
        if v not in allowed:
            res.errors.append("pin %s: %s = %r not allowed (allowed: %s)"
                              % (bit, k, opts[k], ", ".join(str(a).lower() for a in allowed)))
            continue
        clean[k] = v
    return Assignment(bit, pin, clean)


def _what(x) -> str:
    return "tie = %d" % x.value if isinstance(x, Tie) else "board pin %s" % x.pin.name


def _same_port_twice(res: Result) -> None:
    """A port bit given two pins (or a pin and a tie), e.g. leds = [...] together with "leds[0]" = ...:
    the .pcf would place it twice."""
    seen = {}
    for a in res.assignments + res.ties:
        if a.bit in seen and a.bit not in res.twice:
            res.twice.add(a.bit)
            first = seen[a.bit]
            if isinstance(first, Tie) or isinstance(a, Tie):
                res.errors.append("port %s is assigned twice: %s and %s" % (a.bit, _what(first), _what(a)))
            else:
                res.errors.append("port %s is assigned to two board pins: %s and %s" % (a.bit, first.pin.name, a.pin.name))
        seen.setdefault(a.bit, a)


def parse(board: Board, pins: dict) -> Result:
    """Expand and validate the [pins] table (without knowledge of the design)."""
    res = Result()

    def add(a):
        (res.ties if isinstance(a, Tie) else res.assignments).append(a)

    for port, entry in pins.items():
        if isinstance(entry, list):
            for i, e in enumerate(entry):
                a = _parse_entry(board, "%s[%d]" % (port, i), e, res)
                if a:
                    a.bus, a.index = port, i
                    add(a)
        else:
            a = _parse_entry(board, port, entry, res)
            if a:
                add(a)
    used = {}
    for a in res.assignments:
        if a.pin.name in used:
            res.errors.append("board pin %s (%s) is assigned twice: %s and %s" % (a.pin.name, a.pin.where, used[a.pin.name], a.bit))
        used[a.pin.name] = a.bit
    _same_port_twice(res)
    return res


_SPLIT_BIT = re.compile(r".+\[\d+\]")


def bit_names(name: str, entry: dict) -> list[str]:
    """Names of the bits of a port (or net) of a Yosys JSON netlist, in netlist order (LSB first):
    "led", or "d[4]", "d[5]"... An ascending range ([0:3]) has its highest index first.  A bit split
    off a bus by `splitnets -ports` is a one-bit port already named "d[5]" (Yosys keeps an offset)."""
    width = len(entry["bits"])
    off = entry.get("offset", 0)
    if width == 1 and ((not off and "upto" not in entry) or _SPLIT_BIT.fullmatch(name)):
        return [name]
    if entry.get("upto"):
        return ["%s[%d]" % (name, off + width - 1 - i) for i in range(width)]
    return ["%s[%d]" % (name, off + i) for i in range(width)]


def port_bits(netlist: dict, top: str) -> dict:
    """{bit name: direction} of the top module of a Yosys JSON netlist."""
    mods = netlist.get("modules", {})
    if top not in mods:
        raise KeyError("top module %r not found in the netlist (modules: %s)" % (top, ", ".join(sorted(mods))))
    out = {}
    for name, port in mods[top]["ports"].items():
        names = bit_names(name, port)
        for b in reversed(names) if port.get("upto") else names:      # (lowest index first, for the lists)
            out[b] = port["direction"]
    return out


def check(board: Board, pins: dict, bits: dict) -> Result:
    """Validate the pin map against the design ports (bits from port_bits())."""
    res = parse(board, pins)
    # list entries were numbered from 0: shift them to the port's LSB
    for a in res.assignments + res.ties:
        if a.bus:
            idx = sorted(int(b[len(a.bus) + 1:-1]) for b in bits if b.startswith(a.bus + "[") and b.endswith("]"))
            if idx:
                a.bit = "%s[%d]" % (a.bus, idx[0] + a.index)
    _same_port_twice(res)                        # again: list entries now have the bit numbers of the port
    by_bit = {a.bit: a for a in res.assignments}
    kept = []
    for a in res.assignments:
        if a.bit not in bits:
            res.warnings.append("pin %s -> %s: no such port in the design, ignored" % (a.bit, a.pin.name))
            continue
        a.direction = bits[a.bit]
        if a.direction != "input" and a.pin.direction == "in":
            res.errors.append("%s is an %s but board pin %s (%s) is input only" % (a.bit, a.direction, a.pin.name, a.pin.where))
        if a.direction != "output" and a.pin.direction == "out":
            res.errors.append("%s is an %s but board pin %s (%s) is an LED driver output" % (a.bit, a.direction, a.pin.name, a.pin.where))
        if a.options.get("pullup") and a.options.get("pull", a.pin.default_pull) == "none":
            res.warnings.append("pin %s: pullup = %s has no effect with pull = none" % (a.bit, a.options["pullup"]))
            del a.options["pullup"]
        if a.pin.rgb and a.options:
            res.warnings.append("pin %s: I/O options do not apply to the LED driver pin %s, ignored" % (a.bit, a.pin.name))
            a.options.clear()
        kept.append(a)
    res.assignments = kept
    ties = []
    for t in res.ties:
        if t.bit not in bits:
            res.warnings.append("pin %s -> tie = %d: no such port in the design, ignored" % (t.bit, t.value))
            continue
        t.direction = bits[t.bit]
        if t.direction != "input":
            res.errors.append("%s is an %s: only an input can be tied to a fixed value (tie = %d). Leave an %s out "
                              "of [pins] to leave it unconnected" % (t.bit, t.direction, t.value, t.direction))
        ties.append(t)
    res.ties = ties
    given = set(by_bit) | {t.bit for t in ties}
    taken = {a.pin.name for a in kept}
    inputs = [b for b, d in bits.items() if b not in given and d == "input"]
    if inputs:
        free = [p.name for p in board.pins if p.name not in taken and p.direction != "out"]
        res.errors.append("input(s) without a pin in [pins]: %s.  Give each one a board pin, or a fixed value: "
                          "%s = { tie = 0 } (or 1).  Free board pins: %s"
                          % (", ".join(inputs), _key(inputs[0]), ", ".join(free)))
    res.unconnected = [b for b, d in bits.items() if b not in given and d != "input"]
    if res.unconnected:
        res.warnings.append("%s without a pin: not connected (the build removes %s and the logic that only drives %s)"
                            % (", ".join(res.unconnected), "it" if len(res.unconnected) == 1 else "them",
                               "it" if len(res.unconnected) == 1 else "them"))
    inouts = [b for b in res.unconnected if bits[b] == "inout"]
    if inouts:
        res.warnings.append("inout %s without a pin: what the design reads from %s is undefined"
                            % (", ".join(inouts), "it" if len(inouts) == 1 else "them"))
    return res


def _key(bit: str) -> str:
    """A port bit as a [pins] key: "rst_n", or "sel[1]" in quotes."""
    return bit if re.fullmatch(r"[A-Za-z0-9_-]+", bit) else '"%s"' % bit


def pcf_text(board: Board, res: Result, title: str = "") -> str:
    lines = ["# generated by mkbus_ice40up5k%s - do not edit, change [pins] in project.toml instead" % (" for " + title if title else ""),
             "# %s, all banks %s" % (board.device, board.io_type), ""]
    for a in res.assignments:
        p = a.pin
        opts = dict(a.options)
        opts.setdefault("pull", p.default_pull)
        flags = []
        if opts["pull"] == "up" and not p.rgb:
            flags.append("-pullup yes")
            if opts.get("pullup") and opts["pullup"] != "100k":
                flags.append("-pullup_resistor " + PULLUP_PCF[opts["pullup"]])
        lines.append("set_io %s%s %d   # %s %s (%s)" % ("".join(f + " " for f in flags), a.bit, p.fpga_pin, p.name, p.where, p.lattice))
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------------------------
# Ports without a pin.  A .pcf file cannot say "not connected": nextpnr stops on a port without
# set_io (or, with --pcf-allow-unconstrained, places it on a pin of its own choice: a random header
# pin driven).  So the build changes the top level instead: Yosys deletes the ports before synthesis
# (a bus with some bits left out is split into one-bit ports "d[0]", "d[1]"...) and drives the tied
# inputs with their constant.

def _sel(name: str) -> str:
    """A name in a Yosys selection: * ? [ ] \\ are pattern characters there."""
    return re.sub(r"([\[\]*?\\])", r"\\\1", name)


def yosys_trim(res: Result, netlist: dict, top: str) -> list[str]:
    """Yosys commands, after `hierarchy; proc` and before synthesis, that remove the unconnected output
    bits from the top level and tie the inputs given a fixed value (res from check(); netlist: the
    elaborated design, for the port widths).  [] when the pin map gives every port a pin."""
    if not res.trimmed:
        return []
    ports = netlist["modules"][top]["ports"]
    wire = {}                                  # bit name -> (port, name of its wire once split)
    for name, port in ports.items():
        names = bit_names(name, port)
        for b in names:
            wire[b] = (name, b if len(names) > 1 else name)
    bits = res.unconnected + [t.bit for t in res.ties]
    split = sorted({wire[b][0] for b in bits if len(ports[wire[b][0]]["bits"]) > 1})
    t = _sel(top)
    cmds = ["splitnets -ports " + " ".join("%s/w:%s" % (t, _sel(s)) for s in split)] if split else []
    cmds.append("delete -port " + " ".join("%s/w:%s" % (t, _sel(wire[b][1])) for b in bits))
    if res.ties:
        cmds += ["cd %s" % top] + ["connect -set %s 1'%d" % (wire[x.bit][1], x.value) for x in res.ties] + ["cd .."]
    return cmds


def fix_split_ports(netlist: dict, top: str) -> bool:
    """After yosys_trim: the one-bit ports split off a bus keep the bit's offset in the JSON netlist, so
    nextpnr would name "d[5]" as "d[5][5]".  Drops it (in place); True if anything changed."""
    m = netlist.get("modules", {}).get(top)
    changed = False
    for section in ("ports", "netnames"):
        for name, e in (m or {}).get(section, {}).items():
            if len(e.get("bits", ())) == 1 and _SPLIT_BIT.fullmatch(name) and ("offset" in e or "upto" in e):
                e.pop("offset", None)
                e.pop("upto", None)
                changed = True
    return changed


# ---------------------------------------------------------------------------------------------
# iCE40UP5K rules of the board, checked before place and route (a clear message instead of nextpnr's,
# or an error where nextpnr would build something harmful).  Found by building each case with
# nextpnr-ice40 0.11:
# * the RGB pins 39-41 sink the LED D5 with no series resistor: a plain output there builds without a
#   word from nextpnr but drives the LED with an unlimited current.  Only SB_RGBA_DRV / SB_RGB_DRV may drive them.
# * the only PLL takes its input on pin 35 (CLK) as SB_PLL40_PAD / SB_PLL40_2_PAD / SB_PLL40_2F_PAD
#   ("PACKAGEPIN ... is not connected to any PLL BEL" otherwise); SB_PLL40_CORE / 2F_CORE uses pin 35's
#   I/O site for its output A, so it "couldn't be placed" while CLK is used as an input.
# * output B of a two-output PLL takes pin 37's input path ("PLL 'p' B output conflicts with SB_IO ...
#   that's used as input"): mikroBUS SCK cannot be an input then.
# * SB_IO_I3C exists on two pads only (pins 23 and 25).

RGB_CELLS = {"SB_RGBA_DRV": ("RGB0", "RGB1", "RGB2"), "SB_RGB_DRV": ("RGB0", "RGB1", "RGB2")}
PLL_PAD = {"SB_PLL40_PAD", "SB_PLL40_2_PAD", "SB_PLL40_2F_PAD"}
PLL_CORE = {"SB_PLL40_CORE", "SB_PLL40_2F_CORE"}
PLL_TWO = {"SB_PLL40_2_PAD", "SB_PLL40_2F_PAD", "SB_PLL40_2F_CORE"}


# what a pin can do, for the cockpit (Pins page, Blocks page): key -> label
FEATURES = {
    "gclk": "global buffer input",
    "pll": "PLL input pad",
    "ddr": "DDR / registered I/O (SB_IO)",
    "i3c": "I3C pad (SB_IO_I3C)",
    "rgb": "LED driver output (SB_RGBA_DRV)",
}


def io_features(pin: Pin) -> dict:
    """{feature key: (possible, reason when not)} for one board pin."""
    io = not pin.rgb
    return {
        "gclk": (bool(pin.global_input), "" if pin.global_input else
                 "not a global buffer input (a clock still works: nextpnr routes it to a global buffer)"),
        "pll": (pin.pll_pad, "" if pin.pll_pad else "the PLL input pad is pin CLK (the oscillator)"),
        "ddr": (io, "" if io else "LED driver pin: no SB_IO"),
        "i3c": (pin.i3c, "" if pin.i3c else "the I3C pads are IOT_37a (J3.4) and IOT_36b (J3.5)"),
        "rgb": (bool(pin.rgb), "" if pin.rgb else "only the LED pins LED_R, LED_G, LED_B"),
    }


def _port_names(m: dict) -> dict:
    names = {}
    for name, port in m["ports"].items():
        for n, b in zip(bit_names(name, port), port["bits"]):
            names[b] = n
    return names


def hard_cells(netlist: dict, top: str) -> list[tuple]:
    """[(cell name, type, {port: [port bit names it connects to]})] of the iCE40 cells the rules look at."""
    m = netlist.get("modules", {}).get(top)
    if not m:
        return []
    names = _port_names(m)
    out = []
    for cname, c in m["cells"].items():
        t = c["type"]
        if t in RGB_CELLS or t in PLL_PAD or t in PLL_CORE or t == "SB_IO_I3C":
            conn = {p: [names[b] for b in bits if b in names] for p, bits in c.get("connections", {}).items()}
            out.append((cname, t, conn))
    return out


def check_board_rules(board: Board, res: Result, netlist: dict, top: str) -> None:
    """Errors for what the board or the iCE40UP5K cannot do (res from check(); netlist: synthesized)."""
    by_bit = {a.bit: a for a in res.assignments}
    cells = hard_cells(netlist, top)
    rgb_driven = {}                                   # port bit -> RGBx output of an LED driver
    for cname, t, conn in cells:
        if t in RGB_CELLS:
            for out in RGB_CELLS[t]:
                for bit in conn.get(out, []):
                    rgb_driven[bit] = (cname, t, out)
    for a in res.assignments:
        if a.pin.rgb:
            drv = rgb_driven.get(a.bit)
            if drv is None:
                res.errors.append("port %s is on %s (%s), the LED D5 has no series resistor: drive it only from an output "
                                  "RGB0 / RGB1 / RGB2 of SB_RGBA_DRV (constant current; Blocks page), not as a plain output"
                                  % (a.bit, a.pin.name, a.pin.rgb))
            elif drv[2] != a.pin.rgb:
                good = next(p.name for p in board.pins if p.rgb == drv[2])
                res.errors.append("port %s comes from %s of %s %s, which is wired to pin %s: put it on %s (not %s)"
                                  % (a.bit, drv[2], drv[1], drv[0], good, good, a.pin.name))
    for bit, (cname, t, out) in rgb_driven.items():
        a = by_bit.get(bit)
        if a is not None and not a.pin.rgb:
            good = next(p.name for p in board.pins if p.rgb == out)
            res.errors.append("port %s comes from LED driver output %s of %s: it can only go to pin %s (LED D5), not to %s"
                              % (bit, out, cname, good, a.pin.name))
    clk_in = [a for a in res.assignments if a.pin.pll_pad and a.direction in ("input", "inout")]
    plls = [(c, t, conn) for c, t, conn in cells if t in PLL_PAD or t in PLL_CORE]
    if len(plls) > 1:
        res.errors.append("%d PLLs (%s): the iCE40UP5K has one" % (len(plls), ", ".join("%s %s" % (t, c) for c, t, _ in plls)))
    for cname, t, conn in plls:
        if t in PLL_PAD:
            pads = conn.get("PACKAGEPIN", [])
            a = by_bit.get(pads[0]) if pads else None
            if a is not None and not a.pin.pll_pad:
                res.errors.append("%s %s takes its clock from port %s on pin %s, but the PLL input pad is pin CLK (the 48 MHz "
                                  "oscillator, package pin 35): put the PLL's PACKAGEPIN port on CLK" % (t, cname, a.bit, a.pin.name))
        elif clk_in:
            res.errors.append("%s %s cannot be used while port %s is on pin CLK: the PLL output uses that pin's I/O site.  "
                              "Take the 48 MHz clock straight into the PLL with SB_PLL40_PAD (PACKAGEPIN = %s; Blocks page)"
                              % (t, cname, clk_in[0].bit, clk_in[0].bit))
        if t in PLL_TWO:
            for a in res.assignments:
                if a.pin.fpga_pin == 37 and a.direction in ("input", "inout"):
                    res.errors.append("%s %s has two outputs: its output B takes the input path of pin %s (package pin 37), "
                                      "so port %s cannot be an input there.  Use a one-output PLL, or move %s to another pin"
                                      % (t, cname, a.pin.name, a.bit, a.bit))
    for cname, t, conn in cells:
        if t == "SB_IO_I3C":
            for bit in conn.get("PACKAGE_PIN", []):
                a = by_bit.get(bit)
                if a is not None and not a.pin.i3c:
                    ok = [p.name for p in board.pins if p.i3c]
                    res.errors.append("port %s uses SB_IO_I3C %s on pin %s: only %s are I3C pads" % (bit, cname, a.pin.name, " and ".join(ok)))
