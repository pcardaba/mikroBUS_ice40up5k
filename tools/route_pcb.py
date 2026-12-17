"""Route mikroBUS_ice40up5k.kicad_pcb (rev 2.0, 4 layers) on top of the gen_pcb.py placement.

    python3 tools/gen_pcb.py --force        # placed, unrouted board
    python3 tools/route_pcb.py [--check] [--install] [--freeroute [--reuse] [--freeze]]

--check: hand stage only (build/route/hand.kicad_pcb); --install: copy build/route/final.kicad_pcb over the
project board.  By default stage 2 replays tools/route_frozen.json (the Freerouting result of 2026-12-10), so
the whole flow is deterministic.  --freeroute runs Freerouting instead (--reuse: keep its last result,
--freeze: write the result to route_frozen.json).

Stack-up (JLC04161H-7628): F.Cu signals | In1.Cu solid GND (nothing routed on it) | In2.Cu +3V3F plane with a
+1V2 island under the FPGA | B.Cu signals.

Stages
  1. hand routing (ROUTES / VIAS below, every segment and via clearance-checked):
     * FPGA power: each supply pin reaches its own 100 nF capacitor on F.Cu: the via (plane, or the VCCPLL feed
       for pin 29) sits right at the pin and the capacitor right behind it, at least 1.0 mm from the QFN pads
       (JLCPCB recommended chip-to-QFN spacing), with a GND via at the capacitor.
     * FPGA fan-out: flash bus under the flash body, user I/O escapes, CRESET_B / CDONE / clock / reset vias.
  2. the rest: the Freerouting result of 2026-12-10 replayed from route_frozen.json (or a new Freerouting run
     with --freeroute: F.Cu preferred, vias expensive, pre-routed copper protected).
  3. GND pours on F.Cu / B.Cu, stitched to the In1 plane.
The result is checked with kicad-cli DRC (schematic parity included); --install copies it over the project board.
"""
import math
import os
import re
import shutil
import subprocess
import sys
from collections import Counter, defaultdict

import pcbnew

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
PROJECT = "mikroBUS_ice40up5k"
PCB = os.path.join(ROOT, PROJECT + ".kicad_pcb")
WORK = os.path.join(ROOT, "build", "route")
FREEROUTING = os.path.expanduser("~/.local/share/freerouting/freerouting-cli")
FROZEN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "route_frozen.json")
OX, OY = 100.0, 100.0
G = 0.05
CLR = 0.127                    # board minimum clearance (default net class)
CLASS_CLR = {"Power": 0.15, "Clock": 0.2}
EDGE = 0.4
VIA_D, VIA_DRILL = 0.6, 0.3
VIA_PITCH = 1.05               # min centre distance between two vias: 0.9 mm plane antipads + 0.15 mm copper web
W, H, NOTCH = 25.4, 57.15, 2.54
OUTLINE = [(0, 0), (W, 0), (W, H - NOTCH), (W - NOTCH, H), (0, H)]
LAYERS = (pcbnew.F_Cu, pcbnew.B_Cu)
W_SIG = 0.127                  # FPGA fan-out (0.5 mm pitch QFN); 0.15 elsewhere
W_PWR = 0.25

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gen_pcb import ISLAND     # noqa: E402  (+1V2 island on In2)

POWER = {"GND", "+3V3", "+3V3F", "+1V2", "VCCPLL", "+3V3_MB", "+3V3_USB", "VBUS"}
CLOCK = {"CLK_48M", "CLK_OSC", "MB_SCK", "FLASH_SCK"}


def mm(v):
    return pcbnew.FromMM(v)


def to_mm(p):
    return (pcbnew.ToMM(p.x) - OX, pcbnew.ToMM(p.y) - OY)


def pt(x, y):
    return pcbnew.VECTOR2I(mm(OX + x), mm(OY + y))


def short(net):
    return net[1:] if net.startswith("/") else net


def netclass(net):
    n = short(net)
    if n in POWER:
        return "Power"
    if n in CLOCK or n.startswith("Net-(X1"):
        return "Clock"
    return "Default"


def need(a, b, clr=CLR):
    return max(clr, CLASS_CLR.get(netclass(a), 0), CLASS_CLR.get(netclass(b), 0))


def seg_dist(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    L = dx * dx + dy * dy
    t = 0.0 if L == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L))
    return math.hypot(px - ax - t * dx, py - ay - t * dy)


def poly_dist(x, y, poly):
    """Signed distance to a polygon outline: < 0 inside."""
    d = min(seg_dist(x, y, *a, *b) for a, b in zip(poly, poly[1:] + poly[:1]))
    inside = False
    for (ax, ay), (bx, by) in zip(poly, poly[1:] + poly[:1]):
        if (ay > y) != (by > y) and x < ax + (y - ay) * (bx - ax) / (by - ay):
            inside = not inside
    return -d if inside else d


def edge_dist(x, y):
    return -poly_dist(x, y, OUTLINE)


def plane_ok(net, x, y):
    """Can a via of `net` at (x, y) reach its plane (In2: +3V3F outside the island, +1V2 inside)?"""
    n = short(net)
    if n == "+1V2":
        return poly_dist(x, y, ISLAND) < -0.35
    if n == "+3V3F":
        return poly_dist(x, y, ISLAND) > 0.35
    return True


