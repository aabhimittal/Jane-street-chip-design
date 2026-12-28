/*
 * Splice lane: one signal direction of an inline wire editor / protocol engine.
 * SPDX-License-Identifier: Apache-2.0
 *
 * Every bit the lane puts on the wire is  out = (xin & in) ^ ob :
 *   pass (1,0)  flip (1,1)  force (0,v)  shift (0,sr)  crc (0,crc)  repair (1,crc)
 *
 * A bit cell has two events: DRIVE (first half begins) and SAMPLE (second half begins).
 * They come from the cell timer, or from the levels of an external clock (cfg ext).
 * Every instruction takes two clocks (fetch, execute); BIT, WAIT and FIFO moves can stall.
 * See docs/isa.md for the instruction set.
 */
`default_nettype none

module lane (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        run,         // 0: program stopped at address 0, wire edits off
    input  wire [95:0] cfg,
    input  wire [15:0] src,         // synchronised pins and peer flags selectable as inputs
    input  wire        peer_low,    // the opposite direction is pulling our input line low

    output reg  [7:0]  pc,
    output wire        fetch,
    input  wire [15:0] ir,

    input  wire [7:0]  pull_data,
    input  wire        pull_ok,
    output wire        pull,
    output wire [7:0]  push_data,
    input  wire        push_ok,
    output wire        push,

    output reg         d,
    output reg         c,
    output reg         x,
    output reg         oe,
    output reg         fl,
    output wire [7:0]  status
);

  // ------------------------------------------------------------ configuration
  wire [11:0] t1     = cfg[11:0];
  wire [11:0] t2     = cfg[27:16];
  wire        ext    = cfg[36];     // cells follow clock input b instead of the timer
  wire        lvl1   = cfg[37];     // clock level during the first half of a cell
  wire        ret    = cfg[38];     // generated clock returns to lvl1 after the last cell
  wire        gen    = cfg[39];     // generate a clock on c
  wire        str    = cfg[40];     // sample only once b has really left lvl1 (clock stretching)
  wire        wire_m = cfg[41];     // output follows the input every clock (inline, clocked buses)
  wire        ret_m  = cfg[42];     // output changes at SAMPLE (inline, self-timed lines)
  wire        lsb    = cfg[43];
  wire        nrzi   = cfg[44];
  wire        rs     = cfg[45];     // input edges restart the cell, except while oe is on: that is our own echo, 3 clocks late
  wire        rs_f   = cfg[46];     //   ... falling edges only
  wire        od     = cfg[47];     // shared open-drain line: ignore lows the peer lane causes
  wire        crcinv = cfg[48];
  wire        st5    = cfg[49];     // stuff bit after 5 equal bits (CAN)
  wire        st6    = cfg[50];     // stuff bit after 6 ones (USB)
  wire        manch  = cfg[51];
  wire        diff   = cfg[52];     // c carries the complement of d
  wire        c0     = cfg[53];     // value of c while stopped
  wire        oe0    = cfg[54];     // value of oe while stopped
  wire        d0     = cfg[55];     // value of d while stopped
  wire        gate   = cfg[56];     // BIT ends early while e is high (chip select released)
  wire        cond   = cfg[57];     // BIT ends early when a moves while b is high (I2C start/stop)
  wire        hold   = cfg[58];     // d changes HOLD clocks after DRIVE (I2C data hold time)
  wire [31:0] poly   = {cfg[79:64], cfg[95:80]};  // left-aligned generator polynomial

  // ------------------------------------------------------------------ inputs
  wire a_pin = src[cfg[15:12]];
  wire b     = src[cfg[31:28]];
  wire e     = src[cfg[35:32]];

  // Open-drain sharing: while the peer lane holds our line low, and until it has read high again, see a 1.
  // If it stays low for t1+1 clocks, someone else holds it. The program sets t1: longer than the line takes to
  // rise, or the lanes answer each other's lows for ever; shorter than the clock's low time, or a bit comes late.
  // a_pin is two clocks old, so for 4 clocks a high may be from before the peer pulled;
  // believing it lets the peer's own low through and the two directions oscillate.
  reg        mute;
  reg [11:0] mcnt;
  always @(posedge clk)
    if (!rst_n || !od) begin
      mute <= 1'b0;
      mcnt <= 12'd0;
    end else if (peer_low) begin
      mute <= 1'b1;
      mcnt <= 12'd0;
    end else begin
      mcnt <= mcnt + 12'd1;
      if (|mcnt[11:2] & (a_pin | mcnt >= t1)) mute <= 1'b0;
    end
  wire a = a_pin | mute | (od & peer_low);

  reg a1, b1, e1;
  always @(posedge clk) {a1, b1, e1} <= {a, b, e};

  // ------------------------------------------------------------------- state
  reg        ph;                    // 0 fetch, 1 execute
  reg [7:0]  link, sr, rx, ry;
  reg [31:0] crc;
  reg        eq, ne, to;
  reg        xin, ob;               // the current edit
  reg [4:0]  bi;                    // bits done in this BIT
  reg [5:0]  wc;                    // cells waited in this WAIT
  reg [2:0]  rn;                    // equal-bit run length for stuffing
  reg        rl, pa;                // last bit of the run; last sampled line level (NRZI)
  reg [4:0]  hc;                    // clocks until a held-back d changes
  reg        dn;                    //   ... to this value
  reg        tail;                  // only the closing stuff cell is left
  reg        joined, own, stuffc;   // BIT is inside a cell; cell belongs to a BIT; stuff cell

  localparam PARK = 2'd0, H1 = 2'd1, HW = 2'd2, H2 = 2'd3;
  reg [1:0]  cs;
  reg [11:0] tm;

  // ------------------------------------------------------------------ decode
  wire       is_bit  = ph & ir[15];
  wire [2:0] op      = ir[14:12];
  wire       ex      = ph & ~ir[15];
  wire       is_wait = ex & (op == 3'd1);
  wire       is_set  = ex & (op == 3'd2);
  wire       is_jmp  = ex & (op == 3'd3);
  wire       is_load = ex & (op == 3'd4);
  wire       is_mov  = ex & (op == 3'd5);
  wire       is_mat  = ex & (op == 3'd6);
  wire       is_ctl  = ex & (op == 3'd7);

  // BIT: 1 | n[14:10] | act[9:7] | S[6] | feed[5:4] | C[3] | T[2] | R[1] | 0
  wire [4:0] bn     = ir[14:10];
  wire [2:0] act    = ir[9:7];
  wire       f_samp = ir[6];
  wire [1:0] feed   = ir[5:4];
  wire       f_chk  = ir[3];
  wire       f_stf  = ir[2];
  wire       f_rel  = ir[1];

  // ------------------------------------------------------------- cell engine
  wire edge_a  = rs & ~oe & (a ^ a1) & (~rs_f | a1);
  wire t0      = (tm == 12'd0);
  wire cellend = ((cs == H2) & t0) | (edge_a & (cs == H2 || cs == PARK));
  wire half    = (cs == H1) & t0 & ~edge_a;
  wire tick_s  = str ? ((cs == HW) & (b != lvl1 | ~joined)) : half;  // timer SAMPLE

  wire abort = is_bit & ((gate & e) | (cond & (a ^ a1) & b & b1));
  wire start = is_bit & ~abort & ~joined &
              (ext ? (b == lvl1) : (cs == PARK || (cs == H1 && !half) || cellend));
  wire samp = is_bit & ~abort & joined & (ext ? (b != lvl1) : tick_s);
  wire idle_run = is_wait & (ir[5:0] != 6'd0);

  // ------------------------------------------------------------ bit datapath
  wire       in   = nrzi ? ~(a ^ pa) : a;
  wire       sro  = lsb ? sr[0] : sr[7];
  wire       o    = (xin & in) ^ ob;
  wire       stuff_now = (st5 & (rn == 3'd5)) | (st6 & (rn == 3'd6));
  wire [2:0] rn_nx = (!f_stf && !stuffc)  ? 3'd0 :
                     (st6 & ~in)          ? 3'd0 :
                     (stuffc || in != rl) ? 3'd1 : rn + 3'd1;
  wire       due  = f_stf & ((st5 & (rn_nx == 3'd5)) | (st6 & (rn_nx == 3'd6)));
  wire       full = samp & ~stuffc & (bi + 5'd1 == bn);
  wire       last = (full & ~due) | (samp & stuffc & tail);   // a stuff bit it causes belongs to the BIT

  reg nxin, nob;
  always @* begin
    case (act)
      3'd0: {nxin, nob} = 2'b10;            // pass
      3'd1: {nxin, nob} = 2'b11;            // flip
      3'd2: {nxin, nob} = 2'b00;            // zero
      3'd3: {nxin, nob} = 2'b01;            // one
      3'd4: {nxin, nob} = {1'b0, sro};      // shift out
      3'd5: {nxin, nob} = {1'b1, sro};      // flip where the shift register is 1
      3'd6: {nxin, nob} = {1'b0, crc[31] ^ crcinv};  // send / expect checksum
      3'd7: {nxin, nob} = {1'b1, crc[31]};  // repair checksum
    endcase
    if (f_rel & ne) {nxin, nob} = 2'b01;    // lost arbitration: stay recessive
    if (stuff_now)  {nxin, nob} = (wire_m | ret_m) ? 2'b10 : {1'b0, st5 & ~rl};
  end

  localparam HOLD = 5'd20;                  // 333 ns at 60 MHz
  // Line level for a data bit: NRZI toggles on 0
  wire dv_drive = (nxin & in) ^ nob;
  wire lv_drive = nrzi ? (dv_drive ? d : ~d) : (dv_drive ^ manch);
  wire lv_samp  = nrzi ? (o ? d : ~d) : o;

  wire       crc_act = (act[2:1] == 2'b11);
  wire       fbit    = (feed == 2'd1) ? in : (feed == 2'd2) ? o : (in ^ o);
  wire       fb      = crc[31] ^ fbit;
  reg  [31:0] mask;                       // ones over the checksum's width
  integer mi;
  always @* begin
    mask = 32'd0;
    for (mi = 0; mi < 32; mi = mi + 1) mask = mask | (poly << mi);
  end

  // -------------------------------------------------------------------- WAIT
  // WAIT: 0001 | type[11:9] | sel[8:7] | align[6] | timeout[5:0]
  reg wv, wv1;
  always @*
    case (ir[8:7])
      2'd0: {wv, wv1} = {a, a1};
      2'd1: {wv, wv1} = {b, b1};
      2'd2: {wv, wv1} = {e, e1};
      2'd3: {wv, wv1} = 2'b00;              // never: a plain delay
    endcase
  reg whit;
  always @*
    case (ir[11:9])
      3'd0: whit = ~wv & (ir[8:7] != 2'd3);
      3'd1: whit = wv;
      3'd2: whit = ~wv & wv1;
      3'd3: whit = wv & ~wv1;
      default: whit = wv ^ wv1;
    endcase
  wire wexp  = (idle_run & cellend & ~own & (wc + 6'd1 == ir[5:0])) |
               ((ir[8:7] == 2'd3) & (ir[5:0] == 6'd0) & (cellend | cs == PARK));  // to the end of this cell
  wire wdone = is_wait & (whit | wexp);

  // --------------------------------------------------------- moves and branches
  // MOV:  0101 | dst[11:9] | src[8:6] | op[5:4] | nb[3]
  // LOAD: 0100 | dst[11:9] | add[8] | imm[7:0]
  wire [2:0] dst     = ir[11:9];
  wire       from_f  = is_mov & (ir[8:6] == 3'd3);
  wire       to_f    = (is_mov | is_load) & (dst == 3'd3);
  wire       fstall  = (from_f & ~pull_ok) | (to_f & ~push_ok);
  wire       nb      = is_mov & ir[3];
  wire       mvgo    = (is_mov | is_load) & ~fstall;
  reg  [7:0] sv, dvv;
  always @* begin
    case (ir[8:6])
      3'd0: sv = sr;
      3'd1: sv = rx;
      3'd2: sv = ry;
      3'd3: sv = pull_data;
      default: sv = crc[31:24];
    endcase
    if (is_load) sv = ir[7:0];
    case (dst[1:0])
      2'd0: dvv = sr;
      2'd1: dvv = rx;
      default: dvv = ry;
    endcase
  end
  wire [1:0] alu = is_load ? {1'b0, ir[8]} : ir[5:4];
  reg [7:0] res;
  always @*
    case (alu)
      2'd0: res = sv;
      2'd1: res = dvv + sv;
      2'd2: res = dvv ^ sv;
      2'd3: res = dvv & sv;
    endcase
  assign pull      = from_f & mvgo;
  assign push      = to_f & mvgo;
  assign push_data = sv;

  // MATCH: 0110 | src[11:10] | ge[9] | and[8] | imm[7:0]
  wire [7:0] mv = (ir[11:10] == 2'd0) ? sr : (ir[11:10] == 2'd1) ? rx : ry;
  wire       mr = (ir[9] ? (mv >= ir[7:0]) : (mv == ir[7:0])) & (~ir[8] | eq);

  reg jt;
  always @*
    case (ir[11:8])
      4'd0:  jt = 1'b1;
      4'd1:  jt = eq;
      4'd2:  jt = ~eq;
      4'd3:  jt = ne;
      4'd4:  jt = ~ne;
      4'd5:  jt = to;
      4'd6:  jt = a;
      4'd7:  jt = ~a;
      4'd8:  jt = b;
      4'd9:  jt = ~b;
      4'd10: jt = e;
      4'd11: jt = ~e;
      4'd12: jt = (rx != 8'd0);
      4'd13: jt = (ry != 8'd0);
      4'd14: jt = ~pull_ok;
      4'd15: jt = ~push_ok;
    endcase

  // CTL: 0111 | 0 call, 1 ret, 2 halt, 3 jump to sr
  wire halt = is_ctl & (ir[11:8] == 4'd2);
  wire done = is_bit ? (last | abort) :
              is_wait ? wdone :
              (is_mov | is_load) ? (~fstall | nb) :
              (ph & ~halt);

  assign fetch  = ~ph;
  assign status = {halt, 1'b0, own, joined, oe, eq, ne, to};

  // -------------------------------------------------------------- sequential
  always @(posedge clk)
    if (!rst_n || !run) begin
      ph <= 1'b0;  pc <= 8'd0;  link <= 8'd0;
      sr <= 8'd0;  rx <= 8'd0;  ry <= 8'd0;  crc <= 32'd0;
      eq <= 1'b0;  ne <= 1'b0;  to <= 1'b0;
      xin <= 1'b1; ob <= 1'b0;
      bi <= 5'd0;  wc <= 6'd0;  rn <= 3'd0;  rl <= 1'b0;  pa <= 1'b1;
      joined <= 1'b0; own <= 1'b0; stuffc <= 1'b0; tail <= 1'b0;
      hc <= 5'd0;  dn <= 1'b1;
      cs <= PARK;  tm <= 12'd0;
      c <= rst_n & c0;  x <= 1'b1;  oe <= rst_n & oe0;  fl <= 1'b0;
      d <= !rst_n ? 1'b1 : wire_m ? a : d0;
    end else begin
      // program counter
      if (!ph) ph <= 1'b1;
      else if (done) begin
        ph <= 1'b0;
        pc <= pc + 8'd1;
        bi <= 5'd0;
        wc <= 6'd0;
        if (is_jmp & jt) pc <= ir[7:0];
        if (is_ctl) case (ir[11:8])
          4'd0: begin pc <= ir[7:0]; link <= pc + 8'd1; end
          4'd1: pc <= link;
          4'd3: pc <= sr;
          default: ;
        endcase
      end
      if (is_jmp & jt & (ir[11:8] == 4'd12)) rx <= rx - 8'd1;
      if (is_jmp & jt & (ir[11:8] == 4'd13)) ry <= ry - 8'd1;

      // cell timer
      if (cs == H1 || (cs == H2 && !t0)) tm <= tm - 12'd1;
      if (half) begin
        cs <= (str & joined) ? HW : H2;
        tm <= t2;
        if (gen & own) c <= ~lvl1;
      end
      if (str & tick_s) cs <= H2;
      if (cs == H1 && edge_a) tm <= t1;
      if (cellend) begin
        cs <= PARK;
        own <= 1'b0;
        if (gen & own & ret) c <= lvl1;
        if (idle_run & ~own) wc <= wc + 6'd1;
      end
      if ((cellend & edge_a) | (idle_run & (cellend | cs == PARK))) begin
        cs <= H1;
        tm <= t1;
      end
      if (wdone) begin
        to <= ~whit;
        wc <= 6'd0;             // also when a cell ends on this very clock
        if (ir[6] & whit) begin cs <= H1; tm <= t1; own <= 1'b0; end
        else if (!own) cs <= PARK;
      end

      if (hc != 5'd0) begin
        hc <= hc - 5'd1;
        if (hc == 5'd1) d <= dn;
      end

      if (is_bit & done) to <= abort;
      if (abort) begin
        joined <= 1'b0;
        tail   <= 1'b0;
        xin <= 1'b1;
        ob  <= 1'b0;
      end

      // DRIVE
      if (start) begin
        joined <= 1'b1;
        stuffc <= stuff_now;
        xin <= nxin;
        ob  <= nob;
        if (!ext) begin
          own <= 1'b1;
          if (cs != H1) begin cs <= H1; tm <= t1; end
          if (gen) c <= lvl1;
        end
        if (!wire_m && !ret_m) begin
          if (hold) begin
            dn <= lv_drive;
            hc <= HOLD;
          end else d <= lv_drive;
          if (diff) c <= ~lv_drive;
        end
      end

      // SAMPLE
      if (samp) begin
        joined <= 1'b0;
        pa <= a;
        if (ret_m) begin
          d <= lv_samp;
          if (diff) c <= ~lv_samp;
        end else if (manch & ~wire_m) d <= o;
        rl <= in;
        rn <= rn_nx;
        tail <= full & due;
        if (!stuffc) begin
          if (!full) bi <= bi + 5'd1;
          if (f_chk && in != o) ne <= 1'b1;
          if (f_samp || act == 3'd4 || act == 3'd5)
            sr <= lsb ? {f_samp & in, sr[7:1]} : {sr[6:0], f_samp & in};
          if (crc_act)           crc <= {crc[30:0], 1'b0};
          else if (feed != 2'd0) crc <= {crc[30:0], 1'b0} ^ (fb ? poly : 32'd0);
        end
      end

      // moves, matches, pins
      if (mvgo) case (dst)
        3'd0: sr <= res;
        3'd1: rx <= res;
        3'd2: ry <= res;
        3'd4: crc <= sv[0] ? mask : 32'd0;
        default: ;
      endcase
      if (nb) to <= fstall;
      if (is_mat) eq <= mr;
      // SET: 0010 | mask[11:7] | clear[6] | value[5:1] | pass[0]   (fl, oe, x, c, d)
      if (is_set) begin
        if (ir[7]) begin d <= ir[1]; hc <= 5'd0; end
        if (ir[8])  c  <= ir[2];
        if (ir[9])  x  <= ir[3];
        if (ir[10]) oe <= ir[4];
        if (ir[11]) fl <= ir[5];
        if (ir[6]) begin
          ne <= 1'b0;
          to <= 1'b0;
          rn <= 3'd0;
          pa <= a;
        end
        if (ir[0]) begin xin <= 1'b1; ob <= 1'b0; end
      end

      if (wire_m) d <= (xin & a) ^ ob;
    end

  wire _unused = &{1'b0, cfg[63:59], ir[0]};

`ifdef FORMAL
`include "lane_props.vh"
`endif
endmodule
