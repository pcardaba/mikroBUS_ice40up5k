"""Design data for the iCE40UP5K mikroBUS add-on board, rev 2.0 (size L, 4 layers).

Variant of ../mikroBUS_gw1nz (GW1NZ-LV1) with a Lattice iCE40UP5K-SG48I: 5280 LUT4, 128 kbit SPRAM x 4,
8 DSP blocks, PLL, hardened I2C/SPI, RGB LED drivers.  The iCE40UP5K has no reprogrammable on-chip
configuration memory (only one-time NVCM), so the bitstream lives in an external SPI flash (U4): at
power-up the FPGA boots from it in SPI controller (master) mode.

Rev 2.0 (2026-12-10): USB 2.0 full-speed device port on a Type-C receptacle (J5) replaces the SPI programming
header and the PRG jumper.  The flash holds the no2bootloader multiboot image (github.com/no2fpga/no2bootloader:
boot stub, USB DFU bootloader with a soft CPU, user bitstream at 0x080000): power-up / RELOAD runs the user design,
holding RESET (SW1) while the FPGA boots enters the DFU bootloader (dfu-util, no driver).  The FPGA does USB in
logic (D+ / D- on two I/O pins, 1.5k D+ pull-up switched by a third pin), clocked by a 48 MHz oscillator.  The
board takes 3.3 V from the mikroBUS socket or from USB VBUS through a 3.3 V LDO (ideal-diode OR U7).  The
bootloader is written once through bottom-side pogo pads TP1-TP6 (flash SPI + CRESET_B), no header.

Single source of truth used by gen_lib.py, gen_sch.py, gen_pcb.py, gen_pcf.py and check_net.py:
  * FPGA pin table (Lattice FPGA-DS-02008 iCE40 UltraPlus data sheet, SG48 column; checked against the KiCad
    FPGA_Lattice:ICE40UP5K-SG48ITR symbol and the icestorm chip database 5k-sg48)
  * FPGA pin -> net map (pin assignment)
  * connector pin tables and silkscreen labels
  * bill of materials with JLCPCB/LCSC part numbers (checked 2026-11-27, rev 2.0 parts 2026-12-10: stock,
    Basic/Extended, MOQ 1)
  * every part's pin -> net table
"""

# ---------------------------------------------------------------------------
# FPGA: iCE40UP5K-SG48I.  pin -> full Lattice pin name.  Pin 49 = exposed pad (GND, the only ground).
FPGA_PINS = {
    1: "VCCIO_2", 2: "IOB_6a", 3: "IOB_9b", 4: "IOB_8a", 5: "VCC", 6: "IOB_13b", 7: "CDONE", 8: "CRESET_B",
    9: "IOB_16a", 10: "IOB_18a", 11: "IOB_20a", 12: "IOB_22a", 13: "IOB_24a", 14: "IOB_32a/SPI_SO",
    15: "IOB_34a/SPI_SCK", 16: "IOB_35b/SPI_SS", 17: "IOB_33b/SPI_SI", 18: "IOB_31b", 19: "IOB_29b",
    20: "IOB_25b/G3", 21: "IOB_23b", 22: "SPI_VCCIO1", 23: "IOT_37a", 24: "VPP_2V5",
    25: "IOT_36b", 26: "IOT_39a", 27: "IOT_38b", 28: "IOT_41a", 29: "VCCPLL", 30: "VCC", 31: "IOT_42b",
    32: "IOT_43a", 33: "VCCIO_0", 34: "IOT_44b", 35: "IOT_46b/G0", 36: "IOT_48b",
    37: "IOT_45a/G1", 38: "IOT_50b", 39: "RGB0", 40: "RGB1", 41: "RGB2", 42: "IOT_51a", 43: "IOT_49a",
    44: "IOB_3b/G6", 45: "IOB_5b", 46: "IOB_0a", 47: "IOB_2a", 48: "IOB_4a", 49: "GND",
}
POWER_PINS = (1, 5, 22, 24, 29, 30, 33, 49)
# Banks (data sheet 5.1.5): IOT_xx and RGBx = bank 0 (VCCIO_0), IOB_xx with xx > 9 = bank 1 (SPI_VCCIO1),
# IOB_xx with xx <= 9 = bank 2 (VCCIO_2).  All three banks run at 3.3 V.


def lattice_io(pin):
    """Short Lattice I/O name used on silkscreen and in the .pcf comments (e.g. 'IOT_45a')."""
    return FPGA_PINS[pin].split("/")[0]