# ---------------------------------------------------------------------------------------------------
class Occ:
    """Copper items on F.Cu / B.Cu as primitive shapes, for exact clearance checks."""

    def __init__(self, board):
        self.items = []            # (layer set, net, kind, geometry, hole radius)
        for fp in board.GetFootprints():
            for p in fp.Pads():
                ls = {L for L, lay in enumerate(LAYERS) if p.IsOnLayer(lay)}
                if not ls:
                    continue
                x, y = to_mm(p.GetPosition())
                sx, sy = pcbnew.ToMM(p.GetSize().x), pcbnew.ToMM(p.GetSize().y)
                if int(round(p.GetOrientationDegrees())) % 180:
                    sx, sy = sy, sx
                hole = pcbnew.ToMM(max(p.GetDrillSize().x, p.GetDrillSize().y)) / 2 \
                    if p.GetAttribute() == pcbnew.PAD_ATTRIB_PTH else 0
                if p.GetShape() == pcbnew.PAD_SHAPE_CIRCLE:
                    self.items.append((ls, p.GetNetname(), "circle", (x, y, sx / 2), hole))
                else:
                    self.items.append((ls, p.GetNetname(), "rect", (x, y, sx / 2, sy / 2), hole))
        for t in board.GetTracks():
            self.add_track(t)

    def add_track(self, t):
        if isinstance(t, pcbnew.PCB_VIA):
            x, y = to_mm(t.GetPosition())
            self.items.append(({0, 1}, t.GetNetname(), "via", (x, y, pcbnew.ToMM(t.GetWidth(pcbnew.F_Cu)) / 2),
                               pcbnew.ToMM(t.GetDrillValue()) / 2))
        elif t.GetLayer() in LAYERS:
            L = 0 if t.GetLayer() == pcbnew.F_Cu else 1
            a, b = to_mm(t.GetStart()), to_mm(t.GetEnd())
            self.items.append(({L}, t.GetNetname(), "seg", (a[0], a[1], b[0], b[1], pcbnew.ToMM(t.GetWidth()) / 2), 0))

    @staticmethod
    def dist(kind, g, x, y):
        if kind in ("circle", "via"):
            return math.hypot(x - g[0], y - g[1]) - g[2]
        if kind == "rect":
            return math.hypot(max(abs(x - g[0]) - g[2], 0.0), max(abs(y - g[1]) - g[3], 0.0))
        return seg_dist(x, y, g[0], g[1], g[2], g[3]) - g[4]

    @staticmethod
    def seg_to_item(kind, g, ax, ay, bx, by):
        n = max(2, int(math.hypot(bx - ax, by - ay) / 0.01))
        return min(Occ.dist(kind, g, ax + (bx - ax) * k / n, ay + (by - ay) * k / n) for k in range(n + 1))

    def via_conflicts(self, net, x, y, clr=CLR, r=VIA_D / 2):
        out = []
        if edge_dist(x, y) < r + EDGE:
            out.append("edge")
        for ls, n, kind, g, hole in self.items:
            # pitch: two vias that both clear the same inner plane would merge their antipads; a GND via next to
            # a plane (+3V3F / +1V2) via never does (each connects to one of the two planes)
            pair = {short(net), short(n)}
            if kind == "via" and math.hypot(x - g[0], y - g[1]) < VIA_PITCH - 1e-6 and \
                    math.hypot(x - g[0], y - g[1]) > 1e-6 and pair not in ({"GND", "+3V3F"}, {"GND", "+1V2"}):
                out.append("via pitch %s %s" % (short(n), (round(g[0], 2), round(g[1], 2))))
                continue
            if n == net:
                if kind == "rect" and ls == {0} and self.dist(kind, g, x, y) < r + 0.05:
                    out.append("touches own SMD pad")
                continue
            d = self.dist(kind, g, x, y) - r
            if d < need(net, n, clr) - 1e-4:
                out.append("%s %s %s gap %.3f" % (short(n), kind, (round(g[0], 2), round(g[1], 2)), d))
            if hole and math.hypot(x - g[0], y - g[1]) < hole + VIA_DRILL / 2 + 0.25:
                out.append("hole %s" % short(n))
        return out

    def seg_conflicts(self, net, L, ax, ay, bx, by, hw, clr=CLR):
        out = []
        for ls, n, kind, g, hole in self.items:
            if L not in ls or n == net:
                continue
            if kind == "seg":
                cx, cy = (g[0] + g[2]) / 2, (g[1] + g[3]) / 2
                rad = math.hypot(g[2] - g[0], g[3] - g[1]) / 2 + g[4]
            else:
                cx, cy = g[0], g[1]
                rad = math.hypot(g[2], g[3]) if kind == "rect" else g[2]
            c = need(net, n, clr)
            if seg_dist(cx, cy, ax, ay, bx, by) > rad + hw + c + 0.05:
                continue
            d = self.seg_to_item(kind, g, ax, ay, bx, by) - hw
            if d < c - 1e-4:
                out.append("%s %s %s gap %.3f" % (short(n), kind, (round(g[0], 2), round(g[1], 2)), d))
        if edge_dist(ax, ay) < hw + 0.3 or edge_dist(bx, by) < hw + 0.3:
            out.append("edge")
        return out


# ---------------------------------------------------------------------------------------------------
class Board:
    def __init__(self, board):
        self.b = board
        self.pads = {}
        for fp in board.GetFootprints():
            for p in fp.Pads():
                if p.GetNumber():
                    self.pads["%s.%s" % (fp.GetReference(), p.GetNumber())] = p
        self.nets = {str(k): v for k, v in board.GetNetsByName().items()}
        self.occ = Occ(board)
        self.errs = []

    def net(self, name):
        for n in (name, "/" + name):
            if n in self.nets:
                return n
        raise KeyError(name)

    def xy(self, pad):
        return to_mm(self.pads[pad].GetPosition())

    def track(self, net, pts, width, L=0, check=True, tag=""):
        for a, b in zip(pts, pts[1:]):
            if check:
                c = self.occ.seg_conflicts(net, L, a[0], a[1], b[0], b[1], width / 2)
                if c:
                    self.errs.append("%s %s %s: %s-%s  %s" % (tag or short(net), "FB"[L], width, a, b, c))
            t = pcbnew.PCB_TRACK(self.b)
            t.SetStart(pt(*a))
            t.SetEnd(pt(*b))
            t.SetWidth(mm(width))
            t.SetLayer(LAYERS[L])
            t.SetNet(self.nets[net])
            self.b.Add(t)
            self.occ.add_track(t)

    def via(self, net, x, y, check=True, plane=False, tag="", d=VIA_D):
        if check:
            c = self.occ.via_conflicts(net, x, y, r=d / 2)
            if plane and not plane_ok(net, x, y):
                c.append("not on its plane")
            if c:
                self.errs.append("%s via %s: %s" % (tag or short(net), (x, y), c))
        v = pcbnew.PCB_VIA(self.b)
        v.SetPosition(pt(x, y))
        v.SetWidth(mm(d))
        v.SetDrill(mm(VIA_DRILL))
        v.SetNet(self.nets[net])
        self.b.Add(v)
        self.occ.add_track(v)

    def pad_via(self, pad, r=1.6, width=W_PWR, prefer=None, away=None):
        """Via next to `pad` (plane rules respected) joined by a straight F.Cu stub."""
        p = self.pads[pad]
        net = p.GetNetname()
        px, py = self.xy(pad)
        best = None
        n = int(r / G)
        for j in range(-n, n + 1):
            for i in range(-n, n + 1):
                x, y = round((px + i * G) / G) * G, round((py + j * G) / G) * G
                d = math.hypot(x - px, y - py)
                if d > r or d < 0.35:
                    continue
                score = d
                if prefer is not None:
                    score -= 0.5 * ((x - px) * prefer[0] + (y - py) * prefer[1])
                if away is not None:
                    score -= 0.8 * (math.hypot(x - away[0], y - away[1]) - math.hypot(px - away[0], py - away[1]))
                if best and score >= best[0]:
                    continue
                if not plane_ok(net, x, y) or self.occ.via_conflicts(net, x, y):
                    continue
                if self.occ.seg_conflicts(net, 0, px, py, x, y, width / 2):
                    continue
                best = (score, x, y)
        if best is None:
            self.errs.append("no via position for " + pad)
            return None
        _, x, y = best
        self.track(net, [(px, py), (x, y)], width)
        self.via(net, x, y)
        return x, y


# ---------------------------------------------------------------------------------------------------
# U1 geometry (placed rotated 180 deg at (12.7, 20.5)): pad centres, pad tips
def U(n):
    return "U1.%d" % n


def tip(n):
    """Outer end of FPGA pad n."""
    if 1 <= n <= 12:
        return (16.55, round(23.25 - 0.5 * (n - 1), 3))
    if 13 <= n <= 24:
        return (round(15.45 - 0.5 * (n - 13), 3), 16.65)
    if 25 <= n <= 36:
        return (8.85, round(17.75 + 0.5 * (n - 25), 3))
    return (round(9.95 + 0.5 * (n - 37), 3), 24.35)


# Hand-routed copper.  ROUTES: (net, width, [(layer, [points or "REF.PAD"]), ...]); consecutive legs on
# different layers are joined by a via at their shared point (none needed at a through-hole pad).
# VIAS: (net, x, y) plane vias placed before the routes (power).
VIAS = [
    # --- FPGA supply pins between signal pins: plane via right at the pin ---------------------------
    ("+3V3F", 10.95, 15.95),       # pin 22 SPI_VCCIO1 (C10 behind it)
    ("+1V2", 8.3, 20.5),           # pin 30 VCC (C8 behind it)
    ("+3V3F", 8.3, 21.85),         # pin 33 VCCIO_0 (C9 behind it)
    ("+1V2", 17.1, 21.25),         # pin 5 VCC (C7 behind it)
    # --- decoupling capacitor GND vias ----------------------------------------------------------------
    ("GND", 9.0, 14.85),           # C10
    ("GND", 7.32, 15.45),          # C11
    ("GND", 5.9, 20.0),            # C14 + C8
    ("GND", 5.75, 21.82),          # C9
    ("GND", 19.75, 21.25),         # C7
    ("GND", 17.0, 24.85),          # C12
    # --- corner pins: plane via between the pin and its capacitor ---------------------------------------
    ("+3V3F", 8.95, 16.35),        # pin 24 VPP_2V5 (C11 behind it)
    ("+3V3F", 17.1, 23.9),         # pin 1 VCCIO_2 (C12 behind it; clear of the pin-1 silkscreen mark)
    # --- VCCPLL: via between pin 29 and C14, start of the bottom-layer feed from the filter (R1 / C13) ----
    ("VCCPLL", 8.3, 19.45),
]

