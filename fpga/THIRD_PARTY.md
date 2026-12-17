# Third-party software, licences and trademarks

## No third-party tool is stored in this repository

The FPGA tools are **downloaded from their upstream projects when you run `fpga/install.py`**, into
`fpga/.venv` and `fpga/.tools` (both ignored by git).  `fpga/` contains only this project's own code
(Apache-2.0, see `LICENSE`), which runs the tools as separate programs.  (The board design itself is
under CERN-OHL-P-2.0: see "License" in the main [README](../README.md#license).)

| Tool | Used for | Licence | Source | When |
|---|---|---|---|---|
| Yosys (YoWASP build) | synthesis | ISC | github.com/YosysHQ/yosys, pypi.org/project/yowasp-yosys | core |
| nextpnr-ice40 with Project IceStorm (YoWASP build: icepack, icepll, icebram) | place and route, bitstream | ISC | github.com/YosysHQ/nextpnr, github.com/YosysHQ/icestorm, pypi.org/project/yowasp-nextpnr-ice40 | core |
| slang, yosys-slang (inside the Yosys builds above and of the OSS CAD Suite) | SystemVerilog reader (`read_slang`) | MIT (slang), ISC (yosys-slang) | github.com/MikePopoloski/slang, github.com/povik/yosys-slang | core |
| YoWASP runtime, wasmtime-py | run the WebAssembly tools | ISC; Apache-2.0 WITH LLVM-exception | pypi.org | core |
| netlistsvg (browser bundle, including lodash, ajv, sax, uri-js and Node shims: MIT, ISC, BSD-2-Clause) | schematic drawing in the cockpit | MIT | github.com/nturley/netlistsvg, npm package netlistsvg | core |
| ELK (elkjs) | schematic layout in the cockpit | EPL-2.0 OR GPL-3.0-or-later | github.com/kieler/elkjs, npm package elkjs | core |
| OSS CAD Suite | native tools, USB programmer, simulator, viewers | collection: each program keeps its own licence (listed in its `license/` folder) | github.com/YosysHQ/oss-cad-suite-build | `--full` |
| dfu-util | programming over USB (the board's bootloader) | GPL-2.0-or-later | dfu-util.sourceforge.net | `--full` or system |
| iceprog (Project IceStorm), flashrom | bootloader install through the pogo pads | ISC; GPL-2.0-or-later | github.com/YosysHQ/icestorm, flashrom.org | `--full` (iceprog) or system |
| Icarus Verilog | simulation | GPL-2.0-or-later | github.com/steveicarus/iverilog | `--full` or system |
| GTKWave / Surfer | waveforms | GPL-2.0-or-later / EUPL-1.2 | gtkwave.github.io, surfer-project.org | `--full` or system |

pip also installs the Python libraries these packages depend on (each under its own licence).

The cockpit (`mkbus_ice40up5k gui`) is this project's own code: Python standard library on the server side,
plain HTML / CSS / JavaScript in the browser.  Only its schematic view uses third-party code: the
netlistsvg and elkjs files, downloaded from the npm registry by the install (pinned versions, checked
with the SHA-512 published by npm) into `fpga/.tools/web` with their licence files, and loaded
unmodified by the page.

The chip map of the cockpit draws the tile grid of the iCE40UP5K (`views.py`, `UP5K_GRID`): the kind of each
tile, as listed by Project IceStorm's chip database (ISC licence).

## The board's USB bootloader

The bootloader in the flash of the board is [no2bootloader](https://github.com/no2fpga/no2bootloader) (Sylvain
Munaut), built from its sources by `bootloader/build.sh` with a board patch: gateware CERN-OHL-P-2.0, firmware
GPL-3.0-or-later, no2usb LGPL-3.0-or-later / MIT, PicoRV32 ISC.  It is not part of `fpga/`: the tools only talk
to it over USB (dfu-util).  See [bootloader/README.md](../bootloader/README.md).

## No vendor software, IP or documents

* Lattice's design software (iCEcube2, Radiant) is **not required and not used**: the whole flow uses the
  open-source tools, which support every block of the iCE40UP5K.
* **No Lattice IP cores** are used or distributed.  Designs instantiate hardware primitives (e.g.
  `SB_PLL40_PAD`, `SB_RGBA_DRV`) through the open-source Yosys models, and the constraint files use the `.pcf`
  and `.sdc` text formats, for interoperability.
* **No vendor documents** are distributed: datasheets and technical notes are referenced by name and link only
  (`docs/` holds only this project's own documentation; see the reference list in `docs/README.md`).

## Trademarks

Lattice, iCE40 and UltraPlus are trademarks of Lattice Semiconductor Corporation.  mikroBUS is a trademark of
MikroElektronika.  USB Type-C® is a registered trademark of USB Implementers Forum.  Waveshare is a trademark of
Waveshare Electronics.  WCH and CH347 are trademarks of Nanjing Qinheng Microelectronics.  FTDI is a trademark
of Future Technology Devices International.  Other names are trademarks of their owners.  They are used only to
identify the hardware the tools work with.  This project is independent: it is not affiliated with, sponsored
or endorsed by any of these companies.  The name `mkbus_ice40up5k` refers to the board (mikroBUS-compatible,
iCE40UP5K FPGA), not to a product of these companies.
