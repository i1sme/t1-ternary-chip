// Replays the script.hex scenario on the T1 chip over SPI and checks the responses against the reference model.
// Воспроизводит сценарий script.hex на чипе T1 через SPI и сверяет ответы с эталонной моделью.
`timescale 1ns/1ps
module tb_t1;
    // By default the short scenario script.hex. With -DLONG the long random one, long.hex (gen_long.py).
    // По умолчанию короткий сценарий script.hex. С ключом -DLONG длинный случайный long.hex (gen_long.py).
`ifdef LONG
    `include "long_len.vh"
    `define SCRIPT_FILE "long.hex"
`else
    `include "script_len.vh"
    `define SCRIPT_FILE "script.hex"
`endif
    reg clk = 0, rst_n = 0, sck = 0, cs_n = 1, mosi = 0;
    wire [7:0] uo, uio_out, uio_oe;
    always #20 clk = ~clk;                       // 25 MHz / 25 МГц
    reg [4:0] junk_ui = 0;                       // reserved inputs: the chip must ignore them / резервные входы: чип обязан их игнорировать
    reg [7:0] junk_uio = 0;
    tt_um_i1sme_t1 dut (.ui_in({junk_ui, mosi, cs_n, sck}), .uo_out(uo), .uio_in(junk_uio),
                  .uio_out(uio_out), .uio_oe(uio_oe), .ena(1'b1), .clk(clk), .rst_n(rst_n));
    wire miso = uo[0], busy = uo[1], done = uo[2];

    reg [23:0] script [0:N_OPS-1];
    reg [7:0]  rd, op, addr, data;
    integer n, waited, errors = 0, done_pulses = 0, busy_seen = 0;

    always @(posedge clk) begin
        if (done) done_pulses = done_pulses + 1;
        if (done && busy) begin errors = errors + 1; $display("ОШИБКА: DONE при активном BUSY"); end
        if (uio_out !== 8'h00 || uio_oe !== 8'h00 || uo[7:6] !== 2'b00) begin
            errors = errors + 1; $display("ОШИБКА: резервные выводы не равны нулю");
        end
    end
    always @(posedge busy) busy_seen = busy_seen + 1;

    task spi_bits(input [7:0] tx, input integer nbits);   // top nbits bits of the byte / старшие nbits бит байта
        integer k;
        begin
            for (k = 7; k > 7 - nbits; k = k - 1) begin
                mosi = tx[k]; #250 sck = 1; rd = {rd[6:0], miso}; #250 sck = 0;   // SPI at 2 MHz / SPI 2 МГц
            end
        end
    endtask
    task spi_byte(input [7:0] tx);
        begin spi_bits(tx, 8); end
    endtask

    initial begin
        $readmemh(`SCRIPT_FILE, script);
        #200;
        for (n = 0; n < N_OPS; n = n + 1) begin
            {op, addr, data} = script[n];
            junk_ui = $random; junk_uio = $random;
            case (op)
                8'h00: begin cs_n = 0; #250 spi_byte(8'h80); spi_byte(addr); spi_byte(data); #250 cs_n = 1; #500; end
                8'h01, 8'h06: begin
                    cs_n = 0; #250 spi_byte(8'h00); spi_byte(addr); spi_byte(8'h00); #250 cs_n = 1; #500;
                    // During training ignore RESULT and ERR, check BUSY and fixed zeros.
                    if ((op == 8'h06 ? rd & 8'hE3 : rd) !== data) begin
                        errors = errors + 1;
                        if (errors < 20) $display("ОШИБКА: операция %0d, адрес %02x: получено %02x, ожидалось %02x", n, addr, rd, data);
                    end
                    // the result pins must match the status register
                    // вывод результата должен совпадать с регистром статуса
                    if (op == 8'h01 && addr == 8'h02 && (uo[5:4] !== data[4:3] || uo[3] !== data[2])) begin
                        errors = errors + 1; $display("ОШИБКА: операция %0d: выводы результата расходятся со статусом", n);
                    end
                end
                8'h02: begin
                    waited = 0;
                    while (busy !== 1'b0 && waited < 1024) begin
                        @(posedge clk);
                        waited = waited + 1;
                    end
                    if (busy !== 1'b0) $fatal(1, "BUSY timeout: operation %0d", n);
                    #200;
                end
                8'h03: begin rst_n = 0; #200 rst_n = 1; #200; end
                8'h04: begin cs_n = 0; #250 spi_byte(8'h80); spi_byte(addr); #250 cs_n = 1; #500;      // frame cut after 2 bytes / обрыв после 2 байт
                             cs_n = 0; #250 spi_byte(8'h80); spi_byte(addr); spi_bits(data, 7);         // frame cut 1 bit before the end / обрыв за 1 бит до конца
                             cs_n = 1; #500; sck = 0; end
                8'h05: begin cs_n = 0; #250 spi_byte(8'h80); spi_byte(addr); spi_byte(data);              // complete write frame / полный кадр записи
                             spi_byte(8'hFF); spi_byte(8'h80); spi_byte(8'h07); spi_byte(8'hEE);             // extra clock cycles: the chip must ignore them / лишние такты: чип обязан их игнорировать
                             #250 cs_n = 1; #500; end
                default: begin errors = errors + 1; $display("ОШИБКА: неизвестная операция"); end
            endcase
        end
        if (done_pulses != N_STARTS || busy_seen != N_STARTS) begin
            errors = errors + 1;
            $display("ОШИБКА: запусков %0d, импульсов DONE %0d, фронтов BUSY %0d", N_STARTS, done_pulses, busy_seen);
        end
        if (errors == 0) $display("ВСЕ ПРОВЕРКИ ПРОЙДЕНЫ: %0d операций, %0d запусков", N_OPS, N_STARTS);
        else begin
            $display("ОШИБОК: %0d", errors);
`ifdef VERILATOR
            $stop;
`else
            $fatal(1, "T1 regression failed");
`endif
        end
        $finish;
    end
endmodule
