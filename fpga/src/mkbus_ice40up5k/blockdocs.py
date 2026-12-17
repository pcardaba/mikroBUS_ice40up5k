"""Practical documentation of the hard blocks shown on the cockpit's Blocks page.

One entry per block of blocks.CATALOGUE: what the block does, typical uses, every pin of the
primitive (names as in Yosys' iCE40 cell library, checked by the tests), the main settings, what
works with the open-source tools on this board, and the Lattice documents to read.  Facts marked
"tested" were checked by building with Yosys / nextpnr-ice40 / icepack (YoWASP, Yosys 0.71, nextpnr
0.11); nothing here has been checked on hardware yet unless said so.

Each entry:
    what      paragraphs: what it does and how, in plain words
    uses      typical uses
    pins      (port, "in"/"out", description); buses written as in the primitive: ADDRESS[13:0]
    settings  (parameter, values, description)
    notes     limits, board specifics, open-source tool support
    links     (label, url)
    pinsets   "sbio" / "i3c": the API adds the board pins that can take the block
    timing    (merged from TIMING) pin row -> (kind, clock, note): how an input may be driven
    rules     (merged from RULES) the wiring rules that avoid the usual mistakes, shown first
"""
from __future__ import annotations

# Lattice publishes its technical notes on the product page (Documentation tab); the data sheet has a fixed link.
PRODUCT = "https://www.latticesemi.com/Products/FPGAandCPLD/iCE40UltraPlus"
DATASHEET = ("FPGA-DS-02008 iCE40 UltraPlus Family Data Sheet", "https://www.latticesemi.com/view_document?document_id=51968")


def _doc(code: str, title: str, section: str = "") -> tuple:
    """A Lattice technical note, by number and title (download: iCE40 UltraPlus page, Documentation)."""
    return "%s %s%s" % (code, title, (", " + section) if section else ""), PRODUCT


TECHLIB = "FPGA-TN-02026", "iCE40 Technology Library"
PLLGUIDE = "FPGA-TN-02052", "iCE40 sysCLOCK PLL Design and Usage Guide"
OSCGUIDE = "FPGA-TN-02008", "iCE40 Oscillator Usage Guide"
SPRAMGUIDE = "FPGA-TN-02022", "iCE40 SPRAM Usage Guide"
MEMGUIDE = "FPGA-TN-02002", "Memory Usage Guide for iCE40 Devices"
DSPGUIDE = "FPGA-TN-02007", "DSP Function Usage Guide for iCE40 Devices"
I2CSPI = "FPGA-TN-02011", "Advanced iCE40 I2C and SPI Hardened IP User Guide"
ICESTORM = ("Project IceStorm: UltraPlus features (open-source documentation of the bitstream)",
            "https://prjicestorm.readthedocs.io/en/latest/ultraplus.html")

_IO_NOTE = ("Every user pin of the board has an SB_IO except the LED driver pins (LED_R / LED_G / LED_B). With a plain "
            "Verilog port, nextpnr puts one there by itself; instantiate it for registers at the pin, DDR or tri-state.")

