"""Unit tests of the board pin database, the [pins] checker and the iCE40 board rules (no FPGA tools needed).

Run:  python -m unittest discover fpga/tests
"""
import _env  # noqa: F401  (test settings: first import)
import unittest

from mkbus_ice40up5k import constraints
from mkbus_ice40up5k.board import Board

BOARD = Board()


def check(pins, bits):
    return constraints.check(BOARD, pins, bits)


class BoardTest(unittest.TestCase):
    def test_aliases_resolve_to_the_same_pin(self):
        for ref in ("SCK", "sck", "IOT_45a", "iot_45A", "J1.4", "37", 37, "MB_SCK", "mb_sck"):
            self.assertEqual(BOARD.pin(ref).fpga_pin, 37, ref)
        for ref in ("LED_R", "led_red", "RGB2", "41"):
            self.assertEqual(BOARD.pin(ref).name, "LED_R", ref)
        for ref in ("USB_DP", "usb_dp_f", "13"):
            self.assertEqual(BOARD.pin(ref).name, "USB_DP", ref)

    def test_pin_count_and_uniqueness(self):
        # CLK, RESET, 11 mikroBUS, 16 header, 3 USB, 4 flash, 3 LED
        self.assertEqual(len(BOARD.pins), 39)
        self.assertEqual(len({p.fpga_pin for p in BOARD.pins}), 39)
        self.assertEqual(sum(p.group == "header" for p in BOARD.pins), 16)

    def test_no_dedicated_pins_exposed(self):
        # CDONE, CRESET_B and the supply pins stay out of the user pins
        for pkg in (1, 5, 7, 8, 22, 24, 29, 30, 33):
            with self.assertRaises(KeyError):
                BOARD.pin(pkg)
        for ref in ("J4.1", "J4.2", "J3.10", "J1.1"):          # 3V3, GND, GND, AN: not user pins
            with self.assertRaises(KeyError):
                BOARD.pin(ref)

    def test_unknown_pin(self):
        with self.assertRaises(KeyError):
            BOARD.pin("IOT_99z")

    def test_board_facts(self):
        self.assertEqual(BOARD.usb_id, "1209:0001")
        self.assertTrue(BOARD.pin("CLK").pll_pad)
        self.assertEqual(BOARD.pin("SCK").global_input, "G1")
        self.assertEqual({p.name for p in BOARD.pins if p.i3c}, {"IOT_37a", "IOT_36b"})
        self.assertEqual({p.name: p.rgb for p in BOARD.pins if p.rgb}, {"LED_G": "RGB0", "LED_B": "RGB1", "LED_R": "RGB2"})


