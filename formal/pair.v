// Two lanes back to back on a cut open-drain line, as in programs/inline_i2c_sensor.s. SPDX-License-Identifier: Apache-2.0
// A half of the line reads low at once when anyone pulls it, and high only RISE clocks after the last one lets go.
// If t1 is at least RISE + 1, then once the devices on both sides let go, both halves are high within
// 2 RISE + 8 clocks and stay high: the lanes never hold each other down and no echo circulates.
// The lanes are stopped (they pass everything); edges are clean, without bouncing near the threshold.
`default_nettype none
module pair #(parameter [4:0] RISE = 5'd12, parameter [11:0] T1 = 12'd13) (input wire clk, input wire dev_a, input wire dev_b);
  reg rst_n = 1'b0;
  always @(posedge clk) rst_n <= 1'b1;
  wire [95:0] cfg = 96'd1 << 41 | 96'd1 << 47 | T1;   // wire, opendrain, a = input 0
  wire da, db;
  wire free_a = dev_a & db, free_b = dev_b & da;      // nobody pulls
  reg [4:0] ra = 5'd31, rb = 5'd31;                   // clocks since then
  always @(posedge clk) begin
    ra <= !free_a ? 5'd0 : ra + (ra != 5'd31);
    rb <= !free_b ? 5'd0 : rb + (rb != 5'd31);
  end
  wire line_a = free_a & ra >= RISE, line_b = free_b & rb >= RISE;
  reg [1:0] sa = 2'd3, sb = 2'd3;
  always @(posedge clk) begin sa <= {sa[0], line_a}; sb <= {sb[0], line_b}; end
  lane u (.clk(clk), .rst_n(rst_n), .run(1'b0), .cfg(cfg), .src({15'd0, sa[1]}), .peer_low(~db), .d(da),
          .ir(16'd0), .pull_data(8'd0), .pull_ok(1'b0), .push_ok(1'b0));
  lane v (.clk(clk), .rst_n(rst_n), .run(1'b0), .cfg(cfg), .src({15'd0, sb[1]}), .peer_low(~da), .d(db),
          .ir(16'd0), .pull_data(8'd0), .pull_ok(1'b0), .push_ok(1'b0));
  reg [6:0] quiet = 7'd0;
  always @(posedge clk) begin
    quiet <= !(dev_a & dev_b) ? 7'd0 : quiet + (quiet != 7'd127);
    if (dev_a && dev_b && quiet >= 2 * RISE + 7'd8) assert (line_a & line_b);
  end
endmodule
