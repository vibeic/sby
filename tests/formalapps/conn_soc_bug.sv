// The same block with ONE mis-route: in mode 1 the core is fed from pad 0
// instead of pad 1.  Every other route is correct, and in mode 0 this same
// destination is fed correctly -- so only the sel==1 obligation may fail.
//
module soc_top (
    input  wire       clk,
    input  wire [1:0] sel,
    input  wire [3:0] pad_in,
    input  wire       scan_d,
    output wire       core_a,
    output wire       core_b,
    output wire       tie_lo,
    output reg        scan_q
);
    assign core_a = (sel == 2'd0) ? pad_in[0] :
                    (sel == 2'd1) ? pad_in[0] : 1'b0;
    assign core_b = pad_in[2];
    assign tie_lo = 1'b0;

    always @(posedge clk)
        scan_q <= scan_d;
endmodule
