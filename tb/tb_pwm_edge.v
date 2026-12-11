`timescale 1ns/1ps
// 运行期生效口径：由 scripts/run_edge.sh 按落盘 state 重新生成的 active_edge.vh 提供，
// 冷启动后仿真读到的仍是同一套口径。
`include "active_edge.vh"
// 边沿戳记口径矩阵试验台：
//   样本 0 short   短周期多次翻转      period=8  duty=3 dead=0  c=-1
//   样本 1 long    长周期少量翻转      period=32 duty=4 dead=0  c=-1
//   样本 2 dead    死区同低空隙        period=16 duty=8 dead=3  c=-1
//   样本 3 half    中途清相半残圈      period=16 duty=6 dead=0  c=8
//   样本 4 flat    全程无翻转常低对照  period=16 duty=0 dead=0  c=-1
// 每个样本分别在 edge_both=0（只计升高）与 1（升降都计）下跑 64 拍，逐拍输出
// EDGE_BEAT；每个样本末了输出 EDGE_SUM 汇总（升高数 / 降低数 / 戳记总数 / 口径），
// 供 harness.edge_caliber 解析并与口径契约逐条对拍。全程 sample 只看 pwm_p，
// 不涉及戳记计数的既有波形基线（rising/falling 形态）保持不变。
module tb_pwm_edge;
    reg clk = 0;
    reg rst_n = 0;
    reg enable = 0;
    reg clear_pulse = 0;
    reg edge_both = `EDGE_BOTH_DEFAULT;  // 冷启动默认口径由落盘 state 生成的头文件决定
    reg [7:0] period_cfg = 8'd16;
    reg [7:0] duty_cfg = 8'd6;
    reg [3:0] dead_cfg = 4'd0;

    always #5 clk = ~clk;

    wire pwm_p, pwm_n, wrap_out, sticky, a_seen, b_seen, batch_reject;
    wire duty_raw, phase_clear;
    wire [7:0] count_out, rise_count;
    wire [7:0] a_rise, b_rise;
    wire [3:0] accepted_id;

    pwm_top dut (
        .clk(clk), .rst_n(rst_n), .enable(enable),
        .load_pulse(1'b1), .period_cfg(period_cfg), .duty_cfg(duty_cfg), .dead_cfg(dead_cfg),
        .fault_pulse(1'b0), .clear_fault(1'b0),
        .pwm_p(pwm_p), .pwm_n(pwm_n), .count_out(count_out), .wrap_out(wrap_out),
        .rise_count(rise_count), .sticky(sticky), .a_seen(a_seen), .b_seen(b_seen),
        .accepted_id(accepted_id), .batch_reject(batch_reject),
        .clear_phase(clear_pulse), .edge_both(edge_both),
        .duty_raw(duty_raw), .phase_clear(phase_clear),
        .a_rise(a_rise), .b_rise(b_rise)
    );

    integer errors;
    integer beat_count;

    task automatic run_case;
        input integer cid;
        input integer mode;
        input integer cpos;
        input integer per;
        input integer dut;
        input integer dead;
        input integer wlen;
        integer b;
        integer prev;
        integer rises;
        integer falls;
        begin
            edge_both = mode[0];
            period_cfg = per[7:0];
            duty_cfg   = dut[7:0];
            dead_cfg   = dead[3:0];
            clear_pulse = 1'b0;
            rst_n = 1'b0;
            enable = 1'b0;
            prev = 0;
            rises = 0;
            falls = 0;
            repeat (3) @(negedge clk);
            @(negedge clk);
            rst_n = 1'b1;
            // 先让中途改册钩把本样本设定就地装载并稳定，再从干净的第一拍开始计数：
            // 计数窗以外的高低瞬变不进入戳记（也用 enable 门控挡住）。
            repeat (3) @(posedge clk);
            enable = 1'b1;
            #1;
            for (b = 0; b < wlen; b = b + 1) begin
                if (cpos >= 0 && b == cpos)
                    clear_pulse = 1'b1;
                else
                    clear_pulse = 1'b0;
                $display("EDGE_BEAT cid=%0d mode=%0d b=%0d cnt=%0d p=%0b n=%0b rise=%0d both=%0b",
                         cid, mode, b, count_out, pwm_p, pwm_n, rise_count, edge_both);
                if (b > 0) begin
                    // 逐拍边沿：与本拍采样电平相对上一拍
                    if (prev == 0 && pwm_p == 1) rises = rises + 1;
                    if (prev == 1 && pwm_p == 0) falls = falls + 1;
                end
                prev = pwm_p;
                @(posedge clk);
                #1;
                clear_pulse = 1'b0;
            end
            $display("EDGE_SUM cid=%0d mode=%0d rises=%0d falls=%0d total=%0d",
                     cid, mode, rises, falls, rise_count);
            // RTL 级口径核对：只计升高 == rises；升降都计 == rises+falls
            if (mode == 0) begin
                if (rise_count !== rises[7:0]) begin
                    $display("EDGE_FAIL cid=%0d mode=rise_only rise=%0d want=%0d",
                             cid, rise_count, rises);
                    errors = errors + 1;
                end
            end else begin
                if (rise_count !== (rises + falls)) begin
                    $display("EDGE_FAIL cid=%0d mode=both rise=%0d want=%0d",
                             cid, rise_count, rises + falls);
                    errors = errors + 1;
                end
            end
            beat_count = beat_count + 1;
        end
    endtask

    // 冷启动口径试验：不显式拨 mode，直接用头文件里的 EDGE_BOTH_DEFAULT，
    // 在短周期样本上跑 64 拍，验证仿真现场确实按落盘口径计戳。
    task automatic run_cold_case;
        integer b;
        integer prev;
        integer rises;
        integer falls;
        begin
            period_cfg = 8'd8;
            duty_cfg   = 8'd3;
            dead_cfg   = 4'd0;
            clear_pulse = 1'b0;
            rst_n = 1'b0;
            enable = 1'b0;
            edge_both = `EDGE_BOTH_DEFAULT;
            prev = 0;
            rises = 0;
            falls = 0;
            repeat (3) @(negedge clk);
            @(negedge clk);
            rst_n = 1'b1;
            repeat (3) @(posedge clk);
            enable = 1'b1;
            #1;
            for (b = 0; b < 64; b = b + 1) begin
                if (b > 0) begin
                    if (prev == 0 && pwm_p == 1) rises = rises + 1;
                    if (prev == 1 && pwm_p == 0) falls = falls + 1;
                end
                prev = pwm_p;
                @(posedge clk);
                #1;
            end
            $display("EDGE_COLD cid=0 default=%0d rises=%0d falls=%0d total=%0d",
                     `EDGE_BOTH_DEFAULT, rises, falls, rise_count);
            if (`EDGE_BOTH_DEFAULT == 0) begin
                if (rise_count !== rises[7:0]) begin
                    $display("EDGE_FAIL cold rise_only rise=%0d want=%0d", rise_count, rises);
                    errors = errors + 1;
                end
            end else begin
                if (rise_count !== (rises + falls)) begin
                    $display("EDGE_FAIL cold both rise=%0d want=%0d", rise_count, rises + falls);
                    errors = errors + 1;
                end
            end
        end
    endtask

    initial begin
        errors = 0;
        beat_count = 0;
        $display("EDGE_HEADER caliber=%s default=%0d", `EDGE_CALIBER, `EDGE_BOTH_DEFAULT);
        $display("EDGE_MATRIX_START ids=0:short,1:long,2:dead,3:half,4:flat beats=64");
        // 短周期多次翻转
        run_case(0, 0, -1,  8, 3, 0, 64);
        run_case(0, 1, -1,  8, 3, 0, 64);
        // 长周期少量翻转（每圈只抬升一次，窗内仅 2 圈）
        run_case(1, 0, -1, 32, 4, 0, 64);
        run_case(1, 1, -1, 32, 4, 0, 64);
        // 死区同低空隙
        run_case(2, 0, -1, 16, 8, 3, 64);
        run_case(2, 1, -1, 16, 8, 3, 64);
        // 中途清相半残圈
        run_case(3, 0,  8, 16, 6, 0, 64);
        run_case(3, 1,  8, 16, 6, 0, 64);
        // 全程无翻转常低对照
        run_case(4, 0, -1, 16, 0, 0, 64);
        run_case(4, 1, -1, 16, 0, 0, 64);
        // 冷启动默认口径复跑（读 active_edge.vh 里落盘口径）
        run_cold_case;

        if (errors == 0 && beat_count == 10) begin
            $display("TB_PASS edge matrix cases=5 modes=2 beats=64 records=%0d", beat_count);
        end else begin
            $display("TB_FAIL edge matrix errors=%0d records=%0d", errors, beat_count);
        end
        $finish;
    end
endmodule
