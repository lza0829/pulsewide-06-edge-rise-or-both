// 双路旁听：两路独立高电平指示旁路 + 两路各自的升高戳记。
// a_rise / b_rise 只数各自通道的升高沿，与本路主边沿口径（只计升高 / 升降都计）
// 完全无关；口径拨杆只改主路 edge_stamp，邻路这两只戳记不会被改写。
module dual_channel (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       a_high,
    input  wire       b_high,
    output reg        a_seen,
    output reg        b_seen,
    output reg  [7:0] a_rise,
    output reg  [7:0] b_rise
);
    reg prev_a;
    reg prev_b;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            a_seen <= 1'b0;
            b_seen <= 1'b0;
            a_rise <= 8'd0;
            b_rise <= 8'd0;
            prev_a <= 1'b0;
            prev_b <= 1'b0;
        end else begin
            a_seen <= a_high;
            b_seen <= b_high;
            if (a_high && !prev_a)
                a_rise <= a_rise + 8'd1;
            if (b_high && !prev_b)
                b_rise <= b_rise + 8'd1;
            prev_a <= a_high;
            prev_b <= b_high;
        end
    end
endmodule