DOCS = {
    # -----------------------------------------------------------------------------------------
    "pll": dict(
        what=[
            "The PLL (phase-locked loop) makes a new clock from a reference clock, here the board's 48 MHz oscillator on "
            "pin CLK. Inside, a fast oscillator (the VCO, 533 to 1066 MHz) is locked to the reference divided by DIVR+1; "
            "the output is the VCO divided by 2^DIVQ. The generator searches the dividers for the frequency you ask, as "
            "IceStorm's icepll does: multiples of 3 MHz are usually exact, other frequencies are the closest the dividers allow.",
            "On this board the PLL takes its clock straight from the pad of pin CLK (SB_PLL40_PAD): the top-level port on "
            "CLK goes to the PLL's PACKAGEPIN and to nothing else. The two-output version (SB_PLL40_2F_PAD) adds a second "
            "output, e.g. half the frequency, in step with the first; it takes the input path of pin 37 (mikroBUS SCK).",
            "LOCK goes high once the output is stable. Keep the logic that uses the PLL clock in reset until then.",
        ],
        uses=[
            "A faster clock for the logic (e.g. 96 MHz) or a frequency the 48 MHz cannot divide to (25.125 MHz for VGA).",
            "Two clocks in a fixed 2:1 ratio (two-output PLL), e.g. a fast serializer and its word clock.",
        ],
        pins=[
            ("PACKAGEPIN", "in", "The PLL input pad: the top-level port on pin CLK (48 MHz). Nothing else may use that port."),
            ("PLLOUTGLOBAL", "out", "The output clock on a global network: use this one for logic."),
            ("PLLOUTCORE", "out", "The same clock on general routing (for a few loads, or to leave the chip on a pin)."),
            ("LOCK", "out", "1 when the PLL is locked. Asynchronous to every clock."),
            ("RESETB", "in", "Reset, active LOW: 0 stops the PLL and its outputs; 1 runs it."),
            ("BYPASS", "in", "1: the input clock goes straight to the output (no PLL). Tie to 0."),
            ("EXTFEEDBACK", "in", "External feedback (FEEDBACK_PATH = \"EXTERNAL\"): not used, tie to 0."),
            ("DYNAMICDELAY[7:0]", "in", "Fine delay of the feedback / output in dynamic mode: not used, tie to 0."),
            ("LATCHINPUTVALUE", "in", "Low-power mode: holds the output while the PLL sleeps (ENABLE_ICEGATE). Tie to 0."),
            ("SDI", "in", "Test interface: tie to 0."),
            ("SCLK", "in", "Test interface: tie to 0."),
            ("SDO", "out", "Test interface: leave open."),
        ],
        settings=[
            ("DIVR", "0 .. 15", "Reference divider minus 1: phase detector = fin / (DIVR+1), 10 .. 133 MHz."),
            ("DIVF", "0 .. 127", "Feedback divider minus 1: VCO = fin x (DIVF+1) / (DIVR+1), 533 .. 1066 MHz (SIMPLE feedback)."),
            ("DIVQ", "1 .. 6", "Output divider: fout = VCO / 2^DIVQ."),
            ("FILTER_RANGE", "1 .. 6", "Loop filter, from the phase-detector frequency (the generator sets it)."),
            ("FEEDBACK_PATH", "\"SIMPLE\", \"DELAY\", \"PHASE_AND_DELAY\", \"EXTERNAL\"", "SIMPLE: the usual choice."),
            ("PLLOUT_SELECT", "\"GENCLK\", \"GENCLK_HALF\", \"SHIFTREG_0deg\", \"SHIFTREG_90deg\"", "What the output gives: the PLL "
             "clock, half of it, or quadrature clocks (PHASE_AND_DELAY feedback)."),
        ],
        notes=[
            "Limits (data sheet, sysCLOCK PLL): input 10 to 133 MHz, VCO 533 to 1066 MHz, output 16 to 275 MHz. The "
            "logic itself rarely runs faster than about 50 to 100 MHz: check the timing on the Build page.",
            "Open-source tools (tested by building): SB_PLL40_PAD and SB_PLL40_2F_PAD on pin CLK place and route; nextpnr "
            "works out the frequency of the PLL outputs from the 48 MHz of pin CLK. Tested: SB_PLL40_CORE does not place "
            "while pin CLK is used as an input; a PLL on any other pin than CLK is refused; a two-output PLL with SCK used as "
            "an input is refused. The build checks all three with a clear message.",
            "The PLL has no simulation model in the open-source library: the generated wrapper contains an ideal one "
            "(frequency, lock after 100 input clocks, reset).",
            "The bootloader runs its USB logic at 48 MHz from this PLL; your design gets the whole FPGA, PLL included.",
        ],
        links=[_doc(*PLLGUIDE), _doc(*TECHLIB, "SB_PLL40_PAD"), DATASHEET],
    ),
    # -----------------------------------------------------------------------------------------
    "hfosc": dict(
        what=["An oscillator inside the FPGA, 48 MHz nominal, divided by 1, 2, 4 or 8 (48, 24, 12, 6 MHz). It needs no "
              "pin, and can be switched off to save power. Its accuracy is only +-10 %: good for timers, LED blinking, "
              "a soft CPU; not for a UART at high speed, audio or USB, which need the board oscillator (pin CLK)."],
        uses=["A clock for a design that does not need an exact frequency.",
              "A second, independent clock (e.g. to keep a watchdog running when the main clock stops)."],
        pins=[
            ("CLKHFPU", "in", "Power-up: 1 powers the oscillator. Set it 100 us before CLKHFEN (or tie both to 1)."),
            ("CLKHFEN", "in", "Enable: 1 lets the clock out, 0 stops the output."),
            ("CLKHF", "out", "The clock (48 / 24 / 12 / 6 MHz)."),
            ("TRIM0 .. TRIM9", "in", "Frequency trim (TRIM_EN = \"0b1\"): not used, leave open."),
        ],
        settings=[("CLKHF_DIV", "\"0b00\", \"0b01\", \"0b10\", \"0b11\"", "48, 24, 12 or 6 MHz."),
                  ("TRIM_EN", "\"0b0\", \"0b1\"", "Enables the TRIM inputs; keep \"0b0\".")],
        notes=["The output starts about 100 us after power-up (data sheet): logic clocked by it starts later than the rest.",
               "Open-source tools (tested): nextpnr knows the frequency of CLKHF from CLKHF_DIV and times the logic at it.",
               "No simulation model in the open-source library: the generated wrapper carries an ideal one."],
        links=[_doc(*OSCGUIDE), _doc(*TECHLIB, "SB_HFOSC"), DATASHEET],
    ),
    "lfosc": dict(
        what=["A low-power oscillator inside the FPGA at 10 kHz (wide tolerance). It uses very little power and keeps "
              "running when everything else is stopped."],
        uses=["Slow timers (seconds, minutes), a heartbeat LED, wake-up logic of a low-power design."],
        pins=[("CLKLFPU", "in", "Power-up: 1 powers the oscillator (100 us before CLKLFEN)."),
              ("CLKLFEN", "in", "Enable: 1 lets the clock out."),
              ("CLKLF", "out", "The 10 kHz clock.")],
        settings=[],
        notes=["Open-source tools (tested): nextpnr times the logic on CLKLF at 10 kHz by itself.",
               "No simulation model in the open-source library: the generated wrapper carries an ideal one."],
        links=[_doc(*OSCGUIDE), _doc(*TECHLIB, "SB_LFOSC")],
    ),
    "SB_GB": dict(
        what=["Puts a signal on one of the 8 global networks of the FPGA: a low-skew wire that reaches every logic cell. "
              "nextpnr already puts the clocks there by itself, and the high fan-out resets and enables when it can."],
        uses=["A reset or clock enable that drives thousands of flip-flops.", "A clock made in logic (better avoided: "
              "use a clock enable instead)."],
        pins=[("USER_SIGNAL_TO_GLOBAL_BUFFER", "in", "The signal to distribute."),
              ("GLOBAL_BUFFER_OUTPUT", "out", "The same signal on a global network.")],
        settings=[],
        notes=["The global inputs of the board (pins of the Pins page marked G0, G1, G3, G6) enter a global network directly."],
        links=[_doc(*TECHLIB, "SB_GB")],
    ),
    # -----------------------------------------------------------------------------------------
    "rgb": dict(
        what=["The UltraPlus has three constant-current sinks for an RGB LED, on pins 39, 40 and 41. The board's LED D5 "
              "is wired to them with its anode on 3.3 V and NO series resistor: the driver sets the current, from 2 to 24 mA "
              "per colour. A colour is on while its PWM input is 1; switch it on and off fast (PWM) to dim it or mix colours.",
              "On this board RGB0 is green, RGB1 blue and RGB2 red (the generated wrapper takes care of it)."],
        uses=["Status of your design (colours, blinking).", "Colour mixing with three PWM signals."],
        pins=[
            ("CURREN", "in", "1: powers the current reference. Tie to 1 (or switch both enables together)."),
            ("RGBLEDEN", "in", "1: enables the three outputs."),
            ("RGB0PWM", "in", "1: RGB0 sinks its current (green LED on)."),
            ("RGB1PWM", "in", "1: RGB1 sinks its current (blue LED on)."),
            ("RGB2PWM", "in", "1: RGB2 sinks its current (red LED on)."),
            ("RGB0", "out", "To the top-level port on pin LED_G."),
            ("RGB1", "out", "To the top-level port on pin LED_B."),
            ("RGB2", "out", "To the top-level port on pin LED_R."),
        ],
        settings=[
            ("CURRENT_MODE", "\"0b0\", \"0b1\"", "\"0b0\": 4 mA steps (full current); \"0b1\": 2 mA steps (half current)."),
            ("RGB0_CURRENT, RGB1_CURRENT, RGB2_CURRENT", "\"0b000000\" .. \"0b111111\"", "Number of ones = number of current "
             "steps (0 to 6): \"0b000001\" = 2 mA in half-current mode, \"0b000011\" = 4 mA."),
        ],
        notes=["2 to 4 mA is bright enough for this LED (its maximum is 25 mA): the wrapper sets half-current mode.",
               "The blue LED (about 2.9 V at 5 mA) leaves little voltage for the driver at 3.3 V: it lights, its current is "
               "just less exact.",
               "The build refuses a plain output on LED_R / LED_G / LED_B (it would drive the LED with no current limit), and "
               "an RGB output on the wrong colour's pin (tested: nextpnr alone accepts both).",
               "For blinking and breathing without logic, feed the PWM inputs from SB_LEDDA_IP."],
        links=[_doc(*TECHLIB, "SB_RGBA_DRV"), DATASHEET],
    ),
    "warmboot": dict(
        what=["SB_WARMBOOT makes the FPGA load a new configuration from the flash, chosen among four images (S1, S0), as if "
              "RELOAD had been pressed, but without the boot stub reading the button. On this board the flash holds the "
              "bootloader's multiboot layout: image 0 the boot stub, image 1 the USB bootloader, image 2 your design, "
              "image 3 a second design slot.",
              "So a design can start the USB bootloader by itself: no button to press before programming."],
        uses=["Program without buttons: a command received on USB / UART, or a long press of a button, starts the bootloader.",
              "Switch between two designs stored in the flash."],
        pins=[("BOOT", "in", "1: reload now (the design stops at once)."),
              ("S1", "in", "Image number, high bit (image 1 = bootloader: S1 = 0, S0 = 1)."),
              ("S0", "in", "Image number, low bit.")],
        settings=[],
        notes=["Tested by building only. The boot stub of no2bootloader uses SB_WARMBOOT in the same way to start the "
               "bootloader (image 1) or the user design (image 2).",
               "The write protection of the bootloader area set by the stub at power-up stays on: a warm boot does not "
               "power-cycle the flash."],
        links=[_doc(*TECHLIB, "SB_WARMBOOT"), ("bootloader/README.md (flash layout)", "../bootloader/README.md")],
    ),
    # -----------------------------------------------------------------------------------------
    "memory": dict(
        what=["Two kinds of RAM blocks: 30 block RAMs (EBR) of 4 kbit with one write and one read port (256 x 16 to 2048 x 2 "
              "bits each), which may be initialised by the bitstream; and 4 single-port RAMs (SPRAM) of 256 kbit "
              "(16384 x 16 bits), much larger but without initial contents. The Memory page writes plain Verilog that Yosys "
              "maps onto them."],
        uses=["Buffers, FIFOs, tables (EBR); frame buffers, sample memories, soft CPU memory (SPRAM)."],
        pins=[], settings=[],
        notes=["A true dual-port memory (two read / write ports) does not fit the iCE40 RAM blocks: Yosys builds it from logic."],
        links=[_doc(*MEMGUIDE), _doc(*SPRAMGUIDE)],
    ),
    "SB_SPRAM256KA": dict(
        what=["256 kbit of single-port RAM: 16384 words of 16 bits, one address for read and write, one clock. The data "
              "comes out one clock after the address. A write mask writes 4-bit nibbles separately. It has low-power "
              "modes: standby, sleep (contents kept) and power-off (contents lost)."],
        uses=["Large buffers: a frame buffer, audio samples, the memory of a soft CPU (128 kB in all with the four)."],
        pins=[
            ("ADDRESS[13:0]", "in", "Word address."),
            ("DATAIN[15:0]", "in", "Data to write."),
            ("MASKWREN[3:0]", "in", "Write enable per nibble: bit 0 for DATAIN[3:0] ... bit 3 for DATAIN[15:12]."),
            ("WREN", "in", "1: write (the nibbles of MASKWREN), 0: read."),
            ("CHIPSELECT", "in", "1: the RAM works; 0: nothing happens (lower power)."),
            ("CLOCK", "in", "The clock: address, data and enables are taken on its rising edge."),
            ("STANDBY", "in", "1: standby (low power, contents kept, no access)."),
            ("SLEEP", "in", "1: sleep (lower power, contents kept, output 0)."),
            ("POWEROFF", "in", "Active LOW: 0 switches the RAM off and loses its contents. Tie to 1."),
            ("DATAOUT[15:0]", "out", "Read data, one clock after the address."),
        ],
        settings=[],
        notes=["No initial contents: the RAM holds random data after power-up (fill it from your design).",
               "The Memory page generates it from plain Verilog (implementation SPRAM); Yosys combines several blocks for "
               "wider or deeper memories."],
        links=[_doc(*SPRAMGUIDE), _doc(*TECHLIB, "SB_SPRAM256KA")],
    ),
    "SB_MAC16": dict(
        what=["A DSP block: a 16 x 16 multiplier (or two 8 x 8) followed by a 32-bit adder / accumulator, with optional "
              "registers at the inputs, after the multiplier and at the output. Yosys puts the multiplications of your "
              "Verilog (a * b) into these blocks by itself (synth_ice40 -dsp, used by the build)."],
        uses=["Filters (FIR), mixers, multiply-accumulate loops; fast multiplication without logic cells."],
        pins=[
            ("CLK", "in", "Clock of the internal registers."),
            ("CE", "in", "Clock enable of the registers."),
            ("A[15:0]", "in", "Operand A (top 16 bits of the multiplier)."),
            ("B[15:0]", "in", "Operand B."),
            ("C[15:0]", "in", "Upper adder input (accumulator modes)."),
            ("D[15:0]", "in", "Lower adder input (accumulator modes)."),
            ("AHOLD, BHOLD, CHOLD, DHOLD", "in", "1: keep the input registers."),
            ("IRSTTOP, IRSTBOT", "in", "Reset of the input / pipeline registers (top / bottom half)."),
            ("ORSTTOP, ORSTBOT", "in", "Reset of the output registers."),
            ("OLOADTOP, OLOADBOT", "in", "Load the accumulator from C / D."),
            ("ADDSUBTOP, ADDSUBBOT", "in", "0: add, 1: subtract."),
            ("OHOLDTOP, OHOLDBOT", "in", "1: keep the output registers."),
            ("CI, ACCUMCI, SIGNEXTIN", "in", "Carry and sign from a neighbouring block (cascades)."),
            ("O[31:0]", "out", "Result."),
            ("CO, ACCUMCO, SIGNEXTOUT", "out", "Carry and sign to a neighbouring block."),
        ],
        settings=[("A_SIGNED, B_SIGNED", "0, 1", "Signed operands."),
                  ("MODE_8x8", "0, 1", "Two 8 x 8 multipliers instead of one 16 x 16."),
                  ("TOPOUTPUT_SELECT, BOTOUTPUT_SELECT", "0 .. 3", "What reaches O: adder, accumulator register, multiplier...")],
        notes=["Write multiplications in Verilog and let Yosys map them; instantiate SB_MAC16 only for the accumulator / "
               "cascade modes. The DSP function usage guide lists every mode."],
        links=[_doc(*DSPGUIDE), _doc(*TECHLIB, "SB_MAC16")],
    ),
    # -----------------------------------------------------------------------------------------
    "SB_IO": dict(
        what=["The I/O cell of a pin: input buffer, output buffer with an enable (tri-state), and registers right at the "
              "pin for the input, the output and the enable. DDR mode sends or captures two bits per clock (one on each "
              "edge). PIN_TYPE chooses the combination."],
        uses=["Registers at the pin: the same delay on every bit of a bus (tight timing to an external chip).",
              "DDR: twice the data rate on one pin; a clock forwarded to a pin with no skew.",
              "Tri-state and bidirectional pins (a data bus, an open-drain line)."],
        pins=[
            ("PACKAGE_PIN", "inout", "The top-level port on the pin."),
            ("D_OUT_0", "in", "Output data (DDR: sent on the rising edge of OUTPUT_CLK)."),
            ("D_OUT_1", "in", "DDR output data sent on the falling edge."),
            ("OUTPUT_ENABLE", "in", "1: the pin drives; 0: high impedance (tri-state PIN_TYPE only)."),
            ("D_IN_0", "out", "Input data (DDR: captured on the rising edge of INPUT_CLK)."),
            ("D_IN_1", "out", "DDR input data captured on the falling edge."),
            ("INPUT_CLK", "in", "Clock of the input registers."),
            ("OUTPUT_CLK", "in", "Clock of the output and enable registers."),
            ("CLOCK_ENABLE", "in", "Clock enable of the I/O registers (1 if unused)."),
            ("LATCH_INPUT_VALUE", "in", "1: hold the input value (low-power mode). Tie to 0."),
        ],
        settings=[("PIN_TYPE", "6 bits: [5:2] output, [1:0] input", "6'b0110_01 plain output / input, 6'b1010_01 tri-state, "
                   "6'b0101_00 registered output and input, 6'b0100_00 DDR output and DDR input."),
                  ("PULLUP", "1'b0, 1'b1", "Weak pull-up (the Pins page sets it for plain ports)."),
                  ("NEG_TRIGGER", "1'b0, 1'b1", "Registers on the falling edge.")],
        notes=[_IO_NOTE, "A port that goes to an SB_IO you instantiate keeps its pin from the Pins page as usual."],
        links=[_doc(*TECHLIB, "SB_IO"), ("Project IceStorm: I/O tile", "https://prjicestorm.readthedocs.io/en/latest/io_tile.html")],
        pinsets="sbio",
    ),
    "SB_IO_I3C": dict(
        what=["An SB_IO with two pull-ups the design can switch on and off while running: the strong I3C pull-up and a weak "
              "one. Only two pads have it: IOT_37a and IOT_36b (J3.4 and J3.5)."],
        uses=["An I2C / I3C bus on J3.4 / J3.5 without external pull-up resistors.", "A line whose pull-up you switch."],
        pins=[
            ("PACKAGE_PIN", "inout", "The top-level port on J3.4 or J3.5."),
            ("PU_ENB", "in", "Active LOW: 0 switches the I3C pull-up on."),
            ("WEAK_PU_ENB", "in", "Active LOW: 0 switches the weak pull-up on."),
            ("D_OUT_0", "in", "As SB_IO."), ("D_OUT_1", "in", "As SB_IO."), ("OUTPUT_ENABLE", "in", "As SB_IO."),
            ("D_IN_0", "out", "As SB_IO."), ("D_IN_1", "out", "As SB_IO."), ("INPUT_CLK", "in", "As SB_IO."),
            ("OUTPUT_CLK", "in", "As SB_IO."), ("CLOCK_ENABLE", "in", "As SB_IO."), ("LATCH_INPUT_VALUE", "in", "As SB_IO."),
        ],
        settings=[("PIN_TYPE", "as SB_IO", "6'b1010_01 for an open-drain line (drive 0, release)."),
                  ("PULLUP, WEAK_PULLUP", "1'b0, 1'b1", "Enable the pull-ups (then switched by PU_ENB / WEAK_PU_ENB).")],
        notes=["The build refuses SB_IO_I3C on any other pin. Tested by building only."],
        links=[_doc(*TECHLIB, "SB_IO_I3C"), ICESTORM],
        pinsets="i3c",
    ),
    "SB_I2C": dict(
        what=["A hard I2C controller / target (two of them). Your logic talks to it through a small system bus: write and "
              "read its registers (address SBADRI, data SBDATI / SBDATO, strobe SBSTBI, acknowledge SBACKO). The bus lines "
              "SCL / SDA go to pins through SB_IO cells in open-drain mode (SCLO / SCLOE, SDAO / SDAOE)."],
        uses=["An I2C interface without logic for the protocol (mikroBUS SCL / SDA, with the board's 4.7k pull-ups)."],
        pins=[("SBCLKI", "in", "System bus clock."), ("SBRWI", "in", "1: write, 0: read."), ("SBSTBI", "in", "Strobe: starts a register access."),
              ("SBADRI0 .. SBADRI7", "in", "Register address; bits 7:4 select the block (BUS_ADDR74)."),
              ("SBDATI0 .. SBDATI7", "in", "Data to write."), ("SBDATO0 .. SBDATO7", "out", "Data read."),
              ("SBACKO", "out", "Acknowledge: the access is done."), ("I2CIRQ", "out", "Interrupt."), ("I2CWKUP", "out", "Wake-up."),
              ("SCLI", "in", "SCL from the pin."), ("SCLO", "out", "SCL to the pin."), ("SCLOE", "out", "SCL output enable."),
              ("SDAI", "in", "SDA from the pin."), ("SDAO", "out", "SDA to the pin."), ("SDAOE", "out", "SDA output enable.")],
        settings=[("BUS_ADDR74", "\"0b0001\", \"0b0011\"", "Which of the two blocks (left / right)."),
                  ("I2C_SLAVE_INIT_ADDR", "10 bits", "Target address after configuration.")],
        notes=["Experimental: places and routes with nextpnr; not tested on hardware. A protocol made in logic is often "
               "simpler to use: the register sequences are in Lattice's user guide."],
        links=[_doc(*I2CSPI), _doc(*TECHLIB, "SB_I2C")],
    ),
    "SB_SPI": dict(
        what=["A hard SPI controller / target (two of them), programmed through the same system bus as SB_I2C. As a "
              "controller it drives up to four chip selects (MCSNO0..3)."],
        uses=["An SPI interface without logic for the protocol."],
        pins=[("SBCLKI", "in", "System bus clock."), ("SBRWI", "in", "1: write, 0: read."), ("SBSTBI", "in", "Strobe."),
              ("SBADRI0 .. SBADRI7", "in", "Register address."), ("SBDATI0 .. SBDATI7", "in", "Data to write."),
              ("SBDATO0 .. SBDATO7", "out", "Data read."), ("SBACKO", "out", "Acknowledge."), ("SPIIRQ", "out", "Interrupt."),
              ("SPIWKUP", "out", "Wake-up."), ("MI", "in", "Controller in (MISO)."), ("SI", "in", "Target in (MOSI)."),
              ("SCKI", "in", "Clock in (target)."), ("SCSNI", "in", "Chip select in (target)."),
              ("SO", "out", "Target out."), ("SOE", "out", "Target out enable."), ("MO", "out", "Controller out."),
              ("MOE", "out", "Controller out enable."), ("SCKO", "out", "Clock out."), ("SCKOE", "out", "Clock out enable."),
              ("MCSNO0 .. MCSNO3", "out", "Chip selects."), ("MCSNOE0 .. MCSNOE3", "out", "Chip select enables.")],
        settings=[("BUS_ADDR74", "\"0b0000\", \"0b0010\"", "Which of the two blocks (left / right).")],
        notes=["Experimental: places and routes with nextpnr; not tested on hardware.",
               "The flash of the board is on the configuration SPI pins (FLASH_*): a design may read its data there once it runs."],
        links=[_doc(*I2CSPI), _doc(*TECHLIB, "SB_SPI")],
    ),
    "SB_LEDDA_IP": dict(
        what=["A small controller that makes the three PWM signals of the RGB driver by itself: on / off times, breathing "
              "ramps and brightness per colour, set in registers through a byte-wide bus (LEDDADDR, LEDDDAT, LEDDDEN)."],
        uses=["A blinking or breathing status LED with no logic of your own (the bootloader's LED works this way)."],
        pins=[("LEDDCS", "in", "Chip select of the register bus."), ("LEDDCLK", "in", "Register bus clock."),
              ("LEDDDAT0 .. LEDDDAT7", "in", "Register data."), ("LEDDADDR0 .. LEDDADDR3", "in", "Register address."),
              ("LEDDDEN", "in", "Data enable (write strobe)."), ("LEDDEXE", "in", "1: run the PWM."),
              ("LEDDRST", "in", "Reset."), ("PWMOUT0", "out", "To RGB0PWM of SB_RGBA_DRV."),
              ("PWMOUT1", "out", "To RGB1PWM."), ("PWMOUT2", "out", "To RGB2PWM."), ("LEDDON", "out", "1 while the PWM runs.")],
        settings=[],
        notes=["Experimental: places and routes with nextpnr; not tested on hardware. The register map is in the "
               "technology library and Lattice's LED driver notes."],
        links=[_doc(*TECHLIB, "SB_LEDDA_IP")],
    ),
}

