/* Four-byte FIFO. SPDX-License-Identifier: Apache-2.0 */
`default_nettype none

module fifo4 (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       push,         // ignored when full
    input  wire [7:0] din,
    input  wire       pop,          // ignored when empty
    output wire [7:0] dout,
    output reg  [2:0] level
);
  reg [31:0] mem;
  reg [1:0]  rp;
  wire [1:0] wp   = rp + level[1:0];
  wire       do_w = push & ~level[2];
  wire       do_r = pop & (level != 3'd0);
  assign dout = mem[{rp, 3'b000}+:8];
  always @(posedge clk)
    if (!rst_n) begin
      rp <= 2'd0; level <= 3'd0; mem <= 32'd0;
    end else begin
      if (do_w) mem[{wp, 3'b000}+:8] <= din;
      if (do_r) rp <= rp + 2'd1;
      level <= level + {2'b00, do_w} - {2'b00, do_r};
    end
endmodule
