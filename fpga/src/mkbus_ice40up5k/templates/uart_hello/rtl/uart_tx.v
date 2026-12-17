// UART transmitter, 8N1.  Pulse `start` with `data` while `busy` is low.
module uart_tx #(
    parameter integer CLKS_PER_BIT = 417     // 48 MHz / 115200 baud (error 0.08 %)
) (
    input  wire       clk,
    input  wire       rst,
    input  wire       start,
    input  wire [7:0] data,
    output reg        tx = 1'b1,
    output wire       busy
);
    // The bit timer only ever restarts from 0 and is compared with a constant.  On the iCE40 this keeps its
    // carry chain in one piece: loading other constants makes Yosys mix set and reset flip-flops, which cuts
    // the chain and roughly halves the speed (Timing page).  10 bits: CLKS_PER_BIT up to 1024.
    reg [9:0] shift = 10'h3ff;               // stop bit, 8 data bits (LSB first), start bit
    reg [3:0] bits = 0;                      // bits left to send
    reg [9:0] cnt = 0;                       // clocks of the current bit
    wire      tick = cnt == CLKS_PER_BIT - 1;
    assign busy = bits != 0;                 // includes the whole stop bit

    always @(posedge clk) begin
        cnt <= (bits == 0 || tick) ? 10'd0 : cnt + 1'b1;
        if (rst) begin
            tx <= 1'b1; bits <= 0;
        end else if (bits == 0) begin
            if (start) begin
                tx    <= 1'b0;               // start bit at once
                shift <= {2'b11, data};      // then the data bits and the stop bit
                bits  <= 10;
            end
        end else if (tick) begin
            tx    <= shift[0];
            shift <= {1'b1, shift[9:1]};
            bits  <= bits - 1'b1;
        end
    end
endmodule
