// A small CSR block that honours its register map:
//
//   0  ctrl   [0]   en    RW   reset 0
//             [2:1] mode  RO   reset 2 (hardwired strap)
//   1  stat   [0]   err   W1C  reset 0, set by hw_err
//             [1]   ovf   RC   reset 0, set by hw_ovf
//   2  cfg    [7:0] thr   RW   reset 0x20
//
// Hardware set takes precedence over the software effect in the same cycle.
module csr (
    input  wire       clk,
    input  wire       rst,
    input  wire [1:0] addr,
    input  wire [7:0] wdata,
    input  wire       wr,
    input  wire       rd,
    input  wire       hw_err,
    input  wire       hw_ovf,
    output wire [7:0] rdata
);
    localparam [1:0] A_CTRL = 2'd0;
    localparam [1:0] A_STAT = 2'd1;
    localparam [1:0] A_CFG  = 2'd2;

    reg       ctrl_en;
    reg [1:0] ctrl_mode;
    reg       stat_err;
    reg       stat_ovf;
    reg [7:0] cfg_thr;

    wire sel_ctrl = (addr == A_CTRL);
    wire sel_stat = (addr == A_STAT);
    wire sel_cfg  = (addr == A_CFG);

    always @(posedge clk) begin
        if (rst) begin
            ctrl_en   <= 1'b0;
            ctrl_mode <= 2'd2;
            stat_err  <= 1'b0;
            stat_ovf  <= 1'b0;
            cfg_thr   <= 8'h20;
        end else begin
            if (wr && sel_ctrl)
                ctrl_en <= wdata[0];
            // ctrl_mode is read-only: no software write path at all

            if (hw_err)
                stat_err <= 1'b1;
            else if (wr && sel_stat && wdata[0])
                stat_err <= 1'b0;          // write-1-to-clear

            if (hw_ovf)
                stat_ovf <= 1'b1;
            else if (rd && sel_stat)
                stat_ovf <= 1'b0;          // read-to-clear

            if (wr && sel_cfg)
                cfg_thr <= wdata;
        end
    end

    assign rdata = sel_ctrl ? {5'd0, ctrl_mode, ctrl_en} :
                   sel_stat ? {6'd0, stat_ovf, stat_err} :
                   sel_cfg  ? cfg_thr : 8'd0;
endmodule
