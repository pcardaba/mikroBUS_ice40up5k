"""Build mikroBUS_ice40up5k.kicad_pcb (4 layers, placement + planes, not routed: see route_pcb.py) with the KiCad pcbnew API.

Run after gen_sch.py:  python3 tools/gen_pcb.py [--force]
Footprints, values, LCSC fields and schematic links come from the schematic netlist (kicad-cli),
placement from PLACE below, silkscreen pin names from design.connector_rows().
Coordinates: board frame in mm, origin = top-left corner of the board, y down.
"""
import os
import subprocess
import sys
import tempfile

import pcbnew
from sexpr import parse, find, findall
import design
import gen_pro

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
PROJECT = "mikroBUS_ice40up5k"
KICAD_FP = "/usr/share/kicad/footprints"
OX, OY = 100.0, 100.0          # board origin on the drawing sheet

# --- outline: add-on board size L (mikroBUS standard specifications v2.00, 2015, p.12) ---------
W, H = 25.4, 57.15
R_TOP = 2.54                   # rounded top corners
NOTCH = 2.54                   # 45 deg insertion notch, bottom-right corner (mandatory)

# --- pin grid -------------------------------------------------------------------------------------
X_L, X_R = 1.27, W - 1.27      # mikroBUS rows 22.86 mm apart
Y_MB1 = H - 3.81 - 7 * 2.54    # mikroBUS pin 1 (AN / PWM) = 35.56; GND pin 3.81 mm above the bottom edge
Y_IO1 = Y_MB1 - 3.81 - 9 * 2.54  # user I/O pin 1 = 8.89: 1.5 pitch gap -> separate group, off the mikroBUS grid
USB_X, USB_Y = 17.0, 3.35      # J5 USB receptacle, rot 180: mating face 0.3 mm past the top edge, pads row at y 7.39
# bottom pogo pads TP1-TP6: 2 rows x 3 columns at 2.54 mm pitch above J3, offset from the J3 grid by +2.0 mm in x
# (2 mm left seen from the bottom) and -1.0 mm in y (user request 2026-12-10).  A jig located by the J3 holes needs
# the same offsets (not a multiple of 2.54 mm).
TP_X = (X_L + 2.0, X_L + 2.0 + 2.54, X_L + 2.0 + 5.08)   # 3.27, 5.81, 8.35
TP_Y = (Y_IO1 - 2 * 2.54 - 1.0, Y_IO1 - 2.54 - 1.0)       # 2.81, 5.35
TP_D = 1.5                                    # pad diameter (names above the top row / below the bottom row)

FPGA_X, FPGA_Y = 12.7, 20.5
LED_Y = 51.0
# +1V2 island on In2 (In2 is +3V3F elsewhere): under the FPGA body, out to the VCC pin vias (pin 30 left at 8.3,
# pin 5 right at 17.1) and down as a strip (x 9.6 .. 12.45) over the LDO (U2) to its bulk capacitor C4.  No
# bottom-layer signal runs over or near its outline (checked by route_pcb.py); only the VCCPLL feed crosses it.
ISLAND = [(9.2, 17.0), (16.2, 17.0), (16.2, 20.8), (17.9, 20.8), (17.9, 21.8), (16.2, 21.8), (16.2, 24.0),
          (12.45, 24.0), (12.45, 34.0), (9.6, 34.0), (9.6, 24.6), (9.2, 24.6),
          (9.2, 20.95), (7.75, 20.95), (7.75, 19.95), (9.2, 19.95)]

