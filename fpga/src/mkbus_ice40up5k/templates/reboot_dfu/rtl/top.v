// Program without RELOAD: hold RESET for 2 s and the design starts the USB bootloader itself
// (SB_WARMBOOT, image 1).  Meanwhile the LED blinks green; it is red while RESET is held.
// Copy rtl/reboot.v and the hold counter below into your own designs to keep this convenience.
module top #(
    parameter integer HOLD = 96000000,   // clocks RESET must be held: 2 s at 48 MHz
    parameter integer BLINK_BITS = 25    // green blink period 2^BLINK_BITS / 48 MHz = 0.7 s
) (
    input  wire clk,                     // 48 MHz oscillator
    input  wire rst_n,                   // RESET button, active low
    output wire led_r,
    output wire led_g,
    output wire led_b
);
    // Bring the button into the clock domain (two flip-flops against metastability).
    reg [1:0] rst_sync = 2'b00;
    always @(posedge clk) rst_sync <= {rst_sync[0], rst_n};
    wire pressed = ~rst_sync[1];

    reg [31:0] held = 0;
    reg        go = 1'b0;
    always @(posedge clk) begin
        held <= pressed ? (held == HOLD ? held : held + 1'b1) : 32'd0;
        go   <= pressed && held == HOLD;
    end
    reboot u_reboot (.clk(clk), .go(go));

    reg [BLINK_BITS-1:0] blink = 0;
    always @(posedge clk) blink <= blink + 1'b1;

    rgb_led u_led (.red(pressed), .green(~pressed & blink[BLINK_BITS-1]), .blue(1'b0),
                   .led_r(led_r), .led_g(led_g), .led_b(led_b));
endmodule
