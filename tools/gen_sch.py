"""Generate mikroBUS_ice40up5k.kicad_sch (KiCad 9) from design.py.

Connectivity comes from design.PARTS; this file only decides how it is drawn.  Each functional block
is drawn as a circuit (rails, wired parts); nets that leave a block end in a net label.
tools/check_net.py verifies the drawing against design.PARTS.  Run:  python3 tools/gen_sch.py
"""
import os
from sexpr import Sym
import design
import kisch
from kisch import Schematic

S = Sym
ROOT = kisch.ROOT
CAT, PARTS = design.CAT, design.PARTS
UP, DOWN, LEFT, RIGHT = 90, 270, 180, 0
PROJECT = kisch.PROJECT


def fields(ref):
    key, _, desc = PARTS[ref]
    c = CAT[key]
    ds = {"FPGA": "https://www.latticesemi.com/view_document?document_id=51968",
          "LDO": "https://www.ti.com/lit/ds/symlink/tps7a20.pdf",
          "LSW": "https://www.ti.com/lit/ds/symlink/tps22918.pdf",
          "FLASH": "https://www.winbond.com/hq/product/code-storage-flash-memory/serial-nor-flash/?__locale=en&partNo=W25Q32JV",
          "OSC": "https://www.lcsc.com/product-detail/C7471622.html",
          "USBC": "https://www.lcsc.com/product-detail/C165948.html",
          "TVS": "https://www.ti.com/lit/ds/symlink/tpd1e05u06.pdf",
          "LDO33": "https://www.lcsc.com/product-detail/C82942.html",
          "PMUX": "https://www.ti.com/lit/ds/symlink/lm66200.pdf",
          "LED_RGB": "https://www.lcsc.com/datasheet/C2874117.pdf"}.get(key, "~")
    return [("Footprint", c["fp"]), ("Datasheet", ds), ("Description", desc),
            ("LCSC", c.get("lcsc", "")), ("MPN", c.get("mpn", ""))]


HDR_VALUE = {"J1": "mikroBUS_L", "J2": "mikroBUS_R", "J3": "IO_L", "J4": "IO_R"}
HDR_VALUE.update({"TP%d" % k: design.connector_rows()["TP%d" % k][0][2] for k in range(1, 7)})


def place(s, ref, x, y, rot=0, ref_at=None, val_at=None, stub=2.54, stubs=None, manual=()):
    key, nets, _ = PARTS[ref]
    c = CAT[key]
    value = HDR_VALUE.get(ref, c["value"])
    return s.part(c["sym"], ref, value, x, y, rot=rot, nets=dict(nets), fields=fields(ref), stub=stub,
                  in_bom="lcsc" in c, ref_at=ref_at, val_at=val_at, stubs=stubs, manual=manual)


def vert(s, ref, x, y, rot=0, manual="*", side="right"):
    """Vertical R / C / LED / switch, reference and value beside the body."""
    if side == "right":
        ra, va = (x + 2.54, y - 1.27, "left"), (x + 2.54, y + 1.27, "left")
    else:
        ra, va = (x - 3.81, y - 1.27, "right"), (x - 3.81, y + 1.27, "right")
    return place(s, ref, x, y, rot=rot, ref_at=ra, val_at=va, manual=manual)


def horiz(s, ref, x, y):
    """Horizontal R (pin 1 left), reference above, value below."""
    return place(s, ref, x, y, rot=90, ref_at=(x, y - 2.54, "center"), val_at=(x, y + 2.54, "center"), manual="*")


def gnd(s, x, y):
    s.power("GND", x, y, DOWN)


def decap(s, ref, x, ytop, net=None):
    """Capacitor hanging from a rail at ytop (wire already there), GND below."""
    vert(s, ref, x, ytop + 3.81)
    gnd(s, x, ytop + 7.62)


def pull(s, ref, x, y, net, supply="+3V3F", side=RIGHT, wire=5.08):
    """Vertical resistor centred at (x, y): supply on top, bottom pin -> short wire -> net label."""
    vert(s, ref, x, y, side="left" if side == RIGHT else "right")
    s.power(supply, x, y - 3.81, UP)
    s.wire(x, y + 3.81, x, y + 6.35)
    xe = x + wire if side == RIGHT else x - wire
    s.wire(x, y + 6.35, xe, y + 6.35)
    s.label(net, xe, y + 6.35, side)


def flag(s, x, y):
    """PWR_FLAG whose pin sits at (x, y) (end of an existing wire)."""
    s.pwr_n += 1
    ref = "#FLG%03d" % s.pwr_n
    s._symbol("power:PWR_FLAG", ref, "PWR_FLAG", x, y, 0,
              [("Footprint", ""), ("Datasheet", "~"), ("Description", "Power flag")],
              ["1"], ref_at=(x, y - 2, "center"), val_at=(x, y - 4.0, "center"), hide_ref=True, power=True)
    s._pin(x, y)


def pin_notes(s, x, y0, lines):
    """One small text per connector row (2.54 mm pitch), vertically centred on the pin."""
    for i, t in enumerate(lines):
        s.text(t, x, y0 + 2.54 * i - 0.9, size=1.1)


