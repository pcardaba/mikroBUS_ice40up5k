# PLL: 60 MHz from the 48 MHz oscillator

The PLL (SB_PLL40_PAD) multiplies the oscillator by 1.25.  A counter in the 60 MHz domain toggles J3.1
at 60 MHz / 2^26 (about 0.9 Hz, blink an LED), J3.2 shows LOCK, and J3.3 outputs the PLL clock divided
by 8 (7.5 MHz) to measure with an oscilloscope or a frequency counter.  (Logic like this 26-bit counter
reaches about 70 MHz on the iCE40UP5K: the Timing page tells how fast your own design can go.)

The PLL takes its clock straight from the pad of pin CLK: the port `clk` goes to the PLL and to
nothing else.  Other frequencies: Blocks page (PLL), or `mkbus_ice40up5k pll <MHz> -o rtl/pll.v`.
The wrapper carries an ideal model of the PLL, so the testbench checks the lock and the frequency.

Timing: `timing.sdc` constrains `clk` (48 MHz); nextpnr works out the 60 MHz of `fast_clk` from the
PLL settings, so place and route checks that domain too (Constraints page).
