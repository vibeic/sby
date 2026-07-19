// A compliant APB completer: it inserts exactly two wait states and only
// drives PSLVERR in the last cycle of a transfer.  Registers carry initial
// values instead of a reset port, so the whole interface the assertion IP
// binds to is the protocol itself.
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
    reg [1:0] waits = 2'd0;
    reg [7:0] mem0  = 8'd0;
    reg [7:0] mem1  = 8'd0;

    wire access   = psel && penable;
    wire bad_addr = (paddr > 4'd1);

    assign pready  = access && (waits == 2'd2);
    assign pslverr = access && pready && bad_addr;
    assign prdata  = paddr[0] ? mem1 : mem0;

    always @(posedge clk)
        if (access && !pready)
            waits <= waits + 2'd1;
        else
            waits <= 2'd0;

    always @(posedge clk)
        if (access && pready && pwrite && !bad_addr) begin
            if (paddr[0]) mem1 <= pwdata;
            else          mem0 <= pwdata;
        end
endmodule
