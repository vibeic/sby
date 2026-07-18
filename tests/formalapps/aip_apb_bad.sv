// The same completer with two protocol violations:
//   PSLVERR is driven from the address decode alone, so it is asserted
//     outside the last cycle of a transfer;
//   PREADY waits on an external grant, so the completer can stall past any
//     wait-state budget.
module apb_slave (
    input  wire       clk,
    input  wire       psel,
    input  wire       penable,
    input  wire       pwrite,
    input  wire [3:0] paddr,
    input  wire [7:0] pwdata,
    input  wire       grant,
    output wire [7:0] prdata,
    output wire       pready,
    output wire       pslverr
);
    reg [7:0] mem0 = 8'd0;
    reg [7:0] mem1 = 8'd0;

    wire access   = psel && penable;
    wire bad_addr = (paddr > 4'd1);

    assign pready  = access && grant;
    assign pslverr = bad_addr;
    assign prdata  = paddr[0] ? mem1 : mem0;

    always @(posedge clk)
        if (access && pready && pwrite && !bad_addr) begin
            if (paddr[0]) mem1 <= pwdata;
            else          mem0 <= pwdata;
        end
endmodule