def fpga_pin_note(pin):
    alt = design.FPGA_PINS[pin].split("/")[1:]
    return "pin %d" % pin + ("   " + " / ".join(alt) if alt else "")


# -------------------------------------------------------------------------------------------------
def power_block(s):
    s.box(10.16, 10.16, 124.46, 101.6, "Power rails: +3V3 -> +1V2 core, switched +3V3F")
    ry = 30.48                                    # +3V3 rail
    s.power("+3V3", 20.32, ry, UP)
    s.wire(20.32, ry, 55.88, ry)
    decap(s, "C2", 40.64, ry)
    u = place(s, "U2", 66.04, ry + 2.54, ref_at=(58.42, ry - 3.81, "left"), val_at=(66.04, ry - 3.81, "left"),
              manual={"1", "2", "3", "5"})
    assert u["1"] == (55.88, ry), u
    s.path(u["3"], (50.8, u["3"][1]), (50.8, ry))  # EN tied to IN
    gnd(s, *u["2"])
    s.wire(u["5"][0], ry, 111.76, ry)
    s.power("+1V2", 111.76, ry, UP)
    decap(s, "C3", 88.9, ry)
    # load switch: +3V3 -> +3V3F, turned on by +1V2 (power-up order VCC -> SPI_VCCIO1 -> VPP_2V5)
    ly = 60.96
    s.power("+3V3", 20.32, ly, UP)
    s.wire(20.32, ly, 55.88, ly)
    u = place(s, "U3", 66.04, ly + 2.54, ref_at=(58.42, ly - 3.81, "left"), val_at=(66.04, ly - 3.81, "left"),
              manual={"1", "2", "3", "4", "5", "6"})
    assert u["1"] == (55.88, ly), u
    s.wire(u["3"][0], u["3"][1], 50.8, u["3"][1])
    s.power("+1V2", 50.8, u["3"][1], LEFT)
    gnd(s, *u["2"])
    s.wire(u["6"][0], ly, 111.76, ly)            # VOUT -> +3V3F rail
    s.power("+3V3F", 111.76, ly, UP)
    s.path(u["5"], (81.28, u["5"][1]), (81.28, ly))  # QOD tied to VOUT (internal discharge resistor)
    s.path(u["4"], (86.36, u["4"][1]), (86.36, u["4"][1] + 2.54))
    vert(s, "C5", 86.36, u["4"][1] + 6.35)
    gnd(s, 86.36, u["4"][1] + 10.16)
    decap(s, "C6", 99.06, ly)
    # power LED and flags
    s.power("+3V3F", 27.94, 76.2, UP)
    vert(s, "R2", 27.94, 80.01)
    vert(s, "D1", 27.94, 88.9, rot=90)
    s.wire(27.94, 83.82, 27.94, 85.09)
    gnd(s, 27.94, 92.71)
    s.text("PWR", 20.32, 88.27, size=1.1)
    s.pwr_flag(40.64, 90.17, "GND")
    s.text("+3V3 comes from the ideal-diode OR U7 (block above).\n"
           "Power-up order (FPGA-DS-02008 4.5): VCC / VCCPLL first, then\n"
           "SPI_VCCIO1, then VPP_2V5, each after the previous one is above\n"
           "0.5 V. U3 switches the FPGA 3.3 V supplies (+3V3F) on when +1V2\n"
           "passes its 1.0 V ON threshold. Ramps (0.6 .. 10 V/ms): U2 soft-\n"
           "start 1.6 V/ms, U3 with C5 = 1 nF: 1.7 V/ms.", 57.15, 86.36, size=1.1)