class CheckTest(unittest.TestCase):
    def test_ok_with_options(self):
        r = check({"clk": "CLK", "btn": {"pin": "J3.1", "pullup": "10k"}, "led": {"pin": "J3.2", "pull": "none"}},
                  {"clk": "input", "btn": "input", "led": "output"})
        self.assertEqual(r.errors, [])
        pcf = constraints.pcf_text(BOARD, r)
        self.assertIn("set_io -pullup yes -pullup_resistor 10K btn 19", pcf)
        self.assertIn("set_io led 20", pcf)
        self.assertIn("set_io clk 35", pcf)                     # board default: no pull-up on the oscillator

    def test_default_pullup_and_board_pullups(self):
        r = check({"a": "J3.3", "b": "SCL"}, {"a": "inout", "b": "inout"})
        pcf = constraints.pcf_text(BOARD, r)
        self.assertIn("set_io -pullup yes a 21", pcf)           # user pins: weak pull-up by default
        self.assertIn("set_io b 44", pcf)                       # SCL has 4.7k on the board

    def test_bad_option_value_and_name(self):
        r = check({"led": {"pin": "J3.1", "pullup": "47k", "drive": 12}}, {"led": "output"})
        self.assertEqual(len(r.errors), 2, r.errors)

    def test_option_spellings(self):
        for v in ("3.3k", "3k3", "3P3K", "3.3K"):
            r = check({"a": {"pin": "J3.1", "pullup": v}}, {"a": "input"})
            self.assertEqual(r.errors, [], v)
            self.assertIn("-pullup_resistor 3P3K", constraints.pcf_text(BOARD, r))

    def test_pullup_without_pull_is_dropped(self):
        r = check({"a": {"pin": "J3.1", "pull": "none", "pullup": "10k"}}, {"a": "input"})
        self.assertEqual(r.errors, [])
        self.assertTrue(any("no effect" in w for w in r.warnings), r.warnings)
        self.assertNotIn("pullup", constraints.pcf_text(BOARD, r))

    def test_output_on_input_only_pin(self):
        r = check({"x": "RESET"}, {"x": "output"})
        self.assertTrue(any("input only" in e for e in r.errors), r.errors)

    def test_input_on_led_pin(self):
        r = check({"x": "LED_G"}, {"x": "input"})
        self.assertTrue(any("LED driver output" in e for e in r.errors), r.errors)

    def test_pin_used_twice(self):
        r = check({"a": "SCK", "b": "IOT_45a"}, {"a": "input", "b": "input"})
        self.assertTrue(any("assigned twice" in e for e in r.errors), r.errors)

    def test_missing_input_lists_free_pins(self):
        r = check({"a": "SCK"}, {"a": "input", "b": "input"})
        self.assertTrue(any("input(s) without a pin" in e and "b = { tie = 0 }" in e and "MISO" in e and ", SCK," not in e
                            and "LED_R" not in e for e in r.errors), r.errors)
        self.assertEqual(r.unconnected, [])

    def test_extra_entry_is_a_warning(self):
        r = check({"a": "SCK", "ghost": "MISO"}, {"a": "input"})
        self.assertEqual(r.errors, [])
        self.assertEqual(len(r.warnings), 1)

    def test_bus_list_follows_port_lsb(self):
        bits = {"d[4]": "output", "d[5]": "output"}
        r = check({"d": ["J3.1", {"pin": "J3.2", "pullup": "6.8k"}]}, bits)
        self.assertEqual(r.errors, [])
        pcf = constraints.pcf_text(BOARD, r)
        self.assertIn("set_io -pullup yes d[4] 19", pcf)
        self.assertIn("set_io -pullup yes -pullup_resistor 6P8K d[5] 20", pcf)

    def test_port_bits_from_netlist(self):
        net = {"modules": {"top": {"ports": {
            "clk": {"direction": "input", "bits": [2]},
            "led": {"direction": "output", "bits": [3, 4, 5]},
            "x": {"direction": "output", "bits": [6, 7], "offset": 1}}}}}
        self.assertEqual(constraints.port_bits(net, "top"),
                         {"clk": "input", "led[0]": "output", "led[1]": "output", "led[2]": "output",
                          "x[1]": "output", "x[2]": "output"})


# a top level as Yosys writes it: sel is [0:1] (ascending), q is [7:4]
NET = {"modules": {"top": {"ports": {
    "clk": {"direction": "input", "bits": [2]},
    "rst_n": {"direction": "input", "bits": [3]},
    "sel": {"direction": "input", "bits": [4, 5], "upto": 1},
    "q": {"direction": "output", "bits": [6, 7, 8, 9], "offset": 4},
    "io": {"direction": "inout", "bits": [10, 11]},
    "dbg": {"direction": "output", "bits": [12]}}}}}
BITS = constraints.port_bits(NET, "top")


