// T1: ядро чипа. Память, прямой проход (инференс) и шаг обучения в режимах A и B.
// Поведение задано эталонной моделью model/t1_chip.py и должно совпадать с ней до бита.
//
// Операция запускается записью в CTRL (0x01):
//   бит 0: прямой проход;  бит 1: шаг обучения (прямой проход, затем обход всех весов);
//   бит 2: режим B (трит в младших двух битах ячейки), иначе режим A (скрытый вес и порог T).
// Во время операции BUSY = 1 и запись по шине игнорируется. В конце один такт DONE.
`default_nettype none

module t1_core (
    input  wire       clk,
    input  wire       rst_n,
    // Простая шина регистров: её ведёт SPI-приёмник
    input  wire       bus_we,
    input  wire [7:0] bus_addr,
    input  wire [7:0] bus_wdata,
    output reg  [7:0] bus_rdata,
    // Состояние наружу
    output reg        busy,
    output reg        done,
    output reg        err,
    output reg  [1:0] result
);
    localparam N_IN = 32, N_OUT = 4;

    // ---------------- Память ----------------
    reg        [4:0] w [0:N_IN*N_OUT-1]; // 128 ячеек весов по 5 бит
    reg signed [7:0] x [0:N_IN-1];       // 32 входа
    reg signed [7:0] b [0:N_OUT-1];      // 4 смещения
    reg signed [15:0] y [0:N_OUT-1];     // 4 суммы

    // ---------------- Регистры настройки ----------------
    reg        mode_b;                   // 0: режим A (скрытые веса), 1: режим B (триты)
    reg  [3:0] thr;                      // порог T для режима A
    reg  [7:0] scratch;                  // тестовый регистр
    reg  [1:0] label;                    // правильный класс для шага обучения
    reg  [7:0] margin;                   // запас M, сравнение идёт с 4 * M
    reg  [2:0] kexp;                     // k: вероятность шага в режиме B равна 2^-k
    reg  [4:0] wlim;                     // границы скрытого веса: [3:0] верх, [4] симметричные
    reg [15:0] lfsr;                     // генератор случайных чисел

    // ---------------- Запись по шине ----------------
    wire sel_w  = bus_addr[7];                    // 0x80-0xFF
    wire sel_x  = (bus_addr[7:5] == 3'b001);      // 0x20-0x3F
    wire sel_b  = (bus_addr[7:2] == 6'b000100);   // 0x10-0x13
    wire mem_we = bus_we && !busy;
    wire start  = mem_we && (bus_addr == 8'h01) && (bus_wdata[0] || bus_wdata[1]);

    // Состояние операции. Счётчик idx = {номер нейрона, номер входа}.
    reg  [6:0] idx;
    reg        last;                 // такт после последнего веса нейрона: сохранить сумму
    reg        train;                // текущая операция это шаг обучения
    reg        upd;                  // идёт обход весов (вторая половина шага обучения)
    reg        ph;                   // фаза работы с весом: 0 чтение ячейки в регистр, 1 вычисление и запись
    reg signed [15:0] acc;
    reg signed [15:0] best_y;

    wire [1:0] j = idx[6:5];
    wire [4:0] i = idx[4:0];

    // LFSR Фибоначчи, x^16 + x^14 + x^13 + x^11 + 1. За один вес уходит на 16 шагов вперёд.
    function [15:0] lfsr_adv16(input [15:0] s);
        integer n;
        begin
            lfsr_adv16 = s;
            for (n = 0; n < 16; n = n + 1)
                lfsr_adv16 = {lfsr_adv16[0] ^ lfsr_adv16[2] ^ lfsr_adv16[3] ^ lfsr_adv16[5], lfsr_adv16[15:1]};
        end
    endfunction

    always @(posedge clk) begin
        if (!rst_n) begin
            mode_b  <= 1'b0;
            thr     <= 4'd4;
            scratch <= 8'h00;
            label   <= 2'd0;
            margin  <= 8'h00;
            kexp    <= 3'd0;
            wlim    <= 5'h0F;
            lfsr    <= 16'hACE1;
        end else if (mem_we) begin
            if (bus_addr == 8'h01) mode_b      <= bus_wdata[2];
            if (bus_addr == 8'h03) label       <= bus_wdata[1:0];
            if (bus_addr == 8'h04) thr         <= bus_wdata[3:0];
            if (bus_addr == 8'h05) margin      <= bus_wdata;
            if (bus_addr == 8'h06) kexp        <= bus_wdata[2:0];
            if (bus_addr == 8'h07) scratch     <= bus_wdata;
            if (bus_addr == 8'h14) lfsr[7:0]   <= bus_wdata;
            if (bus_addr == 8'h15) lfsr[15:8]  <= bus_wdata;
            if (bus_addr == 8'h16) wlim        <= bus_wdata[4:0];
        end else if (upd && ph) begin
            lfsr <= lfsr_adv16(lfsr);            // на каждом весе, даже если он не меняется
        end
    end

    // ---------------- Тернаризатор: из ячейки веса получается трит ----------------
    // У памяти весов и входов один мультиплексор чтения на всех: во время операции адрес даёт
    // автомат, вне операции шина. Два отдельных мультиплексора (как было до этапа 8) удваивали
    // число длинных проводов, и кристалл не разводился. Поэтому чтение W и X по шине во время
    // операции возвращает 0x00.
    wire        [6:0] w_raddr = busy ? idx : bus_addr[6:0];
    wire        [4:0] cell_w  = w[w_raddr];
    // Регистры после мультиплексоров чтения. Каждый вес обрабатывается за два такта: в фазе 0 ячейка и вход
    // читаются в cell_q и x_q, в фазе 1 идёт вычисление и запись. Так самый длинный путь разбит пополам.
    reg         [4:0] cell_q;
    reg  signed [7:0] x_q;
    wire signed [4:0] latent  = cell_q;
    wire signed [5:0] thr_s   = {2'b00, thr};
    wire a_pos = (latent >=  thr_s);
    wire a_neg = (latent <= -thr_s);
    wire b_pos = (cell_q[1:0] == 2'b01);
    wire b_neg = (cell_q[1:0] == 2'b11);
    wire b_bad = (cell_q[1:0] == 2'b10);
    wire t_pos = mode_b ? b_pos : a_pos;
    wire t_neg = mode_b ? b_neg : a_neg;

    wire        [4:0]  x_raddr = busy ? i : bus_addr[4:0];
    wire signed [7:0]  x_i_mux = x[x_raddr];
    always @(posedge clk) if (busy && !ph) begin cell_q <= cell_w; x_q <= x_i_mux; end
    wire signed [7:0]  x_i     = x_q;
    wire signed [15:0] xi      = {{8{x_i[7]}}, x_i};
    wire signed [15:0] acc_nxt = t_pos ? acc + xi : t_neg ? acc - xi : acc;

    // ---------------- Шаг обучения: что сделать с весом idx ----------------
    // Ошибка нейрона j: +1, если это свой нейрон и сумма меньше запаса; -1, если чужой и сумма больше минус запаса.
    wire signed [15:0] y_j   = y[j];
    wire signed [15:0] m4    = {6'b000000, margin, 2'b00};
    wire e_pos = (j == label) && (y_j <  m4);
    wire e_neg = (j != label) && (y_j > -m4);
    // Направление d = e * sign(x_i)
    wire x_neg = x_i[7];
    wire x_pos = !x_i[7] && (x_i != 8'sd0);
    wire d_pos = (e_pos && x_pos) || (e_neg && x_neg);
    wire d_neg = (e_pos && x_neg) || (e_neg && x_pos);

    // Режим A: скрытый вес на 1 в сторону d, но не дальше границ из WLIM
    wire signed [5:0] lim_hi = {2'b00, wlim[3:0]};
    wire signed [5:0] lim_lo = wlim[4] ? -lim_hi : -lim_hi - 6'sd1;
    wire        [4:0] a_new  = (d_pos && latent < lim_hi) ? cell_q + 5'd1 :
                               (d_neg && latent > lim_lo) ? cell_q - 5'd1 : cell_q;
    // Режим B: трит на 1 в сторону d с насыщением, если младшие k бит LFSR равны нулю
    wire [7:0] k_mask = ~(8'hFF << kexp);
    wire       fire   = ((lfsr[7:0] & k_mask) == 8'h00);
    wire [1:0] b_new  = d_pos ? (b_neg ? 2'b00 : 2'b01) : (b_pos ? 2'b00 : 2'b11);

    wire       upd_w_we   = upd && ph && (d_pos || d_neg) && (!mode_b || fire);
    wire [4:0] upd_w_data = mode_b ? {3'b000, b_new} : a_new;

    // Смещение нейрона j: += e с насыщением, один раз на нейрон (на последнем весе)
    wire signed [7:0] b_j     = b[j];
    wire signed [7:0] b_new_v = e_pos ? ((b_j == 8'sd127)  ? b_j : b_j + 8'sd1) :
                                        ((b_j == -8'sd128) ? b_j : b_j - 8'sd1);
    wire upd_b_we = upd && ph && (i == 5'd31) && (e_pos || e_neg);

    // Общие линии записи в память: либо шина (вне операции), либо шаг обучения
    wire       w_we    = upd ? upd_w_we   : (mem_we && sel_w);
    wire [6:0] w_addr  = w_raddr;                 // тот же адрес, что у чтения: общий дешифратор
    wire [4:0] w_data  = upd ? upd_w_data : bus_wdata[4:0];
    wire       b_we    = upd ? upd_b_we   : (mem_we && sel_b);
    wire [1:0] b_addr  = upd ? j          : bus_addr[1:0];
    wire [7:0] b_data  = upd ? b_new_v    : bus_wdata;

    // Каждая ячейка памяти описана отдельно. Сброс для W и X сделан как запись нуля во все ячейки
    // сразу: тогда у ячейки остаётся одно условие "записать", и синтез берёт триггер со встроенным
    // разрешением записи (edfxtp) вместо триггера с двумя вентилями вокруг. Проводов меньше вдвое.
    wire [4:0] w_din = rst_n ? w_data    : 5'd0;
    wire [7:0] x_din = rst_n ? bus_wdata : 8'd0;
    genvar g;
    generate
        for (g = 0; g < N_IN*N_OUT; g = g + 1) begin : w_cell
            always @(posedge clk)
                if (!rst_n || (w_we && w_addr == g)) w[g] <= w_din;
        end
        for (g = 0; g < N_IN; g = g + 1) begin : x_cell
            always @(posedge clk)
                if (!rst_n || (mem_we && sel_x && bus_addr[4:0] == g)) x[g] <= x_din;
        end
        for (g = 0; g < N_OUT; g = g + 1) begin : b_cell
            always @(posedge clk)
                if (!rst_n)                    b[g] <= 8'sd0;
                else if (b_we && b_addr == g)  b[g] <= b_data;
        end
        for (g = 0; g < N_OUT; g = g + 1) begin : y_cell
            always @(posedge clk)
                if (!rst_n)                              y[g] <= 16'sd0;
                else if (busy && !upd && last && j == g) y[g] <= acc;
        end
    endgenerate

    // ---------------- Автомат операции ----------------
    // Прямой проход: два такта на вес (чтение, сложение), после 32 весов нейрона один такт на сохранение суммы: 260 тактов.
    // Обход весов при обучении: два такта на вес (чтение, запись), 256 тактов. Шаг обучения целиком 516 тактов.
    always @(posedge clk) begin
        done <= 1'b0;
        if (!rst_n) begin
            busy <= 1'b0; err <= 1'b0; result <= 2'd0; train <= 1'b0; upd <= 1'b0; ph <= 1'b0;
            idx <= 7'd0; last <= 1'b0; acc <= 16'sd0; best_y <= 16'sd0;
        end else if (start) begin
            busy <= 1'b1; err <= 1'b0; train <= bus_wdata[1];
            idx  <= 7'd0; last <= 1'b0; ph <= 1'b0;
            acc  <= {{8{b[0][7]}}, b[0]};
        end else if (busy && !last && !ph) begin
            ph <= 1'b1;                              // фаза 0: ячейка и вход читаются в cell_q и x_q
        end else if (upd) begin
            ph  <= 1'b0;
            idx <= idx + 7'd1;
            if (idx == 7'd127) begin
                upd <= 1'b0; busy <= 1'b0; done <= 1'b1;
            end
        end else if (busy && !last) begin
            ph  <= 1'b0;
            acc <= acc_nxt;
            if (mode_b && b_bad) err <= 1'b1;
            if (i == 5'd31) last <= 1'b1;
            else            idx  <= idx + 7'd1;
        end else if (busy && last) begin
            if (j == 2'd0 || acc > best_y) begin
                best_y <= acc;
                result <= j;
            end
            last <= 1'b0;
            idx  <= idx + 7'd1;                  // после нейрона 3 счётчик возвращается в 0
            if (j == 2'd3) begin
                if (train) upd <= 1'b1;
                else begin busy <= 1'b0; done <= 1'b1; end
            end else begin
                acc <= {{8{b[j + 2'd1][7]}}, b[j + 2'd1]};
            end
        end
    end

    // ---------------- Чтение по шине ----------------
    wire [15:0] y_sel = y[bus_addr[2:1]];
    always @(*) begin
        bus_rdata = 8'h00;
        if (sel_w)                         bus_rdata = busy ? 8'h00 : {3'b000, cell_w};
        else if (sel_x)                    bus_rdata = busy ? 8'h00 : x_i_mux;
        else if (sel_b)                    bus_rdata = b[bus_addr[1:0]];
        else if (bus_addr[7:3] == 5'b00001) bus_rdata = bus_addr[0] ? y_sel[15:8] : y_sel[7:0];
        else case (bus_addr)
            8'h00: bus_rdata = 8'hA1;
            8'h02: bus_rdata = {3'b000, result, err, 1'b0, busy};
            8'h03: bus_rdata = {6'b000000, label};
            8'h04: bus_rdata = {4'h0, thr};
            8'h05: bus_rdata = margin;
            8'h06: bus_rdata = {5'b00000, kexp};
            8'h07: bus_rdata = scratch;
            8'h14: bus_rdata = lfsr[7:0];
            8'h15: bus_rdata = lfsr[15:8];
            8'h16: bus_rdata = {3'b000, wlim};
            default: bus_rdata = 8'h00;
        endcase
    end

`ifdef FORMAL
    // ---------------- Формальные свойства (этап 6) ----------------
    // Входы шины свободны: решатель перебирает любые записи в любой момент, в том числе во время операции.
    // f_a, f_i, f_j это произвольные, но постоянные номера веса, входа и нейрона: свойство, доказанное
    // для произвольного номера, верно для всех.
    reg f_past = 1'b0;
    always @(posedge clk) f_past <= 1'b1;
    always @(*) if (!f_past) assume(!rst_n);           // работа начинается со сброса

    (* anyconst *) reg [6:0] f_a;
    (* anyconst *) reg [4:0] f_i;
    (* anyconst *) reg [1:0] f_j;

    reg [9:0] f_cnt = 10'd0;                             // тактов с начала операции
    always @(posedge clk)
        if (!rst_n)       f_cnt <= 10'd0;
        else if (busy)    f_cnt <= f_cnt + 10'd1;          // во время операции счёт ничем не сбрасывается
        else if (bus_we && bus_addr == 8'h01 && bus_wdata[1:0] != 2'b00) f_cnt <= 10'd0;

    wire        [4:0] f_w  = w[f_a];
    wire signed [5:0] f_ws = {f_w[4], f_w};
    wire signed [7:0] f_x  = x[f_i];
    wire signed [7:0] f_b  = b[f_j];
    wire signed [8:0] f_bs = {f_b[7], f_b};
    wire signed [15:0] f_y = y[f_j];
    wire signed [15:0] f_yr = y[result];
    wire signed [1:0] f_trit = (f_w[1:0] == 2'b01) ? 2'sd1 : (f_w[1:0] == 2'b11) ? -2'sd1 : 2'sd0;
    wire fwd = busy && !upd;                            // идёт прямой проход
    wire [5:0] f_k = last ? 6'd32 : {1'b0, i};          // сколько входов нейрона уже учтено в acc
    wire signed [15:0] f_bound = {3'b000, f_k, 7'b0000000};   // 128 * f_k
    wire f_passed = (idx > f_a) || (idx == f_a && last);  // вес f_a в этом проходе уже прочитан
    wire [2:0] f_ready = fwd ? {1'b0, j} : 3'd4;        // сколько сумм уже готово

    always @(posedge clk) if (f_past) begin
        // ---- Автомат: согласованность состояния ----
        if (upd)  assert(busy && train && !last);
        if (last) assert(fwd && i == 5'd31);
        if (done) assert(!busy);
        if (!busy || last) assert(!ph);
        // в фазе 1 в регистрах лежат именно текущая ячейка и текущий вход
        if (busy && ph && idx == f_a) assert(cell_q == f_w);
        if (busy && ph && i == f_i)   assert(x_q == f_x);
        // ---- C1. Автомат не зависает: операция длится ровно 260 тактов (прямой проход) или 516 (обучение) ----
        if (fwd) assert(f_cnt == {j, 6'd0} + j + {i, 1'b0} + ph + {last, 1'b0});   // 65 * j + 2 * i + фаза (+2 на такте сохранения суммы)
        if (upd) assert(f_cnt == 10'd260 + {idx, 1'b0} + ph);
        if ($past(rst_n) && $past(busy) && !busy) begin
            assert(done);
            assert(f_cnt == (train ? 10'd516 : 10'd260));
        end
        if (done) assert($past(busy));
        // ---- C2. Сумматор не переполняется: |acc| <= 128 * (учтённые входы + 1), суммы в пределах -4224..+4223 ----
        if (fwd) assert(acc <= 16'sd127 + f_bound && acc >= -16'sd128 - f_bound);
        assert(f_y <= 16'sd4223 && f_y >= -16'sd4224);
        // ---- C3. Результат это номер наибольшей суммы, при равенстве меньший номер ----
        if ({1'b0, f_j} < f_ready) assert(f_y <= best_y && (f_y != best_y || result <= f_j));
        if (f_ready != 3'd0)       assert(best_y == f_yr && {1'b0, result} < f_ready);
        // ---- C4. Код 10 всегда обнаруживается, а в режиме A флаг ERR не поднимается ----
        if (busy && !mode_b) assert(!err);
        if (fwd && mode_b && f_w[1:0] == 2'b10 && f_passed) assert(err);
        if ($past(rst_n) && $past(fwd) && !fwd && mode_b && $past(f_w[1:0]) == 2'b10) assert(err);
        if ($past(rst_n) && $past(busy) && !$past(start) && $past(err)) assert(err);   // до конца операции флаг не сбрасывается

        if ($past(rst_n)) begin
            // ---- C5. Во время операции запись по шине ничего не меняет ----
            if ($past(busy)) begin
                assert(f_x == $past(f_x));
                assert(mode_b == $past(mode_b) && thr == $past(thr) && label == $past(label) && margin == $past(margin)
                       && kexp == $past(kexp) && wlim == $past(wlim) && scratch == $past(scratch) && train == $past(train));
                if (!$past(upd)) assert(f_w == $past(f_w) && f_b == $past(f_b) && lfsr == $past(lfsr));
            end
            if (!$past(fwd)) assert(f_y == $past(f_y) && result == $past(result));
            // ---- C6. Вне операции состояние меняет только запись по шине ----
            if (!$past(busy) && !$past(bus_we)) begin
                assert(!busy && !done);
                assert(f_w == $past(f_w) && f_x == $past(f_x) && f_b == $past(f_b) && lfsr == $past(lfsr) && err == $past(err));
                assert(mode_b == $past(mode_b) && thr == $past(thr) && label == $past(label) && margin == $past(margin)
                       && kexp == $past(kexp) && wlim == $past(wlim) && scratch == $past(scratch));
            end
            // ---- C7. Обход весов: насыщение без переполнения ----
            if ($past(upd)) begin
                if ($past(idx) != f_a) assert(f_w == $past(f_w));       // меняется только текущий вес
                if (!mode_b) begin
                    // скрытый вес меняется не больше чем на 1 (в 6 битах, то есть без заворота через край) ...
                    assert(f_ws == $past(f_ws) || f_ws == $past(f_ws) + 6'sd1 || f_ws == $past(f_ws) - 6'sd1);
                    // ... и не уходит дальше границ WLIM
                    if ($past(f_ws) >= lim_hi) assert(f_ws <= $past(f_ws));
                    if ($past(f_ws) <= lim_lo) assert(f_ws >= $past(f_ws));
                end else if (f_w != $past(f_w)) begin
                    // трит после шага всегда допустимый код, старшие биты ячейки нулевые, шаг не больше 1
                    assert(f_w[4:2] == 3'b000 && f_w[1:0] != 2'b10);
                    assert(f_trit - $past(f_trit) == 2'sd1 || f_trit - $past(f_trit) == -2'sd1 || f_trit == $past(f_trit));
                end
                // смещение меняется не больше чем на 1 в 9 битах, то есть без заворота +127 -> -128
                assert(f_bs == $past(f_bs) || f_bs == $past(f_bs) + 9'sd1 || f_bs == $past(f_bs) - 9'sd1);
            end
        end
        // ---- C8. Чтение статуса во время операции показывает BUSY ----
        if (bus_addr == 8'h02) assert(bus_rdata[0] == busy && bus_rdata[4:3] == result && bus_rdata[2] == err);
        // ---- C9. Чтение памяти W и X: вне операции своя ячейка, во время операции 0x00 ----
        if (bus_addr == {1'b1, f_a})  assert(bus_rdata == (busy ? 8'h00 : {3'b000, f_w}));
        if (bus_addr == {3'b001, f_i}) assert(bus_rdata == (busy ? 8'h00 : f_x));
        // ---- C10. После такта сброса память и состояние в исходном виде ----
        if (!$past(rst_n)) assert(f_w == 5'd0 && f_x == 8'sd0 && f_b == 8'sd0 && f_y == 16'sd0 && !busy && !err
                                  && thr == 4'd4 && wlim == 5'h0F && lfsr == 16'hACE1 && !mode_b);
    end
`endif
endmodule
