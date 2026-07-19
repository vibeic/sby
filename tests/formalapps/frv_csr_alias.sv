// The CSR block with ONE fault: the cfg address decode aliases, so writes to
// address 3 also land in cfg.thr.  Every field's access type and reset value
// is correct, so this isolates the address-decode half of the value contract:
// only cfg.thr:value may fail.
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
    wire sel_cfg  = (addr == A_CFG) || (addr == 2'd3);  // the only fault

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

            if (hw_err)
                stat_err <= 1'b1;
            else if (wr && sel_stat && wdata[0])
                stat_err <= 1'b0;

            if (hw_ovf)
                stat_ovf <= 1'b1;
            else if (rd && sel_stat)
                stat_ovf <= 1'b0;

            if (wr && sel_cfg)
                cfg_thr <= wdata;
        end
    end

    assign rdata = sel_ctrl ? {5'd0, ctrl_mode, ctrl_en} :
                   sel_stat ? {6'd0, stat_ovf, stat_err} :
                   sel_cfg  ? cfg_thr : 8'd0;
endmodule
