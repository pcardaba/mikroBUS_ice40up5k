# mikroBUS_ice40up5k
Lattice iCE40UP5K FPGA add-on board (size L) for the open mikroBUS™ standard
(mikroBUS standard specifications v2.00, MikroElektronika, 2015), **programmed over USB**.

<p align="center"><img src="docs/board_top.png" alt="Board, top side (3D render)" width="260"></p>

## Board

* Lattice iCE40UP5K FPGA (QFN48): 5280 logic cells, 120 kbit block RAM + 1 Mbit SPRAM, 8 DSP blocks, PLL;
  48 MHz oscillator; 4 MB SPI flash for the design
* **USB-C port**: plug the board into a computer and program it with the open-source tools, through the
  board's own USB bootloader. **No programmer, cable adapter or driver needed**; the board can be powered from
  USB alone
* 27 user I/O at 3.3 V: the mikroBUS signals (SPI, I2C, UART, PWM, INT, RST) and two 10-pin headers;
  an RGB LED driven by the FPGA
* RESET and RELOAD buttons, power / reload / done / reset LEDs; 3.3 V I/O, 4-layer PCB

User documentation: **[docs/](docs/README.md)** (user guide, [pinout](docs/pinout.md),
[schematic](docs/schematic.pdf), [component locations](docs/board_refs.png), [bill of materials](docs/bom.md)).
The KiCad 9 project is at the repository root; `tools/` holds the scripts that generate it, `bootloader/` the
USB bootloader port.

It belongs to a family with [mikroBUS_gw1nz](https://github.com/pcardaba/mikroBUS_gw1nz): same size, connector
set, LEDs and buttons, and the same FPGA tools and cockpit, here with a larger FPGA and programming over USB.

| | mikroBUS_gw1nz | mikroBUS_ice40up5k (this board) |
|---|---|---|
| FPGA | Gowin GW1NZ-LV1: 1152 LUT4 | Lattice iCE40UP5K: 5280 LUT4 |
| Memory | 72 kbit block RAM | 120 kbit block RAM + 1 Mbit SPRAM |
| DSP / hard IP | - | 8 multiply-accumulate blocks, 2 I2C, 2 SPI, RGB LED driver |
| Clock | 24.576 MHz (audio) | 48 MHz (USB) |
| User I/O | 29 | 27 + an RGB LED |
| Programming | JTAG header, any USB-JTAG adapter | USB port, built-in bootloader |
| Power | mikroBUS 3.3 V | mikroBUS 3.3 V or USB |
| FPGA tools | `mkbus_gw1nz` (Yosys, nextpnr, Apicula) | `mkbus_ice40up5k` (Yosys, nextpnr, IceStorm) |

## FPGA design

`fpga/` holds `mkbus_ice40up5k`, an open-source toolchain set up for this board's FPGA (Yosys, nextpnr-ice40,
IceStorm, dfu-util), installed with one command on Linux, Windows or macOS, with board-aware pin assignment and
project templates:

    python3 fpga/install.py --full       # Windows: python fpga\install.py --full
    fpga/mkbus_ice40up5k gui             # Windows: fpga\mkbus_ice40up5k.cmd gui

`gui` opens the cockpit, a graphical interface in your web browser (create a project from a template,
assign pins on a picture of the board, build, simulate, program over USB); stop it with Ctrl+C in the
terminal.  Everything is also available from the command line (`fpga/mkbus_ice40up5k new my_blinky`,
`build`, `program`, ...).  `--full` adds the USB programmer and the simulator; without it you get the core
tools only.

See [fpga/README.md](fpga/README.md).

## License

Copyright 2026 pcardaba.

| Part of the repository | Licence | Text |
|---|---|---|
| **Hardware**: the KiCad design (`mikroBUS_ice40up5k.kicad_pro` / `.kicad_sch` / `.kicad_pcb` / `.kicad_dru`, `sym-lib-table`, `fp-lib-table`), `lib/`, `hw/`, and its documentation in `docs/` | [CERN-OHL-P-2.0](https://spdx.org/licenses/CERN-OHL-P-2.0.html) (CERN Open Hardware Licence v2, permissive) | [LICENSE-HARDWARE](LICENSE-HARDWARE) |
| **Software**: `tools/` (design generators), `fpga/` (FPGA tools, templates, tests), `bootloader/` scripts, `.github/` | [Apache-2.0](https://spdx.org/licenses/Apache-2.0.html) | [LICENSE](LICENSE) |

Hardware notice: this source describes Open Hardware and is licensed under the CERN-OHL-P v2. You may
redistribute and modify this source and make products using it under the terms of the CERN-OHL-P v2.
This source is distributed WITHOUT ANY EXPRESS OR IMPLIED WARRANTY, INCLUDING OF MERCHANTABILITY,
SATISFACTORY QUALITY AND FITNESS FOR A PARTICULAR PURPOSE. Please see the CERN-OHL-P v2 for applicable
conditions. Source location: https://github.com/pcardaba/mikroBUS_ice40up5k

Both licences are permissive: you may use, modify and sell boards and code based on this project,
keeping the copyright and licence notices. Your own FPGA designs made with the tools and templates are
yours.

The USB bootloader is [no2bootloader](https://github.com/no2fpga/no2bootloader), not copied here:
`bootloader/build.sh` fetches it at a fixed commit and applies the board patch, which follows the licence of
each file it changes (gateware CERN-OHL-P-2.0, firmware GPL-3.0-or-later, no2usb LGPL-3.0-or-later / MIT,
PicoRV32 ISC). Boards given away with the bootloader in their flash must come with a pointer to its source:
[bootloader/README.md](bootloader/README.md) is that pointer.

The design uses symbols, footprints and 3D models of the [KiCad libraries](https://www.kicad.org/libraries/license/)
(CC-BY-SA-4.0, with an exception that leaves designs using them free of that licence). Third-party
FPGA tools are downloaded at install time, not stored here: [fpga/THIRD_PARTY.md](fpga/THIRD_PARTY.md).

## Trademarks

mikroBUS is a trademark of MikroElektronika. Lattice, iCE40 and UltraPlus are trademarks of Lattice
Semiconductor Corporation, named only to identify the FPGA (see [fpga/THIRD_PARTY.md](fpga/THIRD_PARTY.md)).
USB Type-C® and USB-C® are registered trademarks of USB Implementers Forum: this board is not USB-IF certified
and carries no USB logo. Winbond is a trademark of Winbond Electronics. This is an independent design, not a
product of MikroElektronika, Lattice Semiconductor or USB-IF.
