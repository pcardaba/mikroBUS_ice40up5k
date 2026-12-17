"""Programming over USB: the board's bootloader (no2bootloader, USB DFU class) and dfu-util.

The flash of the board holds a boot stub, a USB DFU bootloader and the user design (bootloader/README.md).
Power-up and RELOAD start the user design.  To start the bootloader: hold RESET (SW1), press and release
RELOAD (SW2) (or plug the USB cable), release RESET; the RGB LED breathes and the computer sees a USB DFU
device with the board's USB ID (board data: usb.vid / usb.pid, from tools/design.py).  dfu-util then writes
the bitstream into its flash slot (DFU alternate setting 0, 128 kB at 0x080000) and, with -R, resets the
USB bus: the bootloader starts the new design at once.

No driver is needed: Linux and macOS have DFU in dfu-util (Linux: one udev rule for access without root),
Windows 8.1 and later bind their own WinUSB driver from the Microsoft OS 2.0 descriptors of the bootloader.
"""
from __future__ import annotations

import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from .board import Board
from .toolchain import IS_WINDOWS, Toolchain, ToolError

AUTO = "auto"
SLOT_BYTES = 0x20000             # user bitstream slot: 0x080000-0x09ffff (DFU alternate setting 0)

ENTER = ("start the bootloader: hold RESET (SW1), press and release RELOAD (SW2) or plug the USB cable, then "
         "release RESET; the RGB LED breathes (blue)")


@dataclass
class Device:
    vid: int
    pid: int
    devnum: int | None = None
    path: str = ""
    serial: str = ""
    alts: dict = field(default_factory=dict)     # alternate setting -> name
    accessible: bool = True                      # False: seen on USB, but cannot be opened (permissions / driver)

    @property
    def usb_id(self) -> str:
        return "%04x:%04x" % (self.vid, self.pid)

    def describe(self) -> str:
        names = ", ".join("%d: %s" % kv for kv in sorted(self.alts.items()))
        return "%s%s%s%s" % (self.usb_id, " path %s" % self.path if self.path else "", "  (%s)" % names if names else "",
                             "" if self.accessible else "  (no access: permissions / driver)")


def dfu_util(tc: Toolchain) -> str:
    exe = tc.find("dfu-util")
    if not exe:
        raise ToolError("dfu-util not found: run `mkbus_ice40up5k setup --full` (it is in the OSS CAD Suite), or install "
                        "it: Linux `sudo apt install dfu-util`, macOS `brew install dfu-util`")
    return exe


_FOUND = re.compile(r'Found DFU: \[([0-9a-fA-F]{4}):([0-9a-fA-F]{4})\].*?devnum=(\d+).*?path="([^"]*)".*?alt=(\d+), '
                    r'name="([^"]*)"(?:, serial="([^"]*)")?')
_NOACCESS = re.compile(r"Cannot open DFU device ([0-9a-fA-F]{4}):([0-9a-fA-F]{4}) found on devnum (\d+)")


def parse_list(text: str) -> list[Device]:
    """Devices of `dfu-util -l` (one Device per USB device, with its alternate settings)."""
    out: dict = {}
    for line in text.splitlines():
        m = _FOUND.search(line)
        if m:
            key = (int(m[1], 16), int(m[2], 16), m[4] or m[3])
            d = out.setdefault(key, Device(int(m[1], 16), int(m[2], 16), int(m[3]), m[4], m[7] or ""))
            d.alts[int(m[5])] = m[6]
            continue
        m = _NOACCESS.search(line)
        if m:
            key = (int(m[1], 16), int(m[2], 16), m[3])
            out.setdefault(key, Device(int(m[1], 16), int(m[2], 16), int(m[3]), accessible=False))
    return list(out.values())


def list_devices(tc: Toolchain) -> list[Device]:
    try:
        r = subprocess.run([dfu_util(tc), "-l"], capture_output=True, text=True, env=tc.env(), timeout=30)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise ToolError("cannot run dfu-util: %s" % e)
    return parse_list(r.stdout + r.stderr)


def usb_id(board: Board, device: str | None) -> tuple[int, int]:
    """(vid, pid) to look for: the board's bootloader ("auto" / None) or a "vid:pid" of the project."""
    if not device or device == AUTO:
        device = board.usb_id
    m = re.fullmatch(r"([0-9a-fA-F]{4}):([0-9a-fA-F]{4})", device.strip())
    if not m:
        raise ToolError("USB ID %r: expected vid:pid in hexadecimal, e.g. %s" % (device, board.usb_id))
    return int(m[1], 16), int(m[2], 16)