def fpga_block(s):
    s.box(132.08, 10.16, 276.86, 160.02, "FPGA iCE40UP5K-SG48I")
    cx, cy = 204.47, 69.85
    u = place(s, "U1", cx, cy, ref_at=(176.53, 20.32, "left"), val_at=(181.61, 123.19, "left"),
              manual={"5", "30", "22", "24", "33", "1", "49"})
    bx = 171.45
    for group, net, sx in ((("5", "30"), "+1V2", 166.37), (("22", "24", "33", "1"), "+3V3F", 158.75)):
        ys = [u[p][1] for p in group]
        for p in group:
            s.wire(u[p][0], u[p][1], bx, u[p][1])
        s.wire(bx, min(ys), bx, max(ys))
        s.wire(bx, ys[0], sx, ys[0])
        s.power(net, sx, ys[0], UP)
    gx, gy = u["49"]
    s.wire(gx, gy, bx, gy)
    s.wire(bx, gy, bx, gy + 2.54)
    gnd(s, bx, gy + 2.54)
    # decoupling rows under the FPGA: one rail per supply
    ty, by = 135.89, 143.51
    s.text("Decoupling (FPGA-TN-02006 Table 2.2): 100 nF at each supply pin, 4.7 uF per rail.", 139.7, 128.27)
    for net, x0, caps in (("+1V2", 139.7, (("C7", "VCC\npin 5"), ("C8", "VCC\npin 30"), ("C4", "bulk"))),
                          ("+3V3F", 185.42, (("C12", "VCCIO_2\npin 1"), ("C10", "SPI_VCCIO1\npin 22"),
                                             ("C11", "VPP_2V5\npin 24"), ("C9", "VCCIO_0\npin 33")))):
        xs = [x0 + 7.62 + 12.7 * i for i in range(len(caps))]
        s.power(net, x0, ty, UP)
        s.wire(x0, ty, xs[-1], ty)
        s.wire(xs[0], by, xs[-1], by)
        s.wire(xs[-1], by, xs[-1], by + 2.54)
        gnd(s, xs[-1], by + 2.54)
        for (ref, note), x in zip(caps, xs):
            vert(s, ref, x, ty + 3.81)
            s.text(note, x - 8.89, by + 1.27, size=1.1)
    # VCCPLL filter (right of the symbol is taken by the I/O labels: drawn top-left)
    py = 81.28
    s.power("+1V2", 139.7, py, UP)
    s.wire(139.7, py, 142.24, py)
    horiz(s, "R1", 146.05, py)
    s.wire(149.86, py, 167.64, py)
    s.label("VCCPLL", 167.64, py, RIGHT)
    for ref, x in (("C13", 152.4), ("C14", 163.83)):
        decap(s, ref, x, py)
    flag(s, 158.75, py)
    s.text("VCCPLL filter: 100R + 4.7 uF + 100 nF\n(TN-02006 2.2; no GNDPLL pin on SG48)", 137.16, 97.79, size=1.1)


def clock_block(s):
    s.box(281.94, 10.16, 426.72, 54.61, "Clock 48 MHz")
    x = place(s, "X1", 347.98, 30.48, ref_at=(350.52, 21.59, "left"), val_at=(351.79, 39.37, "left"), manual="*")
    ry = x["4"][1]
    s.power("+3V3F", 317.5, ry, UP)
    s.wire(317.5, ry, x["4"][0], ry)
    decap(s, "C15", 325.12, ry)
    s.path(x["1"], (335.28, x["1"][1]), (335.28, ry))      # EN tied high: always running
    gnd(s, *x["2"])
    s.wire(x["3"][0], x["3"][1], 359.41, x["3"][1])
    place(s, "R3", 363.22, x["3"][1], rot=90, ref_at=(363.22, x["3"][1] - 2.54, "center"),
          val_at=(363.22, x["3"][1] + 2.54, "center"), manual="*")
    s.wire(367.03, x["3"][1], 372.11, x["3"][1])
    s.label("CLK_48M", 372.11, x["3"][1], RIGHT)
    s.text("48 MHz: USB full speed (bootloader and user USB designs); / 4 = 12 MHz (iCEBreaker examples).\n"
           "To pin 35 = IOT_46b / G0: global buffer input and PLL input pad (SB_PLL40_PAD).\n"
           "R3 at X1: source termination.", 287.02, 45.72)


def flash_block(s):
    s.box(281.94, 58.42, 405.13, 160.02, "Configuration flash, bootloader programming pads")
    f = place(s, "U4", 327.66, 88.9, ref_at=(314.96, 79.375, "left"), val_at=(330.2, 100.33, "left"), manual="*")
    ry = 71.12                                         # +3V3F rail: VCC, HOLD# / WP# pull-ups, decoupling
    s.wire(f["8"][0], f["8"][1], f["8"][0], ry)
    s.power("+3V3F", f["8"][0], ry, UP)
    s.wire(f["8"][0], ry, 386.08, ry)
    gnd(s, *f["4"])
    for pin, ref, x in (("7", "R7", 363.22), ("3", "R6", 373.38)):
        y = f[pin][1]
        vert(s, ref, x, ry + 5.08)
        s.wire(x, ry, x, ry + 1.27)
        s.wire(x, ry + 8.89, x, y)
        s.wire(f[pin][0], y, x, y)
        s.label(PARTS["U4"][1][pin], f[pin][0] + 1.27, y, RIGHT)
    decap(s, "C16", 386.08, ry)
    # SPI bus to the FPGA; SPI_SS and SPI_SCK pull-ups (boot from the flash in SPI controller mode)
    for pin, ref, x in (("1", "R4", 299.72), ("6", "R5", 289.56)):
        y = f[pin][1]
        vert(s, ref, x, 73.66)
        s.power("+3V3F", x, 69.85, UP)
        s.wire(x, 77.47, x, y)
        s.wire(f[pin][0], y, x, y)
        s.label(PARTS["U4"][1][pin], x + 1.27 if pin == "6" else x + 2.54, y, RIGHT)
    for pin in ("5", "2"):
        x, y = f[pin]
        s.wire(x, y, x - 5.08, y)
        s.label(PARTS["U4"][1][pin], x - 5.08, y, LEFT)
    # pogo pads TP1-TP6 (bottom side, 2 x 3 at 2.54 mm): one row per pad, net label on its right
    x = 375.92
    for k in range(1, 7):
        y = 104.14 + 5.08 * (k - 1)
        place(s, "TP%d" % k, x, y, rot=90, ref_at=(x - 12.7, y, "right"), val_at=(x - 4.445, y, "right"))
    s.text("Pogo pads (bottom side)", 355.6, 97.79, size=1.1)
    s.text("U4: no2bootloader multiboot image: header at 0, boot stub 0x004000, DFU bootloader\n"
           "0x040000 / 0x060000, user bitstream 0x080000 (DFU alt 0), user firmware / data 0x0a0000\n"
           "(DFU alt 1), free from 0x100000 to 4 MB (all readable by the design after configuration).\n"
           "C16 sits at U4 pin 8. WP# / HOLD#: pull-ups only (single-bit SPI; the -IQ part has QE = 1).\n"
           "TP1-TP6: bottom-side pogo pads, used once to install the bootloader (or to recover a\n"
           "board): the jig ties CRST to GND so the FPGA releases the SPI bus, then flashrom\n"
           "-p ch347_spi or iceprog writes the flash. MOSI / MISO are named from the SPI controller.\n"
           "The pads are on the flash bus directly: the programmer may drive it only while CRST is low.",
           287.02, 137.16, size=1.27)