# ref -> (x, y, rotation deg).  Rotation 90 puts pad 1 of a two-pad part at the bottom, 270 at the top,
# 0 at the left, 180 at the right.
PLACE = {
    # connectors (plated holes only)
    "J1": (X_L, Y_MB1, 0), "J2": (X_R, Y_MB1, 0),
    "J3": (X_L, Y_IO1, 0), "J4": (X_R, Y_IO1, 0),
    # FPGA rotated 180 deg: pins 1-12 right (bottom to top), 13-24 top (right to left), 25-36 left (top to
    # bottom), 37-48 bottom (left to right).  CDONE / CRESET_B (7, 8) and SPI (14-17) face the flash, the USB pins
    # 12 (D-), 13 (D+) sit at the top-right corner under the USB receptacle, 18 (D+ pull-up) next to the SPI pins.
    "U1": (FPGA_X, FPGA_Y, 180),
    # ---- top band (rev 2.0): USB receptacle top right, RELOAD + LDO + flash series resistors top left -------------
    # USB Type-C receptacle, mating face at the top edge (shell front 0.3 mm past it).  D+ / D- pads at x 16.25..17.75
    "J5": (USB_X, USB_Y, 180),
    # D+ / D- TVS diodes (0402-size) in the corridor between the receptacle and the series resistors
    "D6": (17.75, 12.4, 0), "D7": (19.45, 12.4, 0),
    # source series resistors between the ESD lanes and the FPGA corner pins 13 / 12, D+ pull-up beside them
    "R22": (17.6, 15.0, 90), "R23": (18.65, 15.0, 90), "R24": (16.52, 13.0, 90),
    # pull-downs (2026-12-11): R27 (USB_PU) in line below R24 (R24 moved 0.9 mm up for it), its USB_PU pad on
    # top; R28 (D-) on the D- lane between the TVS diodes and the series resistors, its GND pad towards D6
    "R27": (16.52, 14.87, 270), "R28": (18.6, 13.12, 180),
    # Type-C CC pull-downs: CC1 in the top-right corner, CC2 (left of the D+/D- contacts) in the top-left band
    "R25": (23.0, 4.8, 90), "R26": (10.58, 6.4, 180),
    # configuration flash above the FPGA, 0.75 mm further left than rev 1.0 (room for the USB parts on its right).
    # Pads: 1 CS (9.775, 9.545), 2 DO (10.815), 3 WP# (12.085), 4 GND (13.355) left; 5 DI (14.725, 13.355),
    # 6 SCK (12.085), 7 HOLD# (10.815), 8 VCC (9.545) right.  FPGA pins 14-17 come up under the body as in rev 1.0.
    "U4": (12.25, 11.45, 0),
    # HOLD# pull-up bridging flash pads 8 (VCC) and 7 (HOLD#); flash VCC capacitor at GND pad 4 (left column): the
    # space right of the flash takes the D+ / D- breakout of the receptacle
    "R7": (16.45, 10.2, 270), "C16": (7.5, 13.355, 0),
    "R6": (7.5, 12.085, 0),                                 # WP# pull-up (pad 3)
    # RELOAD switch top left (mirror of its rev 1.0 position) with its label beside it, USB 3.3 V LDO (rot 90: VIN
    # bottom-left, VOUT top-left) and its capacitors.  Below them the CRESET_B network in one column (C17, R9, R8:
    # their CRESET_B pads in line at x 6.93, plane vias on the left) and the SS / SCK pull-ups R4 / R5 (plane vias
    # below them, SCK arrives along the top of the flash).
    "SW2": (2.8, 4.0, 90),
    "U6": (9.7, 2.55, 90), "C20": (6.9, 1.6, 90), "C19": (6.9, 3.6, 90),
    "C17": (6.42, 5.25, 180), "R9": (6.42, 6.4, 180), "R8": (6.42, 7.55, 0),
    "R4": (8.5, 7.55, 0), "R5": (10.58, 7.55, 180),
    # pogo pads on the bottom side
    "TP1": (TP_X[0], TP_Y[0], 0), "TP3": (TP_X[1], TP_Y[0], 0), "TP5": (TP_X[2], TP_Y[0], 0),
    "TP2": (TP_X[0], TP_Y[1], 0), "TP4": (TP_X[1], TP_Y[1], 0), "TP6": (TP_X[2], TP_Y[1], 0),
    # FPGA decoupling, each 100 nF capacitor behind the via of its supply pin (route_pcb.py routes pin -> via ->
    # capacitor).  Placement v5: every capacitor pad is at least 1.0 mm from the QFN pads (JLCPCB recommended
    # chip-to-QFN spacing, help article "Minimum spacing for SMD components").
    # top-left corner: C11 at VPP_2V5 pin 24 (left of the corner), C10 above the plane via of SPI_VCCIO1 pin 22
    "C10": (10.4, 14.9, 180), "C11": (7.8, 16.3, 180),
    # left side, one column 1.04 mm from the pad tips: C14 (VCCPLL pin 29), C8 (VCC pin 30), C9 (VCCIO_0 pin 33);
    # the escapes of pins 25-28 bend up above C14, 31 / 32 pass between C8 and C9, 34 below C9
    "C14": (7.05, 19.3, 180), "C8": (7.05, 20.46, 180), "C9": (7.05, 21.82, 180),
    # right side: C7 behind the +1V2 via of VCC pin 5, C12 outside the corner behind the via of VCCIO_2 pin 1
    "C7": (18.35, 21.25, 0), "C12": (17.9, 24.0, 270),
    # VCCPLL filter (100 R + 4.7 uF) at the LDO output; VCCPLL reaches C14 / pin 29 on the bottom layer
    "R1": (9.9, 27.25, 0), "C13": (11.9, 27.25, 0),
    # under the FPGA (below the escape band of pins 37-48): LDO + load switch, row B (their capacitors)
    "U2": (10.8, 30.0, 90), "U3": (14.35, 30.0, 90),
    "C3": (8.9, 28.86, 270), "C2": (12.575, 31.4, 270), "C5": (15.6, 27.45, 180),
    "C4": (10.8, 32.75, 0), "C6": (14.35, 32.75, 0),
    # ideal-diode OR (rev 2.0) at the mikroBUS 3V3 pin J1.7 (where the rev 1.0 bulk capacitor was), its VIN1
    # capacitor C1 above it; the USB 3.3 V arrives along the board edge (bottom layer), +3V3 leaves up the rev 1.0
    # +3V3 channel (x 9.6) to U2 / U3
    "U7": (5.45, 51.65, 270), "C1": (4.15, 49.55, 0),
    # U7 capacitors at its pins (2026-12-11): C22 above VOUT (pin 2) on the +3V3 run, C21 below VIN2 (pin 6)
    # next to the via of the USB 3.3 V
    "C22": (5.85, 49.52, 90), "C21": (6.1, 53.95, 270),
    # between the mikroBUS rows: oscillator (its clock reaches pin 35 on the bottom layer), RESET, DONE driver
    "X1": (12.6, 37.0, 0), "R3": (15.4, 36.2, 90), "C15": (10.35, 37.0, 90),   # C15 at X1 VDD (pins 1 / 4)
    # user RGB LED beside the mikroBUS AN pin (no I/O there)
    "D5": (6.6, 36.0, 0),
    # reset network and CDONE pull-up in one column: USER_RST_N runs down its right side, the vias on its left side
    "SW1": (12.7, 42.5, 90), "R13": (15.0, 40.6, 90), "C18": (15.0, 42.7, 90), "R14": (15.0, 44.8, 270),
    "Q1": (12.0, 47.4, 0), "R10": (15.0, 46.9, 90),   # DONE LED driver and the CDONE pull-up
    # I2C pull-ups next to J2, between the label rows
    "R16": (20.9, 44.45, 0), "R17": (20.9, 46.99, 0),
    # LEDs (PWR RLD DONE RST) with their resistors on the right
    "D1": (7.75, LED_Y, 90), "R2": (9.3, LED_Y, 270),       # D1 0.15 mm right of rev 1.0 (clear of U7)
    "D3": (11.0, LED_Y, 90), "R12": (12.7, LED_Y, 90),
    "D2": (14.4, LED_Y, 270), "R11": (16.1, LED_Y, 90),
    "D4": (17.8, LED_Y, 90), "R15": (19.5, LED_Y, 90),
}

