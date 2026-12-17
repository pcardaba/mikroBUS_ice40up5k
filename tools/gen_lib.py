"""Generate the project libraries.

lib/mikroBUS_ice40up5k.kicad_sym:
  ICE40UP5K-SG48       Lattice iCE40UP5K, QFN-48 7x7 mm (pin names from design.FPGA_PINS, Lattice FPGA-DS-02008)
  TPS7A2012PDBVR       TI 300 mA low-noise LDO, fixed 1.2 V, SOT-23-5 (1 IN, 2 GND, 3 EN, 4 NC, 5 OUT)
  TPS22918DBVR         TI 2 A load switch, SOT-23-6 (1 VIN, 2 GND, 3 ON, 4 CT, 5 QOD, 6 VOUT)
  LM66200DRL           TI dual ideal diode (2-input OR), SOT-583-8 (1/5 GND, 2/7 VOUT, 3 VIN1, 4 ~ON, 6 VIN2, 8 ST)
  W25Q32JVSNIQ         Winbond 32 Mbit SPI NOR flash, SOIC-8 150 mil (1 /CS, 2 DO, 3 /WP, 4 GND, 5 DI, 6 CLK, 7 /HOLD, 8 VCC)
  LED_RGB_CA_NH-Z1415  Nationstar NH-Z1415RGBA-SG RGB LED 1.6x1.5 mm, common anode (1 A, 2 R, 3 G, 4 B)
  +3V3F                power symbol of the switched 3.3 V FPGA rail
lib/mikroBUS_ice40up5k.pretty/LED_RGB_Nationstar_NH-Z1415_1.6x1.5mm.kicad_mod (pads from the Nationstar data sheet,
docs_private/Nationstar_NH-Z1415RGBA-SG.pdf (not versioned: download it from the manufacturer) page 5)

All other symbols and footprints come from the KiCad 9 standard libraries.
"""
import os
from sexpr import Sym, dump, parse, findall
import design

S = Sym
FONT = [S("font"), [S("size"), 1.27, 1.27]]
LIB = design.LIB
ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))


def prop(name, value, x=0.0, y=0.0, hide=False, justify=None):
    eff = [S("effects"), FONT]
    if justify:
        eff.append([S("justify")] + [S(j) for j in justify.split()])
    if hide:
        eff.append([S("hide"), S("yes")])
    return [S("property"), name, value, [S("at"), x, y, 0], eff]


def pin(num, name, etype, x, y, ang, length=2.54, hidden=False):
    p = [S("pin"), S(etype), S("line"), [S("at"), x, y, ang], [S("length"), length]]
    if hidden:
        p.append(S("hide"))
    p += [[S("name"), name, [S("effects"), FONT]], [S("number"), str(num), [S("effects"), FONT]]]
    return p


def rect(x1, y1, x2, y2):
    return [S("rectangle"), [S("start"), x1, y1], [S("end"), x2, y2],
            [S("stroke"), [S("width"), 0.254], [S("type"), S("default")]], [S("fill"), [S("type"), S("background")]]]


def poly(pts, fill="none", width=0.254):
    return [S("polyline"), [S("pts")] + [[S("xy"), x, y] for x, y in pts],
            [S("stroke"), [S("width"), width], [S("type"), S("default")]], [S("fill"), [S("type"), S(fill)]]]


def text(s, x, y):
    return [S("text"), s, [S("at"), x, y, 0], [S("effects"), FONT, [S("justify"), S("left")]]]


def symbol(name, props, graphics, pins, pin_names=True):
    s = [S("symbol"), name, [S("pin_names"), [S("offset"), 1.016]] if pin_names else
         [S("pin_names"), [S("offset"), 0], [S("hide"), S("yes")]],
         [S("exclude_from_sim"), S("no")], [S("in_bom"), S("yes")], [S("on_board"), S("yes")]]
    s += props
    s.append([S("symbol"), name + "_0_1"] + graphics)
    s.append([S("symbol"), name + "_1_1"] + pins)
    s.append([S("embedded_fonts"), S("no")])
    return s


def std_props(ref, value, fp, ds, desc, kw, filt, x0, ytop, ybot):
    return [
        prop("Reference", ref, x0, ytop + 1.27, justify="left bottom"),
        prop("Value", value, x0, ybot - 1.27, justify="left top"),
        prop("Footprint", fp, 0, 0, hide=True),
        prop("Datasheet", ds, 0, 0, hide=True),
        prop("Description", desc, 0, 0, hide=True),
        prop("ki_keywords", kw, 0, 0, hide=True),
        prop("ki_fp_filters", filt, 0, 0, hide=True),
    ]