ROUTES = [
    # ================= FPGA power =================
    # top-left corner: pin 24 -> via -> C11 (left of the corner), pin 22 -> via -> C10 above it
    ("+3V3F", W_PWR, [(0, [U(24), tip(24), (9.65, 16.35), (8.95, 16.35), "C11.1"])]),
    ("+3V3F", W_PWR, [(0, [U(22), tip(22), (10.95, 15.95), "C10.1"])]),
    ("GND", W_PWR, [(0, ["C10.2", (9.0, 14.85)])]),
    ("GND", W_PWR, [(0, ["C11.2", (7.32, 15.45)])]),
    # left side: pin 29 -> via -> C14, pin 30 -> via -> C8, pin 33 -> via -> C9
    ("VCCPLL", W_PWR, [(0, [U(29), tip(29), (8.3, 19.45), "C14.1"])]),
    ("+1V2", W_PWR, [(0, [U(30), tip(30), (8.3, 20.5), "C8.1"])]),
    ("+3V3F", W_PWR, [(0, [U(33), tip(33), (8.3, 21.85), "C9.1"])]),
    ("GND", W_PWR, [(0, ["C14.2", (5.9, 20.0)])]),
    ("GND", W_PWR, [(0, ["C8.2", (5.9, 20.0)])]),
    ("GND", W_PWR, [(0, ["C9.2", (5.75, 21.82)])]),
    # right side: pin 5 -> via -> C7, pin 1 -> via -> C12 (outside the corner)
    ("+1V2", W_PWR, [(0, [U(5), tip(5), (17.1, 21.25), "C7.1"])]),
    ("GND", W_PWR, [(0, ["C7.2", (19.75, 21.25)])]),
    ("+3V3F", W_PWR, [(0, [U(1), tip(1), (17.1, 23.9), "C12.1"])]),
    ("GND", W_PWR, [(0, ["C12.2", (17.0, 24.85)])]),
]

# VCCPLL: C14 behind the via at pin 29, the 100 R + 4.7 uF filter at the LDO output; one bottom-layer hop under
# the FPGA (over the +1V2 island, between the exposed-pad via rows) from that via (placed in VIAS) to the filter
ROUTES += [
    ("VCCPLL", 0.2, [(1, [(8.3, 19.45), (8.55, 19.7), (10.3, 19.7), (10.3, 27.3), (10.9, 27.9)]),
                     (0, [(10.9, 27.9), (10.41, 27.4), "R1.2"])]),
    ("VCCPLL", 0.2, [(0, [(10.9, 27.9), (11.42, 27.4), "C13.1"])]),
    ("+1V2", W_PWR, [(0, ["R1.1", (9.6, 27.6), "U2.5"])]),
]
VIAS += [("GND", 12.45, 27.95), ("VBUS", 14.6, 8.7), ("+3V3F", 13.55, 8.65),
         ("GND", 15.6, 15.4),          # R27
         ("GND", 4.65, 48.85),         # C1 and C22 (U7 VIN1 / VOUT capacitors)
         ("GND", 6.95, 54.2)]          # C21 (U7 VIN2 capacitor)
ROUTES += [
    ("GND", W_PWR, [(0, ["C13.2", (12.45, 27.95)])]),
    ("GND", W_PWR, [(0, ["R27.2", (15.6, 15.4)])]),
    ("GND", W_PWR, [(0, ["R28.2", "D6.2"])]),
]