def fpga_bank(pin):
    n = lattice_io(pin)
    if n.startswith(("IOT", "RGB")):
        return 0
    return 2 if int(n[4:-1]) <= 9 else 1


# ---------------------------------------------------------------------------
# Pin map.  U1 is placed rotated 180 deg so that its configuration corner (CDONE, CRESET_B, SPI pins 14-17)
# faces the SPI flash and the USB port at the top of the board.  Going counter-clockwise around
# the placed U1 from its top-left corner the user pins are
#   left side 25 26 27 28 31 32 34 35 36 | bottom 37 38 (RGB 39-41) 42 .. 48 | right side 2 3 4 6 9 .. 12 |
#   top 13 (SPI 14-17) 18 19 20 21 23
# and they are taken in the same order as the connector pins they reach (J3 top->bottom, J1 top->bottom,
# J2 bottom->top, J4 bottom->top) so the fan-out needs no crossings:
#   J3 = 19 20 21 23 25 26 27 28 31, J1 = 32 34 37 38 42, J2 = 43 .. 48, J4 = 2 3 4 6 9 10 11 (bottom -> top).
# The supply pins 29/30 and 33 sit among the left-side signals and 22/24 among the top-side ones: each has its 100 nF
# capacitor and plane vias right next to its pad, between the signal escapes (see tools/route_pcb.py).
# Special pins: 35 = IOT_46b/G0 is the PLL input pad (SB_PLL40_PAD) -> oscillator, reached on the bottom layer.
# SCK on 37 = IOT_45a/G1, a global buffer input for SPI-target logic clocked by SCK.  SCL lands on 44 = IOB_3b/G6.
# 20 = IOB_25b/G3 (J3 pin 3) is the global input offered on the user header.
# 36 = user RESET button (static net, leaves on the bottom layer).
# Rev 1.0 had the quad SPI lines of the flash on 18 (IO2) and 13 (IO3) and pin 12 on J4 pin 2.  Rev 2.0 drops quad SPI
# (WP# / HOLD# back to pull-ups only) and gives the three pins at the top-right corner of U1, nearest to the USB
# receptacle, to USB: 13 (IOB_24a) = D+, 12 (IOB_22a) = D-, 18 (IOB_31b) = D+ pull-up control.  J4 pin 2 is now GND.
# J4 pin 1 (formerly pin 13) = 3.3 V.
# Routing rev 1.0 (2026-11-29): IO2 moved from pin 23 to pin 18.  Pins 14-18 now run under the flash body to its pads
# without crossing anything; pin 23 (between the supply pins 22 and 24) became the J3 pin 4 user I/O and leaves on the
# bottom layer through one via, which leaves room for the decoupling capacitors of pins 22 and 24.
# 39-41 = RGB LED driver (open-drain constant-current sinks) -> common-anode RGB LED D5.
MB_LEFT = [  # J1
    ("AN", None), ("RST", 32), ("CS", 34), ("SCK", 37), ("MISO", 38), ("MOSI", 42), ("3V3", "+3V3_MB"), ("GND", "GND")]
MB_RIGHT = [  # J2
    ("PWM", 48), ("INT", 47), ("RX", 46), ("TX", 45), ("SCL", 44), ("SDA", 43), ("5V", None), ("GND", "GND")]

# User I/O columns (upper part of the board), pin 1 at the top, GND on pin 10.  An int is an FPGA pin, a string a
# supply net.  J3 = 9 I/O; J4 = 3.3 V (+3V3F, so an external module is powered together with the FPGA I/O banks
# and never back-feeds an unpowered FPGA) + 8 I/O.
IO_LEFT = [19, 20, 21, 23, 25, 26, 27, 28, 31]            # J3
IO_RIGHT = ["+3V3F", "GND", 11, 10, 9, 6, 4, 3, 2]        # J4 (pin 2 = GND since rev 2.0: pin 12 went to USB)

OSC_PIN = 35         # IOT_46b / G0: PLL input pad and global buffer input <- 48 MHz oscillator
USER_RST_PIN = 36    # IOT_48b: user reset push button (active low, debounced); static, may hop layers.
                     # Also the bootloader button: held while the FPGA boots -> USB DFU bootloader.
USB_DP_PIN = 13      # IOB_24a -> 22R -> USB D+
USB_DN_PIN = 12      # IOB_22a -> 22R -> USB D-
USB_PU_PIN = 18      # IOB_31b -> 1.5k -> USB D+: driven high = attached (full speed), high-Z = detached
# RGB LED driver pins (open-drain, SB_RGBA_DRV constant-current sinks 2..24 mA) -> D5 cathodes.  The colour order
# follows the routing (no crossing on the way to D5's pads): RGB0 green, RGB1 blue, RGB2 red.
RGB_NETS = {39: "LED_GREEN", 40: "LED_BLUE", 41: "LED_RED"}