def access_hint(usb: str) -> str:
    if IS_WINDOWS:
        return ("Windows: the bootloader asks Windows (8.1 and later) to bind its own WinUSB driver: unplug and plug the "
                "board once in bootloader mode; on Windows 7 install WinUSB with Zadig (https://zadig.akeo.ie) for %s."
                % usb.upper().replace(":", " "))
    if sys.platform.startswith("linux"):
        return "Linux: allow USB access once with the rule printed by `mkbus_ice40up5k udev` (then unplug and plug the board)."
    return "Check that no other program holds the device."


def find(tc: Toolchain, board: Board, device: str | None = None, wait: float = 0.0, log=print) -> Device:
    """The board's bootloader on USB; waits up to `wait` seconds for it (the user presses the buttons)."""
    vid, pid = usb_id(board, device)
    want = "%04x:%04x" % (vid, pid)
    deadline = time.time() + wait
    told = False
    while True:
        found = [d for d in list_devices(tc) if (d.vid, d.pid) == (vid, pid)]
        usable = [d for d in found if d.accessible]
        if len(usable) > 1:
            raise ToolError("several boards in bootloader mode (%s): leave only one plugged in"
                            % ", ".join(d.describe() for d in usable))
        if usable:
            return usable[0]
        if found:
            raise ToolError("the bootloader %s is on USB but cannot be opened. %s" % (want, access_hint(want)))
        if time.time() >= deadline:
            break
        if not told:
            log("waiting %d s for the bootloader (%s) on USB: %s" % (wait, want, ENTER))
            told = True
        time.sleep(0.5)
    raise ToolError("no board in bootloader mode on USB (looked for %s). To %s.  Check the USB cable (a charge-only "
                    "cable has no data wires)" % (want, ENTER))


def detect(tc: Toolchain, board: Board, device: str | None = None, log=print, wait: float = 0.0) -> int:
    d = find(tc, board, device, wait, log)
    log("bootloader found: %s" % d.describe())
    if board.usb.get("test_id") and (not device or device == AUTO):
        log("note: %s is a pid.codes test ID (in-house use): see bootloader/README.md" % board.usb_id)
    return 0


def check_image(path: Path) -> int:
    """Size of a bitstream for the slot; ToolError when it is not one."""
    data = path.read_bytes()
    if len(data) > SLOT_BYTES:
        raise ToolError("%s is %d bytes: larger than the bitstream slot of the bootloader (%d bytes)" % (path, len(data), SLOT_BYTES))
    if b"\x7e\xaa\x99\x7e" not in data[:256]:
        raise ToolError("%s is not an iCE40 bitstream (no synchronisation word 7EAA997E at its start)" % path)
    return len(data)


def download(tc: Toolchain, board: Board, bitstream: Path, device: str | None = None, log=print,
             logfile: Path | None = None, cwd: Path | None = None, wait: float = 0.0, alt: int | None = None) -> None:
    """Write `bitstream` into the board's flash through the bootloader, then start it (USB reset)."""
    from .flow import FlowError, run
    size = check_image(bitstream)
    d = find(tc, board, device, wait, log)
    alt = board.usb.get("alt_bitstream", 0) if alt is None else alt
    log("programming %s (%d bytes) through the USB bootloader %s, slot %d (%s)" % (
        bitstream.name, size, d.usb_id, alt, d.alts.get(alt, "?")))
    cmd = [dfu_util(tc), "-d", d.usb_id, "-a", str(alt)]
    if d.path:
        cmd += ["-p", d.path]
    cmd += ["-D", str(bitstream), "-R"]
    lines = []

    def keep(line):
        lines.append(line)
        if not re.match(r"^(Download\s*\[|\s*$)", line) or "100%" in line:
            log(line)
    rc = run(cmd, cwd or Path.cwd(), logfile or bitstream.with_suffix(".program.log"), tc.env(), keep)
    text = "\n".join(lines)
    if rc and not re.search(r"Download done|Done!", text):
        raise FlowError("programming failed (dfu-util exit %d): %s" % (
            rc, next((l for l in lines if "error" in l.lower() or "cannot" in l.lower()), "see the log")))
    log("done: the board restarts with the new design (keep RESET released)")


def udev_rules(board: Board) -> str:
    vid, pid = board.usb["vid"], board.usb["pid"]
    return ("# mkbus_ice40up5k: access without root to the USB bootloader (DFU) of the iCE40UP5K mikroBUS board\n"
            'SUBSYSTEM=="usb", ATTRS{idVendor}=="%s", ATTRS{idProduct}=="%s", MODE="0660", TAG+="uaccess"\n' % (vid, pid))