S = W_SIG
SIGNALS = [
    # ================= flash (single-bit SPI) under the flash body, all on F.Cu =================
    # The flash sits 0.75 mm further left than in rev 1.0: MISO / SS / SCK leave their pins straight up, step
    # 1.25 mm left together on parallel 45 deg segments below the flash, then run up inside the body
    # (x 12.2 / 12.7 / 13.2) to their pads; MOSI goes straight up into pad 5.
    ("FLASH_MOSI", [(0, [U(14), tip(14), (14.95, 13.355)])]),
    ("FLASH_SCK", [(0, [U(15), tip(15), (14.45, 14.75), (13.2, 13.5), (13.2, 12.385), (13.5, 12.085), "U4.6"])]),
    ("FLASH_SS", [(0, [U(16), tip(16), (13.95, 14.75), (12.7, 13.5), (12.7, 9.845), (12.4, 9.545), "U4.1"])]),
    ("FLASH_MISO", [(0, [U(17), tip(17), (13.45, 14.75), (12.2, 13.5), (12.2, 11.115), (11.9, 10.815), "U4.2"])]),
    # SCK on to its pull-up R5: up inside the body past pad 6, left along the top of the flash
    ("FLASH_SCK", [(0, [(13.2, 12.385), (13.2, 9.25), (12.9, 8.95), (10.37, 8.95), (10.07, 8.65), "R5.2"])]),
    ("FLASH_SS", [(0, ["R4.2", (9.3, 8.5), "U4.1"])]),
    # CRESET_B network column (C17 / R9 / R8), CRESET_SW to the RELOAD button
    ("CRESET_B", [(0, ["C17.1", "R9.1", "R8.2"])]),
    ("CRESET_SW", [(0, ["R9.2", "SW2.1"])]),
    ("FLASH_WP_N", [(0, ["R6.2", "U4.3"])]),
    ("FLASH_HOLD_N", [(0, ["U4.7", "R7.2"])]),
    # ================= USB receptacle breakout (contacts B6 D+ 16.25 | A7 D- 16.75 | A6 D+ 17.25 | B7 D- 17.75) ========
    # D+ contacts joined on F.Cu below A7 (U shape); A7 drops through a 0.56 mm via inside the U and runs on B.Cu to
    # a via on the D- lane; D- (B7) runs on F.Cu to the D- lane (x 19.1): TVS D7, series resistor R23.  D+ runs down
    # x 17.25 to TVS D6, pull-up R24 and series resistor R22.
    ("USB_DP", [(0, ["J5.B6", (16.25, 9.15), (17.25, 9.15), "J5.A6"])]),
    ("USB_DP", [(0, [(17.25, 9.15), (17.25, 11.95), "D6.1", (17.6, 12.6), "R22.2"])]),
    ("USB_DP", [(0, ["R24.2", "D6.1"])]),
    # D+ pull-up control: via beside pin 18, B.Cu under the flash lines, up beside R27; R27 (1k to GND) sits in line
    # below R24, its GND via on its left.  R28 (D- pull-down) lies on the D- lane itself, GND through D6's via.
    ("USB_PU", [(0, [U(18), tip(18), (12.95, 15.18)]),
                (1, [(12.95, 15.18), (14.62, 15.18), (15.6, 14.2)]),
                (0, [(15.6, 14.2), "R27.1", "R24.1"])]),
    # flash MOSI on to its pogo pad: the via sits above R24 (it was where R24 is now), B.Cu back to the frozen run
    ("FLASH_MOSI", [(0, ["U4.5", (15.7, 13.355), (15.97, 13.085), (15.97, 12.08), (16.3, 11.75)]),
                    (1, [(16.3, 11.75), (16.3, 12.45), (15.3189, 13.43)])]),
    ("USB_DN", [(0, ["J5.B7", (17.75, 8.73), (19.1, 10.08), "D7.1", (19.1, 14.04), "R23.2"])]),
    ("USB_DN", [(0, ["J5.A7", (16.75, 8.62)]), (1, [(16.75, 8.62), (19.1, 10.97), (19.1, 11.2)]), (0, [(19.1, 11.2)])]),
    # CC2 (left of the data contacts): via, B.Cu along the top of the flash, up to R26 in the top-left band
    ("USB_CC2", [(0, ["J5.B5", (15.25, 8.35), (15.65, 8.75)]),
                 (1, [(15.65, 8.75), (15.2, 9.3), (11.95, 9.3), (11.7, 9.05), (11.7, 8.2)]),
                 (0, [(11.7, 8.2), (11.7, 6.9), (11.25, 6.45), "R26.1"])]),
    # ================= USB: FPGA corner pins -> series resistors =================
    ("USB_DP_F", [(0, [U(13), tip(13), (15.45, 16.3), (17.3, 16.3), (17.6, 16.0), "R22.1"])]),
    ("USB_DN_F", [(0, [U(12), tip(12), (18.35, 17.75), (18.65, 17.45), "R23.1"])]),
    # ================= left side: J3 pins 5-9, mikroBUS RST / CS, clock, user reset =================
    ("IO_IOT_36B", [(0, [U(25), tip(25), (8.65, 17.55), (2.6, 17.55), (2.0, 18.15), "J3.5"])]),
    ("IO_IOT_39A", [(0, [U(26), tip(26), (8.41, 17.81), (2.85, 17.81), (2.85, 21.59), "J3.6"])]),
    ("IO_IOT_38B", [(0, [U(27), tip(27), (8.17, 18.07), (3.15, 18.07), (3.15, 24.13), "J3.7"])]),
    ("IO_IOT_41A", [(0, [U(28), tip(28), (7.93, 18.33), (3.45, 18.33), (3.45, 26.67), "J3.8"])]),
    ("IO_IOT_42B", [(0, [U(31), tip(31), (8.58, 21.02), (3.75, 21.02), (3.75, 29.21), "J3.9"])]),
    ("MB_RST", [(0, [U(32), tip(32), (8.81, 21.29), (4.05, 21.29), (4.05, 38.1), "J1.2"])]),
    ("MB_CS", [(0, [U(34), tip(34), (8.73, 22.37), (4.35, 22.37), (4.35, 40.64), "J1.3"])]),
    # 48 MHz: via at pin 35, bottom layer (over the +3V3F plane, clear of the island) to R3 at the oscillator
    ("CLK_48M", [(0, [U(35), tip(35), (8.25, 23.05)]),
                    (1, [(8.25, 23.05), (8.4, 23.2), (8.4, 34.25), (8.9, 34.75), (15.4, 34.75)]),
                    (0, [(15.4, 34.75), "R3.2"])]),
    ("USER_RST_N", [(0, [U(36), tip(36), (8.55, 23.55), (7.75, 24.1)]),
                    (1, [(7.75, 24.1), (7.75, 39.4), (15.95, 39.4), (15.95, 39.85)]),
                    (0, [(15.95, 39.85), "R13.2"])]),
    # ================= bottom edge: mikroBUS SCK / MISO / MOSI to J1, RGB LED, I2C / UART / INT / PWM to J2 ====
    ("MB_SCK", [(0, [U(37), tip(37), (9.95, 24.7), (4.7, 24.7), (4.7, 43.18), "J1.4"])]),
    ("MB_MISO", [(0, [U(38), tip(38), (10.45, 25.05), (5.05, 25.05), (5.05, 45.72), "J1.5"])]),
    ("LED_GREEN", [(0, [U(39), tip(39), (10.95, 25.35), (5.35, 25.35), (5.35, 36.4), "D5.3"])]),
    ("LED_BLUE", [(0, [U(40), tip(40), (11.45, 25.65), (5.95, 25.65), "D5.4"])]),
    ("LED_RED", [(0, [U(41), tip(41), (11.95, 25.95), (7.75, 25.95), (7.75, 36.4), "D5.2"])]),
    ("MB_MOSI", [(0, [U(42), tip(42), (12.45, 26.25), (8.05, 26.25), (8.05, 48.26), "J1.6"])]),
    ("MB_SDA", [(0, [U(43), tip(43), (12.95, 26.9), (16.6, 26.9), (16.6, 48.26), "J2.6"])]),
    ("MB_SDA", [(0, ["R17.2", (21.41, 48.26)])]),
    ("MB_SCL", [(0, [U(44), tip(44), (13.45, 26.6), (16.9, 26.6), (16.9, 45.72), "J2.5"])]),
    ("MB_SCL", [(0, ["R16.2", (21.41, 45.72)])]),
    ("MB_TX", [(0, [U(45), tip(45), (13.95, 26.3), (17.2, 26.3), (17.2, 43.18), "J2.4"])]),
    ("MB_RX", [(0, [U(46), tip(46), (14.45, 26.0), (17.5, 26.0), (17.5, 40.64), "J2.3"])]),
    ("MB_INT", [(0, [U(47), tip(47), (14.95, 25.7), (17.8, 25.7), (17.8, 38.1), "J2.2"])]),
    ("MB_PWM", [(0, [U(48), tip(48), (15.45, 25.4), (18.1, 25.4), (18.1, 35.56), "J2.1"])]),
    # ================= right side: J4, CDONE =================
    ("IO_IOB_6A", [(0, [U(2), tip(2), (18.7, 22.75), (18.7, 23.8), "J4.9"])]),
    ("IO_IOB_9B", [(0, [U(3), tip(3), (19.7, 22.25), "J4.8"])]),
    ("IO_IOB_8A", [(0, [U(4), tip(4), (16.6, 21.78), (20.0, 21.78), (22.35, 24.13), "J4.7"])]),
    ("IO_IOB_13B", [(0, [U(6), tip(6), (16.6, 20.72), (20.4, 20.72), (20.4, 21.59), "J4.6"])]),
    ("IO_IOB_16A", [(0, [U(9), tip(9), (16.75, 19.05), "J4.5"])]),
    # pins 10 / 11 run out beyond the D- line (pin 12 -> R23 at x 18.65) before turning up to J4 pins 4 / 3
    ("IO_IOB_18A", [(0, [U(10), tip(10), (20.2, 18.75), (20.2, 17.0), (20.69, 16.51), "J4.4"])]),
    ("IO_IOB_20A", [(0, [U(11), tip(11), (19.75, 18.25), (19.75, 14.5), (20.28, 13.97), "J4.3"])]),
    # CDONE: via beside pin 7, bottom layer down to the DONE LED driver (R10 / Q1 / D3)
    ("CDONE", [(0, [U(7), tip(7), (17.15, 20.15)]),
               (1, [(17.15, 20.15), (18.85, 20.15), (19.0, 20.3), (19.0, 45.6), (14.2, 45.6), (14.2, 46.39)]),
               (0, [(14.2, 46.39), "R10.2"])]),
    ("CDONE", [(0, [(14.2, 46.39), "Q1.1", (10.05, 46.45), (10.05, 51.938), "D3.1"])]),
    # reset button network: USER_RST_N down the right side of the R13 / C18 / R14 column, RST_SW from R14 to the
    # button (left) and to the RST LED (right side, down to D4)
    ("USER_RST_N", [(0, [(15.95, 39.85), (15.95, 44.29), "R14.1"])]),
    ("USER_RST_N", [(0, [(15.95, 43.18), "C18.1"])]),
    ("Net-(D4-K)", [(0, ["R14.2", "SW1.1"])]),
    ("Net-(D4-K)", [(0, ["R14.2", (15.95, 45.31), (15.95, 49.6), (16.95, 49.6), (16.95, 51.787), "D4.1"])]),
]
ROUTES += [(n, S, legs) for n, legs in SIGNALS]
# flash VCC: plane via above pad 8, HOLD# pull-up R7 bridging pads 8 / 7, C16 at GND pad 4
ROUTES += [("+3V3F", W_PWR, [(0, [(13.55, 8.65), (13.95, 9.3), "U4.8", "R7.1"])]),
           ("GND", W_PWR, [(0, ["C16.2", "U4.4"])])]