# USB DFU bootloader (no2bootloader, see bootloader/): USB IDs it enumerates with, and the flash layout.
# 1209:0001 is a pid.codes TEST ID, for in-house testing only: replace it (here, in the patch, then rebuild the
# bootloader) by the project's own product ID before a board is given to anybody.  check_bootloader.py compares.
USB_VID, USB_PID, USB_ID_TEST = 0x1209, 0x0001, True
DFU_ALT_BITSTREAM, DFU_ALT_DATA = 0, 1          # DFU alternate settings: user bitstream, user firmware / data
FLASH_MAP = [  # (start, end, content) of the 4 MB flash U4
    (0x000000, 0x004000, "multiboot header (cold boot loads image 0)"),
    (0x004000, 0x040000, "boot stub: reads the RESET button, warm-boots the user design or the bootloader"),
    (0x040000, 0x080000, "USB DFU bootloader (gateware + firmware); write-protected at every cold boot"),
    (0x080000, 0x0a0000, "user bitstream (DFU alternate setting 0): written by `program`"),
    (0x0a0000, 0x0c0000, "user firmware / data (DFU alternate setting 1, 128 kB)"),
    (0x0c0000, 0x100000, "second user design slot (selected with the button, not written by DFU)"),
    (0x100000, 0x400000, "free: never touched by the bootloader"),
]


def mb_net(name):
    return "MB_" + name


def io_net(pin):
    return "IO_" + lattice_io(pin).upper()


def fpga_nets():
    """FPGA pin -> net (None = not connected)."""
    n = {5: "+1V2", 30: "+1V2", 29: "VCCPLL", 49: "GND",
         1: "+3V3F", 22: "+3V3F", 24: "+3V3F", 33: "+3V3F",
         7: "CDONE", 8: "CRESET_B",
         14: "FLASH_MOSI", 15: "FLASH_SCK", 16: "FLASH_SS", 17: "FLASH_MISO",
         USB_DP_PIN: "USB_DP_F", USB_DN_PIN: "USB_DN_F", USB_PU_PIN: "USB_PU",
         OSC_PIN: "CLK_48M", USER_RST_PIN: "USER_RST_N"}
    n.update(RGB_NETS)
    for name, p in MB_LEFT + MB_RIGHT:
        if isinstance(p, int):
            n[p] = mb_net(name)
    for p in IO_LEFT + IO_RIGHT:
        if isinstance(p, int):
            n[p] = io_net(p)
    assert set(n) == set(FPGA_PINS), sorted(set(FPGA_PINS) - set(n))
    sig = [v for v in n.values() if v and v[0] not in "+G" and v != "VCCPLL"]
    assert len(sig) == len(set(sig)), "a signal net is on two FPGA pins"
    return n


J4_3V3_LABEL = "3.3V(OUT)>"   # front silkscreen; the arrow points at the pin (mirrored to "<3.3V(OUT)" on the back)


def connector_rows():
    """ref -> list of (pin number, net, silkscreen label)."""
    rows = {}
    for ref, table in (("J1", MB_LEFT), ("J2", MB_RIGHT)):
        out = []
        for i, (name, p) in enumerate(table, 1):
            if isinstance(p, int):
                out.append((i, mb_net(name), "%s/%s" % (name, lattice_io(p))))
            else:
                out.append((i, p, name))
        rows[ref] = out
    for ref, table in (("J3", IO_LEFT), ("J4", IO_RIGHT)):
        # J4 pin 1 is a 3.3 V OUTPUT (+3V3F): marked "3.3V(OUT)>" so that nobody takes it for a supply input like
        # the mikroBUS 3V3 pin (user request 2026-12-14)
        rows[ref] = [(i, io_net(p), lattice_io(p)) if isinstance(p, int) else (i, p, "GND" if p == "GND" else J4_3V3_LABEL)
                     for i, p in enumerate(table, 1)] + [(10, "GND", "GND")]
    # TP1-TP6: bottom-side pogo pads (2.54 mm pitch, one row) to write the bootloader into the flash once, or to
    # recover a board: a jig ties CRST to GND (CRESET_B low: the FPGA releases the SPI bus) and a flashrom / iceprog
    # programmer drives SCK / MOSI / SS and reads MISO.  The board is powered from USB (or the mikroBUS socket) meanwhile.
    # MOSI / MISO are named from the SPI controller side (programmer or FPGA): MOSI = flash DI, MISO = flash DO.
    # The pads sit directly on the flash bus (no series resistors since routing rev 2.0): the programmer drives the
    # bus only while CRST is held low by the jig, so it never fights the FPGA.  Tie CRST to GND on the jig, not to a
    # programmer output.
    for k, (net, name) in enumerate((("GND", "GND"), ("CRESET_SW", "CRST"), ("FLASH_SCK", "SCK"), ("FLASH_MOSI", "MOSI"),
                                     ("FLASH_MISO", "MISO"), ("FLASH_SS", "SS")), 1):
        rows["TP%d" % k] = [(1, net, name)]
    return rows


