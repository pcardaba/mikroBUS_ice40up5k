// mikroBUS SPI target (peripheral): a host board reads and writes 4 registers over SPI (mode 0).
// A transfer is 2 bytes while CS is low: command, then data.
//   command bit 7 = 1: write the data byte to register command[1:0]; 0: read it (the FPGA sends it as the
//   second byte).  Registers: 0 ID (0xA5, read-only), 1 RGB LED (bit 0 red, 1 green, 2 blue), 2 scratch,
//   3 counter of the transfers.
// SCK, MOSI and CS are sampled with the 48 MHz clock (SCK up to about 8 MHz): one clock domain, no crossing.
module top (
    input  wire clk,                     // 48 MHz oscillator
    input  wire rst_n,                   // RESET button, active low
    input  wire sck,                     // mikroBUS SCK (J1.4)
    input  wire cs_n,                    // mikroBUS CS (J1.3)
    input  wire mosi,                    // mikroBUS MOSI (J1.6)
    output wire miso,                    // mikroBUS MISO (J1.5): driven only while CS is low
    output wire led_r,
    output wire led_g,
    output wire led_b
);
    // Bring the button into the clock domain (two flip-flops against metastability).
    reg [1:0] rst_sync = 2'b00;
    always @(posedge clk) rst_sync <= {rst_sync[0], rst_n};
    wire rst = ~rst_sync[1];

    // synchronizers of the SPI inputs (asynchronous to clk), and edge detection of SCK
    reg [2:0] sck_s = 3'b000, cs_s = 3'b111;
    reg [1:0] mosi_s = 2'b00;
    always @(posedge clk) begin
        sck_s  <= {sck_s[1:0], sck};
        cs_s   <= {cs_s[1:0], cs_n};
        mosi_s <= {mosi_s[0], mosi};
    end
    wire selected = ~cs_s[1];
    wire rise = sck_s[2:1] == 2'b01;     // sample MOSI
    wire fall = sck_s[2:1] == 2'b10;     // shift MISO

    reg [7:0] regs [0:3];
    integer i;
    initial for (i = 0; i < 4; i = i + 1) regs[i] = 8'h00;

    reg [3:0] nbits = 0;                 // bits received in this transfer
    reg [7:0] shift_in = 0, shift_out = 0, cmd = 0;
    always @(posedge clk) begin
        if (rst) begin
            regs[1] <= 8'h00; regs[2] <= 8'h00; regs[3] <= 8'h00;
        end
        if (!selected) begin
            nbits <= 0;
            shift_out <= 8'h00;
        end else if (rise) begin
            shift_in <= {shift_in[6:0], mosi_s[1]};
            nbits <= nbits + 1'b1;
            if (nbits == 4'd7) begin                         // command byte complete
                cmd <= {shift_in[6:0], mosi_s[1]};
            end else if (nbits == 4'd15) begin               // data byte complete
                if (cmd[7] && cmd[1:0] != 2'd0) regs[cmd[1:0]] <= {shift_in[6:0], mosi_s[1]};
                regs[3] <= regs[3] + 1'b1;
            end
        end else if (fall) begin
            if (nbits == 4'd8)                                // first data bit goes out on this edge
                shift_out <= cmd[1:0] == 2'd0 ? 8'hA5 : regs[cmd[1:0]];
            else
                shift_out <= {shift_out[6:0], 1'b0};
        end
    end
    // MISO is driven only while CS is low (other targets share the line): an I/O cell in tri-state mode
    SB_IO #(.PIN_TYPE(6'b1010_01)) u_miso (.PACKAGE_PIN(miso), .OUTPUT_ENABLE(selected), .D_OUT_0(shift_out[7]));

    rgb_led u_led (.red(regs[1][0]), .green(regs[1][1]), .blue(regs[1][2]), .led_r(led_r), .led_g(led_g), .led_b(led_b));
endmodule