# ================= LDO (U2), load switch (U3), +3V3 input =================
# U2: 1 IN, 2 GND, 3 EN (bottom row, y 31.14); 5 OUT, 4 NC (top row, y 28.86).  U3: 1 VIN, 2 GND, 3 ON (bottom);
# 6 / 5 VOUT, 4 CT (top).  Two lanes run between the pad rows: +1V2 (U2 OUT -> U3 ON) at y 29.8, +3V3 (U2 IN ->
# EN -> U3 VIN) at y 30.2.
W_IN = 0.4
VIAS += [("+1V2", 10.8, 28.95),                       # LDO output into the +1V2 island
         ("+3V3F", 14.2, 41.11), ("GND", 14.2, 42.22), ("+3V3F", 15.0, 48.4),   # R13 / C18 / R10
         ("+1V2", 10.4, 33.55), ("+3V3F", 13.87, 33.7), ("+3V3F", 13.4, 27.55), ("GND", 9.05, 30.25),
         ("GND", 12.575, 33.0), ("GND", 14.4, 27.5)]
ROUTES += [
    ("+3V3F", W_PWR, [(0, ["R13.1", (14.2, 41.11)])]),
    ("GND", W_PWR, [(0, ["C18.2", (14.2, 42.22)])]),
    ("+3V3F", W_PWR, [(0, ["R10.1", (15.0, 48.4)])]),
    ("+1V2", W_PWR, [(0, ["C3.1", (9.4, 28.38), "U2.5", (10.8, 28.95)])]),
    ("GND", W_PWR, [(0, ["C3.2", (9.05, 30.25)])]),
    ("+1V2", 0.2, [(0, ["U2.5", (9.85, 29.6), (10.05, 29.8), (15.1, 29.8), (15.3, 30.0), "U3.3"])]),
    ("+3V3", 0.2, [(0, ["U2.1", (9.85, 30.2), (13.2, 30.2), (13.4, 30.4), "U3.1"])]),
    ("+3V3", 0.2, [(0, [(11.75, 30.2), "U2.3"])]),
    ("+3V3", 0.2, [(0, [(12.575, 30.2), "C2.1"])]),
    ("GND", W_PWR, [(0, ["C2.2", (12.575, 33.0)])]),
    ("GND", W_PWR, [(0, ["U2.2", (11.28, 32.4), "C4.2", (12.575, 33.0)])]),
    ("+1V2", W_PWR, [(0, ["C4.1", (10.4, 33.55)])]),
    ("GND", W_PWR, [(0, ["U3.2", (14.83, 32.4), "C6.2"])]),
    ("+3V3F", W_PWR, [(0, ["C6.1", (13.87, 33.7)])]),
    ("+3V3F", W_PWR, [(0, ["U3.6", "U3.5"])]),
    ("+3V3F", W_PWR, [(0, ["U3.6", (13.4, 27.55)])]),
    # CT capacitor C5 above pin 4 (GND pad on the left, towards its via; CT pad on the right)
    ("Net-(U3-CT)", 0.2, [(0, ["U3.4", (15.3, 28.45), (15.95, 27.8), "C5.1"])]),
    ("GND", W_PWR, [(0, ["C5.2", (14.4, 27.5)])]),
    # ideal-diode OR U7 at J1 pin 7 (rot 270: top row ~ON 4.7 / VIN1 5.2 / VOUT 5.7 / GND 6.2, bottom row
    # GND 4.7 / VIN2 5.2 / VOUT 5.7 / ST 6.2): mikroBUS 3V3 -> C1 -> VIN1; VOUT -> up the rev 1.0 +3V3 column
    # (x 9.6, left of the LDO) to U2 / U3; ~ON and GND joined under the body, GND to J1 pin 8
    ("+3V3_MB", 0.3, [(0, ["J1.7", (2.45, 50.8), (3.1, 50.18), (5.2, 50.18), "U7.3"])]),
    ("+3V3_MB", W_PWR, [(0, [(3.67, 50.18), "C1.1"])]),
    # VOUT: pin 2 -> C22 right above it, then between C22's GND pad and the PWR LED (0.3 mm) to the rev 1.0
    # +3V3 column
    ("+3V3", 0.3, [(0, ["U7.2", (5.7, 50.03), "C22.1", (6.3, 50.03), (6.88, 49.45), (9.15, 49.45), (9.6, 49.0)])]),
    ("+3V3", W_IN, [(0, [(9.6, 49.0), (9.6, 32.0), "U2.1"])]),
    ("GND", W_PWR, [(0, ["C22.2", (5.6, 48.85), (4.65, 48.85)])]),
    ("GND", W_PWR, [(0, ["C1.2", (4.65, 48.85)])]),
    ("+3V3", W_PWR, [(0, ["U7.7", "U7.2"])]),
    ("GND", W_PWR, [(0, ["U7.4", "U7.5"])]),
    ("GND", W_PWR, [(0, ["U7.5", (4.7, 53.0), (4.36, 53.34), "J1.8"])]),
    # USB 3.3 V: U6 (top left) -> C20, then along the board edge on B.Cu (top edge, right edge, bottom edge: the
    # path of the rev 1.0 programmer supply) to U7 VIN2.  Nothing inside the board crosses it.
    ("+3V3_USB", W_PWR, [(0, ["U6.5", "C20.1"])]),
    ("+3V3_USB", W_IN, [(0, ["U6.5", (8.75, 0.75), (9.75, 0.75)]),
                        (1, [(9.75, 0.75), (22.0, 0.75), (22.45, 1.2), (22.45, 54.0), (21.55, 54.9), (5.85, 54.9),
                             (5.2, 54.25), (5.2, 53.45)]),
                        (0, [(5.2, 53.45), "U7.6"])]),
    ("+3V3_USB", W_PWR, [(0, [(5.2, 53.45), "C21.1"])]),      # VIN2 capacitor beside the via
    ("GND", W_PWR, [(0, ["C21.2", (6.95, 54.2)])]),
    # VBUS: both receptacle VBUS pads joined by a B.Cu loop under the receptacle (between its shell pegs), on to
    # the USB LDO U6 (VIN and CE) and C19
    # (0.2 mm on B.Cu: the loop passes between the shell pads and the plastic pegs of the receptacle)
    ("VBUS", W_PWR, [(0, ["J5.A9", (14.6, 8.7)])]),      # via at (14.6, 8.7): VIAS
    ("VBUS", 0.2, [(1, [(14.6, 8.7), (13.46, 7.56), (13.46, 4.2), (12.96, 3.7), (11.95, 3.7), (11.5, 4.0)]),
                     (0, [(11.5, 4.0), "U6.3"])]),
    # U6 VIN (left pin) and C19 from a second via: the VBUS run under the 0402 row would leave no room for vias
    ("VBUS", W_PWR, [(1, [(11.5, 4.0), (11.0, 4.1), (7.95, 4.1)]), (0, [(7.95, 4.1), "U6.1"])]),
    ("VBUS", W_PWR, [(0, [(7.95, 4.1), "C19.1"])]),
    # C19 GND: no via fits between the pogo pads (bottom) -> joined to C20 GND, which has one
    ("GND", 0.2, [(0, ["C19.2", (6.28, 3.12), (6.28, 1.12), "C20.2"])]),
    ("VBUS", 0.2, [(1, [(13.46, 4.2), (13.96, 3.7), (18.75, 3.7), (19.25, 4.2), (19.25, 8.3), (19.45, 8.6)]),
                     (0, [(19.45, 8.6), "J5.A4"])]),
    # receptacle GND pads -> rear shell pads (plated holes on the GND planes)
    ("GND", W_PWR, [(0, [(13.75, 7.0), (12.68, 6.48)])]),
    ("GND", W_PWR, [(0, [(20.25, 7.0), (21.32, 6.48)])]),
    # oscillator: VDD (1) and EN (4) tied, C15 right beside them
    ("+3V3F", W_PWR, [(0, ["X1.4", "X1.1", (10.8, 37.48), "C15.1"])]),
    ("Net-(X1-OUT)", 0.2, [(0, ["X1.3", (14.9, 36.71), "R3.1"])]),
]

