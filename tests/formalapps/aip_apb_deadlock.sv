// A completer that never asserts PREADY.  Every transfer-end check is
// trivially satisfied because no transfer ever ends -- which is exactly the
// false confidence the cover set exists to expose: c_transfer_completes
// becomes UNREACHABLE and the run is reported vacuous.
module apb_slave (
    input  wire       clk,
    input  wire       psel,
    input  wire       penable,
    input  wire       pwrite,
    input  wire [3:0] paddr,
    input  wire [7:0] pwdata,
    output wire [7:0] prdata,
    output wire       pready,
    output wire       pslverr
);
    assign pready  = 1'b0;
    assign pslverr = 1'b0;
    assign prdata  = 8'd0;
endmodule