# ---------------------------------------------------------------------------
# FPGA symbol layout: left = supplies, configuration, SPI flash port; right = user I/O by bank.
FPGA_LEFT = [  # (slot, pin) ; slot 0 = top
    (0, 5), (1, 30), (2, 29), (4, 22), (5, 24), (6, 33), (7, 1),
    (9, 8), (10, 7),
    (12, 15), (13, 16), (14, 14), (15, 17),
    (37, 49),
]
BANK0 = [23, 25, 26, 27, 28, 31, 32, 34, 35, 36, 37, 38, 42, 43, 39, 40, 41]
BANK1 = [6, 9, 10, 11, 12, 13, 18, 19, 20, 21]
BANK2 = [2, 3, 4, 44, 45, 46, 47, 48]
W = 25.4          # half body width
TOP = 45.72       # y of slot 0


def _etype(p):
    n = design.FPGA_PINS[p]
    if p in design.POWER_PINS:
        return "power_in"
    if n == "CRESET_B":
        return "input"
    if n.startswith("RGB") or n == "CDONE":
        return "open_collector" if n.startswith("RGB") else "bidirectional"
    return "bidirectional"


def _pname(p):
    n = design.FPGA_PINS[p]
    return "~{CRESET_B}" if n == "CRESET_B" else n


def fpga_symbol():
    pins = []
    for slot, p in FPGA_LEFT:
        pins.append(pin(p, _pname(p), _etype(p), -(W + 2.54), TOP - 2.54 * slot, 0))
    slot = 0
    g = []
    for bank, plist, sup in ((0, BANK0, "VCCIO_0"), (1, BANK1, "SPI_VCCIO1"), (2, BANK2, "VCCIO_2")):
        g.append(text("Bank %d (%s)" % (bank, sup), -5.08, TOP - 2.54 * slot + 1.27))
        for p in plist:
            pins.append(pin(p, _pname(p), _etype(p), W + 2.54, TOP - 2.54 * slot, 180))
            slot += 1
        slot += 1
    g.append(text("Bank 1 SPI (config)", -22.86, TOP - 2.54 * 11))
    top, bot = TOP + 2.54, TOP - 2.54 * 38
    assert len(FPGA_LEFT) + len(BANK0) + len(BANK1) + len(BANK2) == 49
    assert {p for _, p in FPGA_LEFT} | set(BANK0) | set(BANK1) | set(BANK2) == set(design.FPGA_PINS)
    g = [rect(-W, top, W, bot)] + g
    props = std_props("U", "ICE40UP5K-SG48I", design.CAT["FPGA"]["fp"],
                      "https://www.latticesemi.com/view_document?document_id=51968",
                      "Lattice iCE40 UltraPlus FPGA, 5280 LUT4, 1 Mbit SPRAM, 120 kbit EBR, 8 DSP, 1.2 V core, QFN-48 7x7 mm 0.5 mm pitch",
                      "FPGA Lattice iCE40 UltraPlus", "QFN*48*7x7mm*P0.5mm*", -W, top, bot)
    return symbol("ICE40UP5K-SG48", props, g, pins)


def ldo_symbol():
    g = [rect(-7.62, 5.08, 7.62, -5.08)]
    pins = [
        pin(1, "IN", "power_in", -10.16, 2.54, 0),
        pin(3, "EN", "input", -10.16, -2.54, 0),
        pin(2, "GND", "power_in", 0, -7.62, 90),
        pin(5, "OUT", "power_out", 10.16, 2.54, 180),
        pin(4, "NC", "no_connect", 10.16, -2.54, 180),
    ]
    props = std_props("U", "TPS7A2012PDBVR", design.CAT["LDO"]["fp"], "https://www.ti.com/lit/ds/symlink/tps7a20.pdf",
                      "300 mA low-noise LDO, fixed 1.2 V, internal soft-start, enable, SOT-23-5", "LDO regulator 1.2V",
                      "SOT?23*", -7.62, 5.08, -5.08)
    return symbol("TPS7A2012PDBVR", props, g, pins)


def lsw_symbol():
    g = [rect(-7.62, 5.08, 7.62, -5.08)]
    pins = [
        pin(1, "VIN", "power_in", -10.16, 2.54, 0),
        pin(3, "ON", "input", -10.16, -2.54, 0),
        pin(2, "GND", "power_in", 0, -7.62, 90),
        pin(6, "VOUT", "power_out", 10.16, 2.54, 180),
        pin(5, "QOD", "passive", 10.16, 0, 180),
        pin(4, "CT", "passive", 10.16, -2.54, 180),
    ]
    props = std_props("U", "TPS22918DBVR", design.CAT["LSW"]["fp"], "https://www.ti.com/lit/ds/symlink/tps22918.pdf",
                      "5.5 V 2 A 52 mOhm load switch, adjustable rise time and quick output discharge, SOT-23-6",
                      "load switch power", "SOT?23*", -7.62, 5.08, -5.08)
    return symbol("TPS22918DBVR", props, g, pins)