def config_block(s):
    s.box(10.16, 106.68, 124.46, 190.5, "Configuration control: CRESET_B, CDONE")
    # CRESET_B: pull-up, power-on delay capacitor, RELOAD button / CRST pogo pad through R9
    ry, ny = 116.84, 128.27
    s.power("+3V3F", 30.48, ry, UP)
    vert(s, "R8", 30.48, ry + 3.81)
    s.wire(30.48, ry + 7.62, 30.48, ny)
    s.wire(25.4, ny, 50.8, ny)
    s.label("CRESET_B", 25.4, ny, LEFT)
    s.wire(40.64, ny, 40.64, ny + 2.54)
    decap(s, "C17", 40.64, ny + 2.54)
    horiz(s, "R9", 54.61, ny)
    s.wire(58.42, ny, 81.28, ny)
    s.label("CRESET_SW", 81.28, ny, RIGHT)
    s.wire(68.58, ny, 68.58, ny + 2.54)
    vert(s, "SW2", 68.58, ny + 7.62, rot=270)
    gnd(s, 68.58, ny + 12.7)
    s.text("RELOAD", 58.42, ny + 6.35, size=1.1)
    # CDONE: pull-up, RLD LED (lit while CDONE is low), DONE LED through Q1
    ry, ny = 151.13, 179.07
    s.power("+3V3F", 27.94, ry, UP)
    s.wire(27.94, ry, 71.12, ry)
    for ref, x in (("R10", 35.56), ("R12", 50.8), ("R11", 71.12)):
        vert(s, ref, x, ry + 5.08)
        s.wire(x, ry, x, ry + 1.27)
    for ref, x, name in (("D3", 50.8, "RLD"), ("D2", 71.12, "DONE")):
        vert(s, ref, x, ry + 15.24, rot=90)
        s.wire(x, ry + 8.89, x, ry + 11.43)
        s.text(name, x - 7.62, ry + 14.6, size=1.1)
    s.wire(35.56, ry + 8.89, 35.56, ny)
    s.wire(50.8, ry + 19.05, 50.8, ny)
    q = place(s, "Q1", 68.58, ny, ref_at=(74.93, ny - 1.27, "left"), val_at=(74.93, ny + 1.27, "left"), manual="*")
    s.wire(71.12, ry + 19.05, q["3"][0], q["3"][1])
    gnd(s, *q["2"])
    s.wire(22.86, ny, q["1"][0], ny)
    s.label("CDONE", 22.86, ny, LEFT)
    s.text("CRESET_B has no internal pull-up\n"
           "(DS 5.1.2). C17 holds it low until\n"
           "about 1 ms after +3V3F is up:\n"
           "configuration starts once all supplies\n"
           "are valid (DS 4.6). RELOAD and the\n"
           "CRST pogo pad pull it to 0.3 V\n"
           "through R9 (1k), so nothing shorts\n"
           "C17 directly.\n"
           "CDONE goes high when the FPGA is\n"
           "configured: DONE lit, RLD off.", 86.36, 153.67, size=1.1)