LABEL_H, LABEL_W, LABEL_T = 0.8, 0.6, 0.15     # silkscreen pin names (JLCPCB: line >= 0.15 mm); 0.6 mm wide
                                               # characters leave room for the FPGA decoupling beside U1
PAD_R = 0.85


# ---------------------------------------------------------------------------------------------------
def mm(v):
    return pcbnew.FromMM(v)


def pt(x, y):
    return pcbnew.VECTOR2I(mm(OX + x), mm(OY + y))


def read_netlist():
    with tempfile.TemporaryDirectory() as td:
        out = os.path.join(td, "n.net")
        subprocess.run(["kicad-cli", "sch", "export", "netlist", "-o", out,
                        os.path.join(ROOT, PROJECT + ".kicad_sch")], check=True, capture_output=True)
        t = parse(open(out).read())
    comps = {}
    for c in findall(find(t, "components"), "comp"):
        ref = find(c, "ref")[1]
        props = {find(p, "name")[1]: (find(p, "value")[1] if find(p, "value") else "") for p in findall(c, "property")}
        comps[ref] = dict(value=find(c, "value")[1], footprint=find(c, "footprint")[1],
                          uuid=find(c, "tstamps")[1], props=props)
    pins = {}
    for n in findall(find(t, "nets"), "net"):
        name = find(n, "name")[1]
        for node in findall(n, "node"):
            pins[(find(node, "ref")[1], find(node, "pin")[1])] = name
    return comps, pins


