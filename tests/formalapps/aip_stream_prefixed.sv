// The compliant producer with AXI-Stream-decorated port names, so the
// interface detection has to bind m_axis_tvalid/tready/tdata rather than the
// bare protocol names.
module stream_src (
    input  wire       clk,
    input  wire       m_axis_tready,
    input  wire       push,
    input  wire [7:0] din,
    output reg        m_axis_tvalid = 1'b0,
    output reg  [7:0] m_axis_tdata  = 8'd0
);
    always @(posedge clk) begin
        if (m_axis_tvalid && m_axis_tready)
            m_axis_tvalid <= 1'b0;
        else if (!m_axis_tvalid && push) begin
            m_axis_tvalid <= 1'b1;
            m_axis_tdata  <= din;
        end
    end
endmodule