def user_block(s):
    s.box(10.16, 195.58, 124.46, 254.0, "User reset button, user RGB LED")
    ny = 223.52
    s.power("+3V3F", 33.02, ny - 11.43, UP)
    vert(s, "R13", 33.02, ny - 7.62)
    s.wire(33.02, ny - 3.81, 33.02, ny)
    s.wire(30.48, ny, 44.45, ny)
    s.label("USER_RST_N", 30.48, ny, LEFT)
    s.wire(39.37, ny, 39.37, ny + 2.54)
    vert(s, "C18", 39.37, ny + 6.35, side="left")
    gnd(s, 39.37, ny + 10.16)
    horiz(s, "R14", 48.26, ny)
    s.wire(52.07, ny, 68.58, ny)
    s.wire(58.42, ny, 58.42, ny + 2.54)
    vert(s, "SW1", 58.42, ny + 7.62, rot=270)
    gnd(s, 58.42, ny + 12.7)
    s.text("RESET /\nBOOT", 48.26, ny + 5.08, size=1.1)
    s.power("+3V3F", 68.58, ny - 21.59, UP)
    vert(s, "R15", 68.58, ny - 17.78)
    s.wire(68.58, ny - 13.97, 68.58, ny - 11.43)
    vert(s, "D4", 68.58, ny - 7.62, rot=90)
    s.wire(68.58, ny - 3.81, 68.58, ny)
    s.text("RST", 62.23, ny - 8.26, size=1.1)
    # user RGB LED on the RGB0-2 constant-current sinks, common anode on +3V3F (VCCIO_0)
    d = place(s, "D5", 104.14, 215.9, ref_at=(99.06, 205.74, "left"), val_at=(99.06, 226.06, "left"), manual={"1"})
    ax, ay = d["1"]
    s.path((ax, ay), (ax + 2.54, ay), (ax + 2.54, ay - 5.08))
    s.power("+3V3F", ax + 2.54, ay - 5.08, UP)
    s.text("RGB0-2 = FPGA pins 39-41\n(SB_RGBA_DRV constant-current\nsinks, no resistors needed).", 91.44, 229.87, size=1.1)
    s.text("USER_RST_N goes to FPGA pin %d (%s): an ordinary input, the reset is user logic.\n"
           % (design.USER_RST_PIN, design.lattice_io(design.USER_RST_PIN)) +
           "Debounce: 10k x 100 nF = 1 ms on release, 1k x 100 nF = 0.1 ms on press. RST LED lit while pressed.\n"
           "Bootloader: RESET held while the FPGA boots (RELOAD or USB plug-in) -> USB DFU bootloader.",
           15.24, 245.11, size=1.1)


def mikrobus_block(s):
    s.box(132.08, 165.1, 276.86, 254.0, "mikroBUS (3.3 V only, 5 V pin unused)")
    note = {}
    for table in (design.MB_LEFT, design.MB_RIGHT):
        for name, p in table:
            note[name] = ("%-5s %s  %s" % (name, design.lattice_io(p), fpga_pin_note(p))) if isinstance(p, int) else \
                         {"AN": "AN     not connected", "5V": "5V     not connected"}.get(name, name)
    j = place(s, "J1", 165.1, 195.58, ref_at=(162.56, 182.88, "left"), val_at=(162.56, 210.82, "left"),
              stub=5.08, manual={"7", "8"})
    s.wire(j["7"][0], j["7"][1], 144.78, j["7"][1])
    s.label("+3V3_MB", 144.78, j["7"][1], LEFT)
    s.path(j["8"], (154.94, j["8"][1]), (154.94, j["8"][1] + 2.54))
    gnd(s, 154.94, j["8"][1] + 2.54)
    pin_notes(s, 168.91, j["1"][1], [note[n] for n, _ in design.MB_LEFT])
    j = place(s, "J2", 243.84, 195.58, ref_at=(241.3, 182.88, "left"), val_at=(241.3, 210.82, "left"),
              stub=5.08, manual={"5", "6", "8"})
    for pin, ref, x in (("5", "R16", 220.98), ("6", "R17", 213.36)):   # I2C pull-ups
        y = j[pin][1]
        s.wire(j[pin][0], y, x, y)
        s.label(PARTS["J2"][1][pin], 226.06, y, RIGHT)
        vert(s, ref, x, 180.34, side="left" if ref == "R17" else "right")
        s.power("+3V3F", x, 176.53, UP)
        s.wire(x, 184.15, x, y)
    s.path(j["8"], (233.68, j["8"][1]), (233.68, j["8"][1] + 2.54))
    gnd(s, 233.68, j["8"][1] + 2.54)
    pin_notes(s, 246.38, j["1"][1], [note[n] for n, _ in design.MB_RIGHT])
    s.text("Pin names as on the socket: MISO and RX are driven by this board, MOSI and TX by the host.\n"
           "SCK is on a global buffer input (G1) for SPI-target logic clocked by SCK; SCL is on G6.\n"
           "G1 is also the PLL output B site: with a two-output PLL (SB_PLL40_2_PAD) pin 37 is output only.\n"
           "Silkscreen: <mikroBUS name>/<Lattice I/O name>, e.g. SCK/IOT_45a.", 137.16, 228.6)


