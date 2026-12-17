// Run logic at 60 MHz from the PLL.
module top (
    input  wire clk,                     // 48 MHz oscillator: the PLL takes it straight from the pin
    input  wire rst_n,                   // RESET button, active low
    output wire led,                     // J3.1: blinks at 60 MHz / 2^26 (0.9 Hz)
    output wire locked,                  // J3.2: PLL lock
    output wire div8                     // J3.3: 60 MHz / 8 = 7.5 MHz, for an oscilloscope
);
    wire fast_clk;
    pll u_pll (.clock_pin(clk), .clock_out(fast_clk), .locked(locked));

    // reset synchronized to the fast clock, held while the PLL is not locked
    reg [1:0] rst_sync = 2'b00;
    always @(posedge fast_clk) rst_sync <= {rst_sync[0], rst_n & locked};
    wire rst = ~rst_sync[1];

    reg [25:0] count = 0;
    always @(posedge fast_clk)
        if (rst) count <= 0;
        else     count <= count + 1'b1;

    assign led  = count[25];
    assign div8 = count[2];
endmodule
