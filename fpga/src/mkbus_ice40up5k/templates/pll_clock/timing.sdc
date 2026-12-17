# Timing constraints (SDC) of this project: edit them on the Constraints page of the cockpit, or here.
# The build sends the clocks to nextpnr (place and route), which checks every path between flip-flops
# against them.  Times in nanoseconds.

# board oscillator X1 (pin CLK): 48 MHz
create_clock -name clk -period 20.833 [get_ports {clk}]

# fast_clk, the PLL output (60 MHz), needs no line: nextpnr works it out from the PLL settings (x 1.25).