# ---------------------------------------------------------------------------
# Part catalogue.  lcsc = JLCPCB part number; basic = JLCPCB Basic part (no feeder fee).
FP_R = "Resistor_SMD:R_0402_1005Metric"
FP_C = "Capacitor_SMD:C_0402_1005Metric"
FP_C0603 = "Capacitor_SMD:C_0603_1608Metric"
LIB = "mikroBUS_ice40up5k"

CAT = {
    "R22":   dict(sym="Device:R", value="22",    fp=FP_R, lcsc="C25092", mpn="0402WGF220JTCE", basic=True),
    "R1k5":  dict(sym="Device:R", value="1.5k",  fp=FP_R, lcsc="C25867", mpn="0402WGF1501TCE", basic=True),
    "R5k1":  dict(sym="Device:R", value="5.1k",  fp=FP_R, lcsc="C25905", mpn="0402WGF5101TCE", basic=True),
    "R12k":  dict(sym="Device:R", value="12k",   fp=FP_R, lcsc="C25752", mpn="0402WGF1202TCE", basic=True),
    "R22k":  dict(sym="Device:R", value="22k",   fp=FP_R, lcsc="C25768", mpn="0402WGF2202TCE", basic=True),
    "R100":  dict(sym="Device:R", value="100",   fp=FP_R, lcsc="C25076", mpn="0402WGF1000TCE", basic=True),
    "R1k":   dict(sym="Device:R", value="1k",    fp=FP_R, lcsc="C11702", mpn="0402WGF1001TCE", basic=True),
    "R4k7":  dict(sym="Device:R", value="4.7k",  fp=FP_R, lcsc="C25900", mpn="0402WGF4701TCE", basic=True),
    "R10k":  dict(sym="Device:R", value="10k",   fp=FP_R, lcsc="C25744", mpn="0402WGF1002TCE", basic=True),
    "C1n":   dict(sym="Device:C", value="1nF",   fp=FP_C, lcsc="C1523",  mpn="0402B102K500NT", basic=True),
    "C100n": dict(sym="Device:C", value="100nF", fp=FP_C, lcsc="C1525",  mpn="CL05B104KO5NNNC", basic=True),
    "C1u":   dict(sym="Device:C", value="1uF",   fp=FP_C, lcsc="C52923", mpn="CL05A105KA5NQNC", basic=True),
    "C4u7":  dict(sym="Device:C", value="4.7uF", fp=FP_C, lcsc="C23733", mpn="CL05A475MP5NRNC", basic=True),
    "C10u":  dict(sym="Device:C", value="10uF",  fp=FP_C0603, lcsc="C19702", mpn="CL10A106KP8NNNC", basic=True),
    "LED_R": dict(sym="Device:LED", value="Red",    fp="LED_SMD:LED_0603_1608Metric", lcsc="C2286", mpn="KT-0603R", basic=True),
    "LED_G": dict(sym="Device:LED", value="Green",  fp="LED_SMD:LED_0805_2012Metric", lcsc="C2297", mpn="KT-0805G", basic=True),
    "LED_Y": dict(sym="Device:LED", value="Yellow", fp="LED_SMD:LED_0805_2012Metric", lcsc="C2296", mpn="KT-0805Y", basic=True),
    "LED_RGB": dict(sym=LIB + ":LED_RGB_CA_NH-Z1415", value="RGB", fp=LIB + ":LED_RGB_Nationstar_NH-Z1415_1.6x1.5mm",
                    lcsc="C2874117", mpn="NH-Z1415RGBA-SG", basic=False),
    "NMOS":  dict(sym="Transistor_FET:2N7002", value="2N7002", fp="Package_TO_SOT_SMD:SOT-23", lcsc="C8545", mpn="2N7002", basic=True),
    "SW":    dict(sym="Switch:SW_Push", value="TS-1088-AR02016", fp="Button_Switch_SMD:SW_SPST_TS-1088-xR020",
                  lcsc="C720477", mpn="TS-1088-AR02016", basic=True),
    "FPGA":  dict(sym=LIB + ":ICE40UP5K-SG48", value="ICE40UP5K-SG48I",
                  fp="Package_DFN_QFN:QFN-48-1EP_7x7mm_P0.5mm_EP5.3x5.3mm", lcsc="C2678152", mpn="ICE40UP5K-SG48I", basic=False),
    # Winbond since rev 2.0: the bootloader's flash write protection (volatile status-register write) is written for
    # Winbond status registers.  SOIC-8 150 mil, same footprint and pinout as the rev 1.0 IS25LP032D.
    "FLASH": dict(sym=LIB + ":W25Q32JVSNIQ", value="W25Q32JVSNIQ", fp="Package_SO:SOIC-8_3.9x4.9mm_P1.27mm",
                  lcsc="C5355146", mpn="W25Q32JVSNIQ", basic=False),
    "LDO":   dict(sym=LIB + ":TPS7A2012PDBVR", value="TPS7A2012PDBVR", fp="Package_TO_SOT_SMD:SOT-23-5",
                  lcsc="C2864597", mpn="TPS7A2012PDBVR", basic=False),
    "LSW":   dict(sym=LIB + ":TPS22918DBVR", value="TPS22918DBVR", fp="Package_TO_SOT_SMD:SOT-23-6",
                  lcsc="C131941", mpn="TPS22918DBVR", basic=False),
    # 48 MHz (USB full speed needs 48 MHz within 0.25 %; the iCE40 PLL can't make it from 24.576 MHz, the internal
    # HFOSC is +-10 %).  Same YXC OT2EL series and 3.2x2.5 footprint as the rev 1.0 24.576 MHz part (C5203547).
    "OSC":   dict(sym="Oscillator:ASE-xxxMHz", value="48MHz", fp="Oscillator:Oscillator_SMD_Abracon_ASE-4Pin_3.2x2.5mm",
                  lcsc="C7471622", mpn="OT2EL89CJI-111YLC-48M", basic=False),
    # --- USB (rev 2.0) ---
    "USBC":  dict(sym="Connector:USB_C_Receptacle_USB2.0_16P", value="USB_C_2.0",
                  fp="Connector_USB:USB_C_Receptacle_HRO_TYPE-C-31-M-12", lcsc="C165948", mpn="TYPE-C-31-M-12",
                  basic=False),
    # single-line TVS, 0.42 pF, 0402-size X1SON (routing: a flow-through 2-line array would not fit under J5)
    "TVS":   dict(sym="Power_Protection:TPD1E05U06DPY", value="TPD1E05U06DPYR",
                  fp="Package_SON:Texas_DPY0002A_0.6x1mm_P0.65mm", lcsc="C436349", mpn="TPD1E05U06DPYR", basic=False),
    "LDO33": dict(sym="Regulator_Linear:ME6211C33M5", value="ME6211C33M5G-N", fp="Package_TO_SOT_SMD:SOT-23-5",
                  lcsc="C82942", mpn="ME6211C33M5G-N", basic=False),
    "PMUX":  dict(sym=LIB + ":LM66200DRL", value="LM66200DRLR", fp="Package_TO_SOT_SMD:SOT-583-8",
                  lcsc="C3235556", mpn="LM66200DRLR", basic=False),
    # Pogo pads (bare copper, nothing assembled)
    "TPAD":  dict(sym="Connector:TestPoint", value="TP", fp="TestPoint:TestPoint_Pad_D1.5mm"),
    # Through-hole pin positions only: not assembled by JLCPCB (excluded from BOM / CPL).
    "HDR8":  dict(sym="Connector_Generic:Conn_01x08", value="mikroBUS", fp="Connector_PinHeader_2.54mm:PinHeader_1x08_P2.54mm_Vertical"),
    "HDR10": dict(sym="Connector_Generic:Conn_01x10", value="IO", fp="Connector_PinHeader_2.54mm:PinHeader_1x10_P2.54mm_Vertical"),
}


