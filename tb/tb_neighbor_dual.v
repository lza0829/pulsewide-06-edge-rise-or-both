`timescale 1ns/1ps
// 邻路双路核对试验台：period=12 duty=4 dead=1 的互补双路。
// 逐拍输出 NEIGH_BEAT（pwm_p / pwm_n / 双路私有指示 a_seen / b_seen / 两路升高戳记），
// 由 harness.dual_slot 解析日志，核对甲路私有序列只跟 pwm_p、乙路只跟 pwm_n，
// 且两路升高戳记分别与本路抬升一致——邻路高拍记录与边沿戳记不得被串改。
module tb_neighbor_dual;
    reg clk = 0;
    reg rst_n = 0;
    reg edge_both = 0;
    always #5 clk = ~clk;

    wire pwm_p, pwm_n, wrap_out, sticky, a_seen, b_seen, batch_reject;
    wire duty_raw, phase_clear;
    wire [7:0] count_out, rise_count;
    wire [7:0] a_rise, b_rise;
    wire [3:0] accepted_id;

    pwm_top dut (
        .clk(clk), .rst_n(rst_n), .enable(1'b1),
        .load_pulse(1'b1), .period_cfg(8'd12), .duty_cfg(8'd4), .dead_cfg(4'd1),
        .fault_pulse(1'b0), .clear_fault(1'b0),
        .pwm_p(pwm_p), .pwm_n(pwm_n), .count_out(count_out), .wrap_out(wrap_out),
        .rise_count(rise_count), .sticky(sticky), .a_seen(a_seen), .b_seen(b_seen),
        .accepted_id(accepted_id), .batch_reject(batch_reject),
        .clear_phase(1'b0), .edge_both(edge_both),
        .duty_raw(duty_raw), .phase_clear(phase_clear),
        .a_rise(a_rise), .b_rise(b_rise)
    );

    integer b;
    integer rise_a_calc, rise_b_calc;
    integer prev_p, prev_n;
    integer both_low;
    integer errors;
    integer mode0_a, mode0_b;
    integer mode1_a, mode1_b;

    // 跑一段 72 拍：mode 下逐拍输出 NEIGH_BEAT（主路口径由 edge_both 拨）。
    task automatic run_neigh_window;
        input integer mode;
        begin
            edge_both = mode[0];
            rst_n = 1'b0;
            prev_p = 0;
            prev_n = 0;
            rise_a_calc = 0;
            rise_b_calc = 0;
            both_low = 0;
            repeat (3) @(posedge clk);
            rst_n = 1'b1;
            repeat (2) @(posedge clk);
            for (b = 0; b < 72; b = b + 1) begin
                @(posedge clk);
                #1;
                $display("NEIGH_BEAT mode=%0d b=%0d cnt=%0d p=%0b n=%0b a=%0b b=%0b rise=%0d arise=%0d brise=%0d",
                         mode, b, count_out, pwm_p, pwm_n, a_seen, b_seen,
                         rise_count, a_rise, b_rise);
                if (pwm_p && !prev_p) rise_a_calc = rise_a_calc + 1;
                if (pwm_n && !prev_n) rise_b_calc = rise_b_calc + 1;
                if (!pwm_p && !pwm_n) both_low = both_low + 1;
                prev_p = pwm_p;
                prev_n = pwm_n;
            end
            // a_rise 只数 pwm_p 升高；比较时允许计数在采样点差一（末拍沿仍在推进）。
            if (!(a_rise >= rise_a_calc - 1 && a_rise <= rise_a_calc + 1
                  && b_rise >= rise_b_calc - 1 && b_rise <= rise_b_calc + 1
                  && rise_a_calc >= 2 && rise_b_calc >= 2 && both_low > 0)) begin
                $display("NEIGH_FAIL mode=%0d a_rise=%0d/%0d b_rise=%0d/%0d both_low=%0d",
                         mode, a_rise, rise_a_calc, b_rise, rise_b_calc, both_low);
                errors = errors + 1;
            end
        end
    endtask

    initial begin
        errors = 0;
        // 先跑只计升高口径，记下两路升高戳记的末值。
        run_neigh_window(0);
        mode0_a = a_rise;
        mode0_b = b_rise;
        $display("NEIGH_MODE_SUM mode=0 arise=%0d brise=%0d", mode0_a, mode0_b);
        // 再把主路口径拨到升降都计：邻路两只戳记必须维持原状，不得被改写。
        run_neigh_window(1);
        mode1_a = a_rise;
        mode1_b = b_rise;
        $display("NEIGH_MODE_SUM mode=1 arise=%0d brise=%0d", mode1_a, mode1_b);
        if (mode1_a !== mode0_a || mode1_b !== mode0_b) begin
            $display("NEIGH_FAIL caliber flip rewrote neighbor stamps mode0=%0d/%0d mode1=%0d/%0d",
                     mode0_a, mode0_b, mode1_a, mode1_b);
            errors = errors + 1;
        end
        if (errors == 0) begin
            $display("TB_PASS neighbor isolate a_rise=%0d b_rise=%0d both_low=%0d flip_invariant=1",
                     mode0_a, mode0_b, both_low);
        end else begin
            $display("TB_FAIL neighbor isolate errors=%0d", errors);
        end
        $finish;
    end
endmodule
