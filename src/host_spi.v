/*
 * Host port: SPI mode 0, chip select active low, everything in 16-bit words, MSB first.
 * SPDX-License-Identifier: Apache-2.0
 *
 * First word:  write[15] | space[14:12] | lane[11:8] | address[7:0]
 * Then data words; the address increments after each one, except for FIFOs.
 * Spaces: 0 program, 1 lane config, 2 pins, 3 lane FIFO, 4 control/status
 * Reading a FIFO takes the byte out, except at addresses 0x80 and up (peek).
 * SCK is oversampled: at most clk/8.
 */
`default_nettype none

module host_spi (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        sck_i,
    input  wire        cs_n_i,
    input  wire        mosi_i,
    output reg         miso,

    output reg         wr,          // one clock: write wdata to {space, lane, addr}, steady one clock longer
    output reg         rd,          // one clock: start reading {space, lane, addr}
    output reg         pop,         // one clock: the word at a FIFO's head was sent out
    output reg  [2:0]  space,
    output reg  [3:0]  lane,
    output reg  [7:0]  addr,
    output reg  [15:0] wdata,
    input  wire [15:0] rdata        // valid two clocks after rd
);
  reg [2:0]  sck;
  reg [1:0]  cs_n, mosi;
  reg        head, write, inc, inc1, rd1, rd2;
  reg        full;                // the word being sent holds a FIFO byte
  reg [3:0]  n;
  reg [14:0] sh;
  reg [15:0] tx;
  wire       rise = sck[1] & ~sck[2];
  wire       fall = ~sck[1] & sck[2];
  wire [15:0] word = {sh, mosi[1]};

  always @(posedge clk)
    if (!rst_n) begin
      sck <= 3'd0; cs_n <= 2'b11; mosi <= 2'd0;
      head <= 1'b1; write <= 1'b0; inc <= 1'b0; inc1 <= 1'b0; rd1 <= 1'b0; rd2 <= 1'b0; full <= 1'b0;
      n <= 4'd0; sh <= 15'd0; tx <= 16'd0; miso <= 1'b0;
      wr <= 1'b0; rd <= 1'b0; pop <= 1'b0;
      space <= 3'd0; lane <= 4'd0; addr <= 8'd0; wdata <= 16'd0;
    end else begin
      sck  <= {sck[1:0], sck_i};
      cs_n <= {cs_n[0], cs_n_i};
      mosi <= {mosi[0], mosi_i};
      wr <= 1'b0; rd <= 1'b0; pop <= 1'b0; inc <= 1'b0; inc1 <= inc; rd1 <= rd; rd2 <= rd1;
      // After a write the address moves one clock late: the config latches need it still while wr is high.
      if (inc1 && space != 3'd3) addr <= addr + 8'd1;
      if (rd2) {full, tx} <= {rdata[15], rdata};
      if (cs_n[1]) begin
        head <= 1'b1;
        n    <= 4'd0;
        miso <= 1'b0;
      end else begin
        if (rise) begin
          sh <= word[14:0];
          n  <= n + 4'd1;
          if (n == 4'd15) begin
            head <= 1'b0;
            if (head) begin
              {write, space, lane, addr} <= word;
              rd <= ~word[15];
            end else begin
              wdata <= word;
              wr    <= write;
              pop   <= ~write & (space == 3'd3) & ~addr[7] & full;
              inc   <= write;
              if (!write) begin         // at clk/8 the next word is due in four clocks
                rd   <= 1'b1;
                if (space != 3'd3) addr <= addr + 8'd1;
              end
            end
          end
        end
        if (fall) begin
          {miso, tx} <= rd2 ? {rdata, 1'b0} : {tx, 1'b0};     // the word may arrive on this very clock
        end
      end
    end
endmodule
