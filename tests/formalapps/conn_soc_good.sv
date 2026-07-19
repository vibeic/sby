// An SoC-scale routing block: a pad reaches the core through a mode mux, one
// pad is hard-wired, one output is tied off, and one path is retimed by a
// register.  None of these are wires, which is the point -- "is pad 1 really
// connected to the core in mode 1" is not answerable by reading the netlist.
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
                    (sel == 2'd1) ? pad_in[1] : 1'b0;
    assign core_b = pad_in[2];
    assign tie_lo = 1'b0;

    always @(posedge clk)
        scan_q <= scan_d;
endmodule
