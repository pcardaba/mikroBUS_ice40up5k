#!/bin/sh
# Build the USB DFU bootloader image (no2bootloader) for the iCE40UP5K mikroBUS add-on board rev 2.0.
#
#   bootloader/build.sh            -> build/no2bootloader-mikrobus-ice40up5k.bin  (multiboot image, write at 0)
#
# no2bootloader is not copied into this repository: the script clones it at a fixed commit into build/
# (ignored by git) and applies the board entry bootloader/no2bootloader-mikrobus-ice40up5k.patch.
# The clone in build/no2bootloader belongs to this script: it is reset to the fixed commit at every run.
#
# Tools on the PATH: yosys, nextpnr-ice40, icepack (OSS CAD Suite) and riscv-none-elf-gcc (xPack), git, make,
# python3.  If build/toolchain/ holds them (see bootloader/README.md) they are used automatically.
# Known good: OSS CAD Suite 2025-12-01 (Yosys 0.59, nextpnr 0.9), xPack riscv-none-elf-gcc 15.2.0-1.
# OSS CAD Suite 2026-12-10 (Yosys 0.71) fails on this version of the bootloader sources.
set -e

COMMIT=37dda02fba084f85f6da31ee228d3bbabbb91add      # no2bootloader v0.5-56 (2026-01-29)
BOARD=mikrobus-ice40up5k
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(dirname "$HERE")
SRC=$ROOT/build/no2bootloader
OUT=$ROOT/build/no2bootloader-$BOARD.bin

for d in "$ROOT"/build/toolchain/oss-cad-suite-20251201/bin "$ROOT"/build/toolchain/xpack-riscv-none-elf-gcc-*/bin; do
	[ -d "$d" ] && PATH=$d:$PATH
done
export PATH
for t in yosys nextpnr-ice40 icepack riscv-none-elf-gcc git make python3; do
	command -v $t >/dev/null || { echo "missing tool: $t (see bootloader/README.md)" >&2; exit 1; }
done

python3 "$ROOT/tools/check_bootloader.py"

if [ ! -d "$SRC/.git" ]; then
	mkdir -p "$ROOT/build"
	git clone https://github.com/no2fpga/no2bootloader.git "$SRC"
fi
cd "$SRC"
git fetch -q origin
git checkout -q -f $COMMIT
git clean -q -fdx
git submodule -q update --init --recursive
git submodule -q foreach --recursive "git checkout -q -f . && git clean -q -fdx"
git apply "$HERE/no2bootloader-$BOARD.patch"

make -C gateware/ice40-stub BOARD=$BOARD PRE_CLEAN=1 bootloader > "$ROOT/build/no2bootloader-$BOARD.log" 2>&1 || {
	tail -20 "$ROOT/build/no2bootloader-$BOARD.log" >&2
	echo "build failed: see build/no2bootloader-$BOARD.log" >&2
	exit 1
}
cp gateware/ice40-stub/build-tmp/bootloader.bin "$OUT"

echo "timing:"
grep -h "Max frequency" gateware/ice40/build-tmp/no2bootloader-ice40.pnr.rpt gateware/ice40-stub/build-tmp/ice40-stub.pnr.rpt | tail -n +3 | sed 's/^Info: /  /'
if grep -h "Max frequency" gateware/ice40/build-tmp/no2bootloader-ice40.pnr.rpt gateware/ice40-stub/build-tmp/ice40-stub.pnr.rpt | grep -q FAIL; then
	echo "timing FAILED: try another seed (make -C gateware/ice40 SEED=n)" >&2
	exit 1
fi
echo "written $OUT ($(wc -c < "$OUT") bytes)"
