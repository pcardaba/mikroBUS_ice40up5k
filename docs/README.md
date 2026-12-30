# mikroBUS_ice40up5k user guide (board rev 2.0)

A small FPGA board for learning digital design: one Lattice **iCE40UP5K** FPGA (iCE40UP5K-SG48I) on a
**mikroBUS add-on board, size L** (25.4 x 57.15 mm). It plugs into a mikroBUS socket of a host board or can be
used on its own, and is **programmed over USB** with open-source tools: no programmer, no adapter, no driver.

<!-- Status: fill in once boards are built and tested, e.g. "rev 2.0: 10 boards built, all functions tested". -->

<p align="center">
  <img src="board_top.png" alt="Board, top side (3D render)" width="300">
  &nbsp;&nbsp;
  <img src="board_bottom.png" alt="Board, bottom side (3D render)" width="300">
</p>

(3D renders of the design, as the board comes: plated holes, no pin headers. The FPGA, the oscillator and the
USB receptacle are drawn with the closest stock KiCad models: same size and pins, generic body; the RGB LED has
no model.)

## Files in this folder

| File | Contents |
|---|---|
| [README.md](README.md) | this guide |
| [pinout.md](pinout.md) | every connector pin, its FPGA pin, Lattice I/O name and constraint-file port |
| [schematic.pdf](schematic.pdf) | full schematic |
| [board_refs.png](board_refs.png) | **where each part is**: board picture with the reference of every component and pin 1 of the chips ([below](#where-each-part-is)) |
| [placement_top.svg](placement_top.svg) | the same as a plain line drawing |
| [bom.md](bom.md) | bill of materials with JLCPCB / LCSC part numbers, and what each part is for |
| [board_top.png](board_top.png), [board_bottom.png](board_bottom.png) | 3D renders |

Elsewhere in the repository:

* [`hw/mikroBUS_ice40up5k.pcf`](../hw/mikroBUS_ice40up5k.pcf): reference constraint file, every user pin
  with its pull-up.
* [`fpga/`](../fpga/README.md): `mkbus_ice40up5k`, open-source tools to write, build, simulate and load a
  design for this board, with templates.
* [`bootloader/`](../bootloader/README.md): the USB bootloader of the board (no2bootloader port).
* `mikroBUS_ice40up5k.kicad_pro` / `.kicad_sch` / `.kicad_pcb` (repository root): the KiCad 9 design.
* [`tools/`](../tools): scripts that generate the design and these files (see "Design files" below).

## Features

* **FPGA**: iCE40UP5K, QFN48: 5280 logic cells (LUT4 + flip-flop), 120 kbit block RAM (30 x 4 kbit),
  1 Mbit single-port RAM (4 x 256 kbit SPRAM), 8 DSP blocks (16 x 16 multiply-accumulate), 1 PLL,
  48 MHz and 10 kHz internal oscillators, 2 hard I2C and 2 hard SPI blocks, an RGB LED driver.
* **Configuration flash**: 4 MB SPI flash (Winbond W25Q32JV) holding the USB bootloader, your design and
  free room for your data. The design is loaded at every power-up.
* **USB 2.0 full speed** on a USB Type-C receptacle: programming through the bootloader, power, and USB for
  your own designs (USB is made in FPGA logic).
* **Clock**: 48 MHz oscillator on a global clock / PLL input pin (exact for USB; /4 = 12 MHz).
* **27 user I/O at 3.3 V**: 11 on the mikroBUS rows (SPI, I2C, UART, PWM, INT, RST) and 16 on two 10-pin
  headers at the top of the board (J4 also gives 3.3 V for a small module).
* **RGB LED** (D5) on the FPGA's constant-current driver.
* **RESET** push button (debounced, to an FPGA input; held at power-up: bootloader) and **RELOAD** push
  button (reloads the design from the flash).
* **4 LEDs**: power, reload / loading, done, reset.
* **Power**: 3.3 V from the mikroBUS socket, or 5 V from USB (on-board 3.3 V regulator); both may be connected
  (ideal-diode OR). On-board regulator for the 1.2 V FPGA core.

## Getting started

1. Install the FPGA tools and create a project from a template ([fpga/README.md](../fpga/README.md)):

       python3 fpga/install.py --full
       fpga/mkbus_ice40up5k new ~/fpga/blinky
       cd ~/fpga/blinky && <repo>/fpga/mkbus_ice40up5k build

   or do the same in the graphical cockpit: `fpga/mkbus_ice40up5k gui`.
2. Connect the board's USB port (J5) to the computer with a USB-C data cable. The red **PWR** LED lights.
3. Start the bootloader: **hold RESET, press and release RELOAD, release RESET**. The RGB LED breathes blue.
4. `mkbus_ice40up5k program` (or Program in the cockpit) writes the design into the flash and starts it.
   The green **DONE** LED lights and the RGB LED steps through red, green and blue.

The design stays in the flash: it starts at every power-up and every press of RELOAD.

## Power

* From the **mikroBUS socket**: 3.3 V on J1.7 (`3V3`). The mikroBUS `5V` pin (J2.7) is not connected.
* From **USB**: 5 V VBUS through an on-board 3.3 V regulator (500 mA).
* Both at once is fine: an ideal-diode OR (U7) takes the higher one and blocks reverse current both ways.
  **Do not power the board from USB while it sits in a host socket that is switched off**: the FPGA's outputs
  would feed the host through its I/O pins.
* The FPGA's 3.3 V rail (I/O banks, flash, oscillator, J4.1) is switched on after the 1.2 V core, as the
  iCE40 requires.
* **The I/Os are not 5 V tolerant**. Use level shifters with 5 V devices.
* J4 pin 1 (`3.3V(OUT)>` on the silkscreen) is a 3.3 V **output**: it gives the board's 3.3 V to a small module
  plugged on the header. It is not a supply input: power the board from the mikroBUS socket or from USB only.

## Clock

X1 is a 48 MHz oscillator (with a 22 ohm series resistor R3) on FPGA pin 35 (`IOT_46b`, global buffer input
G0, the input pad of the PLL): port `clk_48m` in the constraint file, board pin `CLK` in the FPGA tools.
48 MHz is what a USB full-speed core needs; the PLL makes other frequencies (16 to 275 MHz) from it. The
header pin `IOB_25b` (J3.2) and the mikroBUS `SCK` and `SCL` pins are global inputs too, for an external
clock. The FPGA also has internal 48 MHz (+-10 %) and 10 kHz oscillators.

## Configuration, LEDs and buttons

At power-up the FPGA loads its configuration from the SPI flash: first a small boot stub, which starts your
design (or the USB bootloader when RESET is held). See [Programming](#programming).

| LED | Colour | Lit when |
|---|---|---|
| PWR (D1) | red | the FPGA's 3.3 V rail is up |
| RLD (D3) | yellow | CDONE is low: the FPGA is loading, being reloaded, or has no valid design |
| DONE (D2) | green | the FPGA is configured and the design runs (CDONE high) |
| RST (D4) | red | the RESET button is pressed |
| D5 | RGB | driven by your design (SB_RGBA_DRV); breathes blue while the bootloader waits |

| Button | Effect |
|---|---|
| RESET (SW1) | drives FPGA pin 36 (`IOT_48b`, port `user_rst_n`) low while pressed. Active low, 10k pull-up, 1 ms RC debounce. It is an ordinary input for your design. **Held while the FPGA boots, it starts the USB bootloader.** |
| RELOAD (SW2) | pulses `CRESET_B`: the FPGA reloads its configuration from the flash, as at power-up. |

The configuration pins (CDONE, CRESET_B) are not available to designs. A design cannot lock the board: RELOAD
with RESET held always reaches the bootloader, and the flash can always be rewritten through the pogo pads.

## Connectors and headers

All connectors are plated through-holes on the 2.54 mm grid (1.0 mm drill), **no header is soldered**
at the factory. Pin 1 is the square pad. Full tables: [pinout.md](pinout.md).

| Ref | Where | Pins | Use |
|---|---|---|---|
| J1, J2 | long edges, lower part | 1x8 each | mikroBUS rows: AN, RST, CS, SCK, MISO, MOSI, 3V3, GND / PWM, INT, RX, TX, SCL, SDA, 5V, GND |
| J3, J4 | long edges, upper part | 1x10 each | 16 user I/O labelled with the Lattice I/O names (`IOB_29b`, `IOT_37a`, ...), 3.3 V, 3 GND |
| J5 | top edge | USB-C | USB 2.0 full speed: programming, power, USB for your designs |
| TP1-TP6 | bottom | pads | pogo pads: bootloader install and recovery (GND, CRST, SCK, MOSI, MISO, SS) |

* **mikroBUS rows**: positions follow the mikroBUS standard (v2.00), so the board fits a standard
  socket once two 1x8 male headers are soldered in J1 and J2 (plastic on the bottom side, pins
  pointing down). The silkscreen gives both names: `SCK/IOT_45a` is mikroBUS `SCK` on Lattice I/O `IOT_45a`.
  AN is not connected (the FPGA has no analog input). SCL and SDA have 4.7k pull-ups to 3.3 V on the
  board (R16, R17).
* **User I/O headers**: a separate group above the mikroBUS rows, so they stay free when the board is
  in a socket. With the board in a socket, headers soldered on the top side (pins up) are easier to
  reach and do not touch the host board. `IOT_37a` (J3.4) and `IOT_36b` (J3.5) are the FPGA's two I3C pads,
  with pull-ups a design can switch on and off.
* **RGB LED pins**: the LED D5 has no series resistor: the FPGA's constant-current driver sets its current.
  The `mkbus_ice40up5k` tools refuse a plain output on these pins.

## Programming

The flash holds a boot stub, the USB bootloader ([no2bootloader](https://github.com/no2fpga/no2bootloader))
and your design ([bootloader/README.md](../bootloader/README.md)). Power-up and RELOAD start your design.

1. **Start the bootloader**: hold RESET, press and release RELOAD (or plug the USB cable), release RESET. The
   RGB LED breathes blue and the computer sees a USB DFU device.
2. **Write the design**: `mkbus_ice40up5k program` (it waits for the bootloader with `--wait 20`), the
   Program page of the cockpit, or dfu-util directly:

       dfu-util -d 1209:0001 -a 0 -D build/blinky.bin -R

   The design is written at 0x080000 of the flash and starts at once (`-R`).

**No driver is needed**: on Windows 8.1 and later the bootloader asks Windows to bind its own WinUSB driver; on
macOS nothing is needed; on Linux one udev rule gives access without root (`mkbus_ice40up5k udev` prints it).
`dfu-util` comes with the OSS CAD Suite (`python3 fpga/install.py --full`), or `sudo apt install dfu-util`,
`brew install dfu-util`.

**Without the buttons**: a design can start the bootloader itself (`SB_WARMBOOT`, image 1). The `reboot_dfu`
template does it when RESET is held for 2 s, so programming needs one hand.

**USB ID**: the bootloader uses `1209:0001`, a [pid.codes](https://pid.codes) test ID, for boards used in-house;
see [USB IDs](#usb-ids-vidpid) before giving boards away or publishing a USB design.

**Flash layout** (4 MB): 0x000000-0x07ffff boot stub and bootloader (write-protected at every power-up),
0x080000 your design, 0x0a0000 your data (DFU alternate setting 1, 128 kB), 0x100000 and above free, never
touched by the bootloader. Your design can read and write its data in the flash after configuration, on the
same SPI pins (`FLASH_*` in the tools).

### USB IDs (VID:PID)

Every USB device tells the computer a vendor ID (VID) and a product ID (PID). The operating system, dfu-util,
udev rules and drivers find a device by them, so two different devices must not share a VID:PID. A VID of your
own costs a USB-IF fee. For open-source projects, [pid.codes](https://pid.codes) gives PIDs free of charge under
its VID `1209`.

**Which ID to use**

| Case | ID |
|---|---|
| The bootloader, on boards built from this repository unchanged | the board's own ID, from `tools/design.py` (`USB_VID`, `USB_PID`): nothing to request |
| Your own USB design (a USB serial port, HID, ...), on your bench | a pid.codes **test PID**, `1209:0001` to `1209:0010`, shared by everybody: never in a design you publish or give away |
| Your own USB design, published or on boards given to other people | **your own PID**: request one from pid.codes (below) |
| A modified bootloader, or boards of your own derived from this design, that behave differently | your own PID, so that tools do not mistake your device for this board |

For a design that is not open source, pid.codes does not apply: use the IDs of a USB-IF vendor ID (yours, or
one that a company sublicenses to you).

**Requesting a PID from pid.codes** (the [how-to](https://pid.codes/howto/) is the reference):

1. Meet the prerequisites first, or the request is rejected. The source must be in a **public repository**
   (work in progress is fine). For a USB device it must hold the files people can modify: HDL / firmware and,
   if you make hardware, the PCB design. It needs a **LICENSE file** with a recognised open-source licence
   (OSI for software and HDL, OSHW for hardware; both if the project has both).
2. Fork the pid.codes repository on GitHub. The how-to links it.
3. Add your organisation page, `org/<name>/index.md` (no spaces; a person is fine):

       ---
       layout: org
       title: Your name or organisation
       site: https://github.com/<you>
       ---
       One line about you or your organisation.

4. Choose a free PID in the [list](https://pid.codes/1209/). `0x0000-0x0FFF` and `0x1xxx` are reserved. Add
   `1209/<PID>/index.md`:

       ---
       layout: pid
       title: Short device name (shown by lsusb / Device Manager)
       owner: <name>
       license: Apache-2.0
       site: https://github.com/<you>/<project>
       source: https://github.com/<you>/<project>
       ---
       What the device is and does.

   `owner` is the directory name of step 3. `license` names the licence of your project (the one above is only
   an example). `source` points to the HDL / firmware and the PCB files.
5. Commit and open a pull request. The PID is yours once the pull request is merged and appears on
   pid.codes. PIDs go to requests in the order they arrive: if another request takes your number first,
   choose another one. Ask for a single PID per device. A second PID needs a reason.

**Using your ID** once you have it:

* In your design: the device descriptor (`idVendor`, `idProduct`) of your USB core.
* On the computer: Linux needs a udev rule for that ID, in the same form as the one `mkbus_ice40up5k udev`
  prints for the bootloader. A design that keeps a DFU interface is reached with `program -d vid:pid` or
  `[program] device` in `project.toml`.
* For the bootloader of boards of your own: in the patch (`firmware/usb_desc_dfu.c`) and in `tools/design.py`,
  as [bootloader/README.md](../bootloader/README.md) explains. Then rebuild the bootloader and the board data.

pid.codes is not endorsed by USB-IF. A PID from it does not make a device USB-IF certified and gives no right
to the USB logo.

### Bootloader install and recovery (pogo pads)

The bootloader is written once into each new board, and can be written again if the flash is ever erased,
through the pogo pads TP1-TP6 on the bottom (2.54 mm grid). A jig holds six pogo pins, ties CRST to GND (the
FPGA lets go of the flash) and connects an SPI programmer at 3.3 V: an FTDI FT232H / FT2232H board (iceprog) or
the Waveshare USB to UART/I2C/SPI/JTAG adapter (WCH CH347, flashrom). Power the board from USB, or 3.3 V on J1.7, meanwhile.

    bootloader/build.sh                                                   # builds the image
    fpga/mkbus_ice40up5k pogo build/no2bootloader-mikrobus-ice40up5k.bin  # writes it (iceprog; --programmer ch347)

With the CH347, flashrom needs the chip name (`-c "W25Q32JV"`), and a first plain probe to wake the flash; the `pogo`
command does both. Details, wiring and the jig: [bootloader/README.md](../bootloader/README.md).

## Writing a design

* Constraint file: start from [`hw/mikroBUS_ice40up5k.pcf`](../hw/mikroBUS_ice40up5k.pcf) (every line has
  `-nowarn`: a design declares only the ports it uses) or let `mkbus_ice40up5k` write it from board names
  (`SCK`, `TX`, `IOB_29b`, `J3.1`, `LED_R`).
* Device: `nextpnr-ice40 --up5k --package sg48`; synthesis `synth_ice40 -device u -dsp -spram`. Bitstream with
  `icepack -s` (the flash stays awake after configuration, so the design can read it at once). The
  `mkbus_ice40up5k` tools do all this.
* The RGB LED: through `SB_RGBA_DRV` only (2-4 mA in half-current mode is enough).
* The PLL: `SB_PLL40_PAD` with its `PACKAGEPIN` on the clock pin (`CLK`, pin 35); a two-output PLL takes the
  input path of pin 37 (mikroBUS SCK).
* Designs without USB may leave the USB pins out: the board's pull-downs keep the port detached.

## Mechanical and PCB

* mikroBUS add-on board **size L**: 25.4 x 57.15 mm, mikroBUS standard specifications v2.00 (2015).
* 4-layer FR4, 1.6 mm, ENIG finish. Layers: top signals, GND plane, 3.3 V plane (with a 1.2 V island),
  bottom signals.
* All parts are on the top side ([where each part is](#where-each-part-is)); the pogo pads are on the bottom.

## Design files

The schematic, the board and the files in this folder come from scripts in [`tools/`](../tools)
(Python, KiCad 9). `tools/design.py` is the single source of the pin map, the parts list, the USB IDs and the
flash layout.

| Command | Writes |
|---|---|
| `python3 tools/gen_docs.py` | this folder's generated files: schematic PDF, renders, component picture, placement drawing, pinout, BOM |
| `python3 tools/gen_pcf.py` | `hw/mikroBUS_ice40up5k.pcf` and the board data of the `fpga/` tools |
| `python3 tools/gen_fab.py` | `production/`: Gerbers, BOM and placement (CPL) files for JLCPCB PCB + assembly |
| `bootloader/build.sh` | the bootloader image (checks its pins against `tools/design.py` first) |

The manufacturing files of each revision are also attached to the GitHub release of that revision.

## Where each part is

The board has no room for the component references on its silkscreen; this picture gives them (click it to
enlarge). The value and the function of each part are in [bom.md](bom.md). The pogo pads TP1-TP6 are on the bottom,
with their names printed on the board.

<p align="center"><a href="board_refs.png"><img src="board_refs.png" alt="Board, top side, with the reference of every component" width="800"></a></p>

## Reference documents

Vendor documents are not copied in this repository; download them from their publishers:

| Document | Topic |
|---|---|
| [Lattice FPGA-DS-02008](https://www.latticesemi.com/view_document?document_id=51968) | iCE40 UltraPlus family data sheet |
| [Lattice FPGA-TN-02006](https://www.latticesemi.com/view_document?document_id=47779) | iCE40 hardware checklist |
| [Lattice FPGA-TN-02001](https://www.latticesemi.com/view_document?document_id=46502) | iCE40 programming and configuration |
| [Lattice FPGA-DS-02053](https://www.latticesemi.com/view_document?document_id=213) | package diagrams |
| [Lattice iCE40 UltraPlus page](https://www.latticesemi.com/Products/FPGAandCPLD/iCE40UltraPlus) | technical notes: technology library (FPGA-TN-02026), PLL (FPGA-TN-02052), memory (FPGA-TN-02002, FPGA-TN-02022), DSP (FPGA-TN-02007), I2C / SPI (FPGA-TN-02011), oscillators (FPGA-TN-02008) |
| [TI TPS7A20](https://www.ti.com/lit/ds/symlink/tps7a20.pdf) | 1.2 V LDO (U2) |
| [TI TPS22918](https://www.ti.com/lit/ds/symlink/tps22918.pdf) | 3.3 V load switch (U3, power-up order) |
| [TI LM66200](https://www.ti.com/lit/ds/symlink/lm66200.pdf) | ideal-diode OR (U7) |
| [no2bootloader](https://github.com/no2fpga/no2bootloader) | the USB bootloader |
| [mikroBUS standard](https://www.mikroe.com/mikrobus) | mikroBUS socket and add-on board specification (v2.00) |

## Revision history

| Rev | Date | Changes |
|---|---|---|
| 1.0 | 2026-11-29 | first routed revision: programming header (SPI flash), 24.576 MHz oscillator |
| 2.0 | 2026-12-11 | USB-C port with a USB DFU bootloader, 48 MHz oscillator, USB / mikroBUS power OR, pogo pads |

## License

Copyright 2026 pcardaba. The board design and this documentation are licensed under the
CERN-OHL-P-2.0 ([LICENSE-HARDWARE](../LICENSE-HARDWARE)); the software (`tools/`, `fpga/`) under
Apache-2.0 ([LICENSE](../LICENSE)). Details: [README](../README.md#license).

mikroBUS is a trademark of MikroElektronika; Lattice, iCE40 and UltraPlus are trademarks of Lattice
Semiconductor Corporation; USB Type-C® is a registered trademark of USB Implementers Forum (this board is not
USB-IF certified). This is an independent design (see the [README](../README.md#trademarks)).
