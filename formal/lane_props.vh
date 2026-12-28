// Proof obligations for one lane, included at the end of src/lane.v when FORMAL is defined.
// The program (ir) and every input are free: the solver tries all of them. SPDX-License-Identifier: Apache-2.0
  reg f_past = 1'b0;
  always @(posedge clk) f_past <= 1'b1;

`ifdef PROVE_WIRE
  initial assume (!rst_n);
  always @(posedge clk) assume ($stable(cfg));
  // Wire mode, program that never edits (any instructions, BITs only "pass"): the output is the input one
  // clock later, always. With the two synchroniser flops in project.v that is three clocks pin to pin.
  always @* begin
    assume (wire_m & ~od);
    if (ir[15]) assume (act == 3'd0 && !f_rel);
  end
  always @(posedge clk) begin
    if (f_past) assert (xin & ~ob);
    if (f_past && $past(rst_n)) assert (d == $past(a_pin));
  end
`endif

`ifdef PROVE_CRC
  initial assume (!rst_n);
  always @(posedge clk) begin
    assume ($stable(cfg));
    if (f_past && $past(ph & ~done)) assume ($stable(ir));   // the memory holds its output until the next fetch
  end
  // An edited frame's checksum is valid exactly when the incoming frame's was.
  // Two ghost receivers with the same polynomial and the same arbitrary start value read the bits that come in
  // and the bits that go out. Allowed program: load crc zeros, any edits with feed=delta, then W repair bits.
  // Passed bits without feed (start, stop and acknowledge bits) may stand anywhere; the checksum does not cover them.
  (* anyconst *) reg [5:0]  f_w;                      // checksum width, 1 to 32
  (* anyconst *) reg [31:0] f_init;
  reg [31:0] f_rx = 0, f_tx = 0;
  reg [5:0]  f_n = 0;                                 // repair bits done
  reg        f_on = 1'b0;                             // inside a frame
  wire [32:0] f_low  = (33'd1 << (6'd32 - f_w)) - 33'd1;
  wire [32:0] f_zero = (33'd1 << (6'd32 - f_w + f_n)) - 33'd1;
  wire f_start = mvgo & is_load & (dst == 3'd4) & ~sv[0];
  wire f_skip  = act == 3'd0 && feed == 2'd0;
  wire f_bit   = samp & ~stuffc & ~f_skip;
  always @* begin
    assume (f_w >= 1 && f_w <= 32 && (poly & f_low[31:0]) == 0 && poly[31 - (f_w - 1)]);
    assume ((wire_m | ret_m) & ~nrzi & ~manch & ~hold & run);
    if (is_bit) assume (!f_stf && act != 3'd6 && (act == 3'd7 ? !f_rel : (feed == 2'd3 || f_skip)));
    if (f_on && f_n != 0 && is_bit) assume (act == 3'd7 || f_skip);
    if (f_on && f_n == f_w && is_bit) assume (f_skip);
    if (is_mov | is_load) assume (dst != 3'd4 || f_start);
  end
  always @(posedge clk)
    if (!rst_n) begin f_on <= 1'b0; f_n <= 6'd0; end
    else if (f_start) begin f_on <= 1'b1; f_n <= 6'd0; f_rx <= f_init; f_tx <= f_init; end
    else if (f_bit) begin
      f_rx <= {f_rx[30:0], 1'b0} ^ (f_rx[31] ^ in ? poly : 32'd0);
      f_tx <= {f_tx[30:0], 1'b0} ^ (f_tx[31] ^ o  ? poly : 32'd0);
      if (act == 3'd7) f_n <= f_n + 6'd1;
    end
  always @(posedge clk) begin
    if (f_past) assert (!stuffc && !tail && rn == 0 && (!joined || is_bit));
    if (f_on) begin
      assert (f_n <= f_w);
      assert (crc == (f_rx ^ f_tx));                  // the invariant
      assert ((crc & f_zero[31:0]) == 0);
      if (joined && act == 3'd7) assert (xin && ob == crc[31]);   // the edit in force is the current one
      if (f_n == f_w) assert (f_rx == f_tx);          // both receivers reach the same verdict
    end
    // what the ghost receiver calls "out" is what appears on the line
    if (f_past && $past(rst_n & run & samp)) assert (d == $past(o));
    cover (f_on && f_n == f_w && f_w == 8 && f_rx == 0 && sr == 8'h5a);
  end
`endif