# Timing of the pins: how each input may be driven relative to the block's clocks.
#   clock   a clock input: connect a clock net (pin CLK, PLL, oscillator ...)
#   sync    synchronous: sampled on an edge of the named clock: drive it from flip-flops on that clock
#   async   asynchronous: may change at any time, from any clock domain or a pin
#   strobe  edge-sensitive control: each edge acts, so it must be a clean pulse from a flip-flop
#   quasi   a setting: change it rarely, then restart the block
#   pad     connected to the pin
TIMING_KINDS = {"clock": "clock", "sync": "synchronous", "async": "asynchronous OK", "strobe": "clean pulse",
                "quasi": "setting", "pad": "pin"}

TIMING = {
    "pll": {
        "PACKAGEPIN": ("pad", "", "The pad of pin CLK."),
        "PLLOUTGLOBAL": ("clock", "", "A clock: use it once LOCK is high."),
        "PLLOUTCORE": ("clock", "", "A clock on general routing."),
        "LOCK": ("async", "", "Not synchronous to any clock: pass it through a two-flip-flop synchronizer before use (advice)."),
        "RESETB": ("async", "", "Asynchronous level: any source."),
        "BYPASS": ("quasi", "", "Tie to 0."),
    },
    "hfosc": {"CLKHFPU": ("async", "", "Level, any source; about 100 us to start."),
              "CLKHFEN": ("async", "", "Level. Do not drive it from logic clocked by CLKHF, or it can never restart (advice)."),
              "CLKHF": ("clock", "", "A clock unrelated to CLK: synchronize the signals that cross (advice).")},
    "lfosc": {"CLKLFPU": ("async", "", "Level, any source."), "CLKLFEN": ("async", "", "Level, any source."),
              "CLKLF": ("clock", "", "A 10 kHz clock unrelated to every other clock.")},
    "rgb": {"RGB0PWM": ("async", "", "Any logic: the LED follows it."), "RGB1PWM": ("async", "", "Any logic."),
            "RGB2PWM": ("async", "", "Any logic."), "CURREN": ("quasi", "", "Tie to 1."), "RGBLEDEN": ("quasi", "", "Tie to 1."),
            "RGB0": ("pad", "", "Pin LED_G."), "RGB1": ("pad", "", "Pin LED_B."), "RGB2": ("pad", "", "Pin LED_R.")},
    "warmboot": {"BOOT": ("strobe", "", "Drive it from a flip-flop: a glitch reloads the FPGA (advice)."),
                 "S1": ("quasi", "", "Stable before BOOT rises."), "S0": ("quasi", "", "Stable before BOOT rises.")},
    "SB_SPRAM256KA": {"CLOCK": ("clock", "", "The RAM clock."),
                      "ADDRESS[13:0]": ("sync", "CLOCK", "Taken on the rising edge of CLOCK."),
                      "DATAIN[15:0]": ("sync", "CLOCK", "Taken on the rising edge of CLOCK."),
                      "MASKWREN[3:0]": ("sync", "CLOCK", "With WREN."), "WREN": ("sync", "CLOCK", "Taken on the rising edge."),
                      "CHIPSELECT": ("sync", "CLOCK", "Taken on the rising edge."),
                      "DATAOUT[15:0]": ("sync", "CLOCK", "Valid one clock after the address.")},
    "SB_IO": {"PACKAGE_PIN": ("pad", "", "The pin."), "INPUT_CLK": ("clock", "", "Input register clock."),
              "OUTPUT_CLK": ("clock", "", "Output register clock."),
              "D_OUT_0": ("sync", "OUTPUT_CLK", "Registered PIN_TYPE: drive it from flip-flops on OUTPUT_CLK."),
              "D_OUT_1": ("sync", "OUTPUT_CLK", "DDR: as D_OUT_0, sent on the falling edge."),
              "D_IN_0": ("sync", "INPUT_CLK", "Registered PIN_TYPE: on the INPUT_CLK domain."),
              "D_IN_1": ("sync", "INPUT_CLK", "DDR: captured on the falling edge, available after the next rising edge.")},
}

