// Two lanes back to back on a cut open-drain line, as in programs/inline_i2c_sensor.s. SPDX-License-Identifier: Apache-2.0
// Whatever happened before (the start state is free), once the devices on both sides let go,
// both halves of the line are high within LIMIT clocks and stay high: the lanes never hold each other down.
`default_nettype none
module pair #(parameter LIMIT = 3) (input wire clk, input wire dev_a, input wire dev_b);
  localparam [95:0] CFG = 96'd1 << 41 | 96'd1 << 47;  // wire, opendrain, a = input 0
  wire da, db;
  wire line_a = dev_a & db, line_b = dev_b & da;      // 0 wins
  reg [1:0] sa, sb;
  always @(posedge clk) begin sa <= {sa[0], line_a}; sb <= {sb[0], line_b}; end
  lane u (.clk(clk), .rst_n(1'b1), .run(1'b0), .cfg(CFG), .src({15'd0, sa[1]}), .peer_low(~db), .d(da),
          .ir(16'd0), .pull_data(8'd0), .pull_ok(1'b0), .push_ok(1'b0));
  lane v (.clk(clk), .rst_n(1'b1), .run(1'b0), .cfg(CFG), .src({15'd0, sb[1]}), .peer_low(~da), .d(db),
          .ir(16'd0), .pull_data(8'd0), .pull_ok(1'b0), .push_ok(1'b0));
  reg [7:0] quiet = 0;
  always @(posedge clk) begin
    quiet <= !(dev_a & dev_b) ? 8'd0 : (quiet == LIMIT) ? quiet : quiet + 8'd1;
    if (quiet == LIMIT && dev_a && dev_b) assert (line_a & line_b);
  end
endmodule
