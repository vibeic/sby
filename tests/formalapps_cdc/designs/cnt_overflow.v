// BUG: a free-running counter with an assertion that it never exceeds 6.
// The counter wraps only at 15, so it reaches 7 and the assertion fails.
module cnt_overflow(input clk, output reg [3:0] count);
    initial count = 4'd0;
    always @(posedge clk) count <= count + 4'd1;
    always @(posedge clk) assert (count <= 4'd6);
endmodule