RULES = {
    "pll": ["The PLL input is the top-level port on pin CLK, connected to PACKAGEPIN only.",
            "Clock the logic from the PLL output only after LOCK is high; synchronize LOCK first (it is asynchronous)."],
    "hfosc": ["The oscillator clock is unrelated to CLK: synchronize every signal that crosses between the two.",
              "Never drive CLKHFEN from logic clocked by CLKHF."],
    "lfosc": ["The 10 kHz clock is unrelated to every other clock: synchronize what crosses."],
    "rgb": ["RGB0 / RGB1 / RGB2 go to the top-level ports on LED_G / LED_B / LED_R, nothing in between.",
            "Keep the current low: 2-4 mA (half-current mode, \"0b000001\" / \"0b000011\")."],
    "warmboot": ["Drive BOOT from a flip-flop, with S1 / S0 already stable.", "Image 1 is the USB bootloader, image 2 your design."],
    "SB_SPRAM256KA": ["POWEROFF is active low: tie it to 1.", "No initial contents: write before you read."],
    "SB_IO": ["PACKAGE_PIN connects straight to a top-level port.",
              "With registered PIN_TYPEs, drive D_OUT from flip-flops on OUTPUT_CLK and read D_IN on INPUT_CLK."],
}

for _k, _v in TIMING.items():
    DOCS[_k]["timing"] = _v
