# Start the USB bootloader from the design: hold RESET 2 s

Normally the bootloader starts when RESET is held while the FPGA boots (RESET + RELOAD).  This design
starts it by itself when RESET is held for 2 s (SB_WARMBOOT, `rtl/reboot.v` made on the Blocks page:
Warm boot): one hand, one button, then `mkbus_ice40up5k program`.  The LED blinks green while the design
runs and is red while RESET is held.  Copy `rtl/reboot.v` and the hold counter into your own designs.
