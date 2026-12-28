`default_nettype none
`timescale 1ns / 1ps

/* This testbench just instantiates the module and makes some convenient wires
   that can be driven / tested by the cocotb test.py.
*/
module tb ();

  // Dump the signals to a FST file. You can view it with gtkwave or surfer.
  initial begin
    if (!$test$plusargs("nodump")) begin
      $dumpfile("tb.fst");
      $dumpvars(0, tb);
    end
    #1;
  end

  // Wire up the inputs and outputs:
  reg clk;
  reg rst_n;
  reg ena;
  reg [7:0] ui_drv;             // from the test: bits 2:0 are the host port
  reg [7:0] uio_drv;
  reg       board;              // 1: bus pins are real wires with pull-ups and devices on them
  wire [7:0] ui_in;
  wire [7:0] uio_in;
  wire [7:0] uo_out;
  wire [7:0] uio_out;
  wire [7:0] uio_oe;
  // Pins have a level from the start, as on a real board; ui_drv = 2: the host port is not selected
  initial {clk, rst_n, ena, ui_drv, uio_drv, board} = {3'b001, 8'd2, 8'd0, 1'b0};

  // Replace tt_um_aabhimittal_splice with your module name:
  tt_um_aabhimittal_splice user_project (
      .ui_in  (ui_in),    // Dedicated inputs
      .uo_out (uo_out),   // Dedicated outputs
      .uio_in (uio_in),   // IOs: Input path
      .uio_out(uio_out),  // IOs: Output path
      .uio_oe (uio_oe),   // IOs: Enable path (active high: 0=input, 1=output)
      .ena    (ena),      // enable - goes high when design is selected
      .clk    (clk),      // clock
      .rst_n  (rst_n)     // not reset
  );

  // One scalar net per pin, so that device models can attach to it. dev, dev2: two devices, 1 releases a uio wire.
  // lag: ns until a device's output appears. rise: ns until a wire nobody pulls low any more reads high.
  assign ui_in[2:0] = ui_drv[2:0];
  genvar p;
  generate
    for (p = 0; p < 8; p = p + 1) begin : pin
      reg   ui, dev, dev2;
      reg   pull;               // level of the resistor on a uio wire
      integer lag, rise;
      wire  #(lag) late = dev;
      wire  out = lag != 0 ? late : dev;
      wire  low = (uio_oe[p] & ~uio_out[p]) | ~out | ~dev2;
      wire  #(rise, 0) slow = ~low;
      wire  up = rise != 0 ? slow : 1'b1;
      wire  uo = uo_out[p];
      wire  io;
      assign (pull1, pull0) io = pull & up;
      assign io = uio_oe[p] ? uio_out[p] : 1'bz;
      assign io = out ? 1'bz : 1'b0;
      assign io = dev2 ? 1'bz : 1'b0;
      assign uio_in[p] = board ? io : uio_drv[p];
      if (p > 2) assign ui_in[p] = board ? ui : ui_drv[p];
      initial {ui, dev, dev2, pull, lag, rise} = {4'b1111, 64'd0};
    end
  endgenerate

`ifndef GL_TEST
  // Lane registers, packed for the lockstep test (order: Lane.state() in test.py)
  wire [83:0] state [0:7];
  wire [671:0] states = {state[7], state[6], state[5], state[4], state[3], state[2], state[1], state[0]};
  genvar i;
  generate
    for (i = 0; i < 8; i = i + 1) begin : g_state
      assign state[i] = {
          user_project.lanes[i].g.u.pc, user_project.lanes[i].g.u.link, user_project.lanes[i].g.u.sr,
          user_project.lanes[i].g.u.rx, user_project.lanes[i].g.u.ry, user_project.lanes[i].g.u.crc,
          user_project.lanes[i].g.u.eq, user_project.lanes[i].g.u.ne, user_project.lanes[i].g.u.to,
          user_project.lanes[i].g.u.d, user_project.lanes[i].g.u.c, user_project.lanes[i].g.u.x,
          user_project.lanes[i].g.u.oe, user_project.lanes[i].g.u.fl,
          user_project.lanes[i].g.u.xin, user_project.lanes[i].g.u.ob,
          user_project.lanes[i].g.u.joined, user_project.lanes[i].g.u.own};
    end
  endgenerate
`endif

endmodule