class UnconnectedTest(unittest.TestCase):
    PINS = {"clk": "CLK", "rst_n": {"tie": 1}, "sel": ["J3.1", {"tie": 0}], "q[4]": "J3.2", "q[6]": "J3.3", "io": ["SDA", "SCL"]}

    def test_bit_names(self):
        self.assertEqual(constraints.bit_names("sel", NET["modules"]["top"]["ports"]["sel"]), ["sel[1]", "sel[0]"])   # [0:1]: MSB first
        self.assertEqual(constraints.bit_names("q[5]", {"bits": [7], "offset": 5}), ["q[5]"])      # split off by splitnets
        self.assertEqual(constraints.bit_names("s", {"bits": [7], "offset": 3}), ["s[3]"])         # [3:3] s

    def test_outputs_left_out_and_ties(self):
        r = check(self.PINS, BITS)
        self.assertEqual(r.errors, [])
        self.assertEqual(r.unconnected, ["q[5]", "q[7]", "dbg"])
        self.assertEqual([(t.bit, t.value) for t in r.ties], [("rst_n", 1), ("sel[1]", 0)])     # list entry: from the port's LSB
        self.assertTrue(any("q[5], q[7], dbg without a pin: not connected" in w for w in r.warnings), r.warnings)
        pcf = constraints.pcf_text(BOARD, r)
        self.assertNotIn("rst_n", pcf)
        self.assertNotIn("q[5]", pcf)
        self.assertIn("set_io -pullup yes sel[0] 19", pcf)

    def test_tie_errors(self):
        r = check({"clk": "CLK", "rst_n": {"tie": 2}, "sel": [{"tie": 0, "pin": "J3.1"}, {"tie": True}],
                   "dbg": {"tie": 0}, "q[4]": {"tie": 1}}, BITS)
        text = "\n".join(r.errors)
        self.assertIn("rst_n: tie = 2 not allowed", text)
        self.assertIn("sel[0]: tie = ... is instead of a pin", text)
        self.assertIn("sel[1]: tie = True not allowed", text)
        self.assertIn("dbg is an output: only an input can be tied", text)
        self.assertIn("q[4] is an output", text)
        r = check({"clk": "CLK", "rst_n": "RESET", "sel": ["J3.1", "J3.2"], "sel[0]": {"tie": 1}}, BITS)
        self.assertTrue(any("port sel[0] is assigned twice: board pin IOB_29b and tie = 1" in e for e in r.errors), r.errors)

    def test_input_left_out_is_an_error(self):
        r = check({"clk": "CLK", "sel": ["J3.1", {"tie": 0}]}, BITS)
        self.assertTrue(any(e.startswith("input(s) without a pin in [pins]: rst_n.") and "rst_n = { tie = 0 }" in e
                            for e in r.errors), r.errors)

    def test_yosys_trim(self):
        r = check(self.PINS, BITS)
        self.assertEqual(constraints.yosys_trim(r, NET, "top"), [
            "splitnets -ports top/w:q top/w:sel",
            "delete -port top/w:q\\[5\\] top/w:q\\[7\\] top/w:dbg top/w:rst_n top/w:sel\\[1\\]",
            "cd top", "connect -set rst_n 1'1", "connect -set sel[1] 1'0", "cd .."])
        full = check({"clk": "CLK", "rst_n": "RESET", "sel": ["J3.1", "J3.2"], "q": ["J3.3", "J3.4", "J3.5", "J3.6"],
                      "io": ["SDA", "SCL"], "dbg": "J3.7"}, BITS)
        self.assertEqual(constraints.yosys_trim(full, NET, "top"), [])         # every port has a pin: nothing changes

    def test_fix_split_ports(self):
        net = {"modules": {"top": {"ports": {"q[5]": {"direction": "output", "bits": [3], "offset": 5}, "led": {"direction": "output", "bits": [4]}},
                                   "netnames": {"q[5]": {"bits": [3], "offset": 5}}}}}
        self.assertTrue(constraints.fix_split_ports(net, "top"))
        self.assertEqual(net["modules"]["top"]["ports"]["q[5]"], {"direction": "output", "bits": [3]})
        self.assertEqual(constraints.port_bits(net, "top"), {"q[5]": "output", "led": "output"})
        self.assertFalse(constraints.fix_split_ports(net, "top"))


