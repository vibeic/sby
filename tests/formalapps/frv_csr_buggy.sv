// The same CSR block with four independent register-map violations, one per
// contract kind that FRV exists to catch.  ctrl.en is left correct as a
// control: it must still PROVE while its neighbours fail.
//
//   ctrl.mode  RO  but given a software write path      -> access violation
//   stat.err   W1C but implemented as plain RW          -> access violation
//   stat.ovf   RC  but never cleared by a read          -> access violation
//   cfg.thr    RW  but resets to 0x00 instead of 0x20   -> reset violation
//              and address 3 aliases onto it            -> decode violation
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
    wire sel_cfg  = (addr == A_CFG) || (addr == 2'd3);  // decode aliasing

    always @(posedge clk) begin
        if (rst) begin
            ctrl_en   <= 1'b0;
            ctrl_mode <= 2'd2;
            stat_err  <= 1'b0;
            stat_ovf  <= 1'b0;
            cfg_thr   <= 8'h00;            // wrong reset value
        end else begin
            if (wr && sel_ctrl) begin
                ctrl_en   <= wdata[0];
                ctrl_mode <= wdata[2:1];   // read-only field is writable
            end

            if (hw_err)
                stat_err <= 1'b1;
            else if (wr && sel_stat)
                stat_err <= wdata[0];      // plain RW instead of W1C

            if (hw_ovf)
                stat_ovf <= 1'b1;          // never cleared by a read

            if (wr && sel_cfg)
                cfg_thr <= wdata;
        end
    end

    assign rdata = sel_ctrl ? {5'd0, ctrl_mode, ctrl_en} :
                   sel_stat ? {6'd0, stat_ovf, stat_err} :
                   sel_cfg  ? cfg_thr : 8'd0;
endmodule