def mux_symbol():
    g = [rect(-7.62, 5.08, 7.62, -7.62)]
    pins = [
        pin(3, "VIN1", "power_in", -10.16, 2.54, 0),
        pin(6, "VIN2", "power_in", -10.16, 0, 0),
        pin(4, "~{ON}", "input", -10.16, -2.54, 0),
        pin(2, "VOUT", "power_out", 10.16, 2.54, 180),
        pin(7, "VOUT", "passive", 10.16, 0, 180),
        pin(8, "ST", "open_collector", 10.16, -2.54, 180),
        pin(1, "GND", "power_in", -1.27, -10.16, 90),
        pin(5, "GND", "passive", 1.27, -10.16, 90),
    ]
    props = std_props("U", "LM66200DRL", design.CAT["PMUX"]["fp"], "https://www.ti.com/lit/ds/symlink/lm66200.pdf",
                      "Dual ideal diode: the higher of VIN1 / VIN2 feeds VOUT, reverse current blocked, 1.6-5.5 V, "
                      "2.5 A, active-low enable, SOT-583-8", "power mux ideal diode OR", "SOT?583*", -7.62, 5.08, -7.62)
    return symbol("LM66200DRL", props, g, pins)


def flash_symbol():
    g = [rect(-12.7, 7.62, 12.7, -7.62)]     # wide body: the pin names of both sides clear the VCC / GND names
    pins = [
        pin(1, "~{CS}", "input", -15.24, 5.08, 0),
        pin(6, "CLK", "input", -15.24, 2.54, 0),
        pin(5, "DI/IO0", "bidirectional", -15.24, 0, 0),
        pin(2, "DO/IO1", "bidirectional", -15.24, -2.54, 0),
        pin(3, "~{WP}/IO2", "bidirectional", 15.24, 0, 180),
        pin(7, "~{HOLD}/IO3", "bidirectional", 15.24, 5.08, 180),
        pin(8, "VCC", "power_in", 0, 10.16, 270),
        pin(4, "GND", "power_in", 0, -10.16, 90),
    ]
    props = std_props("U", "W25Q32JVSNIQ", design.CAT["FLASH"]["fp"],
                      "https://www.winbond.com/hq/product/code-storage-flash-memory/serial-nor-flash/?__locale=en&partNo=W25Q32JV",
                      "32 Mbit 133 MHz SPI / quad SPI serial NOR flash, 2.7-3.6 V, SOIC-8 150 mil",
                      "flash memory SPI NOR", "SOIC*3.9x4.9mm*P1.27mm*", -10.16, 7.62, -7.62)
    return symbol("W25Q32JVSNIQ", props, g, pins)


def rgb_symbol():
    """Common-anode RGB LED, pin numbers of the Nationstar NH-Z1415RGBA-SG (1 A, 2 R, 3 G, 4 B)."""
    g = [rect(-5.08, 7.62, 5.08, -7.62)]
    for y, c in ((5.08, "R"), (0, "G"), (-5.08, "B")):
        g.append(poly([(1.27, y + 1.016), (1.27, y - 1.016)]))
        g.append(poly([(1.27, y), (-1.27, y + 1.016), (-1.27, y - 1.016), (1.27, y)]))
        g.append(poly([(-1.27, y), (-2.54, y)]))
        g.append(poly([(1.27, y), (2.54, y)]))
        g.append(text(c, -2.2, y + 1.6))
    g.append(poly([(2.54, 5.08), (2.54, -5.08)]))
    pins = [
        pin(1, "A", "passive", 7.62, 0, 180),
        pin(2, "RK", "passive", -7.62, 5.08, 0),
        pin(3, "GK", "passive", -7.62, 0, 0),
        pin(4, "BK", "passive", -7.62, -5.08, 0),
    ]
    props = std_props("D", "RGB", design.CAT["LED_RGB"]["fp"],
                      "https://www.lcsc.com/datasheet/C2874117.pdf",
                      "RGB LED, common anode, Nationstar NH-Z1415RGBA-SG 1.6x1.5 mm (1 A, 2 red K, 3 green K, 4 blue K)",
                      "LED RGB common anode", "LED*RGB*NH-Z1415*", -5.08, 7.62, -7.62)
    s = symbol("LED_RGB_CA_NH-Z1415", props, g, pins, pin_names=False)
    return s


