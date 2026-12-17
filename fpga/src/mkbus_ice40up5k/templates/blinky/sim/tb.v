`timescale 1ns / 1ps
// Testbench: with DIV_BITS = 6 the colour must change every 16 clock cycles: red, green, blue, off.
module tb;
    reg clk = 0, rst_n = 0;
    wire led_r, led_g, led_b;
    always #10.417 clk = ~clk;           // 48 MHz

    top #(.DIV_BITS(6)) dut (.clk(clk), .rst_n(rst_n), .led_r(led_r), .led_g(led_g), .led_b(led_b));

    // the LED driver sinks current (pin 0) while a colour is on
    wire [2:0] on = {led_r === 1'b0, led_g === 1'b0, led_b === 1'b0};
    integer errors = 0, k;
    initial begin
        $dumpfile("build/wave.vcd");
        $dumpvars(0, tb);
        repeat (3) @(posedge clk);
        if (on !== 3'b111) begin $display("FAIL: not white during reset (%b)", on); errors = errors + 1; end
        rst_n = 1;
        repeat (4) @(posedge clk);       // the synchronizer, then count = 0: red
        for (k = 0; k < 8; k = k + 1) begin
            repeat (8) @(posedge clk);   // middle of a 16-cycle step
            if (on !== (k % 4 == 0 ? 3'b100 : k % 4 == 1 ? 3'b010 : k % 4 == 2 ? 3'b001 : 3'b000)) begin
                $display("FAIL: step %0d, LED %b", k, on); errors = errors + 1;
            end
            repeat (8) @(posedge clk);
        end
        if (errors == 0) $display("PASS: red, green, blue, off, twice; white in reset");
        $finish;
    end
endmodule
