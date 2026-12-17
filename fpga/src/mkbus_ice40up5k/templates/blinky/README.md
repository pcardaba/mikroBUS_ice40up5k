# Blink the RGB LED of the board

The user RGB LED D5 steps through red, green, blue and off, 1.4 s each; it is white while RESET is
held.  Nothing to wire: the LED is on the board, driven by the FPGA's constant-current driver
(`rtl/rgb_led.v`, made on the Blocks page: RGB LED driver).

    mkbus_ice40up5k build      # bitstream in build/
    mkbus_ice40up5k sim        # testbench (needs Icarus Verilog: mkbus_ice40up5k setup --full)
    mkbus_ice40up5k program    # over USB: hold RESET, press RELOAD, release RESET first (bootloader)