def add_seg(board, a, b, layer, width=0.1):
    s = pcbnew.PCB_SHAPE(board, pcbnew.SHAPE_T_SEGMENT)
    s.SetStart(pt(*a))
    s.SetEnd(pt(*b))
    s.SetLayer(layer)
    s.SetWidth(mm(width))
    board.Add(s)


def add_arc(board, start, mid, end, layer, width=0.05):
    s = pcbnew.PCB_SHAPE(board, pcbnew.SHAPE_T_ARC)
    s.SetArcGeometry(pt(*start), pt(*mid), pt(*end))
    s.SetLayer(layer)
    s.SetWidth(mm(width))
    board.Add(s)


def add_poly(board, pts, layer, fill=True, width=0.0):
    s = pcbnew.PCB_SHAPE(board, pcbnew.SHAPE_T_POLY)
    s.SetPolyPoints([pt(x, y) for x, y in pts])
    s.SetLayer(layer)
    s.SetFilled(fill)
    s.SetWidth(mm(width))
    board.Add(s)


def add_text(board, txt, x, y, layer=None, rot=0, h=LABEL_H, w=LABEL_W, t=LABEL_T, just="center", bold=False):
    layer = pcbnew.F_SilkS if layer is None else layer
    tx = pcbnew.PCB_TEXT(board)
    tx.SetText(txt)
    tx.SetPosition(pt(x, y))
    tx.SetLayer(layer)
    tx.SetTextSize(pcbnew.VECTOR2I(mm(w), mm(h)))
    tx.SetTextThickness(mm(t))
    tx.SetTextAngleDegrees(rot)
    tx.SetHorizJustify({"left": pcbnew.GR_TEXT_H_ALIGN_LEFT, "right": pcbnew.GR_TEXT_H_ALIGN_RIGHT,
                        "center": pcbnew.GR_TEXT_H_ALIGN_CENTER}[just])
    tx.SetVertJustify(pcbnew.GR_TEXT_V_ALIGN_CENTER)
    if layer in (pcbnew.B_SilkS, pcbnew.B_Cu, pcbnew.B_Fab):
        tx.SetMirrored(True)
    board.Add(tx)
    return tx


def design_rules(board):
    """JLCPCB 4-layer standard capabilities with margin (also written to the .kicad_pro by gen_pro.py)."""
    ds = board.GetDesignSettings()
    ds.m_TrackMinWidth = mm(0.127)
    ds.m_MinClearance = mm(0.127)
    ds.m_ViasMinSize = mm(0.5)
    ds.m_ViasMinAnnularWidth = mm(0.13)
    ds.m_MinThroughDrill = mm(0.3)
    ds.m_HoleToHoleMin = mm(0.25)
    ds.m_HoleClearance = mm(0.2)
    ds.m_CopperEdgeClearance = mm(0.3)
    ds.m_MinSilkTextHeight = mm(0.8)
    ds.m_MinSilkTextThickness = mm(0.15)
    ds.SetBoardThickness(mm(1.6))


def outline(board):
    e, r = pcbnew.Edge_Cuts, R_TOP
    c45 = r * (1 - 0.7071067811865476)
    add_seg(board, (r, 0), (W - r, 0), e, 0.05)
    add_arc(board, (W - r, 0), (W - c45, c45), (W, r), e)
    add_seg(board, (W, r), (W, H - NOTCH), e, 0.05)
    add_seg(board, (W, H - NOTCH), (W - NOTCH, H), e, 0.05)
    add_seg(board, (W - NOTCH, H), (0, H), e, 0.05)
    add_seg(board, (0, H), (0, r), e, 0.05)
    add_arc(board, (0, r), (c45, c45), (r, 0), e)