def netlist(cells, ports):
    """A synthesized top level: ports {name: (direction, bit)}, cells {name: (type, {port: [bits]})}."""
    return {"modules": {"top": {
        "ports": {n: {"direction": d, "bits": [b]} for n, (d, b) in ports.items()},
        "cells": {n: {"type": t, "connections": c} for n, (t, c) in cells.items()}}}}


class BoardRulesTest(unittest.TestCase):
    def rules(self, pins, ports, cells):
        bits = {n: d for n, (d, _) in ports.items()}
        r = check(pins, bits)
        self.assertEqual(r.errors, [])
        constraints.check_board_rules(BOARD, r, netlist(cells, ports), "top")
        return r.errors

    def test_led_needs_the_driver(self):
        ports = {"r": ("output", 2), "g": ("output", 3), "b": ("output", 4)}
        e = self.rules({"r": "LED_R", "g": "LED_G", "b": "LED_B"}, ports, {})
        self.assertEqual(len(e), 3, e)
        self.assertIn("no series resistor", e[0])
        drv = {"u": ("SB_RGBA_DRV", {"RGB0": [3], "RGB1": [4], "RGB2": [2]})}
        self.assertEqual(self.rules({"r": "LED_R", "g": "LED_G", "b": "LED_B"}, ports, drv), [])
        e = self.rules({"r": "LED_G", "g": "LED_R", "b": "LED_B"}, ports, drv)           # colours swapped
        self.assertTrue(any("put it on LED_G" in x for x in e), e)

    def test_driver_output_on_a_plain_pin(self):
        ports = {"r": ("output", 2)}
        e = self.rules({"r": "J3.1"}, ports, {"u": ("SB_RGBA_DRV", {"RGB2": [2]})})
        self.assertTrue(any("can only go to pin LED_R" in x for x in e), e)

    def test_pll_pins(self):
        ports = {"clk": ("input", 2), "sck": ("input", 3)}
        pad = {"p": ("SB_PLL40_PAD", {"PACKAGEPIN": [2]})}
        self.assertEqual(self.rules({"clk": "CLK", "sck": "SCK"}, ports, pad), [])
        e = self.rules({"clk": "J3.1", "sck": "SCK"}, ports, pad)
        self.assertTrue(any("PLL input pad is pin CLK" in x for x in e), e)
        e = self.rules({"clk": "CLK", "sck": "SCK"}, ports, {"p": ("SB_PLL40_CORE", {"REFERENCECLK": [2]})})
        self.assertTrue(any("SB_PLL40_PAD" in x for x in e), e)
        e = self.rules({"clk": "CLK", "sck": "SCK"}, ports, {"p": ("SB_PLL40_2F_PAD", {"PACKAGEPIN": [2]})})
        self.assertTrue(any("output B takes the input path" in x for x in e), e)
        self.assertEqual(self.rules({"clk": "CLK", "sck": "J3.1"}, ports, {"p": ("SB_PLL40_2F_PAD", {"PACKAGEPIN": [2]})}), [])

    def test_i3c_pads(self):
        ports = {"a": ("inout", 2)}
        cell = {"u": ("SB_IO_I3C", {"PACKAGE_PIN": [2]})}
        self.assertEqual(self.rules({"a": "J3.4"}, ports, cell), [])
        self.assertTrue(self.rules({"a": "J3.1"}, ports, cell))

    def test_features(self):
        f = constraints.io_features(BOARD.pin("CLK"))
        self.assertTrue(f["gclk"][0] and f["pll"][0])
        f = constraints.io_features(BOARD.pin("LED_R"))
        self.assertFalse(f["ddr"][0])
        self.assertTrue(f["rgb"][0])
        self.assertTrue(constraints.io_features(BOARD.pin("J3.5"))["i3c"][0])
        self.assertEqual(set(constraints.FEATURES), set(f))


if __name__ == "__main__":
    unittest.main()
