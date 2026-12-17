# mikroBUS SPI target: registers a host board reads and writes

The FPGA is an SPI peripheral of the mikroBUS host (mode 0, up to about 8 MHz).  Each transfer is 2 bytes
with CS low: a command byte (bit 7 = write, bits 1:0 = register), then the data byte (the FPGA answers
a read in that byte).  Registers: 0 ID (0xA5), 1 RGB LED (bit 0 red, 1 green, 2 blue), 2 scratch,
3 number of transfers.  Example: write 0x81 0x04 to light the LED blue.

The SPI pins are sampled with the 48 MHz clock, so the whole design has one clock.  (SCK is on a global
input of the FPGA, for designs that clock their logic with SCK itself.)
