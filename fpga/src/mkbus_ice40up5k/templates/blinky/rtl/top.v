// Blinky: the RGB LED D5 of the board steps through red, green, blue and off (1.4 s each);
// white while RESET is held.  No wiring needed.
module top #(
    parameter integer DIV_BITS = 28      // 4 colour steps of 2^(DIV_BITS-2) / 48 MHz = 1.4 s
) (
    input  wire clk,                     // 48 MHz oscillator
    input  wire rst_n,                   // RESET button, active low (asynchronous to clk)
    output wire led_r,                   // RGB LED D5, through the constant-current driver
    output wire led_g,
    output wire led_b
);
    // Bring the button into the clock domain (two flip-flops against metastability).
    reg [1:0] rst_sync = 2'b00;
    always @(posedge clk) rst_sync <= {rst_sync[0], rst_n};
    wire rst = ~rst_sync[1];

    reg [DIV_BITS-1:0] count = 0;
    always @(posedge clk)
        if (rst) count <= 0;
        else     count <= count + 1'b1;

    wire [1:0] colour = count[DIV_BITS-1:DIV_BITS-2];    // 0 red, 1 green, 2 blue, 3 off
    rgb_led u_led (
        .red  (rst | colour == 2'd0),
        .green(rst | colour == 2'd1),
        .blue (rst | colour == 2'd2),
        .led_r(led_r), .led_g(led_g), .led_b(led_b)
    );
endmodule