def io_block(s):
    s.box(281.94, 165.1, 405.13, 254.0, "User I/O (3.3 V, Lattice I/O names)")
    for ref, x, table in (("J3", 314.96, design.IO_LEFT), ("J4", 373.38, design.IO_RIGHT)):
        sup = {str(i) for i, p in enumerate(table, 1) if not isinstance(p, int)}
        j = place(s, ref, x, 200.66, ref_at=(x - 2.54, 185.42, "left"), val_at=(x - 2.54, 218.44, "left"),
                  stub=5.08, manual={"10"} | sup)
        for pin in sup:                       # supply pin: wire out, power symbol above (clear of the labels)
            px, py = j[pin]
            if PARTS[ref][1][pin] == "GND":       # around the net labels, down to the GND of pin 10
                s.path((px, py), (x - 22.86, py), (x - 22.86, j["10"][1]), (x - 10.16, j["10"][1]))
                continue
            s.path((px, py), (x - 15.24, py), (x - 15.24, py - 2.54))
            s.power(PARTS[ref][1][pin], x - 15.24, py - 2.54, UP)
        s.path(j["10"], (x - 10.16, j["10"][1]), (x - 10.16, j["10"][1] + 2.54))
        gnd(s, x - 10.16, j["10"][1] + 2.54)
        pin_notes(s, x + 3.81, j["1"][1], [fpga_pin_note(p) if isinstance(p, int) else
                                            ("GND" if p == "GND" else "3.3 V (" + p + ")") for p in table])
    s.text("Pin 1 at the top of each column, GND on pin 10, 3.3 V on J4 pin 1 (+3V3F: on with the FPGA I/O banks),\n"
           "GND also on J4 pin 2 (rev 1.0: pin 12, now USB D-).\n"
           "Silkscreen = Lattice I/O name; the .pcf file uses the package pin number (hw/mikroBUS_ice40up5k.pcf lists both).\n"
           "IOB_25b (J3 pin 3) is a global buffer input (G3).\n"
           "Bank 0 = IOT_xx, bank 1 = IOB_xx (xx > 9), bank 2 = IOB_xx (xx <= 9); all banks at 3.3 V.",
           287.02, 233.68)








def usb_block(s):
    s.box(408.94, 10.16, 575.31, 132.08, "USB 2.0 full speed device (Type-C receptacle), D+ / D- to the FPGA")
    j = place(s, "J5", 431.8, 60.96, ref_at=(421.64, 33.02, "left"), val_at=(421.64, 35.56, "left"),
              manual={"A1", "A12", "B1", "B12", "A4", "A9", "B4", "B9", "A5", "B5", "A6", "B6", "A7", "B7"})
    px = j["A4"][0]
    s.wire(px, j["A4"][1], px + 7.62, j["A4"][1])
    s.power("VBUS", px + 7.62, j["A4"][1], UP)
    gx, gy = j["A1"]
    s.wire(gx, gy, gx, gy + 2.54)
    gnd(s, gx, gy + 2.54)
    # CC1 / CC2: separate 5.1k Rd to GND (USB sink)
    for pin, ref, x in (("A5", "R25", 469.9), ("B5", "R26", 490.22)):
        y = j[pin][1]
        s.wire(px, y, x - 3.81, y)
        s.label(PARTS["J5"][1][pin], px + 2.54, y, RIGHT)
        place(s, ref, x, y, rot=90, ref_at=(x - 0.635, y - 2.54, "right"), val_at=(x + 0.635, y - 2.54, "left"),
              manual="*")
        s.wire(x + 3.81, y, x + 6.35, y)
        s.power("GND", x + 6.35, y, RIGHT)
    # D- (A7 / B7) and D+ (A6 / B6): both contacts of each line joined at the receptacle
    yn, yp = j["A7"][1], j["B6"][1]
    for a, b in (("A7", "B7"), ("A6", "B6")):
        s.wire(px, j[a][1], px + 5.08, j[a][1])
        s.wire(px, j[b][1], px + 5.08, j[b][1])
        s.wire(px + 5.08, j[a][1], px + 5.08, j[b][1])
    xr = 543.56                                         # series resistors, FPGA side on the right
    s.wire(px + 5.08, yn, xr - 3.81, yn)
    s.wire(px + 5.08, yp, xr - 3.81, yp)
    s.label("USB_DN", px + 7.62, yn, RIGHT)
    s.label("USB_DP", px + 7.62, yp, RIGHT)
    # TVS diodes to GND (pin 1 = line, pin 2 = GND)
    for ref, x, y in (("D7", 480.06, yn), ("D6", 508.0, yp)):
        d = place(s, ref, x, 78.74, rot=180, ref_at=(x + 3.81, 77.47, "left"), val_at=(x + 3.81, 80.01, "left"),
                  manual="*")
        s.wire(x, y, d["1"][0], d["1"][1])
        s.path(d["2"], (d["2"][0], 83.82))
        gnd(s, d["2"][0], 83.82)
    # 1.5k pull-up on D+, switched by the FPGA
    x = 528.32
    place(s, "R24", x, 46.99, ref_at=(x + 2.54, 45.72, "left"), val_at=(x + 2.54, 48.26, "left"), manual="*")
    s.wire(x, 50.8, x, yp)
    s.path((x, 43.18), (x, 40.64), (x + 17.78, 40.64))
    s.label("USB_PU", x + 17.78, 40.64, RIGHT)
    # pull-downs against the weak pull-ups of unconfigured / unused FPGA pins
    place(s, "R27", x + 10.16, 44.45, ref_at=(x + 12.7, 43.18, "left"), val_at=(x + 12.7, 45.72, "left"), manual="*")
    gnd(s, x + 10.16, 48.26)
    xd = 467.36
    s.wire(xd, yn, xd, 71.12)
    vert(s, "R28", xd, 74.93, side="left")
    gnd(s, xd, 78.74)
    # 22R series resistors (pin 2 = connector side)
    for ref, y, net in (("R23", yn, "USB_DN_F"), ("R22", yp, "USB_DP_F")):
        place(s, ref, xr, y, rot=270, ref_at=(xr, y - 2.54, "center"), val_at=(xr, y + 2.54, "center"), manual="*")
        s.wire(xr + 3.81, y, xr + 8.89, y)
        s.label(net, xr + 8.89, y, RIGHT)
    s.text("to FPGA pin %d (%s)" % (design.USB_PU_PIN, design.lattice_io(design.USB_PU_PIN)), 546.1, 35.56, size=1.1)
    s.text("to FPGA pin %d (%s)" % (design.USB_DN_PIN, design.lattice_io(design.USB_DN_PIN)), 546.1, yn - 6.35, size=1.1)
    s.text("to FPGA pin %d (%s)" % (design.USB_DP_PIN, design.lattice_io(design.USB_DP_PIN)), 546.1, yp + 4.445, size=1.1)
    s.text("J5 as a USB 2.0 Type-C sink: R25 / R26 = separate 5.1k Rd on CC1 / CC2 (a C-to-C cable gives VBUS only with Rd\n"
           "on CC); both D+ contacts (A6 / B6) and both D- contacts (A7 / B7) joined, SBU unused, shell to GND.\n"
           "D6 / D7 (0.42 pF TVS) clamp D+ / D- at the receptacle. R22 / R23 (22R) add to the FPGA LVCMOS33 driver to\n"
           "approach the USB full-speed driver impedance (28 .. 44 ohm). R24 = 1.5k full-speed pull-up on D+, switched by\n"
           "the FPGA: USB_PU high = attached, low or high-Z = detached (the host sees a re-plug after each reconfiguration).\n"
           "R27 (1k) and R28 (10k) hold D+ / D- low against the weak pull-ups (up to 128 uA) of FPGA pins that are not\n"
           "configured yet or not used by the design: no phantom device on the host.\n"
           "USB is done in FPGA logic with single-ended LVCMOS33 receivers (no2usb core of the no2bootloader DFU image,\n"
           "or any soft USB core in a user design), clocked from the 48 MHz oscillator (USB needs 48 MHz +-0.25 %).\n"
           "VBUS only feeds the 3.3 V LDO U6 (Power input block). Not USB-IF certified.",
           414.02, 96.52, size=1.27)


