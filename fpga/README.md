# mkbus_ice40up5k: FPGA design tools for the board

`mkbus_ice40up5k` gives you everything you need to write a design for the board's FPGA (iCE40UP5K-SG48I),
build it and load it over USB, with open-source tools, on Linux, Windows or macOS:

* **one-command install** of a toolchain pinned and tested for this FPGA: Yosys (synthesis), nextpnr-ice40
  (place and route), Project IceStorm (bitstream), optionally dfu-util (programming over USB), Icarus Verilog
  (simulation) and GTKWave / Surfer (waveforms);
* **pin assignment by board names**: write `SCK`, `TX`, `IOB_29b`, `J3.1` or `LED_R` instead of package pin
  numbers; the tools check the map and the rules of the board, and write the constraint file (`.pcf`) for you;
* **programming over USB** through the board's bootloader: no programmer, no adapter, no driver;
* **templates** to start from (RGB LED blinker, UART, PWM, PLL, SPI target, bootloader without buttons), each
  with a self-checking testbench.

* a **cockpit**: a graphical interface in your web browser, with a picture of the board to place
  your ports and set their I/O options, build reports, simulation and programming (`mkbus_ice40up5k gui`).

It is the sibling of `mkbus_gw1nz` of the [mikroBUS_gw1nz](https://github.com/pcardaba/mikroBUS_gw1nz) board:
same commands, same project file, same cockpit; what differs comes from the FPGA (iCE40 instead of Gowin) and
the USB port.

## Quick start

You need Python >= 3.10 ([python.org](https://www.python.org/downloads/); on Windows tick "Add
python.exe to PATH"; on Debian/Ubuntu also `sudo apt install python3-venv`).

Linux / macOS:

    python3 fpga/install.py --full          # tools, about 3 GB on disk, no administrator rights
    fpga/mkbus_ice40up5k new ~/fpga/blinky  # new project from the blinky template
    cd ~/fpga/blinky
    <repo>/fpga/mkbus_ice40up5k build       # bitstream: build/blinky.bin
    <repo>/fpga/mkbus_ice40up5k program --wait 20   # then: hold RESET, press RELOAD, release RESET
    <repo>/fpga/mkbus_ice40up5k gui         # the same in the graphical interface (cockpit)

Windows (Command Prompt or PowerShell, from the repository folder):

    python fpga\install.py --full
    fpga\mkbus_ice40up5k.cmd new %USERPROFILE%\fpga\blinky
    cd %USERPROFILE%\fpga\blinky
    <repo>\fpga\mkbus_ice40up5k.cmd build
    <repo>\fpga\mkbus_ice40up5k.cmd program --wait 20
    <repo>\fpga\mkbus_ice40up5k.cmd gui

If you prefer to start from the graphical interface, run only the first line (install), then
`fpga/mkbus_ice40up5k gui` (Windows: `fpga\mkbus_ice40up5k.cmd gui`) and create the project from a template on
its Project page: see "Cockpit" below.

Instead of the launcher you can activate the environment (`source fpga/.venv/bin/activate`, or
`fpga\.venv\Scripts\activate` on Windows) and type `mkbus_ice40up5k ...` anywhere.

### Core and full install

`python3 fpga/install.py` alone installs the **core tools** (about 400 MB): Yosys, nextpnr-ice40 and the
IceStorm tools compiled to WebAssembly (YoWASP), the same on every OS.  They build bitstreams, but cannot load
them into the board or simulate.  The first build then takes a minute longer (the tools are compiled for your
machine on first use); afterwards a small design builds in a few seconds.

`--full` adds the [OSS CAD Suite](https://github.com/YosysHQ/oss-cad-suite-build): native Yosys, nextpnr and
IceStorm (faster), **dfu-util** (programming over USB), iceprog (bootloader install), Icarus Verilog
(simulation), Verilator (deeper source check), GTKWave and Surfer (waveforms).  **Do it unless these tools are
already installed on your computer** (`mkbus_ice40up5k doctor` tells you).  The release is pinned (date in
`src/mkbus_ice40up5k/toolchain.py`, `OSS_CAD_DATE`) and was tested with this board's flow.  No administrator
rights are needed.

    python3 fpga/install.py --full          # download 0.6-0.75 GB, 2.5 GB on disk

It installs the core tools first if needed, then the OSS CAD Suite into `fpga/.tools/oss-cad-suite/`
(the `MKBUS_TOOLS_DIR` environment variable chooses another folder).  The download is checked against
the SHA-256 of the release.  Running it again does nothing if the pinned release is already installed;
`fpga/mkbus_ice40up5k setup --full --force` reinstalls it.  The cockpit's Setup page has the same
function (button "Install OSS CAD Suite").

On Linux you can instead `sudo apt install dfu-util iverilog gtkwave` (Debian's versions, not the tested ones)
and keep the core install; on macOS `brew install dfu-util icarus-verilog`.

#### If the download fails (proxy, firewall)

The installer uses Python's own downloader.  Behind a proxy, first try giving it the proxy address
(Python and pip both read these variables):

    export HTTPS_PROXY=http://proxy.example.com:8080     # Linux / macOS
    set HTTPS_PROXY=http://proxy.example.com:8080        # Windows Command Prompt

If it still fails, download the archive yourself (browser, `curl`, `wget`) and put it in the tools
folder **under its original name**: the installer finds it there, checks its SHA-256 and installs it
without downloading anything.  When the download fails, the error message gives the exact URL and the
exact path for your computer.  For the pinned release 2026-12-05:

| Computer | File |
|---|---|
| Linux x64 | `oss-cad-suite-linux-x64-20261205.tgz` |
| Linux ARM64 | `oss-cad-suite-linux-arm64-20261205.tgz` |
| macOS Apple silicon | `oss-cad-suite-darwin-arm64-20261205.tgz` |
| macOS Intel | `oss-cad-suite-darwin-x64-20261205.tgz` |
| Windows x64 | `oss-cad-suite-windows-x64-20261205.tgz` |

from `https://github.com/YosysHQ/oss-cad-suite-build/releases/download/2026-12-05/<file>`.
Example on Linux x64, from the repository folder (`-L` follows GitHub's redirect; add
`--proxy http://proxy.example.com:8080` if needed):

    mkdir -p fpga/.tools
    curl -L -o fpga/.tools/oss-cad-suite-linux-x64-20261205.tgz \
      https://github.com/YosysHQ/oss-cad-suite-build/releases/download/2026-12-05/oss-cad-suite-linux-x64-20261205.tgz
    python3 fpga/install.py --full

A file with the wrong checksum (download cut short, other release) is refused and left in place:
delete it and download it again.  After a successful install the archive is deleted.  If the core
install itself fails behind the proxy (pip), set `HTTPS_PROXY` as above.

## Cockpit (graphical interface)

Start it from a terminal, in the repository folder (or with the full path of the launcher, from any
folder):

    fpga/mkbus_ice40up5k gui                   # Linux / macOS
    fpga\mkbus_ice40up5k.cmd gui               # Windows (Command Prompt or PowerShell)
    mkbus_ice40up5k gui                        # if the environment is activated (see Quick start)

It starts a small local server, prints its link and opens it in your default web browser:

    mkbus_ice40up5k cockpit: http://127.0.0.1:<port>/?k=<key>   (Ctrl+C to stop)

Keep the terminal open while you work; **Ctrl+C** in it stops the cockpit (closing the browser tab does
not).  Without a project folder it reopens the last project you used; with none yet, it opens on the
Project page, where you create one from a template or open an existing folder.  Options:

    fpga/mkbus_ice40up5k gui ~/fpga/blinky     # open this project folder
    fpga/mkbus_ice40up5k gui --port 8080       # fixed port (default: any free port)
    fpga/mkbus_ice40up5k gui --no-browser      # do not open the browser: open the printed link yourself

If the browser does not open (no default browser, remote session), copy the printed link, key
included, into a browser on the same computer.

The cockpit has these pages:

* **Live source check**: every time a source file is added or saved, the cockpit checks it at once
  (syntax of each file with Yosys, then the whole design from the top module: missing modules,
  ports; testbenches with Icarus Verilog when installed).  The top bar shows "sources OK" or the
  number of errors / warnings; the Project page lists them per file, and a click opens the editor at
  the line.  **Deeper check (Verilator)** adds a lint (undeclared or unused signals, width
  mismatches, ...) when Verilator is installed.  The Pins page follows the design's ports as you
  edit.
* **Project**: create a project from a template, open one, edit its settings, open the sources in
  your editor: the one chosen in **Setup**, or automatically `$EDITOR` if set (terminal editors such
  as vim or nano open in a terminal window), else Visual Studio Code if installed, else a text editor
  of the system (Notepad++ or Notepad on Windows, TextEdit on macOS, gedit / Kate / Mousepad / ... or
  nano on Linux).
* **Pins**: the board as it is made (outline, connectors and silkscreen read from the KiCad PCB).
  Click a pad, the oscillator, the RESET button, or the markers of the RGB LED, the USB port and the flash to
  give it a port of your design and set its pull-up; or pick pins from the port list.  The map is checked as
  you go and saved in `project.toml`; the `.pcf` file the build will use is shown.
* **Constraints**: the timing constraints, i.e. the project's SDC file: the clocks (with the ones
  worked out automatically from the board oscillator, the PLL and the internal oscillators), the input /
  output delays and the other commands, each with its status (sent to place and route, recorded but not
  checked, error).  Forms add clocks and delays; the file can also be edited in the page, checked
  as you type against the design.  See "Timing constraints" below.
* **Build**: one click, with resource bars, timing and the first error line if something fails.
  A design too slow for its clock is still built (bitstream written), marked "timing FAILED", and
  programming it asks for a confirmation.  "Tool options" adds your own command-line options to Yosys,
  nextpnr and icepack (see "Tool options").
* **Stop** (console bar): stops the tool that is running, e.g. a simulation whose testbench never
  calls `$finish`.
* **Timing**: the results of the last build.  A verdict, then per clock the frequency needed and
  reached, the period, the critical path and the margin (slack); clocks that no constraint reaches.
  The slowest path of each clock step by step (clock to output, logic, routing, setup) as a bar
  against the period, with the Verilog lines it goes through (click to open them) and advice when it
  fails (pipeline, carry chain, a carry chain cut in pieces, routing share: another placement seed, or a lower
  clock).  The slack histogram of every flip-flop input.  **Clock domain crossings and asynchronous inputs**,
  which nextpnr does not check: each register taking a signal from another clock, a pin or the PLL lock,
  with a verdict (2-flip-flop synchronizer, single flip-flop, logic before the synchronizer, word
  crossing bit by bit).  "Build with another seed" tries another placement.
* **Schematic**: the design drawn as a circuit (adders, multiplexers, registers, sub-modules...),
  module by module, before it is mapped to the FPGA; wheel to zoom, drag to pan, click a sub-module to
  open it.  Drawn in the browser by netlistsvg and the ELK layout engine (downloaded by the install).
* **Chip map**: a **Resources** assessment (used / available and % for logic cells, adder cells, flip-flops,
  I/O pins, block RAM, SPRAM, DSP blocks, PLL, oscillators, global buffers, plus the timing margin) with a
  verdict: fits comfortably, getting tight, nearly full, or does not fit (when place and route fails, the
  counts come from synthesis and the reason is shown).  Below it, the iCE40UP5K tile by tile (logic, I/O,
  block RAM, DSP, hard IP) with what the last build placed where, coloured by module instance, and the I/O
  pins used with their port and board names.
* **Blocks**: the hard blocks of the iCE40UP5K, all supported by the open-source tools, with how many the last
  build uses: PLL, 48 MHz and 10 kHz oscillators, RGB LED driver and warm boot (ready-made wrapper modules with
  a simulation model, settings computed for what you ask), global buffers, SPRAM, DSP, I/O cells (DDR,
  registered, tri-state), I3C pads, hard I2C / SPI and the LED PWM controller (instantiation templates with
  every port and parameter commented).  Copy the code or add the file to the project in one click.  Each block
  names the Lattice documents to read and has an expandable practical summary: how it works, typical uses,
  every pin and setting, the board pins that can take it, and what was tested with the open-source tools.
  Every pin has a **timing class** telling how it may be driven (clock, synchronous to a named clock,
  asynchronous OK, clean pulse, setting, or pin), and each block shows its **wiring rules** first.
  The **PLL** wrapper takes the 48 MHz of pin CLK straight from the pad (SB_PLL40_PAD) and computes the
  dividers as IceStorm's icepll does; optional outputs: lock, half frequency (two-output PLL), reset input.
  The **warm boot** wrapper restarts the FPGA into the USB bootloader from your design: programming without
  the buttons.
* **Memory**: RAM and ROM generator: single-port, simple dual-port, true dual-port or ROM; depth,
  width, block RAM / SPRAM / flip-flops or automatic, read latency, output register, write mode,
  clock enable, one or two clocks, initial contents from a hex file.  It writes plain Verilog that Yosys
  maps onto the RAM blocks and that simulates as it is, and shows what it costs (measured by
  synthesizing it, plus what the last build already uses).  Generated memories can be edited later.
  The iCE40 RAM blocks have one write and one read port: a true dual-port memory is built from logic; SPRAM is
  single-port, has no initial contents and keeps its output during a write (no-change).
* **Simulate**: run the testbench, see PASS / FAIL and the waveforms in the page (signal list, zoom,
  cursor with values in hex / decimal / binary); GTKWave or Surfer for more.  Long simulations are
  fine: the waveform file is read a piece at a time (about 1 MB of memory and 30 ms per MB of file, up
  to 1 GB) and a zoomed-out view costs the same as a zoomed-in one.  The FPGA primitives come from Yosys'
  iCE40 library; the PLL, the oscillators and the LED driver have no behaviour there, so the wrappers of the
  Blocks page carry their own model.
* **Program**: find the board's bootloader on USB, write the bitstream into the flash and start it; the flash
  layout; the bootloader install / recovery through the pogo pads.
* **Setup**: tool versions, choice of the editor (the editors installed on the computer, or any
  command; saved for your user), install of the optional OSS CAD Suite.

The cockpit and the command line share the same project files: use either, or both.  It listens on
127.0.0.1 only and every request needs a random per-session key, so other computers and other web
pages cannot use it.  The key is in the link that `gui` prints and opens (`http://127.0.0.1:<port>/?k=...`):
the page is served only with it, so another user of the same computer cannot use your cockpit either;
to open it in another browser, copy that link.  Saving from the cockpit rewrites `project.toml` in a
standard layout (your own comments in it are not kept).

## Commands

| Command | What it does |
|---|---|
| `mkbus_ice40up5k gui [project]` | open the cockpit in the web browser |
| `mkbus_ice40up5k doctor` | check the tools and look for the board's bootloader on USB |
| `mkbus_ice40up5k setup --full` | download the OSS CAD Suite (dfu-util, simulator, viewers) |
| `mkbus_ice40up5k templates` | list the project templates |
| `mkbus_ice40up5k new <dir> [-t template]` | create a project (default template: blinky; `-t empty`: `project.toml` only, also in a folder that already holds your design files) |
| `mkbus_ice40up5k pins [-p <project>] [--free]` | list the board pins (and which ones a project uses) |
| `mkbus_ice40up5k check [--lint]` | check the sources (syntax, design, testbench; `--lint`: Verilator) without building |
| `mkbus_ice40up5k build [-v] [--seed N]` | synthesis, pin check, place and route, bitstream |
| `mkbus_ice40up5k sim [--view]` | run the testbench, optionally open the waveforms; skipped (not an error) when the project has no testbench |
| `mkbus_ice40up5k program [--wait S] [-d vid:pid]` | write the bitstream into the board through its USB bootloader, then start it; `--wait`: time to start the bootloader |
| `mkbus_ice40up5k detect [--wait S]` | look for the board's bootloader on USB |
| `mkbus_ice40up5k udev` | Linux: print the USB permission rule for the bootloader |
| `mkbus_ice40up5k pll <MHz> -o rtl/pll.v` | write a PLL module (SB_PLL40_PAD on pin CLK) for an output frequency |
| `mkbus_ice40up5k pogo <image> [--programmer iceprog\|ch347]` | write a flash image (the bootloader) through the pogo pads, with a jig |
| `mkbus_ice40up5k selftest` | build and simulate every template (checks the installation) |

Commands that work on a project take its folder as an argument, or use the current folder.
Outputs and logs go to `<project>/build/`.

## Project file

Each project folder has a `project.toml`:

```toml
[project]
name = "blinky"
top = "top"                     # top-level module
sources = ["rtl/*.v"]           # Verilog / SystemVerilog files, globs allowed (also outside the folder)
exclude = ["rtl/old_*.v"]       # left out of sources / testbench (files, globs or folders; optional)
testbench = ["sim/tb.v"]        # for `sim` (optional: without one the simulation is skipped)
tb_top = "tb"
reader = "auto"                 # SystemVerilog reader: auto (default), slang or yosys (see below)

[timing]                        # optional: the default is timing.sdc
sdc = "timing.sdc"              # timing constraints (SDC), see "Timing constraints"

[program]
device = "auto"                 # the board's USB bootloader, or a USB ID "vid:pid"

[oss]                           # optional: extra options of each tool (see below)
synth_ice40 = "-abc9"
nextpnr = "--placer-heap-alpha 0.2 --tmg-ripup"

[pins]                          # top-level port = board pin
clk   = "CLK"                   # 48 MHz oscillator
rst_n = "RESET"                 # RESET button (active low)
btn   = { pin = "IOB_29b", pullup = "10k" }
tx    = "TX"
data  = ["J3.1", "J3.2", "J3.3", "J3.4"]   # bus: data[0], data[1], ...
"bus[7]" = "J4.9"                          # one bit of a bus
led_r = "LED_R"                            # RGB LED: from SB_RGBA_DRV only
mode  = { tie = 1 }                        # input without a pin, fixed at logic 1
sel   = ["J4.3", { tie = 0 }]              # bus: sel[0] on a pin, sel[1] fixed at 0
```

**Ports without a pin.**  A pin constraint file (`.pcf`) cannot say "not connected": nextpnr stops on
a port that has no `set_io` (or, told to accept it, places it on a pin of its own choice, which would drive a
random header pin).  So the build changes the top level of the design instead:

* an **output** (or inout) left out of `[pins]` is **not connected**: the build removes the port and
  the logic that only drives it (a warning lists them).  Some bits of a bus may have pins and the
  others not.  What the design reads from an unconnected inout is undefined.
* an **input** needs a pin, or a fixed value: `{ tie = 0 }` or `{ tie = 1 }`.  An input left out
  stops the build, since its value would be unknown.  The constant propagates through the design
  (a reset input tied inactive removes the reset logic, for example).

How: Yosys deletes these ports (and ties the inputs) before synthesis; a bus with only some bits on pins is
split into one-bit ports (`sel[0]`, `sel[1]`...), which keeps the names of the pin map.  The simulation is
not changed: the testbench drives every input itself.  In the cockpit, the board pin column of the Pins page
offers "tie 0" / "tie 1" for the inputs, and says "not connected" for the outputs without a pin.

Globs pick up new files automatically (`rtl/**/*.v` also searches sub-folders); `exclude` leaves
files out without deleting them, for example an old version kept for reference.  In the cockpit each
file has an "in the project" checkbox that edits this list; excluded files stay listed (crossed out)
so they can be ticked back.  Ticking a file excluded by a pattern replaces the pattern with the files
it matches at that moment (except the one ticked), after a confirmation.

A project whose file lists have a problem (a glob matching no file, every source excluded) still
opens: the problem is shown as an error, and check / build / simulation wait until it is fixed.
The testbench is optional: a project without one builds normally and `sim` (or Simulate in the
cockpit) is skipped; a testbench entry matching no file is only a warning, it skips the simulation
and does not block the build.

File names are relative to the project folder, or absolute (`~` allowed), and the files may live
outside the project folder: `sources = ["rtl/*.v", "../common/uart.v", "~/ip/fifo/*.v"]`.  The tools
get such files as `../` paths from the project folder (the WebAssembly tools of the core install
cannot read some absolute paths, `/tmp` for example), and the cockpit lists and opens them under
that name.  In the cockpit, "Add files…" next to the sources and testbench lists picks a file, or
every Verilog file of a folder (written relative when the file is near the project, up to
`../../../`, absolute otherwise).

### Tool options

The build gives each tool the options it needs for this board, and they stay.  `[oss]` adds your own options
for the cases where you know a tool and want one of its options for a reason of your own: a placer setting
when timing is tight, `-abc9` to compare results, and so on.  In the cockpit: Build page, "Tool options".  It
shows the options the build gives under each field, and an "Options…" button prints the tool's own help in
the console.

| key | tool (build step) | your options go |
|---|---|---|
| `synth_ice40` | Yosys `synth_ice40` command (1, synthesis) | after `synth_ice40 -device u -dsp -spram` |
| `nextpnr` | `nextpnr-ice40` (3, place and route) | after the build's options |
| `icepack` | IceStorm `icepack` (4, bitstream) | after `-s`, before the input and output files |

Each value is a command-line string (quote a value that has spaces; forward slashes in paths), or a
list with one argument per element.  The build log and `build/build.json` record the options used.
The build checks the options before it starts and refuses, with the reason:

* options the build sets itself (netlist, output and report files, the device and package, `-top`, `-json`,
  `-device`, icepack's `-s`);
* options that another setting owns: `--seed` / `-r` (seed field, `build --seed`), `--sdc` / `--freq`
  (Constraints page), `--pcf` (Pins page), `--pcf-allow-unconstrained` (ports without a pin, above);
* options that would leave no bitstream (`--pack-only`, `--no-place`, `-run`, icepack's `-u` or picture
  options) or hide the messages the build reads (`-q`).

An abbreviated option name (for example `--see` for `--seed`, which nextpnr accepts) is checked in the same
way.  Everything else is passed to the tool as written.

### SystemVerilog

Yosys reads the sources (live check, schematic, build) with one of two readers, chosen by `reader` in
`[project]` (cockpit: Project tab, "SystemVerilog reader"):

* `slang`: Yosys' `read_slang` ([yosys-slang](https://github.com/povik/yosys-slang), built into the
  Yosys of both toolchains), a complete SystemVerilog 2017 front end: packages and `import pkg::*`
  (in a module header, inside a module or at file level), `pkg::NAME`, typedefs, enums, packed
  structs, interfaces, `always_ff` / `always_comb`, in any file order.
* `yosys`: Yosys' built-in `read_verilog -sv`: Verilog 2005 and a subset of SystemVerilog (no
  `import` in or before a module, no package types).
* `auto` (default): `slang` when a source is a `.sv` file, `yosys` otherwise (the Verilog templates
  and projects keep the reader they were made with; with `slang` they give the same bitstreams).

With `slang` the live check reads all the sources together (a package and its users live in different
files) and reports each message on its file; the iCE40 primitives (`SB_PLL40_PAD`, `SB_RGBA_DRV`, ...) are
given to slang as black boxes generated from Yosys' cell library (`build/ice40_prims_bb.v`).  The tools that
read the files in the order given (Icarus Verilog, Verilator) get the files that declare packages first, each
after the packages it uses, whatever the order of `sources`.

A new project starts from a template or empty (`mkbus_ice40up5k new <dir> -t empty`, or "empty" in the
cockpit's New project card): the empty project is a `project.toml` with no source, no testbench and
no pin, ready for your own files; it can be created in a folder that already holds them.

### Board pins and I/O options

A board pin can be named by its board name (`SCK`, `TX`, `CLK`, `RESET`, `LED_R`, `USB_DP`, `FLASH_SS`,
header pins by their Lattice I/O name `IOB_29b`), its connector position (`J3.1`), its Lattice I/O name
(`IOT_45a`), its package pin (`37`) or its net name (`MB_SCK`).  `mkbus_ice40up5k pins` prints the table with
the silkscreen labels.  The build stops with a clear message if a port has no pin, a pin is used twice, an
output goes to an input-only pin (CLK, RESET) or an option is misspelled.

The iCE40 I/O has no drive strength, slew rate, pull-down or hysteresis setting: only a pull-up (each option
was checked to change the bitstream).  All pins are 3.3 V LVCMOS33.

| Option | Values | Default | Applies to |
|---|---|---|---|
| `pull` | `up`, `none` | `up` (`none` on CLK, RESET, SCL, SDA, USB, flash: pulled on the board) | all |
| `pullup` | `3.3k`, `6.8k`, `10k`, `100k` | `100k` | with `pull = up` |

### Rules of the board checked by the build

Found by building each case with nextpnr-ice40; the build stops before place and route with a clear message:

* **RGB LED pins** (`LED_R`, `LED_G`, `LED_B`, pins 41 / 39 / 40): the LED D5 has no series resistor.  They
  take only the RGB outputs of `SB_RGBA_DRV`, each on its own colour (RGB0 green, RGB1 blue, RGB2 red).  nextpnr
  alone accepts a plain output there, which would drive the LED with no current limit.
* **PLL**: the PLL takes its clock on pin CLK (35) as `SB_PLL40_PAD` / `SB_PLL40_2F_PAD`; `SB_PLL40_CORE` cannot
  be placed while CLK is used as an input; a two-output PLL takes the input path of pin 37 (mikroBUS SCK); the
  iCE40UP5K has one PLL.
* **I3C pads**: `SB_IO_I3C` only on `IOT_37a` (J3.4) and `IOT_36b` (J3.5).

In the cockpit the **Pins** page lists what the selected pin can do (global buffer input, PLL input pad, DDR /
registered I/O, I3C pad, LED driver output) and highlights on the board the pins that can do a chosen one.

## Timing constraints

Each project has an SDC file, `timing.sdc` (Constraints page of the cockpit), with the standard
timing constraints: clocks, input / output delays, false paths, and so on.  The file is kept
complete, so it stays valid for other tools, but nextpnr uses only part of it:

* **Synthesis** (Yosys) reads no constraint: it always maps the logic for the smallest depth.
* **Place and route** (nextpnr-ice40) checks every path between flip-flops against the **clocks**.  The build
  checks the SDC file, then writes `build/<name>.sdc` for nextpnr with one `create_clock` per clock of the file
  (`create_generated_clock` converted).
* Clocks found **automatically**: the port on pin CLK gets the 48 MHz of the oscillator when the file does
  not constrain it, and nextpnr-ice40 works out the outputs of the PLL and of the internal oscillators
  (`SB_HFOSC`, `SB_LFOSC`) itself.  The Constraints page shows them too, computed here from the same settings;
  a `create_clock` or `create_generated_clock` for them is allowed, and checked against those settings.
* **Input / output delays** (`set_input_delay`, `set_output_delay`) are recorded but **not checked**:
  nextpnr's SDC reader takes clocks only.
* **Other commands** (`set_false_path`, `set_multicycle_path`, `set_clock_groups`, ...) are kept
  but not applied, so a crossing between two clocks is still reported.

An unknown command, a name that is not in the design or a wrong value stops the build with the
line number.  A clock that no constraint reaches (a counter output used as a clock, for example)
is reported after place and route as "no constraint".  Old projects with `[clock] mhz` still
build: that value is the target of the clocks the SDC file leaves out, until it is removed on the
Constraints page.

## Board pins

* **CLK**: 48 MHz oscillator (global buffer input G0, the input pad of the PLL).  48 MHz is what a USB
  full-speed core needs; /4 = 12 MHz.
* **RESET**: push button, active low, debounced on the board.  Held while the FPGA boots, it starts the USB
  bootloader instead of your design.
* **mikroBUS** (J1, J2): RST, CS, SCK, MISO, MOSI, PWM, INT, RX, TX, SCL, SDA (AN is not connected,
  the FPGA has no ADC).  SCL and SDA have 4.7k pull-ups on the board.  SCK (G1) and SCL (G6) are global inputs.
* **Headers** J3 and J4 (top of the board): 16 user I/O; J3.2 (`IOB_25b`) is a global input (G3), J3.4 / J3.5
  the I3C pads.  J4.1 is the board's 3.3 V, J4.2 and pin 10 of both headers GND.
* **LED_R / LED_G / LED_B**: the RGB LED D5, through `SB_RGBA_DRV` only.
* **USB_DP / USB_DN / USB_PU**: the USB port, for your own USB designs (a 48 MHz USB core such as no2usb):
  D+ / D- through 22 ohm, and the 1.5k D+ pull-up switched by USB_PU (high: attached).  Designs without USB may
  leave them out: pull-downs on the board keep the port detached.
* **FLASH_SCK / FLASH_SS / FLASH_MOSI / FLASH_MISO**: the SPI flash, for your design's data once it runs (from
  0x0a0000; the bootloader keeps 0x000000-0x07ffff write-protected).  Keep FLASH_SS high when not used.
* CDONE and CRESET_B are configuration pins of the board, not available to designs.

The pin data comes from the board design (`tools/design.py`, via `tools/gen_pcf.py`).

## Programming

The board is programmed over its USB port, through its own bootloader (no2bootloader, USB DFU class), with
dfu-util: no programmer, no adapter, no driver to install.

1. Connect the board's USB port to the computer.
2. Start the bootloader: **hold RESET, press and release RELOAD, release RESET**.  The RGB LED breathes blue.
3. `mkbus_ice40up5k program` (or Program in the cockpit): the bitstream is written into the flash (slot at
   0x080000) and starts at once; it also starts at every power-up and RELOAD.

`program --wait 20` (the cockpit waits by default) gives you 20 s to press the buttons after starting it.
With the `reboot_dfu` template (or its `rtl/reboot.v` in your design) holding RESET for 2 s starts the
bootloader from the running design: no RELOAD needed.

Access to the board, once per computer (`mkbus_ice40up5k doctor` tells you when it is needed):

* Linux: install the rule printed by `mkbus_ice40up5k udev` (it gives the logged-in user access to the
  bootloader), then unplug and plug the board.
* Windows 8.1 and later: nothing: the bootloader asks Windows to use its own WinUSB driver.  Windows 7: install
  WinUSB with [Zadig](https://zadig.akeo.ie) for the bootloader's USB ID.
* macOS: nothing.

The bootloader's USB ID is `1209:0001`, a pid.codes test ID for boards used in-house (see
`bootloader/README.md`); `[program] device` or `program -d vid:pid` choose another one. Which USB ID your own
USB designs should use, and how to get one: [USB IDs](../docs/README.md#usb-ids-vidpid).

**Bootloader install and recovery**: `mkbus_ice40up5k pogo <image>` writes a whole flash image through the
pogo pads TP1-TP6 on the bottom of the board, with a jig that ties CRST to GND, and an FTDI FT232H / FT2232H
adapter (iceprog, default) or a WCH CH347 adapter (`--programmer ch347`, flashrom).  It is needed once per new
board, or if the flash was ever erased.  See `bootloader/README.md`.

## Toolchains

| | core (default install) | full (`--full`) |
|---|---|---|
| synthesis, place and route, bitstream | YoWASP Yosys + nextpnr-ice40 with IceStorm (WebAssembly), pinned in `pyproject.toml` | OSS CAD Suite native binaries, release pinned in `toolchain.py` |
| programming, simulation, waveforms | from the PATH if installed | included |

If the OSS CAD Suite is installed it is used; `--toolchain yowasp` or `--toolchain oss-cad-suite`
(or the `MKBUS_TOOLCHAIN` environment variable) forces one.  The download of the OSS CAD Suite is
checked against the SHA-256 published by its GitHub release.

## Limits

* Languages: Verilog and SystemVerilog (synthesizable SystemVerilog 2017 through slang, see
  "SystemVerilog"; Icarus Verilog simulates a smaller subset: no `unique case` checks, few classes).
  VHDL is not supported.
* The timing report comes from nextpnr's model of the device (Project IceStorm): keep a margin.  It covers the
  paths between flip-flops (setup side); input / output timing and crossings between clocks are not timed (the
  Timing page checks the crossings structurally).
* In simulation the PLL, the oscillators, the LED driver and the hard I2C / SPI blocks have no behaviour in
  Yosys' library: use the Blocks page wrappers, which carry a model.
* The UltraPlus is not a fast FPGA: logic with counters and adders runs at about 50 to 80 MHz.

## Maintainers

* The pin database `src/mkbus_ice40up5k/board/mikroBUS_ice40up5k.json` is generated: edit `tools/design.py`
  and run `python3 tools/gen_pcf.py`.
* The templates' wrapper files (`rgb_led.v`, `pll.v`, `reboot.v`) are made by the Blocks page generators;
  `python -m unittest discover -s fpga/tests` checks that the templates build, and `mkbus_ice40up5k selftest`
  that they build and pass their testbenches.
* Updating the core tools: change the two pinned versions in `pyproject.toml` together, reinstall, run
  `mkbus_ice40up5k selftest` and `python -m unittest discover -s fpga/tests`.  CI (`.github/workflows/fpga.yml`)
  does both on Linux and Windows; run it by hand with the "full" option to test the OSS CAD Suite too.
* The tests never use your settings (they set `MKBUS_SETTINGS`).
* Updating the OSS CAD Suite: set `OSS_CAD_DATE` and the five SHA-256 digests in `toolchain.py`
  (from the GitHub release page or `api.github.com/repos/YosysHQ/oss-cad-suite-build/releases/tags/<date>`),
  and the release date in "Core and full install" / "If the download fails" above (file names, URLs).
  The bootloader (`bootloader/build.sh`) needs an older release, see `bootloader/README.md`.

Licences of the tools and trademark notes: [THIRD_PARTY.md](THIRD_PARTY.md).