def zone(board, net, layer, pts, priority=0, name=""):
    z = pcbnew.ZONE(board)
    z.SetLayer(layer)
    z.SetNet(board.FindNet(net))
    assert z.GetNetCode() > 0, net
    z.SetAssignedPriority(priority)
    # 0.15 mm antipads / minimum web: two vias 1.05 mm apart still keep a copper web between them on the planes
    # (hole to plane copper 0.3 mm, JLCPCB asks >= 0.2 mm on inner layers)
    z.SetLocalClearance(mm(0.15))
    z.SetMinThickness(mm(0.15))
    z.SetPadConnection(pcbnew.ZONE_CONNECTION_THERMAL)
    z.SetThermalReliefGap(mm(0.25))
    z.SetThermalReliefSpokeWidth(mm(0.3))
    z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)
    if name:
        z.SetZoneName(name)
    o = z.Outline()
    o.NewOutline()
    for x, y in pts:
        o.Append(mm(OX + x), mm(OY + y))
    board.Add(z)
    return z


def board_poly(inset=0.0):
    """Board outline polygon (corners approximated), optionally inset."""
    i = inset
    return [(i + 0.8, i), (W - i - 0.8, i), (W - i, i + 0.8), (W - i, H - NOTCH - i * 0.4),
            (W - NOTCH - i * 0.4, H - i), (i, H - i), (i, i + 0.8)]


# --- silkscreen ----------------------------------------------------------------------------------
def pin_xy(ref, pin):
    """Board position of a connector pin from PLACE (stock 2.54 mm header footprints)."""
    x, y, rot = PLACE[ref]
    return (x, y + 2.54 * (int(pin) - 1))


def silkscreen(board):
    rows = design.connector_rows()
    gap = PAD_R + 0.35
    for ref, side in (("J1", "L"), ("J3", "L"), ("J2", "R"), ("J4", "R")):
        for p, net, label in rows[ref]:
            x, y = pin_xy(ref, p)
            if side == "L":
                add_text(board, label, x + gap, y, just="left")
            else:
                add_text(board, label, x - gap, y, just="right")
    # separation between the user I/O group and the mikroBUS rows, 3.3 V marker
    ysep = Y_MB1 - 1.9
    add_seg(board, (0.4, ysep), (3.4, ysep), pcbnew.F_SilkS, 0.15)
    add_seg(board, (W - 3.4, ysep), (W - 0.4, ysep), pcbnew.F_SilkS, 0.15)
    # buttons and LEDs
    sx, sy, _ = PLACE["SW2"]
    add_text(board, "RELOAD", sx + 2.35, sy - 0.85, rot=90)    # beside the switch (J3 pin 1 is right below it)
    sx, sy, _ = PLACE["SW1"]
    add_text(board, "RST/BOOT", sx - 2.6, sy, rot=90)
    for ref, label in (("D1", "PWR"), ("D3", "RLD"), ("D2", "DONE"), ("D4", "RST")):
        x, y, _ = PLACE[ref]
        add_text(board, label, x, y + 2.6)
    x, y, _ = PLACE["D5"]
    add_text(board, "RGB", x, y - 1.95, w=0.6)                # above D5, between the J1 labels
    # board name and the 3.3 V marker (front, bottom), revision on the back
    add_text(board, design.BOARD["name_silk"], 1.2, H - 1.35, h=1.0, w=0.9, t=0.18, just="left")
    add_text(board, "3.3V I/O ONLY", 23.0, H - 1.35, h=0.8, w=0.7, just="right")
    add_text(board, "iCE40UP5K FPGA  rev " + design.BOARD["rev"], W / 2, H - 1.6, layer=pcbnew.B_SilkS, h=1.0, w=0.9, t=0.18)
    add_text(board, "4 layers  ENIG  3.3V only", W / 2, H - 3.2, layer=pcbnew.B_SilkS)
    # back side: pin names horizontally (mikroBUS standard v2.00, p.12), mikroBUS names only
    for ref, side in (("J1", "L"), ("J2", "R"), ("J3", "L"), ("J4", "R")):
        for p, net, label in rows[ref]:
            x, y = pin_xy(ref, p)
            label = label.split("/")[0]
            if label == design.J4_3V3_LABEL:     # seen from below the pin is left of the text: arrow first
                label = "<" + label.rstrip(">")
            # mirrored on the back: left column labels sit to the right of the pin seen from below
            if side == "L":
                add_text(board, label, x + gap, y, layer=pcbnew.B_SilkS, just="right")
            else:
                add_text(board, label, x - gap, y, layer=pcbnew.B_SilkS, just="left")
    # pogo pads (bottom): name above each top-row pad, below each bottom-row pad (between it and J3 pin 1)
    for k in range(1, 7):
        x, y, _ = PLACE["TP%d" % k]
        off = TP_D / 2 + 0.6
        add_text(board, rows["TP%d" % k][0][2], x, y - off if k % 2 else y + off, layer=pcbnew.B_SilkS)