# vias between 0.5 mm pitch contacts: 0.56 mm (0.3 mm drill, 0.13 mm annular ring)
SMALL_VIAS = {(16.75, 8.62): 0.56}

# power / GND pads that only need their own via to a plane (searched next to the pad)
PAD_VIAS = ["D1.1", "R12.1", "R11.1", "R15.1", "Q1.2", "SW1.2", "SW2.2",
            "C15.2", "X1.2", "X1.1", "D5.1", "R16.1", "R17.1",
            "C16.1", "R8.1", "C17.2", "R2.1", "U4.4", "R6.1", "R4.1", "R5.1",
            "U6.2", "C20.2", "R25.2", "R26.2", "D6.2", "D7.2", "U7.1"]


def build_routes(bd):
    for net, x, y in VIAS:
        bd.via(bd.net(net), x, y, plane=True, tag="VIA %s" % net)
    for net, width, legs in ROUTES:
        name = bd.net(net)
        prev = None
        for L, pts in legs:
            first = pts[0]
            pts = [bd.xy(p) if isinstance(p, str) else p for p in pts]
            tht = isinstance(first, str) and bd.pads[first].GetAttribute() == pcbnew.PAD_ATTRIB_PTH
            if prev is not None and prev != L and not tht:
                bd.via(name, *pts[0], tag=net, d=SMALL_VIAS.get(tuple(pts[0]), VIA_D))
            if len(pts) > 1:
                bd.track(name, pts, width, L, tag=net)
            prev = L
    for pad in PAD_VIAS:
        if bd.pad_via(pad) is None:
            bd.pad_via(pad, r=2.5)


def add_frozen(bd):
    """Stage 2 (default): the copper Freerouting added on 2026-12-10, kept in route_frozen.json.  Not checked
    here (the pad model of Occ is too coarse for Freerouting's 45 degree tracks next to pads): the KiCad DRC of
    the final board checks it.  Returns the number of items."""
    import json
    data = json.load(open(FROZEN))
    for net, L, x1, y1, x2, y2, w in data["tracks"]:
        bd.track(bd.net(net), [(x1, y1), (x2, y2)], w, L, check=False)
    for net, x, y, d in data["vias"]:
        bd.via(bd.net(net), x, y, check=False, d=d)
    return len(data["tracks"]) + len(data["vias"])


def freeze(routed, hand):
    """Write route_frozen.json: every signal track / via of `routed` that the hand stage `hand` does not have."""
    import json

    def key(t):
        if isinstance(t, pcbnew.PCB_VIA):
            x, y = to_mm(t.GetPosition())
            return ("via", short(t.GetNetname()), round(x, 3), round(y, 3))
        a, b = sorted([tuple(round(v, 3) for v in to_mm(t.GetStart())), tuple(round(v, 3) for v in to_mm(t.GetEnd()))])
        return ("seg", short(t.GetNetname()), t.GetLayer(), a, b)
    have = {key(t) for t in hand.GetTracks()}
    tracks, vias = [], []
    for t in routed.GetTracks():
        net = short(t.GetNetname())
        if netclass(net) == "Power" or key(t) in have:
            continue
        if isinstance(t, pcbnew.PCB_VIA):
            x, y = to_mm(t.GetPosition())
            vias.append([net, round(x, 4), round(y, 4), round(pcbnew.ToMM(t.GetWidth(pcbnew.F_Cu)), 3)])
        else:
            a, b = to_mm(t.GetStart()), to_mm(t.GetEnd())
            tracks.append([net, 0 if t.GetLayer() == pcbnew.F_Cu else 1, round(a[0], 4), round(a[1], 4),
                           round(b[0], 4), round(b[1], 4), round(pcbnew.ToMM(t.GetWidth()), 3)])
    with open(FROZEN, "w") as f:
        f.write('{\n "comment": "Copper added by Freerouting, kept as data so that tools/route_pcb.py is deterministic. '
                'tracks: net, layer (0 F.Cu, 1 B.Cu), x1, y1, x2, y2, width; vias: net, x, y, diameter (board mm). '
                'Regenerate with route_pcb.py --freeroute --freeze.",\n "tracks": [\n')
        f.write(",\n".join("  " + json.dumps(t) for t in sorted(tracks)))
        f.write('\n ],\n "vias": [\n')
        f.write(",\n".join("  " + json.dumps(v) for v in sorted(vias)))
        f.write('\n ]\n}\n')
    return len(tracks), len(vias)


# ---------------------------------------------------------------------------------------------------
def save(board, path):
    board.BuildConnectivity()
    pcbnew.ZONE_FILLER(board).Fill(board.Zones())
    pcbnew.SaveBoard(path, board)
    for ext in (".kicad_pro", ".kicad_dru", ".kicad_sch"):     # project rules + schematic (DRC parity)
        shutil.copy(os.path.join(ROOT, PROJECT + ext), os.path.splitext(path)[0] + ext)


def drc(path):
    rpt = os.path.join(WORK, os.path.splitext(os.path.basename(path))[0] + ".drc.rpt")
    subprocess.run(["kicad-cli", "pcb", "drc", "--schematic-parity", "-o", rpt, path], capture_output=True)
    counts = Counter()
    for line in open(rpt):
        if line.startswith("["):
            counts[line.split("]")[0][1:]] += 1
    return dict(counts), rpt


# ---------------------------------------------------------------------------------------------------
# Stage 2: Freerouting for what is left (power nets excluded: they are complete after stage 1)
AUTOROUTE = """    (autoroute_settings
      (fanout off)
      (autoroute on)
      (postroute on)
      (vias on)
      (via_costs %d)
      (plane_via_costs 5)
      (start_ripup_costs 100)
      (start_pass_no 1)
      (layer_rule F.Cu
        (active on)
        (preferred_direction horizontal)
        (preferred_direction_trace_costs 1.0)
        (against_preferred_direction_trace_costs 1.2)
      )
      (layer_rule B.Cu
        (active on)
        (preferred_direction vertical)
        (preferred_direction_trace_costs %.1f)
        (against_preferred_direction_trace_costs %.1f)
      )
    )
"""