for _k, _v in RULES.items():
    DOCS[_k]["rules"] = _v


def pin_names(entry: dict) -> list[str]:
    """Port names documented in an entry: "D0, D1", "D0 .. D7" and "FBDSEL[5:0]" expanded to D0, D1, ..., FBDSEL."""
    import re
    out = []
    for name, _, _ in entry.get("pins", []):
        for part in name.split(","):
            part = part.strip()
            m = re.fullmatch(r"([A-Z_]+)(\d+) \.\. \1(\d+)", part)
            if m:
                out += ["%s%d" % (m[1], i) for i in range(int(m[2]), int(m[3]) + 1)]
            elif part:
                out.append(part.split("[")[0])
    return out


def _first_sentence(text: str) -> str:
    """Text up to the first full stop that ends a sentence (not inside parentheses, not an ellipsis)."""
    import re
    for m in re.finditer(r"(?<!\.)\.\s+(?=[A-Z0-9\"])", text):
        head = text[:m.start()]
        if head.count("(") == head.count(")"):
            return head
    return text.rstrip(".")


def pin_docs(entry: dict) -> dict:
    """{port: first sentence of its description [timing class]}, for the comments of instantiation templates."""
    out = {}
    for name, _, text in entry.get("pins", []):
        first = _first_sentence(text)
        kind, clk, _ = entry.get("timing", {}).get(name, (None, "", ""))
        if kind and kind not in ("pad", "clock"):
            first += " [%s]" % ("sync to " + clk if kind == "sync" else TIMING_KINDS[kind])
        for n in pin_names(dict(pins=[(name, "", "")])):
            out[n] = first
    return out