def power_input_block(s):
    s.box(10.16, 10.16, 124.46, 111.76, "Power input: mikroBUS 3V3 or USB VBUS (ideal-diode OR)")
    # mikroBUS 3V3 -> VIN1, USB 3.3 V -> VIN2, VOUT -> +3V3
    u = place(s, "U7", 91.44, 35.56, ref_at=(83.82, 25.4, "left"), val_at=(83.82, 27.94, "left"), manual="*")
    y1 = u["3"][1]
    s.wire(u["3"][0], y1, 22.86, y1)
    s.label("+3V3_MB", 22.86, y1, LEFT)
    s.text("mikroBUS 3V3\n(J1 pin 7)", 13.97, y1 + 1.27, size=1.1)
    flag(s, 33.02, y1)
    decap(s, "C1", 45.72, y1)
    s.path(u["4"], (76.2, u["4"][1]), (76.2, u["4"][1] + 5.08))               # ~ON tied low: always enabled
    gnd(s, 76.2, u["4"][1] + 5.08)
    s.path(u["1"], (u["1"][0], u["1"][1] + 2.54), (u["5"][0], u["5"][1] + 2.54), u["5"])
    gnd(s, u["1"][0], u["1"][1] + 2.54)
    s.path(u["7"], (104.14, u["7"][1]), (104.14, u["2"][1]))
    s.wire(u["2"][0], u["2"][1], 116.84, u["2"][1])
    s.power("+3V3", 116.84, u["2"][1], UP)
    decap(s, "C22", 110.49, u["2"][1])
    # USB VBUS -> 3.3 V LDO -> VIN2
    ly = 71.12
    v = place(s, "U6", 45.72, ly + 2.54, ref_at=(40.64, ly - 6.35, "left"), val_at=(40.64, ly - 3.81, "left"),
              manual={"1", "3", "5"})
    assert v["1"] == (38.1, ly), v
    s.power("VBUS", 15.24, ly, UP)
    s.wire(15.24, ly, 38.1, ly)
    flag(s, 24.13, ly)
    decap(s, "C19", 30.48, ly)
    s.text("USB VBUS\n(J5)", 13.97, ly + 1.27, size=1.1)
    s.path(v["3"], (35.56, v["3"][1]), (35.56, ly))         # CE tied to VIN
    s.path(v["5"], (63.5, ly), (63.5, u["6"][1]), u["6"])
    s.label("+3V3_USB", 63.5, 55.88, RIGHT)
    decap(s, "C20", 58.42, ly)
    decap(s, "C21", 68.58, u["6"][1])
    s.text("U7 LM66200 dual ideal diode: +3V3 follows the higher of VIN1 (mikroBUS 3V3) and VIN2\n"
           "(USB 3.3 V). Reverse current is blocked on both inputs: USB never feeds the host's\n"
           "3V3 rail and the host never feeds VBUS. ~ON tied low (always on), ST unused.\n"
           "U6: VBUS (4.4 .. 5.25 V) -> 3.3 V, 500 mA. VBUS capacitance 4.7 uF (USB 2.0: 1 .. 10 uF).\n"
           "C1 / C21 / C22 sit at the U7 pins (TI: 1 uF at each input, 0.1 uF or more at the output);\n"
           "+3V3 bulk: C2 (4.7 uF) at U2 / U3. Do not power the board from USB while it sits in an\n"
           "unpowered host socket: the FPGA outputs would back-feed the host through its I/O pins.",
           13.97, 93.98, size=1.1)


