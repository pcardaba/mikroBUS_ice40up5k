`timescale 1ns / 1ps
// Testbench: a short press must not reboot; a press of HOLD clocks must start the bootloader.
module tb;
    reg clk = 0, rst_n = 1;
    wire led_r, led_g, led_b;
    always #10.417 clk = ~clk;           // 48 MHz

    top #(.HOLD(200), .BLINK_BITS(4)) dut (.clk(clk), .rst_n(rst_n), .led_r(led_r), .led_g(led_g), .led_b(led_b));

    integer boots = 0, errors = 0;
    always @(posedge dut.u_reboot.boot) boots = boots + 1;
    initial begin
        $dumpfile("build/wave.vcd");
        $dumpvars(0, tb);
        repeat (10) @(posedge clk);
        rst_n = 0; repeat (100) @(posedge clk);
        if (led_r !== 1'b0) begin $display("FAIL: red LED off while RESET is held"); errors = errors + 1; end
        rst_n = 1; repeat (20) @(posedge clk);
        if (boots != 0) begin $display("FAIL: rebooted after a short press"); errors = errors + 1; end
        rst_n = 0; repeat (300) @(posedge clk);
        if (boots != 1) begin $display("FAIL: %0d warm boots after a long press, expected 1", boots); errors = errors + 1; end
        if (errors == 0) $display("PASS: short press ignored, long press starts the bootloader (warm boot image 1)");
        $finish;
    end
endmodule
