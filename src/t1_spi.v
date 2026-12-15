// SPI-приёмник, режим 0. Кадр из трёх байт: команда (0x80 запись, 0x00 чтение), адрес, данные.
// Сигналы SPI пересинхронизируются в домен clk, поэтому тактовый домен в чипе один.
`default_nettype none

module t1_spi (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       sck,
    input  wire       cs_n,
    input  wire       mosi,
    output wire       miso,
    output reg        bus_we,
    output reg  [7:0] bus_addr,
    output reg  [7:0] bus_wdata,
    input  wire [7:0] bus_rdata
);
    reg [2:0] sck_s, cs_s;
    reg [1:0] mosi_s;
    always @(posedge clk) begin
        sck_s  <= {sck_s[1:0], sck};
        cs_s   <= {cs_s[1:0], cs_n};
        mosi_s <= {mosi_s[0], mosi};
    end
    wire sck_rise = (sck_s[2:1] == 2'b01);
    wire sck_fall = (sck_s[2:1] == 2'b10);
    wire active   = !cs_s[1];

    reg [4:0] bitcnt;
    reg [7:0] shift_in, shift_out;
    reg       is_write;

    always @(posedge clk) begin
        bus_we <= 1'b0;
        if (!rst_n || !active) begin
            bitcnt <= 5'd0; is_write <= 1'b0; shift_out <= 8'h00;
            if (!rst_n) begin bus_addr <= 8'h00; bus_wdata <= 8'h00; shift_in <= 8'h00; end
        end else begin
            if (sck_rise && bitcnt != 5'd24) begin      // после 24-го бита лишние такты SCK игнорируются
                shift_in <= {shift_in[6:0], mosi_s[1]};
                bitcnt   <= bitcnt + 5'd1;
                if (bitcnt == 5'd7)  is_write <= shift_in[6];              // старший бит команды
                if (bitcnt == 5'd15) bus_addr <= {shift_in[6:0], mosi_s[1]};
                if (bitcnt == 5'd23) begin
                    bus_wdata <= {shift_in[6:0], mosi_s[1]};
                    bus_we    <= is_write;
                end
            end
            if (sck_fall) begin
                if (bitcnt == 5'd16) shift_out <= bus_rdata;               // данные чтения в третьем байте
                else                 shift_out <= {shift_out[6:0], 1'b0};
            end
        end
    end
    assign miso = shift_out[7];

`ifdef FORMAL
    // ---------------- Формальные свойства (этап 6) ----------------
    // Эталон описан на выводах, задержанных на 2 такта (столько идёт пересинхронизация), и хранит
    // весь кадр из 24 бит одним регистром. Свойства связывают с ним выходы приёмника.
    reg [2:0] f_t = 3'd0;                      // первые такты: история выводов ещё не накоплена
    always @(posedge clk) if (f_t != 3'd7) f_t <= f_t + 3'd1;
    always @(*) if (f_t < 3'd4) assume(!rst_n);
    wire f_ok = (f_t >= 3'd5);

    reg f_cs1 = 1, f_cs2 = 1, f_sck1 = 0, f_sck2 = 0, f_sck3 = 0, f_mosi1 = 0, f_mosi2 = 0;
    always @(posedge clk) begin
        f_cs1 <= cs_n;  f_cs2 <= f_cs1;
        f_sck1 <= sck;  f_sck2 <= f_sck1;  f_sck3 <= f_sck2;
        f_mosi1 <= mosi; f_mosi2 <= f_mosi1;
    end
    wire f_rise = !f_cs2 &&  f_sck2 && !f_sck3;
    wire f_fall = !f_cs2 && !f_sck2 &&  f_sck3;

    reg  [4:0] f_n = 0;                        // принято бит в этом кадре, не больше 24
    reg [23:0] f_frame = 0;                    // принятые биты, первый принятый бит старший
    reg        f_ld = 0;                       // байт чтения загружен в сдвиговый регистр
    reg  [7:0] f_rd = 0;                       // что было на шине в момент загрузки
    reg  [3:0] f_m = 0;                        // сколько бит ответа уже выдвинуто
    wire f_we_evt = rst_n && f_rise && (f_n == 5'd23) && f_frame[22];   // 24-й бит кадра записи
    always @(posedge clk) begin
        if (!rst_n || f_cs2) begin
            f_n <= 0; f_ld <= 0; f_m <= 0;
            if (!rst_n) f_frame <= 0;           // между кадрами старые биты остаются, значимы только f_n последних
        end else begin
            if (f_rise && f_n != 5'd24) begin f_frame <= {f_frame[22:0], f_mosi2}; f_n <= f_n + 5'd1; end
            if (f_fall) begin
                if (f_n == 5'd16) begin f_ld <= 1; f_rd <= bus_rdata; f_m <= 0; end
                else if (f_ld && f_m != 4'd8) f_m <= f_m + 4'd1;
            end
        end
    end

    wire [23:0] f_sh       = f_frame >> (f_n - 5'd16);
    wire  [7:0] f_addr_now = f_sh[7:0];            // второй байт кадра, когда принято 16 и больше бит

    always @(posedge clk) if (f_ok) begin
        // S1. Импульс записи появляется тогда и только тогда, когда принят 24-й бит кадра записи.
        //     Отсюда же: оборванный кадр и кадр чтения записи не дают, лишние такты SCK второй записи не дают.
        assert(bus_we == $past(f_we_evt));
        // S2. В момент записи адрес и данные равны второму и третьему байту кадра.
        if (bus_we) assert(f_frame[23] && bus_addr == f_frame[15:8] && bus_wdata == f_frame[7:0]);
        // S3. Адрес выставлен уже после второго байта: чтение идёт по правильному адресу.
        if (f_n >= 5'd16) assert(bus_addr == f_addr_now);
        // S4. MISO: до загрузки ноль, после загрузки по одному биту ответа, старший первым.
        if (!f_ld) assert(shift_out == 8'h00);
        if (f_ld)  assert(shift_out == (f_rd << f_m));
        if (f_ld && f_m != 4'd8) assert(miso == f_rd[3'd7 - f_m[2:0]]);
        // Связь внутреннего состояния с эталоном (нужна для индукции)
        assert(bitcnt == f_n);
        assert(f_n <= 5'd24 && f_m <= 4'd8);
        assert(shift_in == f_frame[7:0]);
        if (f_n >= 5'd8) assert(is_write == f_frame[f_n - 5'd1]);
        // Достижимость: полный кадр записи и полный кадр чтения
        cover(bus_we);
        cover(f_ld && f_m == 4'd8 && f_rd == 8'hA5);
    end
`endif
endmodule
