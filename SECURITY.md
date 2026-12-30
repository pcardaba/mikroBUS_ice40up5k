# Security policy

## Reporting a vulnerability

Please report security problems **privately**, not in a public issue: on the repository page, open the
**Security** tab and choose **Report a vulnerability**
([direct link](https://github.com/pcardaba/mikroBUS_ice40up5k/security/advisories/new)). Say what is affected,
how to reproduce it and what an attacker could do with it.

This is a small educational project maintained in spare time: reports are answered on a best-effort basis,
and a fix is published with a note in the repository once it is ready.

## What is covered

* **FPGA tools** (`fpga/`): the installer and its downloads (checksums, extraction), and the cockpit, which
  is a web server on the local machine (`mkbus_ice40up5k gui`: loopback interface only, session key in the
  link). Examples: a web page or a project file that makes the cockpit read, write or run something it should
  not; a download that is not checked.
* **Design generators** (`tools/`) and the **workflows** (`.github/`).
* Only the current `main` branch is maintained.

## What is not

* **USB bootloader**: it is [no2bootloader](https://github.com/no2fpga/no2bootloader), used unmodified apart
  from the board entry in `bootloader/`. Report problems of the bootloader itself to that project; a mistake
  in the board entry (pins, flash protection, USB descriptors) belongs here.
* **Third-party tools** downloaded at install time (Yosys, nextpnr, IceStorm, OSS CAD Suite, dfu-util...):
  report them to their projects, listed in [fpga/THIRD_PARTY.md](fpga/THIRD_PARTY.md). A pinned version here
  that has a known vulnerability is welcome as a report or an ordinary issue.
* **Hardware faults** (schematic or layout errors, electrical safety): these are not secrets, open an ordinary
  [issue](https://github.com/pcardaba/mikroBUS_ice40up5k/issues).