def power_3v3f():
    """+3V3F power symbol: copy of power:+3V3 renamed (KiCad 9 takes a power net name from the Value)."""
    t = parse(open("/usr/share/kicad/symbols/power.kicad_sym").read())
    src = {s[1]: s for s in findall(t, "symbol")}["+3V3"]
    out = [S("symbol"), "+3V3F"]
    for x in src[2:]:
        if isinstance(x, list) and x and x[0] == "property" and x[1] == "Value":
            x = [x[0], "Value", "+3V3F"] + x[3:]
        elif isinstance(x, list) and x and x[0] == "property" and x[1] == "Description":
            x = [x[0], "Description", "Power symbol: switched 3.3 V FPGA rail (+3V3F)"] + x[3:]
        elif isinstance(x, list) and x and x[0] == "symbol":
            x = [x[0], "+3V3F" + x[1][len("+3V3"):]] + x[2:]
        out.append(x)
    return out


def library():
    return [S("kicad_symbol_lib"), [S("version"), 20241209], [S("generator"), "mikroBUS_ice40up5k_gen"],
            [S("generator_version"), "1.0"], fpga_symbol(), ldo_symbol(), lsw_symbol(), mux_symbol(), flash_symbol(),
            rgb_symbol(), power_3v3f()]


# ---------------------------------------------------------------------------
def rgb_footprint():
    """Nationstar NH-Z1415RGBA-SG (1.6 x 1.5 mm).  Data sheet p.5 reference pads: 0.5 x 0.4 mm, 1.8 mm outer span in x
    (0.8 mm gap), 1.2 mm outer span in y.  Top view: 4 (B-) top-left, 1 (+) top-right, 3 (G-) bottom-left,
    2 (R-) bottom-right."""
    name = "LED_RGB_Nationstar_NH-Z1415_1.6x1.5mm"
    px, py, pw, ph = 0.65, 0.4, 0.5, 0.4
    pads = {"1": (px, -py), "2": (px, py), "3": (-px, py), "4": (-px, -py)}

    def line(layer, a, b, w):
        return [S("fp_line"), [S("start"), a[0], a[1]], [S("end"), b[0], b[1]],
                [S("stroke"), [S("width"), w], [S("type"), S("solid")]], [S("layer"), layer]]

    def rect_lines(layer, x0, y0, x1, y1, w):
        return [line(layer, a, b, w) for a, b in (((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)),
                                                   ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0)))]

    fp = [S("footprint"), name, [S("version"), 20241229], [S("generator"), "mikroBUS_ice40up5k_gen"],
          [S("generator_version"), "1.0"], [S("layer"), "F.Cu"],
          [S("descr"), "Nationstar NH-Z1415RGBA-SG RGB LED 1.6x1.5 mm, common anode, pads per data sheet (LCSC C2874117)"],
          [S("tags"), "LED RGB Nationstar NH-Z1415"],
          [S("property"), "Reference", "REF**", [S("at"), 0, -1.6, 0], [S("layer"), "F.SilkS"],
           [S("effects"), [S("font"), [S("size"), 1, 1], [S("thickness"), 0.15]]]],
          [S("property"), "Value", name, [S("at"), 0, 1.6, 0], [S("layer"), "F.Fab"],
           [S("effects"), [S("font"), [S("size"), 1, 1], [S("thickness"), 0.15]]]],
          [S("attr"), S("smd")]]
    fp += rect_lines("F.Fab", -0.8, -0.75, 0.8, 0.75, 0.1)
    fp += rect_lines("F.CrtYd", -1.15, -1.0, 1.15, 1.0, 0.05)
    # silkscreen: short bars above and below the body, anode (pad 1) marker on the right of pad 1
    fp.append(line("F.SilkS", (-0.3, -0.87), (0.3, -0.87), 0.12))
    fp.append(line("F.SilkS", (-0.3, 0.87), (0.3, 0.87), 0.12))
    fp.append([S("fp_poly"), [S("pts"), [S("xy"), 1.45, -0.7], [S("xy"), 1.45, -0.1], [S("xy"), 1.1, -0.4]],
               [S("stroke"), [S("width"), 0.1], [S("type"), S("solid")]], [S("fill"), S("yes")], [S("layer"), "F.SilkS"]])
    for num, (x, y) in pads.items():
        fp.append([S("pad"), num, S("smd"), S("roundrect"), [S("at"), x, y], [S("size"), pw, ph],
                   [S("layers"), "F.Cu", "F.Paste", "F.Mask"], [S("roundrect_rratio"), 0.15]])
    fp.append([S("embedded_fonts"), S("no")])
    return name, fp


if __name__ == "__main__":
    os.makedirs(os.path.join(ROOT, "lib", LIB + ".pretty"), exist_ok=True)
    with open(os.path.join(ROOT, "lib", LIB + ".kicad_sym"), "w") as f:
        f.write(dump(library()) + "\n")
    name, fp = rgb_footprint()
    with open(os.path.join(ROOT, "lib", LIB + ".pretty", name + ".kicad_mod"), "w") as f:
        f.write(dump(fp) + "\n")
    print("written lib/%s.kicad_sym, lib/%s.pretty/%s.kicad_mod" % (LIB, LIB, name))
