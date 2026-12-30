# USB DFU bootloader for the board (no2bootloader port)

The board is programmed over USB by [no2bootloader](https://github.com/no2fpga/no2bootloader) (Sylvain Munaut),
the bootloader of the iCEBreaker-bitsy, icE1usb and Fomu. Its code is **not copied here**: `build.sh` clones it at a
fixed commit and applies the board entry `no2bootloader-mikrobus-ice40up5k.patch` (80 lines, nothing else is changed).

| File | Content |
|---|---|
| `no2bootloader-mikrobus-ice40up5k.patch` | board entry: pins, 48 MHz PLL settings, RGB LED order, flash protection bits, USB strings / IDs |
| `build.sh` | clone at commit `37dda02` (v0.5-56, 2026-01-29), apply the patch, build, copy the image to `build/` |
| `../tools/check_bootloader.py` | checks the pins of the patch against `tools/design.py` (run by `build.sh`) |

## What the board entry sets

* **Pins** (same as `hw/mikroBUS_ice40up5k.pcf`): flash 14 / 15 / 16 / 17, USB D+ 13, D- 12, pull-up 18, clock 35,
  button 36 (RESET, active low), RGB LED 39 / 40 / 41.
* **Clock**: the 48 MHz oscillator enters on the PLL pad (pin 35): `SB_PLL40_2F_PAD`, 48 MHz in -> 48 MHz and
  24 MHz out (DIVR 0, DIVF 15, DIVQ 4, filter range 4: the settings no2bootloader already uses for the 48 MHz Fomu).
  The second PLL output takes the global buffer of pin 37 (mikroBUS SCK); the bootloader does not use that pin.
* **RGB LED**: RGB0 green, RGB1 blue, RGB2 red.
* **Flash write protection** (boot stub, at every cold boot): W25Q32JV status registers SR1 = 0x30, SR2 = 0x03,
  written volatile: the lower 512 kB (0x000000-0x07ffff = multiboot header, stub, bootloader) are read-only until
  the next power cycle, for the bootloader itself and for user designs.
* **USB IDs**: `1209:0001`, a pid.codes **test ID, for in-house testing only**. Before a board is given to anybody,
  replace it in the patch (`firmware/usb_desc_dfu.c`) and in `tools/design.py` (`USB_VID`, `USB_PID`: the FPGA tools
  look for it; `tools/check_bootloader.py` compares the two) by the project's own VID:PID, then rebuild.
  How to get a VID:PID (pid.codes, free for open-source projects): [USB IDs](../docs/README.md#usb-ids-vidpid).

## Build

Tools: Yosys, nextpnr-ice40 and icestorm ([OSS CAD Suite](https://github.com/YosysHQ/oss-cad-suite-build/releases)),
a RISC-V bare-metal GCC ([xPack riscv-none-elf-gcc](https://github.com/xpack-dev-tools/riscv-none-elf-gcc-xpack/releases)),
git, make, python3.

```
bootloader/build.sh        # -> build/no2bootloader-mikrobus-ice40up5k.bin (400 kB multiboot image)
```

Checked 2026-12-11 with **OSS CAD Suite 2025-12-01** (Yosys 0.59, nextpnr 0.9) and xPack GCC 15.2.0-1, both unpacked
under `build/toolchain/` (the script adds them to the PATH when they are there): 2323 logic cells (43 %), timing met
(48 MHz domain 53.1 MHz, 24 MHz domain 27.4 MHz, stub 70 MHz at 12 MHz). **OSS CAD Suite 2026-12-10 (Yosys 0.71)
does not build this version of the sources** (Yosys rejects `ice40_spram_gen.v`, then nextpnr a net of the button
input): use the 2025-12-01 release for the bootloader. User designs build with either.

## Install (once per board) and use

1. Write `build/no2bootloader-mikrobus-ice40up5k.bin` at address 0 of the flash through the pogo pads TP1-TP6
   (CRST tied to GND): `fpga/mkbus_ice40up5k pogo build/no2bootloader-mikrobus-ice40up5k.bin` (iceprog with an FTDI
   FT232H / FT2232H; `--programmer ch347` for the Waveshare CH347 adapter with flashrom, see [below](#with-the-waveshare-ch347-adapter-flashrom)).
   Wiring and jig: [user guide](../docs/README.md#bootloader-install-and-recovery-pogo-pads).
2. Normal start (power-up, RELOAD): the stub starts the user design at 0x080000. With an empty slot the FPGA
   stays unconfigured (RLD LED on).
3. **Bootloader**: hold RESET, press RELOAD (or plug USB), release RESET and wait a second. The RGB LED breathes
   blue and the computer shows a DFU device.
   `fpga/mkbus_ice40up5k program` (or the Program page of the cockpit, or `dfu-util -d 1209:0001 -a 0 -D top.bin -R`)
   writes the bitstream and starts it. Pressing RESET in the bootloader also starts the user design. A design can
   start the bootloader itself with `SB_WARMBOOT` image 1 (the `reboot_dfu` template of `fpga/`).
4. More slots: each further press of RESET within 0.7 s of the last one steps the stub to the next image
   (bootloader -> user design 1 at 0x080000 -> user design 2 at 0x0c0000 -> ...). DFU alternate settings:
   0 = user bitstream (0x080000, 128 kB), 1 = user firmware / data (0x0a0000, 128 kB).
5. Bootloader update over USB: only when the flash is not write-protected (stub left through the fourth extra
   press, RGB LED pink instead of blue): alternate settings 2 / 3. The pogo pads always work.

### With the Waveshare CH347 adapter (flashrom)

Used for the first rev 2.0 boards (2026-12-30, flashrom 1.4.0 of Debian 13). `pogo --programmer ch347` runs the two
flashrom commands of step 3; by hand:

1. Adapter in **mode 1** (UART + SPI + I2C: `lsusb` shows `1a86:55db`). Wire SCK, MOSI, MISO, CS0 -> SS and GND; leave
   the adapter's supply pin unconnected.
2. Fit the jig **before** powering the board (from USB, or 3.3 V on J1.7), then plug the adapter, so that the FPGA does
   not boot. A clamp that presses the RELOAD button is fine: the button ties the same net as the CRST pad to GND.
   Do not connect CRST to a programmer output.
3. Pad the image to the 4 MB of the flash, wake the flash, write:

   ```
   cp build/no2bootloader-mikrobus-ice40up5k.bin build/pogo4M.bin
   head -c $((4194304 - $(stat -c %s build/pogo4M.bin))) /dev/zero | tr '\0' '\377' >> build/pogo4M.bin
   sudo /usr/sbin/flashrom -p ch347_spi
   sudo /usr/sbin/flashrom -p ch347_spi -c "W25Q32JV" -w build/pogo4M.bin
   ```

   The write must end with `VERIFIED`. Then unplug the adapter, switch the board off and remove the jig.

* **`-c "W25Q32JV"` is mandatory to write**: flashrom knows several chips with the ID of this flash (`EF 4016`:
  W25Q32BV / CV / DV, W25Q32FV, W25Q32JV) and does not choose by itself.
* **Run the plain probe first**: with `-c` alone flashrom may answer `No EEPROM/flash device found`. The probable cause
  is a flash left in deep power-down by an FPGA boot: `-c` sends only the read-ID command, which a sleeping flash
  ignores, while the plain probe also sends the wake-up command (0xAB). It may report several chips, or an
  unknown "SFDP-capable chip": both are normal here.
* The message `UNTESTED for operations: WP` is harmless.
* Debian installs flashrom in `/usr/sbin`, which is not in the PATH of an ordinary user.
* Still not found: check 3.3 V on J4.1, about 0 V on the CRST pad, and the pogo contacts.

**Linux**: no driver. For access without root (`fpga/mkbus_ice40up5k udev` prints it), `/etc/udev/rules.d/60-mkbus-ice40up5k.rules`:

```
SUBSYSTEM=="usb", ATTRS{idVendor}=="1209", ATTRS{idProduct}=="0001", MODE="0660", TAG+="uaccess"
```

**Windows** (8.1 and later): no driver to install. The bootloader carries Microsoft OS 2.0 descriptors, so Windows
binds its own WinUSB driver at the first plug-in; `dfu-util.exe` (dfu-util.sourceforge.net, also in the OSS CAD
Suite) then works as on Linux. Windows 7 needs Zadig.

**macOS**: no driver (`brew install dfu-util`).

## Licences

no2bootloader gateware CERN-OHL-P-2.0, firmware GPL-3.0-or-later, no2usb LGPL-3.0-or-later / MIT, PicoRV32 ISC,
build scripts BSD-3-Clause / MIT. The patch in this directory follows the licence of each file it changes. Boards
given away with the bootloader in their flash must come with a pointer to its source: this directory (commit and
patch) is that pointer.
