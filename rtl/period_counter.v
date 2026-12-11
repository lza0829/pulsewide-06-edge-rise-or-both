`include "pwm_params.vh"
// 周期计数：从 0 数到 PERIOD-1 再回绕。
// phase_clr 是清相钩送来的同步归零请求（半残圈样本中途触发）；
// 运行时 phase_clr 优先级高于期末回绕；冷启动 rst_n 一律回到 0。
module period_counter (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       enable,
    input  wire       phase_clr,
    input  wire [7:0] period,
    output reg  [7:0] count,
    output reg        wrap
);
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            count <= 8'd0;
            wrap  <= 1'b0;
        end else if (!enable) begin
            wrap <= 1'b0;
        end else if (phase_clr) begin
            count <= 8'd0;
            wrap  <= 1'b0;
        end else if (count >= (period - 8'd1)) begin
            count <= 8'd0;
            wrap  <= 1'b1;
        end else begin
            count <= count + 8'd1;
            wrap  <= 1'b0;
        end
    end
endmodule