def build():
    s = Schematic()
    # Column 1: the power chain from the inputs down to the configuration and reset circuits;
    # column 2: FPGA, clock, mikroBUS; column 3: flash, user I/O; column 4: USB.  Each block function keeps
    # its own coordinates; s.at() places it on the sheet.
    power_input_block(s)
    s.at(0, 106.68)
    power_block(s)
    config_block(s)
    user_block(s)
    s.at(0, 0)
    fpga_block(s)
    s.at(-149.86, 154.94)
    clock_block(s)
    s.at(0, 50.8)
    mikrobus_block(s)
    s.at(0, -48.26)
    flash_block(s)
    io_block(s)
    s.at(0, 0)
    usb_block(s)
    s.text("Power tree\n"
           "  USB VBUS (5 V) -> U6 LDO -> +3V3_USB;   mikroBUS 3V3 (J1 pin 7) -> +3V3_MB\n"
           "  +3V3_USB or +3V3_MB (the higher one) -> U7 ideal-diode OR -> +3V3\n"
           "  +3V3 -> U2 LDO -> +1V2 (FPGA VCC, VCCPLL through R1 / C13 / C14)\n"
           "  +3V3 -> U3 load switch (on when +1V2 is up) -> +3V3F: FPGA I/O banks and VPP_2V5, flash,\n"
           "          oscillator, pull-ups, LEDs, J4 pin 1\n"
           "\n"
           "Notes\n"
           "1. Pin map and LCSC part numbers: tools/design.py (single source). FPGA constraints:\n"
           "   hw/mikroBUS_ice40up5k.pcf (tools/gen_pcf.py). This sheet is generated by tools/gen_sch.py.\n"
           "2. Open-source flow: yosys (synth_ice40) + nextpnr-ice40 --up5k --package sg48 + icepack; then over\n"
           "   USB: hold RESET, press RELOAD, release RESET, dfu-util -a 0 -D design.bin -R.\n"
           "   Bootloader install / recovery: pogo pads TP1-TP6 with flashrom -p ch347_spi or iceprog.\n"
           "3. SPI pins 14-17 are user I/O after configuration, wired to the flash only. USB pins %d / %d / %d\n"
           "   are free for a user USB core. RGB0-2 (pins 39-41) drive the user RGB LED D5 through SB_RGBA_DRV\n"
           "   (half-current mode, 2-4 mA).\n"
           % (design.USB_DP_PIN, design.USB_DN_PIN, design.USB_PU_PIN) +
           "4. J1-J4 are plated holes only (headers not assembled), TP1-TP6 bare pads: excluded from BOM / CPL.\n"
           "5. Resistors and capacitors are 0402; exact parts (tolerance, voltage, dielectric): BOM in tools/design.py.\n"
           "\n"
           "Revisions\n"
           "  1.0  2026-11-29  SPI programming header, 24.576 MHz clock, quad SPI flash\n"
           "  2.0  2026-12-10  USB Type-C port and DFU bootloader, 48 MHz clock, power input OR, pogo pads\n"
           "  2.0  2026-12-11  schematic redrawn; R27 / R28 USB pull-downs, C21 / C22 at U7 (board re-routed)" % (),
           414.02, 139.7, size=1.5)

    tb = [S("title_block"), [S("title"), design.BOARD["title"]], [S("date"), design.BOARD["date"]],
          [S("rev"), design.BOARD["rev"]],
          [S("comment"), 1, "4-layer 1.6 mm, ENIG. LCSC field = JLCPCB part number."],
          [S("comment"), 2, "J1-J4 plated holes and TP1-TP6 pads: not assembled."]]
    return s, tb


def main():
    s, tb = build()
    missing = set(PARTS) - s.refs
    assert not missing, missing
    out = os.path.join(ROOT, PROJECT + ".kicad_sch")
    with open(out, "w") as f:
        f.write(s.render(tb))
    print("written", out, "(%d parts)" % len(s.refs))


if __name__ == "__main__":
    main()
