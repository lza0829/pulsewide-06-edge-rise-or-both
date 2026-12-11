// 边沿戳记：按当前计数口径统计高低跳变的戳记总数。
//   count_both = 0（只计升高 / rise_only）：戳记总数只数 0→1 的升高沿，
//     降低沿一律不计；总数严格等于本窗内的电平升高次数。
//   count_both = 1（升降都计 / both）：升高沿与降低沿各记一记，
//     总数等于升高次数与降低次数的合计。
// enable 为低时电平尚未进入正式走圈（复位后的稳定期）：戳记不记数，也不推进
// 上一拍状态。使能后的第一拍只把当时的电平作为基准（primed），不计成一个沿，
// 这样“本圈升高次数”只数窗口内真正发生的 0→1 跳变；若窗口起点已经是高电平，
// 那次低→高发生在窗口之外，不补记。
// 常低（无翻转）输入在两种口径下都保持 0：没有升高也没有降低。
// 本模块只观察传递给 sample 的这一路电平；邻路通道的戳记不经过这里，
// 因此切口径不会改写邻路通道的戳记个数。
module edge_stamp (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       enable,
    input  wire       sample,
    input  wire       count_both,
    output reg  [7:0] rise_count
);
    reg prev;
    reg primed;
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            prev <= 1'b0;
            primed <= 1'b0;
            rise_count <= 8'd0;
        end else if (enable) begin
            if (!primed) begin
                prev <= sample;          // 使能第一拍只取基准，不计沿
                primed <= 1'b1;
            end else begin
                if (sample && !prev)
                    rise_count <= rise_count + 8'd1;      // 升高沿：两种口径都记
                else if (!sample && prev && count_both)
                    rise_count <= rise_count + 8'd1;      // 降低沿：只在升降都计口径记
                prev <= sample;
            end
        end
    end
endmodule
