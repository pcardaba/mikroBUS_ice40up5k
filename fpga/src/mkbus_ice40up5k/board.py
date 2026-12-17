"""Board pin database (generated from tools/design.py by tools/gen_pcf.py)."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

BOARD_JSON = Path(__file__).with_name("board") / "mikroBUS_ice40up5k.json"

WHERE = {"CLK": "oscillator X1", "RESET": "button SW1"}
GROUP_WHERE = {"usb": "USB port J5", "flash": "flash U4", "led": "RGB LED D5"}


@dataclass(frozen=True)
class Pin:
    name: str               # board name: CLK, RESET, SCK, ..., IOB_29b, USB_DP, FLASH_SCK, LED_R
    group: str              # board, mikroBUS, header, usb, flash, led
    fpga_pin: int           # SG48 package pin
    io: str                 # Lattice I/O name (IOT_45a, RGB0)
    lattice: str            # full Lattice pin name (IOT_45a/G1, IOB_32a/SPI_SO)
    bank: int
    net: str
    connector: str | None   # J1..J4
    conn_pin: int | None
    silk: str | None
    default_pull: str
    direction: str          # "in" (board drives it), "out" (LED sinks) or "inout"
    notes: tuple = field(default_factory=tuple)
    aliases: tuple = field(default_factory=tuple)
    global_input: str | None = None   # G0..G7: global buffer input
    pll_pad: bool = False             # the PLL input pad (SB_PLL40_PAD)
    i3c: bool = False                 # SB_IO_I3C site
    rgb: str | None = None            # RGB0..RGB2: constant-current LED sink

    @property
    def where(self) -> str:
        if self.connector:
            return "%s.%d" % (self.connector, self.conn_pin)
        return WHERE.get(self.name) or GROUP_WHERE.get(self.group, "on board")


class Board:
    def __init__(self, path: Path = BOARD_JSON):
        data = json.loads(Path(path).read_text())
        self.data = data
        self.device = data["device"]
        self.family = data["family"]
        self.io_type = data["io_type"]
        self.clock_mhz = data["clock"]["mhz"]
        self.nextpnr_args = list(data["nextpnr_args"])
        self.usb = dict(data["usb"])
        self.pins = [Pin(**dict(p, notes=tuple(p["notes"]), aliases=tuple(p["aliases"]))) for p in data["pins"]]
        self._lookup = {}
        for p in self.pins:
            for key in (p.name,) + p.aliases:
                self._lookup[key.upper()] = p

    @property
    def usb_id(self) -> str:
        """vid:pid of the board's USB bootloader (DFU)."""
        return "%s:%s" % (self.usb["vid"], self.usb["pid"])

    def pin(self, ref) -> Pin:
        """Resolve a board pin from its board name (SCK), Lattice I/O name (IOT_45a), connector position
        (J1.4), package pin number (37) or net name (MB_SCK); case-insensitive."""
        key = str(ref).strip().upper()
        if key in self._lookup:
            return self._lookup[key]
        raise KeyError("unknown board pin %r. Use a name from `mkbus_ice40up5k pins` (e.g. SCK, IOB_29b, J3.1, CLK, LED_R)" % ref)
