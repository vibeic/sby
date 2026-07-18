// FIX: the counter wraps at 6, so `count <= 6` always holds -> no failure.
module cnt_wrap(input clk, output reg [3:0] count);
    initial count = 4'd0;
    always @(posedge clk)
        if (count == 4'd6) count <= 4'd0;
        else count <= count + 4'd1;
    always @(posedge clk) assert (count <= 4'd6);
endmodule
