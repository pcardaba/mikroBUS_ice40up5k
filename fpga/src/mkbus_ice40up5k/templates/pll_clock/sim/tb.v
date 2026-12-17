`timescale 1ns / 1ps
// Testbench: the PLL must lock and give 60 MHz (measured on div8 = 7.5 MHz).  The PLL wrapper
// (rtl/pll.v, Blocks page) carries an ideal model of the PLL for simulation.
module tb;
    reg clk = 0, rst_n = 0;
    wire led, locked, div8;
    always #10.417 clk = ~clk;           // 48 MHz

    top dut (.clk(clk), .rst_n(rst_n), .led(led), .locked(locked), .div8(div8));

    integer edges = 0;
    always @(posedge div8) edges = edges + 1;

    initial begin
        $dumpfile("build/wave.vcd");
        $dumpvars(0, tb);
        repeat (5) @(posedge clk);
        rst_n = 1;
        fork : waiting
            begin wait (locked === 1'b1); disable waiting; end
            begin #200000; disable waiting; end
        join
        if (locked !== 1'b1) begin $display("FAIL: the PLL did not lock"); $finish; end
        #1000 edges = 0;                 // the reset is released two fast clocks after the lock
        #100000;                         // 100 us of 7.5 MHz: 750 periods
        if (edges < 746 || edges > 754) $display("FAIL: %0d periods of div8 in 100 us, expected about 750 (7.5 MHz)", edges);
        else $display("PASS: PLL locked, div8 = %0d periods in 100 us (7.5 MHz, so 60 MHz from the PLL)", edges);
        $finish;
    end
endmodule