def via_fences(board):
    """Temporary via keep-outs over every SMD pad (the Freerouting CLI fan-out stage ignores via_at_smd off)."""
    fences = []
    for fp in board.GetFootprints():
        for p in fp.Pads():
            if p.GetAttribute() != pcbnew.PAD_ATTRIB_SMD or (fp.GetReference() == "U1" and p.GetNumber() == "49"):
                continue
            bb = p.GetBoundingBox()
            z = pcbnew.ZONE(board)
            z.SetIsRuleArea(True)
            z.SetDoNotAllowVias(True)
            z.SetDoNotAllowTracks(False)
            z.SetDoNotAllowCopperPour(False)
            z.SetDoNotAllowPads(False)
            z.SetDoNotAllowFootprints(False)
            ls = pcbnew.LSET()
            ls.AddLayer(pcbnew.F_Cu)
            ls.AddLayer(pcbnew.B_Cu)
            z.SetLayerSet(ls)
            o = z.Outline()
            o.NewOutline()
            e = mm(0.02)
            for x, y in ((bb.GetLeft() - e, bb.GetTop() - e), (bb.GetRight() + e, bb.GetTop() - e),
                         (bb.GetRight() + e, bb.GetBottom() + e), (bb.GetLeft() - e, bb.GetBottom() + e)):
                o.Append(int(x), int(y))
            board.Add(z)
            fences.append(z)
    # no F.Cu track under the USB receptacle body (metal shell on the board), only at its pad row
    z = pcbnew.ZONE(board)
    z.SetIsRuleArea(True)
    z.SetDoNotAllowTracks(True)
    z.SetDoNotAllowVias(True)
    z.SetDoNotAllowCopperPour(False)
    z.SetDoNotAllowPads(False)
    z.SetDoNotAllowFootprints(False)
    z.SetLayer(pcbnew.F_Cu)
    o = z.Outline()
    o.NewOutline()
    for x, y in ((12.0, 0.0), (22.0, 0.0), (22.0, 6.55), (12.0, 6.55)):
        o.Append(mm(OX + x), mm(OY + y))
    board.Add(z)
    fences.append(z)
    return fences


def freeroute(board_path, out_path, via_costs=200, b_cost=2.0, passes=60):
    """Export DSN (hand-routed copper protected), run the Freerouting CLI, import the session."""
    base = os.path.splitext(board_path)[0]
    b = pcbnew.LoadBoard(board_path)
    fences = via_fences(b)
    if not pcbnew.ExportSpecctraDSN(b, base + ".dsn"):
        raise SystemExit("DSN export failed")
    s = open(base + ".dsn").read().replace("(type route)", "(type protect)")
    # (the 0.56 mm via of the receptacle breakout stays in the via list: the session file refers to it)
    s = re.sub(r'    \(via ("Via\[0-3\]_600:300_um"[^\n]*)\)\n    \(rule', r'    (via \1)\n    (rule', s, count=1)
    key = s[s.index('    (via "Via[0-3]_600:300_um"'):s.index("\n    (rule", s.index('    (via "Via[0-3]_600:300_um"'))] + "\n    (rule"
    if key not in s:
        raise SystemExit("unexpected DSN structure")
    # no via inside an SMD pad (pogo pads, switch pads, flash pads)
    s = s.replace(key, AUTOROUTE % (via_costs, b_cost, b_cost * 1.2) + "    (control\n      (via_at_smd off)\n    )\n"
                  + key, 1)
    # vias at least 1.05 mm apart (centre to centre): 0.45 mm via-to-via clearance
    s = s.replace("      (clearance 31.75 (type smd_smd))\n", "      (clearance 31.75 (type smd_smd))\n"
                  "      (clearance 450 (type via_via))\n", 1)
    open(base + ".fr.dsn", "w").write(s)
    with open(base + ".fr.log", "w") as log:
        subprocess.run([FREEROUTING, "-de", base + ".fr.dsn", "-do", base + ".ses", "-mp", str(passes),
                        "--router.autorouter.ignore_net_classes=Power", "--gui.enabled=false"],
                       stdout=log, stderr=log, check=True)
    if not pcbnew.ImportSpecctraSES(b, base + ".ses"):
        raise SystemExit("SES import failed")
    for z in fences:
        b.Remove(z)
    for t in b.GetTracks():                 # Freerouting necks tracks down at some pads: back to the board minimum
        if not isinstance(t, pcbnew.PCB_VIA) and t.GetWidth() < mm(W_SIG):
            t.SetWidth(mm(W_SIG))
    save(b, out_path)
    return b


# ---------------------------------------------------------------------------------------------------
# Stage 3: GND pours on the outer layers, stitched to the In1 plane
def gnd_pours(board):
    gnd = board.GetNetsByName()["GND"]
    for lay, name in ((pcbnew.F_Cu, "GND top"), (pcbnew.B_Cu, "GND bottom")):
        z = pcbnew.ZONE(board)
        z.SetLayer(lay)
        z.SetNet(gnd)
        z.SetZoneName(name)
        o = z.Outline()
        o.NewOutline()
        for x, y in OUTLINE:
            o.Append(mm(OX + x), mm(OY + y))
        z.SetLocalClearance(mm(0.25))
        z.SetMinThickness(mm(0.25))
        z.SetPadConnection(pcbnew.ZONE_CONNECTION_THERMAL)     # thermal reliefs: even soldering of 0402 parts
        z.SetThermalReliefGap(mm(0.2))
        z.SetThermalReliefSpokeWidth(mm(0.3))
        z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)
        z.SetAssignedPriority(0)
        board.Add(z)
    board.BuildConnectivity()
    pcbnew.ZONE_FILLER(board).Fill(board.Zones())


def stitch(board, pitch=2.5):
    """GND vias on a staggered grid wherever both outer pours have copper and a via fits."""
    zones = {z.GetLayer(): z for z in board.Zones() if not z.GetIsRuleArea() and z.GetNetname() == "GND"
             and z.GetLayer() in LAYERS}
    occ = Occ(board)
    # every via / plated or plain hole: a stitching via closer than 1.15 mm would merge its In2 antipad with the
    # other one into a slot (slotted holes counted from their nearest end)
    holes = []
    for t in board.GetTracks():
        if isinstance(t, pcbnew.PCB_VIA):
            x, y = to_mm(t.GetPosition())
            holes.append((x, y, x, y, VIA_D / 2))
    for fp in board.GetFootprints():
        for p in fp.Pads():
            if p.GetAttribute() in (pcbnew.PAD_ATTRIB_PTH, pcbnew.PAD_ATTRIB_NPTH):
                x, y = to_mm(p.GetPosition())
                dx, dy = pcbnew.ToMM(p.GetDrillSize().x) / 2, pcbnew.ToMM(p.GetDrillSize().y) / 2
                if int(round(p.GetOrientationDegrees())) % 180:
                    dx, dy = dy, dx
                r = min(dx, dy)
                holes.append((x - (dx - r), y - (dy - r), x + (dx - r), y + (dy - r), r))

    def too_close(cx, cy):
        return any(seg_dist(cx, cy, ax, ay, bx, by) - r < 1.15 - VIA_D / 2 for ax, ay, bx, by, r in holes)
    labels = [d.GetEffectiveShape(d.GetLayer()) for d in board.GetDrawings()
              if d.GetClass() == "PCB_TEXT" and d.GetLayer() in (pcbnew.F_SilkS, pcbnew.B_SilkS)]
    added = 0
    row = 0
    y = 1.2
    while y < H - 0.8:
        x = 1.0 + (pitch / 2 if row % 2 else 0.0)
        while x < W - 0.8:
            for dx, dy in ((0, 0), (0.3, 0), (-0.3, 0), (0, 0.3), (0, -0.3), (0.3, 0.3), (-0.3, -0.3)):
                cx, cy = round((x + dx) / G) * G, round((y + dy) / G) * G
                ok = all(zones[L].HitTestFilledArea(L, pt(cx + ex, cy + ey))
                         for L in LAYERS for ex, ey in ((0.35, 0), (-0.35, 0), (0, 0.35), (0, -0.35)))
                if ok and not too_close(cx, cy) and not occ.via_conflicts("GND", cx, cy, clr=0.2) and \
                        not any(sh.Collide(pt(cx, cy), mm(VIA_DRILL / 2 + 0.1)) for sh in labels):
                    v = pcbnew.PCB_VIA(board)
                    v.SetPosition(pt(cx, cy))
                    v.SetWidth(mm(VIA_D))
                    v.SetDrill(mm(VIA_DRILL))
                    v.SetNet(board.GetNetsByName()["GND"])
                    board.Add(v)
                    occ.add_track(v)
                    holes.append((cx, cy, cx, cy, VIA_D / 2))
                    added += 1
                    break
            x += pitch
        y += pitch / 2
        row += 1
    board.BuildConnectivity()
    pcbnew.ZONE_FILLER(board).Fill(board.Zones())
    return added