def strip_clipped_silk(board):
    """Remove footprint silkscreen strokes that run over another part's pad (the fab clips them anyway)."""
    pads = [(f, p) for f in board.GetFootprints() for p in f.Pads() if p.IsOnLayer(pcbnew.F_Mask)]
    gone = 0
    for fp in board.GetFootprints():
        for item in list(fp.GraphicalItems()):
            if item.GetLayer() != pcbnew.F_SilkS or item.Type() != pcbnew.PCB_SHAPE_T:
                continue
            sh = item.GetEffectiveShape(pcbnew.F_SilkS)
            for f, p in pads:
                if f is fp:
                    continue
                if p.GetEffectiveShape(pcbnew.F_Mask).Collide(sh, mm(0.05)):
                    fp.Remove(item)
                    gone += 1
                    break
    return gone


def strip_edge_silk(fp, ymin=0.3):
    """Remove footprint silkscreen strokes that reach past the top board edge (USB receptacle front)."""
    for item in list(fp.GraphicalItems()):
        if item.GetLayer() == pcbnew.F_SilkS and item.Type() == pcbnew.PCB_SHAPE_T:
            if item.GetBoundingBox().GetTop() < mm(OY + ymin):
                fp.Remove(item)


def strip_silk(fp):
    """Remove the stock silkscreen outline of pin headers (labels replace it; edge columns would overhang)."""
    for item in list(fp.GraphicalItems()):
        if item.GetLayer() == pcbnew.F_SilkS and item.Type() == pcbnew.PCB_SHAPE_T:
            fp.Remove(item)


