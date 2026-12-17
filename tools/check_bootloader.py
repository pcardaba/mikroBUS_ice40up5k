"""Check the no2bootloader board patch (bootloader/*.patch) against design.py.

The patch carries two pin constraint files for the bootloader (boot stub and DFU image).  Their pin numbers
must be the ones of design.py (the single source): flash SPI, USB, clock, button, RGB LED.
Exit code 1 on any mismatch.  Run:  python3 tools/check_bootloader.py
"""
import os
import re
import sys
import design

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
PATCH = os.path.join(ROOT, "bootloader", "no2bootloader-mikrobus-ice40up5k.patch")


def expected():
    net_pin = {net: pin for pin, net in design.fpga_nets().items()}
    rgb = {net: pin for pin, net in design.RGB_NETS.items()}
    return {
        "spi_mosi": net_pin["FLASH_MOSI"], "spi_miso": net_pin["FLASH_MISO"], "spi_clk": net_pin["FLASH_SCK"],
        "spi_cs_n": net_pin["FLASH_SS"],
        "usb_dp": design.USB_DP_PIN, "usb_dn": design.USB_DN_PIN, "usb_pu": design.USB_PU_PIN,
        "clk_in": design.OSC_PIN, "btn": design.USER_RST_PIN,
        # RGB0 / RGB1 / RGB2 are fixed pins of the package
        "rgb[0]": 39, "rgb[1]": 40, "rgb[2]": 41,
        "uart_rx": net_pin["MB_TX"], "uart_tx": net_pin["MB_RX"],
    }, rgb


def main():
    exp, rgb = expected()
    bad = 0
    files = {}
    cur = None
    for line in open(PATCH):
        m = re.match(r"\+\+\+ b/(.*)", line)
        if m:
            cur = m.group(1)
            continue
        m = re.match(r"\+set_io\s+(?:-\S+\s+(?:yes\s+)?)*(\S+)\s+(\d+)", line)
        if m and cur and cur.endswith(".pcf"):
            files.setdefault(cur, {})[m.group(1)] = int(m.group(2))
    if len(files) != 2:
        print("expected 2 .pcf files in the patch, found", sorted(files))
        bad += 1
    for f, pins in sorted(files.items()):
        for port, pin in sorted(pins.items()):
            if exp.get(port) != pin:
                print("MISMATCH %s: %s on pin %d, design.py says %s" % (f, port, pin, exp.get(port)))
                bad += 1
        need = set(exp) - {"clk_in", "uart_rx", "uart_tx"} if "stub" in f else set(exp)
        for port in sorted(need - set(pins)):
            print("MISSING %s: %s" % (f, port))
            bad += 1
    # colour order used by the patch: RGB_MAP 12'h021 (stub) and led.c (firmware) assume 39 green, 40 blue, 41 red
    if rgb != {"LED_GREEN": 39, "LED_BLUE": 40, "LED_RED": 41}:
        print("RGB colour order changed in design.py: update RGB_MAP (stub boards.vh) and led.c in the patch")
        bad += 1
    # USB IDs: the patch's device descriptor must use the IDs of design.py (the cockpit looks for them)
    text = open(PATCH).read()
    ids = re.findall(r"^\+\s*\.idVendor\s*=\s*0x([0-9a-fA-F]{4}),\s*\n\+\s*\.idProduct\s*=\s*0x([0-9a-fA-F]{4})", text, re.M)
    if [(int(v, 16), int(p, 16)) for v, p in ids] != [(design.USB_VID, design.USB_PID)]:
        print("USB IDs in the patch %s, design.py says %04x:%04x" % (ids, design.USB_VID, design.USB_PID))
        bad += 1
    print("bootloader patch: %d pcf files, %d mismatches" % (len(files), bad))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