def drop_redundant(board):
    """Remove tracks lying entirely on a longer track of the same net and layer."""
    tr = [t for t in board.GetTracks() if not isinstance(t, pcbnew.PCB_VIA)]
    gone = 0
    for t in tr:
        a, b = to_mm(t.GetStart()), to_mm(t.GetEnd())
        for u in tr:
            if u is t or u.GetNetname() != t.GetNetname() or u.GetLayer() != t.GetLayer() or \
                    u.GetLength() <= t.GetLength():
                continue
            p, q = to_mm(u.GetStart()), to_mm(u.GetEnd())
            if seg_dist(*a, *p, *q) < 1e-3 and seg_dist(*b, *p, *q) < 1e-3:
                board.Remove(t)
                gone += 1
                break
    return gone


def report(board):
    """Vias per signal net, bottom-layer length, island-edge crossings, vias in SMD pads."""
    vias = Counter(short(t.GetNetname()) for t in board.GetTracks() if isinstance(t, pcbnew.PCB_VIA))
    blen = defaultdict(float)
    for t in board.GetTracks():
        if not isinstance(t, pcbnew.PCB_VIA) and t.GetLayer() == pcbnew.B_Cu:
            blen[short(t.GetNetname())] += pcbnew.ToMM(t.GetLength())
    sig = {k: v for k, v in sorted(vias.items()) if netclass(k) != "Power"}
    print("signal vias: %d  %s" % (sum(sig.values()), sig))
    print("power vias: %s" % {k: v for k, v in sorted(vias.items()) if netclass(k) == "Power"})
    print("B.Cu mm: %s" % {k: round(v, 1) for k, v in sorted(blen.items())})
    cross = defaultdict(int)
    for t in board.GetTracks():
        if isinstance(t, pcbnew.PCB_VIA) or t.GetLayer() != pcbnew.B_Cu or netclass(t.GetNetname()) == "Power":
            continue
        a, c = to_mm(t.GetStart()), to_mm(t.GetEnd())
        k = int(max(abs(c[0] - a[0]), abs(c[1] - a[1])) / 0.05) + 1
        ins = [poly_dist(a[0] + (c[0] - a[0]) * i / k, a[1] + (c[1] - a[1]) * i / k, ISLAND) < 0.3 for i in range(k + 1)]
        cross[short(t.GetNetname())] += sum(1 for i in range(k) if ins[i] != ins[i + 1])
    print("B.Cu signals over / near the island edge: %s" % (dict(cross) if any(cross.values()) else "none"))
    inpad = [(f.GetReference(), p.GetNumber(), to_mm(v.GetPosition()))
             for v in board.GetTracks() if isinstance(v, pcbnew.PCB_VIA)
             for f in board.GetFootprints() for p in f.Pads()
             if p.GetAttribute() == pcbnew.PAD_ATTRIB_SMD and p.HitTest(v.GetPosition())
             and not (f.GetReference() == "U1" and p.GetNumber() in ("49", ""))]
    print("vias in SMD pads: %s" % (inpad if inpad else "none"))


def plane_report(board):
    """Inner planes: islands, and fill holes shared by more than one via / pad (merged antipads = slots)."""
    items = [to_mm(t.GetPosition()) for t in board.GetTracks() if isinstance(t, pcbnew.PCB_VIA)]
    items += [to_mm(p.GetPosition()) for f in board.GetFootprints() for p in f.Pads()
              if p.GetAttribute() == pcbnew.PAD_ATTRIB_PTH]
    for z in board.Zones():
        if z.GetIsRuleArea():
            continue
        for L in (pcbnew.In1_Cu, pcbnew.In2_Cu):
            if not z.IsOnLayer(L):
                continue
            f = pcbnew.SHAPE_POLY_SET(z.GetFilledPolysList(L))
            f.Unfracture()
            slots = []
            for i in range(f.OutlineCount()):
                for h in range(f.HoleCount(i)):
                    hole = f.Hole(i, h)
                    inside = [q for q in items if hole.PointInside(pt(*q))]
                    if len(inside) > 1:
                        c = hole.BBox().GetCenter()
                        slots.append(((round(pcbnew.ToMM(c.x) - OX, 2), round(pcbnew.ToMM(c.y) - OY, 2)), len(inside)))
            print("%s (%s): %d fill area(s), merged antipads: %s" % (z.GetZoneName(), board.GetLayerName(L),
                                                                     f.OutlineCount(), slots or "none"))


def refill(path):
    """Refill all zones of `path` in a fresh process (inside one long pcbnew session the zone filler kept using
    the antipad clearance of the first board loaded, 0.2 mm instead of the planes' 0.15 mm)."""
    subprocess.run([sys.executable, os.path.abspath(__file__), "--refill", path], check=True, capture_output=True)


def main():
    if "--refill" in sys.argv:
        b = pcbnew.LoadBoard(sys.argv[sys.argv.index("--refill") + 1])
        b.BuildConnectivity()
        pcbnew.ZONE_FILLER(b).Fill(b.Zones())
        pcbnew.SaveBoard(sys.argv[sys.argv.index("--refill") + 1], b)
        return
    os.makedirs(WORK, exist_ok=True)
    src = sys.argv[sys.argv.index("--src") + 1] if "--src" in sys.argv else PCB
    board = pcbnew.LoadBoard(src)
    bd = Board(board)
    build_routes(bd)
    print("conflicts: %d" % len(bd.errs))
    for e in bd.errs:
        print("  " + e)
    out = os.path.join(WORK, "hand.kicad_pcb")
    save(board, out)
    print("written", out)
    if "--check" in sys.argv:
        return
    routed = os.path.join(WORK, "routed.kicad_pcb")
    if "--freeroute" in sys.argv:              # new autorouting run (not deterministic), optionally kept as data
        if "--reuse" not in sys.argv:
            freeroute(out, routed)
        if "--freeze" in sys.argv:
            print("frozen: %d tracks, %d vias -> %s" % (freeze(pcbnew.LoadBoard(routed), pcbnew.LoadBoard(out)) + (FROZEN,)))
    else:                                      # default: hand routes + the frozen Freerouting result
        print("frozen autoroute items: %d" % add_frozen(bd))
        save(board, routed)
    b = pcbnew.LoadBoard(routed)
    print("redundant tracks removed:", drop_redundant(b))
    report(b)
    gnd_pours(b)
    print("stitching vias:", stitch(b))
    final = os.path.join(WORK, "final.kicad_pcb")
    save(b, final)
    refill(final)
    b = pcbnew.LoadBoard(final)
    plane_report(b)
    print("final DRC:", drc(final)[0])
    if "--install" in sys.argv:
        b = pcbnew.LoadBoard(final)
        b.GetTitleBlock().SetComment(0, "Rev 2.0 routed 2026-12-11 (tools/route_pcb.py): 4 layers, In1 solid GND")
        pcbnew.SaveBoard(PCB, b)
        import gen_pro
        gen_pro.main()          # pcbnew.SaveBoard rewrites the .kicad_pro with default rules: restore ours
        refill(PCB)
        print("installed", PCB, "DRC:", drc(PCB)[0])


if __name__ == "__main__":
    main()
