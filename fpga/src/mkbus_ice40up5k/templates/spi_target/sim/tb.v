`timescale 1ns / 1ps
// Testbench: an SPI host (mode 0, 4 MHz) reads the ID, writes and reads back registers, lights the LED.
module tb;
    reg clk = 0, rst_n = 0, sck = 0, cs_n = 1, mosi = 0;
    wire miso, led_r, led_g, led_b;
    always #10.417 clk = ~clk;           // 48 MHz

    top dut (.clk(clk), .rst_n(rst_n), .sck(sck), .cs_n(cs_n), .mosi(mosi), .miso(miso),
             .led_r(led_r), .led_g(led_g), .led_b(led_b));

    task xfer(input [7:0] cmd, input [7:0] data, output [7:0] got);   // one 2-byte transfer
        reg [15:0] out;
        integer i;
        begin
            out = {cmd, data};
            cs_n = 0; #200;
            for (i = 15; i >= 0; i = i - 1) begin
                mosi = out[i]; #125;
                sck = 1; if (i < 8) got[i] = miso; #125;
                sck = 0;
            end
            #200 cs_n = 1; #300;
        end
    endtask

    reg [7:0] r;
    integer errors = 0;
    initial begin
        $dumpfile("build/wave.vcd");
        $dumpvars(0, tb);
        repeat (5) @(posedge clk);
        rst_n = 1; #200;
        xfer(8'h00, 8'h00, r); if (r !== 8'hA5) begin $display("FAIL: ID %h, expected A5", r); errors = errors + 1; end
        xfer(8'h82, 8'h3C, r);
        xfer(8'h02, 8'h00, r); if (r !== 8'h3C) begin $display("FAIL: scratch %h, expected 3C", r); errors = errors + 1; end
        xfer(8'h81, 8'h02, r);                                       // green on
        if (!(led_g === 1'b0 && led_r !== 1'b0 && led_b !== 1'b0)) begin $display("FAIL: LED not green"); errors = errors + 1; end
        xfer(8'h03, 8'h00, r); if (r !== 8'd4) begin $display("FAIL: %0d transfers counted, expected 4", r); errors = errors + 1; end
        if (miso !== 1'bz) begin $display("FAIL: MISO driven while CS is high"); errors = errors + 1; end
        if (errors == 0) $display("PASS: ID read, register written and read back, LED green, transfers counted");
        $finish;
    end
endmodule