def two(a, b):
    return {"1": a, "2": b}


def led(anode, cathode):          # Device:LED pin 1 = K, pin 2 = A
    return {"1": cathode, "2": anode}


# ref -> (catalogue key, pin -> net, short description).  None = not connected.
PARTS = {
    # --- power input (rev 2.0): mikroBUS 3V3 or USB VBUS -> 3.3 V LDO, OR-ed by an ideal-diode pair -> +3V3 -----
    # U7 (LM66200) feeds +3V3 from the higher of its inputs and blocks reverse current on both: USB never feeds the
    # host's 3V3 rail and the host never feeds VBUS.  Placed at the mikroBUS 3V3 pin (J1 pin 7); the USB 3.3 V comes
    # along the board edge on the bottom layer.  (TPS2116 priority mux of placement v1 dropped while routing: its
    # threshold divider and capacitors had no room.)
    "U7":  ("PMUX", {"1": "GND", "2": "+3V3", "3": "+3V3_MB", "4": "GND", "5": "GND", "6": "+3V3_USB",
                     "7": "+3V3", "8": None},
            "3.3 V ideal-diode OR: mikroBUS 3V3 / USB 3.3 V -> +3V3, reverse current blocked both ways"),
    "C1":  ("C1u", two("+3V3_MB", "GND"), "mikroBUS 3V3 input (U7 VIN1)"),
    "U6":  ("LDO33", {"1": "VBUS", "2": "GND", "3": "VBUS", "4": None, "5": "+3V3_USB"},
            "USB VBUS 5 V -> 3.3 V, 500 mA LDO (dropout 120 mV at 100 mA)"),
    "C19": ("C4u7", two("VBUS", "GND"), "VBUS input (USB 2.0: at most 10 uF on VBUS)"),
    "C20": ("C1u", two("+3V3_USB", "GND"), "LDO output"),
    # U7 capacitors at its pins (LM66200 data sheet 9 / 10.1; added 2026-12-11): the USB 3.3 V reaches VIN2 through
    # 84 mm of trace, and the +3V3 bulk capacitor C2 sits 22 mm away at U2 / U3
    "C21": ("C1u", two("+3V3_USB", "GND"), "U7 VIN2 input capacitor, at the pin"),
    "C22": ("C1u", two("+3V3", "GND"), "U7 VOUT capacitor, at the pin"),
    # --- 1.2 V core LDO; switched 3.3 V rail for the FPGA (power-up order) --------------------------------------
    "U2":  ("LDO", {"1": "+3V3", "2": "GND", "3": "+3V3", "4": None, "5": "+1V2"},
            "1.2 V core LDO (VCC 1.14..1.26 V), soft-start 750 us typ"),
    "C2":  ("C4u7", two("+3V3", "GND"), "LDO and load switch input (U2 and U3 side by side), +3V3 bulk"),
    "C3":  ("C1u", two("+1V2", "GND"), "LDO output (stability, >= 1 uF)"),
    "C4":  ("C4u7", two("+1V2", "GND"), "1.2 V bulk near the FPGA (TN-02006 Table 2.2: 4.7 uF)"),
    "U3":  ("LSW", {"1": "+3V3", "2": "GND", "3": "+1V2", "4": "LSW_CT", "5": "+3V3F", "6": "+3V3F"},
            "3.3 V FPGA rail switch: ON = +1V2 (VIH 1.0 V), so SPI_VCCIO1 / VPP_2V5 rise after VCC (DS 4.5)"),
    "C5":  ("C1n", two("LSW_CT", "GND"), "rise time: SR = 0.55 us/(V pF) x 1000 pF + 30 = 580 us/V -> 1.7 V/ms (DS: 0.6..10 V/ms)"),
    "C6":  ("C4u7", two("+3V3F", "GND"), "+3V3F bulk at the switch output (the In2 plane feeds all +3V3F pins)"),
    # FPGA decoupling: 100 nF at every supply pin, 4.7 uF per rail (Lattice FPGA-TN-02006 Table 2.2)
    # (the description names the pin each capacitor is placed next to: see PLACE in gen_pcb.py)
    "C7":  ("C100n", two("+1V2", "GND"), "VCC pin 5"),
    "C8":  ("C100n", two("+1V2", "GND"), "VCC pin 30"),
    "C9": ("C100n", two("+3V3F", "GND"), "VCCIO_0 pin 33"),
    "C10": ("C100n", two("+3V3F", "GND"), "SPI_VCCIO1 pin 22"),
    "C11": ("C100n", two("+3V3F", "GND"), "VPP_2V5 pin 24"),
    "C12": ("C100n", two("+3V3F", "GND"), "VCCIO_2 pin 1"),
    # PLL supply filter (TN-02006 Table 2.2: 100 R + 4.7 uF + 100 nF; SG48 has no GNDPLL pin)
    "R1":  ("R100", two("+1V2", "VCCPLL"), "VCCPLL filter"),
    "C13": ("C4u7", two("VCCPLL", "GND"), "VCCPLL filter"),
    "C14": ("C100n", two("VCCPLL", "GND"), "VCCPLL pin 29"),
    "R2":  ("R1k", two("+3V3F", "LED_PWR_A"), "power LED (on the FPGA 3.3 V rail since rev 2.0)"),
    "D1":  ("LED_R", led("LED_PWR_A", "GND"), "PWR: board powered (+3V3F up, i.e. 3.3 V input and 1.2 V present)"),
    # --- FPGA + clock ---------------------------------------------------------------------------
    "U1":  ("FPGA", {str(k): v for k, v in fpga_nets().items()}, "FPGA"),
    "X1":  ("OSC", {"1": "+3V3F", "2": "GND", "3": "CLK_OSC", "4": "+3V3F"},
            "48 MHz: USB full speed (no2bootloader, user USB designs); /4 = 12 MHz as on iCEBreaker; PLL input pad G0"),
    "C15": ("C100n", two("+3V3F", "GND"), "oscillator VDD"),
    "R3":  ("R22", two("CLK_OSC", "CLK_48M"), "oscillator output series resistor, at X1 (source termination)"),
    # --- configuration flash (SPI controller boot) -----------------------------------------------------
    "U4":  ("FLASH", {"1": "FLASH_SS", "2": "FLASH_MISO", "3": "FLASH_WP_N", "4": "GND",
                      "5": "FLASH_MOSI", "6": "FLASH_SCK", "7": "FLASH_HOLD_N", "8": "+3V3F"},
            "32 Mbit SPI NOR flash: no2bootloader multiboot image (user bitstream at 0x080000), the rest free for user data"),
    "C16": ("C100n", two("+3V3F", "GND"), "flash VCC"),
    "R4":  ("R10k", two("+3V3F", "FLASH_SS"), "SPI_SS pull-up: SPI controller boot from flash (TN-02006 Table 3.1)"),
    "R5":  ("R10k", two("+3V3F", "FLASH_SCK"), "SPI_SCK pull-up (TN-02006 Table 3.1)"),
    "R6":  ("R10k", two("+3V3F", "FLASH_WP_N"), "flash WP# inactive (single-bit SPI only since rev 2.0)"),
    "R7":  ("R10k", two("+3V3F", "FLASH_HOLD_N"), "flash HOLD# inactive"),
    # --- USB 2.0 full speed device (rev 2.0) --------------------------------------------------------------------
    # Type-C receptacle as a USB 2.0 sink: separate 5.1k Rd on CC1 and CC2 (needed for VBUS from C-to-C cables),
    # both D+ (A6/B6) and both D- (A7/B7) contacts joined, SBU unused, shell to GND.  D6 / D7 clamp D+ / D-; R22 / R23
    # bring the FPGA driver up to the USB driver impedance (28..44 ohm); R24 = full-speed
    # pull-up on D+ switched by the FPGA (USB_PU high-Z = detached, so the host re-enumerates after a reboot).
    "J5":  ("USBC", {"A1": "GND", "A12": "GND", "B1": "GND", "B12": "GND", "S1": "GND",
                     "A4": "VBUS", "A9": "VBUS", "B4": "VBUS", "B9": "VBUS",
                     "A5": "USB_CC1", "B5": "USB_CC2", "A6": "USB_DP", "B6": "USB_DP", "A7": "USB_DN", "B7": "USB_DN",
                     "A8": None, "B8": None},
            "USB 2.0 Type-C receptacle (full speed device, 3.3 V logic)"),
    "R25": ("R5k1", two("USB_CC1", "GND"), "CC1 Rd: USB sink"),
    "R26": ("R5k1", two("USB_CC2", "GND"), "CC2 Rd: USB sink"),
    "D6":  ("TVS", two("USB_DP", "GND"), "USB D+ ESD protection (TVS to GND)"),
    "D7":  ("TVS", two("USB_DN", "GND"), "USB D- ESD protection (TVS to GND)"),
    "R22": ("R22", two("USB_DP_F", "USB_DP"), "D+ series resistor at the FPGA"),
    "R23": ("R22", two("USB_DN_F", "USB_DN"), "D- series resistor at the FPGA"),
    "R24": ("R1k5", two("USB_PU", "USB_DP"), "D+ 1.5k full-speed pull-up, switched by FPGA pin %d" % USB_PU_PIN),
    # Pull-downs against the weak pull-ups (11..128 uA) of FPGA pins that are unconfigured or unused by the design
    # (added 2026-12-11): without them D+ / D- can float into the undefined band and the host reports a device.
    # R27 loads the pull-up pin with 3.3 mA when it drives high (VOH stays above 3.0 V); with pin 18 and pin 13
    # pulled up at their maximum D+ stays below 0.4 V, D- (pin 12) below 0.8 V.
    "R27": ("R1k", two("USB_PU", "GND"), "USB_PU pull-down: D+ held low (through R24) unless pin %d drives high" % USB_PU_PIN),
    "R28": ("R10k", two("USB_DN", "GND"), "D- pull-down (with the host's 15k: 6k)"),
    # --- CRESET_B / RELOAD, CDONE and its LEDs -----------------------------------------------------------
    "R8":  ("R10k", two("+3V3F", "CRESET_B"), "CRESET_B pull-up (DS 5.1.2: no internal pull-up)"),
    "C17": ("C100n", two("CRESET_B", "GND"), "power-on delay: CRESET_B rises about 1 ms after +3V3F (DS 4.6)"),
    "R9":  ("R1k", two("CRESET_B", "CRESET_SW"), "RELOAD / pogo pad CRST series resistor (C17 never shorted directly)"),
    "SW2": ("SW", two("CRESET_SW", "GND"), "RELOAD: pulses CRESET_B, the FPGA reloads its bitstream from the flash"),
    "R10": ("R10k", two("+3V3F", "CDONE"), "CDONE pull-up (TN-02006 Table 3.1)"),
    "Q1":  ("NMOS", {"1": "CDONE", "2": "GND", "3": "LED_DONE_K"}, "DONE LED driver (keeps the LED load off CDONE)"),
    "R11": ("R1k", two("+3V3F", "LED_DONE_A"), "DONE LED (1k since 2026-12-14, was 330R: too bright on mikroBUS_gw1nz)"),
    "D2":  ("LED_G", led("LED_DONE_A", "LED_DONE_K"), "DONE: configured, user mode"),
    "R12": ("R1k", two("+3V3F", "LED_RLD_A"), "RLD LED"),
    "D3":  ("LED_Y", led("LED_RLD_A", "CDONE"), "RLD: lit while CDONE is low (reset / loading / no valid bitstream)"),
    # --- user reset -----------------------------------------------------------------------------
    "R13": ("R10k", two("+3V3F", "USER_RST_N"), "user reset pull-up (debounce: 10k x 100nF = 1 ms)"),
    "C18": ("C100n", two("USER_RST_N", "GND"), "user reset debounce"),
    "R14": ("R1k", two("USER_RST_N", "RST_SW"), "user reset discharge (0.1 ms) / button current limit"),
    "SW1": ("SW", two("RST_SW", "GND"), "RESET: user logic reset, active low; held during boot -> DFU bootloader"),
    "R15": ("R1k", two("+3V3F", "LED_RST_A"), "RST LED"),
    "D4":  ("LED_R", led("LED_RST_A", "RST_SW"), "RST: lit while RESET is pressed"),
    # --- user RGB LED on the FPGA's constant-current drivers (no series resistors: SB_RGBA_DRV sets the current) ---
    "D5":  ("LED_RGB", {"1": "+3V3F", "2": "LED_RED", "3": "LED_GREEN", "4": "LED_BLUE"},
            "user RGB LED, common anode on +3V3F (= VCCIO_0, the RGB pins' bank): drive with SB_RGBA_DRV"),
    # --- mikroBUS I2C ---------------------------------------------------------------------------
    "R16": ("R4k7", two("+3V3F", "MB_SCL"), "I2C SCL pull-up"),
    "R17": ("R4k7", two("+3V3F", "MB_SDA"), "I2C SDA pull-up"),
}

# connectors
_rows = connector_rows()
for _ref, _key, _desc in (("J1", "HDR8", "mikroBUS left row (AN..GND)"), ("J2", "HDR8", "mikroBUS right row (PWM..GND)"),
                          ("J3", "HDR10", "user I/O, left column"), ("J4", "HDR10", "user I/O, right column")) + \
        tuple(("TP%d" % k, "TPAD", "pogo pad %s (bootloader programming / recovery)" % _rows["TP%d" % k][0][2])
              for k in range(1, 7)):
    PARTS[_ref] = (_key, {str(p): n for p, n, _ in _rows[_ref]}, _desc)

BOARD = dict(
    title="iCE40UP5K FPGA mikroBUS add-on board (size L)",
    rev="2.0",
    date="2026-12-11",
    company="",
    name_silk="iCE40UP5K FPGA",   # board name: the mikroBUS standard (v2.00, p.12) forbids the word "click" on third-party boards
)
