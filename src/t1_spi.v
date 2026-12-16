// SPI slave, mode 0. A frame is three bytes: command (0x80 write, 0x00 read), address, data.
// The SPI signals are resynchronised into the clk domain, so the chip has a single clock domain.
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
            if (sck_rise && bitcnt != 5'd24) begin      // after the 24th bit extra SCK cycles are ignored / после 24-го бита лишние такты SCK игнорируются
                shift_in <= {shift_in[6:0], mosi_s[1]};
                bitcnt   <= bitcnt + 5'd1;
                if (bitcnt == 5'd7)  is_write <= shift_in[6];              // top bit of the command / старший бит команды
                if (bitcnt == 5'd15) bus_addr <= {shift_in[6:0], mosi_s[1]};
                if (bitcnt == 5'd23) begin
                    bus_wdata <= {shift_in[6:0], mosi_s[1]};
                    bus_we    <= is_write;
                end
            end
            if (sck_fall) begin
                if (bitcnt == 5'd16) shift_out <= bus_rdata;               // read data go out in the third byte / данные чтения в третьем байте
                else                 shift_out <= {shift_out[6:0], 1'b0};
            end
        end
    end
    assign miso = shift_out[7];

`ifdef FORMAL
    // ---------------- Formal properties (stage 6) / Формальные свойства (этап 6) ----------------
    // The reference is described on the pins delayed by 2 cycles (the resynchronisation latency) and keeps
    // the whole 24-bit frame in one register. The properties tie the outputs of the slave to it.
    // Эталон описан на выводах, задержанных на 2 такта (столько идёт пересинхронизация), и хранит
    // весь кадр из 24 бит одним регистром. Свойства связывают с ним выходы приёмника.
    reg [2:0] f_t = 3'd0;                      // first cycles: the pin history is not collected yet / первые такты: история выводов ещё не накоплена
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

    reg  [4:0] f_n = 0;                        // bits received in this frame, at most 24 / принято бит в этом кадре, не больше 24
    reg [23:0] f_frame = 0;                    // received bits, the first received bit is the most significant / принятые биты, первый принятый бит старший
    reg        f_ld = 0;                       // the read byte has been loaded into the shift register / байт чтения загружен в сдвиговый регистр
    reg  [7:0] f_rd = 0;                       // what was on the bus at the moment of loading / что было на шине в момент загрузки
    reg  [3:0] f_m = 0;                        // how many response bits have been shifted out / сколько бит ответа уже выдвинуто
    wire f_we_evt = rst_n && f_rise && (f_n == 5'd23) && f_frame[22];   // 24th bit of a write frame / 24-й бит кадра записи
    always @(posedge clk) begin
        if (!rst_n || f_cs2) begin
            f_n <= 0; f_ld <= 0; f_m <= 0;
            if (!rst_n) f_frame <= 0;           // between frames the old bits stay, only the last f_n are meaningful / между кадрами старые биты остаются, значимы только f_n последних
        end else begin
            if (f_rise && f_n != 5'd24) begin f_frame <= {f_frame[22:0], f_mosi2}; f_n <= f_n + 5'd1; end
            if (f_fall) begin
                if (f_n == 5'd16) begin f_ld <= 1; f_rd <= bus_rdata; f_m <= 0; end
                else if (f_ld && f_m != 4'd8) f_m <= f_m + 4'd1;
            end
        end
    end

    wire [23:0] f_sh       = f_frame >> (f_n - 5'd16);
    wire  [7:0] f_addr_now = f_sh[7:0];            // second byte of the frame, once 16 or more bits are received / второй байт кадра, когда принято 16 и больше бит

    always @(posedge clk) if (f_ok) begin
        // S1. The write pulse appears if and only if the 24th bit of a write frame has been received.
        // It follows that a truncated frame and a read frame cause no write, and extra SCK cycles cause no second write.
        // S1. Импульс записи появляется тогда и только тогда, когда принят 24-й бит кадра записи.
        //     Отсюда же: оборванный кадр и кадр чтения записи не дают, лишние такты SCK второй записи не дают.
        assert(bus_we == $past(f_we_evt));
        // S2. At the moment of the write, address and data equal the second and third bytes of the frame.
        // S2. В момент записи адрес и данные равны второму и третьему байту кадра.
        if (bus_we) assert(f_frame[23] && bus_addr == f_frame[15:8] && bus_wdata == f_frame[7:0]);
        // S3. The address is set right after the second byte: the read uses the correct address.
        // S3. Адрес выставлен уже после второго байта: чтение идёт по правильному адресу.
        if (f_n >= 5'd16) assert(bus_addr == f_addr_now);
        // S4. MISO: zero before loading, then one response bit at a time, most significant first.
        // S4. MISO: до загрузки ноль, после загрузки по одному биту ответа, старший первым.
        if (!f_ld) assert(shift_out == 8'h00);
        if (f_ld)  assert(shift_out == (f_rd << f_m));
        if (f_ld && f_m != 4'd8) assert(miso == f_rd[3'd7 - f_m[2:0]]);
        // Link between the internal state and the reference (needed for induction)
        // Связь внутреннего состояния с эталоном (нужна для индукции)
        assert(bitcnt == f_n);
        assert(f_n <= 5'd24 && f_m <= 4'd8);
        assert(shift_in == f_frame[7:0]);
        if (f_n >= 5'd8) assert(is_write == f_frame[f_n - 5'd1]);
        // Reachability: a complete write frame and a complete read frame
        // Достижимость: полный кадр записи и полный кадр чтения
        cover(bus_we);
        cover(f_ld && f_m == 4'd8 && f_rd == 8'hA5);
    end
`endif
endmodule
