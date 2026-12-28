/*
 * Splice: a programmable chip that sits inside a live bus and edits it.
 * SPDX-License-Identifier: Apache-2.0
 */
`default_nettype none

`ifndef LANES
`define LANES 8
`endif

module tt_um_aabhimittal_splice (
    input  wire [7:0] ui_in,    // Dedicated inputs
    output wire [7:0] uo_out,   // Dedicated outputs
    input  wire [7:0] uio_in,   // IOs: Input path
    output wire [7:0] uio_out,  // IOs: Output path
    output wire [7:0] uio_oe,   // IOs: Enable path (active high: 0=input, 1=output)
    input  wire       ena,      // always 1 when the design is powered, so you can ignore it
    input  wire       clk,      // clock
    input  wire       rst_n     // reset_n - low to reset
);
  localparam NL = `LANES;

  // ------------------------------------------------------------- pin inputs
  reg [12:0] s1, s2;
  always @(posedge clk) begin
    s1 <= {uio_in, ui_in[7:3]};
    s2 <= s1;
  end

  // -------------------------------------------------------------- host port
  wire        wr, rd, pop, miso;
  wire [2:0]  space;
  wire [3:0]  hlane;
  wire [7:0]  haddr;
  wire [15:0] wdata;
  reg  [15:0] rdata;
  host_spi host (
      .clk(clk), .rst_n(rst_n),
      .sck_i(ui_in[0]), .cs_n_i(ui_in[1]), .mosi_i(ui_in[2]), .miso(miso),
      .wr(wr), .rd(rd), .pop(pop), .space(space), .lane(hlane), .addr(haddr),
      .wdata(wdata), .rdata(rdata)
  );

  reg [NL-1:0] run;
  always @(posedge clk)
    if (!rst_n) run <= {NL{1'b0}};
    else if (wr && space == 3'd4) run <= wdata[NL-1:0];

  // Pin routing: five words of three 5-bit selectors {lane, signal} for uo[1..7], uio[0..7],
  // then one word of 2-bit uio modes. Signal: 0 d, 1 c, 2 x, 3 constant 0.
  // Modes: 0 input, 1 driven, 2 driven while the lane's oe is set, 3 open drain.
  reg [14:0] psel [0:4];
  reg [15:0] umode;
  integer k;
  always @(posedge clk)
    if (!rst_n) begin
      for (k = 0; k < 5; k = k + 1) psel[k] <= 15'h7fff;
      umode <= 16'd0;
    end else if (wr && space == 3'd2) begin
      if (haddr[2:0] == 3'd5) umode <= wdata;
      for (k = 0; k < 5; k = k + 1)
        if (haddr[2:0] == k[2:0]) psel[k] <= wdata[14:0];
    end
  wire [74:0] sel = {psel[4], psel[3], psel[2], psel[1], psel[0]};

  // ------------------------------------------------------------------ lanes
  wire [31:0] sig;                  // {0, x, c, d} per lane, eight lanes of space
  wire [7:0]  oe, fl;
  wire [15:0] lane_rd [0:NL-1];

  genvar i, j;
  generate
    for (i = 0; i < 8; i = i + 1) begin : lanes
      if (i < NL) begin : g
        // Lane configuration in latches, to save area and wires. wr comes straight from a flop and
        // everything it is combined with is steady around it, so the enables cannot glitch.
        // Not reset: no output is routed to a lane until the host has loaded it.
        reg  [95:0] cfg;
        wire        me = (hlane == i[3:0]);
        for (j = 0; j < 6; j = j + 1) begin : w
          wire open = wr & me & (space == 3'd1) & (haddr[2:0] == j[2:0]);
          /* verilator lint_off LATCH */
          always @* if (open) cfg[16*j+:16] = wdata;
          /* verilator lint_on LATCH */
        end

        wire [15:0] ir;
        wire [7:0]  pc, st, h2l, l2h, pushd;
        wire        fetch, pull, push;
        wire [2:0]  hl_level, lh_level;
        wire        hwr = wr & me & (space == 3'd0);
        wire        hrd = rd & me & (space == 3'd0);
        wire        d, c, x;

        lane u (
            .clk(clk), .rst_n(rst_n), .run(run[i]), .cfg(cfg),
            .src({fl[i^2], fl[i^1], 1'b0, s2}),
            .peer_low(~sig[4*(i^1)]),
            .pc(pc), .fetch(fetch), .ir(ir),
            .pull_data(h2l), .pull_ok(hl_level != 3'd0), .pull(pull),
            .push_data(pushd), .push_ok(~lh_level[2]), .push(push),
            .d(d), .c(c), .x(x), .oe(oe[i]), .fl(fl[i]), .status(st)
        );
        assign sig[4*i+:4] = {1'b0, x, c, d};

        fifo4 to_lane (
            .clk(clk), .rst_n(rst_n), .push(wr & me & (space == 3'd3)), .din(wdata[7:0]),
            .pop(pull), .dout(h2l), .level(hl_level));
        fifo4 to_host (
            .clk(clk), .rst_n(rst_n), .push(push), .din(pushd),
            .pop(pop & me), .dout(l2h), .level(lh_level));

        // Program memory: the lane reads while running, the host reads and writes while stopped.
        // The instance names are used in src/config.json.
        RM_IHPSG13_1P_256x16_c2_bm_bist sram (
            .A_CLK(clk),
            .A_MEN(run[i] ? fetch : (hwr | hrd)),
            .A_WEN(~run[i] & hwr),
            .A_REN(run[i] | hrd),
            .A_ADDR(run[i] ? pc : haddr),
            .A_DIN(wdata),
            .A_DLY(1'b1),
            .A_DOUT(ir),
            .A_BM(16'hffff),
            .A_BIST_CLK(1'b0), .A_BIST_EN(1'b0), .A_BIST_MEN(1'b0), .A_BIST_WEN(1'b0),
            .A_BIST_REN(1'b0), .A_BIST_ADDR(8'd0), .A_BIST_DIN(16'd0), .A_BIST_BM(16'd0)
        );

        assign lane_rd[i] =
            (space == 3'd0) ? ir :
            (space == 3'd3) ? {lh_level != 3'd0, 1'b0, hl_level, lh_level, l2h} :
                              {st, pc};
      end else begin : off
        assign sig[4*i+:4] = 4'b0001;
        assign oe[i] = 1'b0;
        assign fl[i] = 1'b0;
      end
    end
  endgenerate

  always @(posedge clk) rdata <= (hlane < NL) ? lane_rd[hlane[$clog2(NL)-1:0]] : 16'd0;

  // ------------------------------------------------------------ pin outputs
  assign uo_out[0] = miso;
  generate
    for (i = 1; i < 8; i = i + 1) begin : uo
      assign uo_out[i] = sig[sel[5*(i-1)+:5]];
    end
    for (i = 0; i < 8; i = i + 1) begin : uio
      wire [4:0] s = sel[5*(i+7)+:5];
      wire [1:0] m = umode[2*i+:2];
      wire       v = sig[s];
      assign uio_out[i] = v & (m != 2'd3);
      assign uio_oe[i]  = (m == 2'd1) | (m == 2'd2 & oe[s[4:2]]) | (m == 2'd3 & ~v);
    end
  endgenerate

  wire _unused = &{1'b0, ena, haddr};

`ifdef FORMAL
`include "top_props.vh"
`endif
endmodule