# --- build -----------------------------------------------------------------------------------------
def build(out_path):
    comps, pins = read_netlist()
    missing = sorted(set(comps) - set(PLACE))
    extra = sorted(set(PLACE) - set(comps))
    if missing or extra:
        raise SystemExit("placement table mismatch: missing %s, unknown %s" % (missing, extra))

    board = pcbnew.CreateEmptyBoard() if hasattr(pcbnew, "CreateEmptyBoard") else pcbnew.BOARD()
    board.SetCopperLayerCount(4)
    board.SetLayerName(pcbnew.In1_Cu, "In1.Cu_GND")
    board.SetLayerName(pcbnew.In2_Cu, "In2.Cu_PWR")
    board.SetLayerType(pcbnew.In1_Cu, pcbnew.LT_POWER)
    board.SetLayerType(pcbnew.In2_Cu, pcbnew.LT_POWER)
    design_rules(board)
    outline(board)

    nets = {}
    for name in sorted(set(pins.values())):
        ni = pcbnew.NETINFO_ITEM(board, name)
        board.Add(ni)
        nets[name] = ni

    for ref, c in sorted(comps.items()):
        nick, fpname = c["footprint"].split(":")
        lib_dir = os.path.join(ROOT, "lib", nick + ".pretty") if nick == PROJECT else os.path.join(KICAD_FP, nick + ".pretty")
        fp = pcbnew.FootprintLoad(lib_dir, fpname)
        if fp is None:
            raise SystemExit("footprint not found: " + c["footprint"])
        fp.SetFPID(pcbnew.LIB_ID(nick, fpname))
        fp.SetReference(ref)
        fp.SetValue(c["value"])
        for key in ("LCSC", "MPN"):
            if c["props"].get(key):
                fp.SetField(key, c["props"][key])
                fld = fp.GetFieldByName(key)
                fld.SetVisible(False)
                fld.SetLayer(pcbnew.F_Fab)
        fp.SetPath(pcbnew.KIID_PATH("/" + c["uuid"]))
        x, y, rot = PLACE[ref]
        board.Add(fp)
        fp.SetPosition(pt(x, y))
        fp.SetOrientationDegrees(rot)
        r = fp.Reference()
        r.SetLayer(pcbnew.F_Fab)              # no room on the silkscreen: designators on the assembly layer
        r.SetTextSize(pcbnew.VECTOR2I(mm(0.5), mm(0.5)))
        r.SetTextThickness(mm(0.08))
        r.SetPosition(fp.GetPosition())
        fp.Value().SetVisible(False)
        if ref in ("J1", "J2", "J3", "J4"):   # plated holes only: not assembled, not in BOM / CPL
            fp.SetAttributes(fp.GetAttributes() | pcbnew.FP_EXCLUDE_FROM_BOM | pcbnew.FP_EXCLUDE_FROM_POS_FILES)
            fp.SetBoardOnly(False)
            strip_silk(fp)
        if ref == "J5":
            strip_edge_silk(fp)
            for pad in fp.Pads():             # shell pads: solid to the GND pours (no starved thermal reliefs)
                if pad.GetNumber() == "S1":
                    pad.SetLocalZoneConnection(pcbnew.ZONE_CONNECTION_FULL)
        if ref.startswith("TP"):              # bare pogo pads on the bottom side: nothing assembled
            fp.SetAttributes(fp.GetAttributes() | pcbnew.FP_EXCLUDE_FROM_BOM | pcbnew.FP_EXCLUDE_FROM_POS_FILES)
            strip_silk(fp)                    # (stock circle: the pads sit on a 2.54 mm grid with their names)
            for pad in fp.Pads():
                pad.SetSize(pcbnew.VECTOR2I(mm(TP_D), mm(TP_D)))
            fp.Flip(fp.GetPosition(), pcbnew.FLIP_DIRECTION_TOP_BOTTOM if hasattr(pcbnew, "FLIP_DIRECTION_TOP_BOTTOM") else False)
            fp.Reference().SetLayer(pcbnew.B_Fab)
        for pad in fp.Pads():
            name = pins.get((ref, pad.GetNumber()))
            if name and name in nets:
                pad.SetNet(nets[name])

    # exposed pad: GND vias (0.3 mm drill) to the inner GND plane
    for dx, dy in [(a, b) for a in (-1.6, 0, 1.6) for b in (-1.6, 0, 1.6)]:
        v = pcbnew.PCB_VIA(board)
        v.SetPosition(pt(FPGA_X + dx, FPGA_Y + dy))
        v.SetWidth(mm(0.6))
        v.SetDrill(mm(0.3))
        v.SetNet(nets["GND"])
        board.Add(v)

    # planes: In1 = solid GND, In2 = +3V3F (switched FPGA rail) with a +1V2 island; +3V3 (mikroBUS) is routed
    full = board_poly(0.0)
    zone(board, "GND", pcbnew.In1_Cu, full, 0, "GND plane")
    zone(board, "+3V3F", pcbnew.In2_Cu, full, 0, "3V3F plane")
    zone(board, "+1V2", pcbnew.In2_Cu, ISLAND, 1, "1V2 island")

    silkscreen(board)
    strip_clipped_silk(board)

    tb = board.GetTitleBlock()
    tb.SetTitle(design.BOARD["title"])
    tb.SetRevision(design.BOARD["rev"])
    tb.SetDate(design.BOARD["date"])
    tb.SetComment(0, "Rev 2.0 placement v1 (USB) - not routed yet")
    pcbnew.SaveBoard(out_path, board)
    fill_zones(out_path)
    gen_pro.main()          # pcbnew.SaveBoard rewrites the .kicad_pro with default rules: restore ours last


def fill_zones(path):
    """Reload (so the board has its project and connectivity), fill the zones, save."""
    b = pcbnew.LoadBoard(path)
    b.BuildConnectivity()
    pcbnew.ZONE_FILLER(b).Fill(b.Zones())
    pcbnew.SaveBoard(path, b)


if __name__ == "__main__":
    out = os.path.join(ROOT, PROJECT + ".kicad_pcb")
    if os.path.exists(out) and "--force" not in sys.argv:
        b = pcbnew.LoadBoard(out)
        if len(b.GetTracks()) > 5:
            raise SystemExit("%s already has tracks: refusing to overwrite (use --force)" % out)
    build(out)
    print("written", out)
