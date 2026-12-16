// Top level in the Tiny Tapeout format.
// Верхний уровень в формате Tiny Tapeout.
`default_nettype none

module tt_um_i1sme_t1 (
    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n
);
    reg [1:0] rst_s;                       // reset synchroniser / синхронизатор сброса
    always @(posedge clk) rst_s <= {rst_s[0], rst_n};
    wire rst_ni = rst_s[1];

    wire       bus_we, miso, busy, done, err;
    wire [7:0] bus_addr, bus_wdata, bus_rdata;
    wire [1:0] result;

    t1_spi spi (.clk(clk), .rst_n(rst_ni), .sck(ui_in[0]), .cs_n(ui_in[1]), .mosi(ui_in[2]),
                .miso(miso), .bus_we(bus_we), .bus_addr(bus_addr), .bus_wdata(bus_wdata),
                .bus_rdata(bus_rdata));
    t1_core core (.clk(clk), .rst_n(rst_ni), .bus_we(bus_we), .bus_addr(bus_addr),
                  .bus_wdata(bus_wdata), .bus_rdata(bus_rdata), .busy(busy), .done(done),
                  .err(err), .result(result));

    assign uo_out  = {2'b00, result, err, done, busy, miso};
    assign uio_out = 8'h00;
    assign uio_oe  = 8'h00;
    wire _unused = &{ena, uio_in, ui_in[7:3], 1'b0};
endmodule
