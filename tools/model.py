"""Cycle-accurate reference model of Splice, a second description of the chip that shares no code with the RTL.

chip.step(...) is one rising clock edge. Pin outputs are attributes of the state after it.
"""
from collections import deque

M8, M32 = 0xff, 0xffffffff


class Lane:
    def __init__(self, cfg=0, prog=()):
        self.prog = (list(prog) + [0] * 256)[:256]
        self.configure(cfg)
        self.to_lane, self.to_host = deque(), deque()
        self.mute, self.mcount = 0, 0
        self.prev = (0, 0, 0)
        self.d, self.c, self.x, self.oe, self.fl = 1, 0, 1, 0, 0
        self.stop(1)

    def configure(self, cfg):
        f = lambda i: cfg >> i & 1
        self.sel = (cfg >> 12 & 15, cfg >> 28 & 15, cfg >> 32 & 15)
        self.t = (cfg & 0xfff, cfg >> 16 & 0xfff)
        (self.ext, self.lvl1, self.ret, self.gen, self.stretch, self.wire, self.retimed, self.lsb,
         self.nrzi, self.resync, self.fallsync, self.opendrain, self.crcinv, self.can, self.usb,
         self.manch, self.diff, self.c0, self.oe0, self.d0, self.gate, self.startstop,
         self.hold) = (f(i) for i in range(36, 59))
        self.poly = (cfg >> 64 & 0xffff) << 16 | cfg >> 80 & 0xffff
        ones = self.poly
        for s in (1, 2, 4, 8, 16):
            ones |= ones << s
        self.ones = ones & M32

    def stop(self, a):
        self.pc = self.link = self.sr = self.rx = self.ry = self.crc = 0
        self.eq = self.ne = self.to = 0
        self.edit = (1, 0)                      # (keep the input?, xor with)
        self.busy = False                       # executing (True) or fetching (False)
        self.bits = self.waited = 0
        self.run, self.runlvl, self.level = 0, 0, 1
        self.inbit = False                      # a BIT has driven and not yet sampled
        self.owned = False                      # the running cell was used by a BIT
        self.stuffing = self.tail = False
        self.late = None                        # [clocks left, level] of a held-back data change
        self.cell, self.left = "park", 0        # park, first, stretch, second
        self.c, self.x, self.oe, self.fl = self.c0, 1, self.oe0, 0
        self.d = a if self.wire else self.d0

    # -- helpers -------------------------------------------------------------------------------
    def out(self, inp):
        keep, flip = self.edit
        return keep & inp ^ flip

    def begin_cell(self):
        self.cell, self.left = "first", self.t[0]

    def drive_line(self, level):
        self.d = level
        if self.diff:
            self.c = 1 - level

    def choose_edit(self, act, release):
        run_full = (self.can and self.run == 5) or (self.usb and self.run == 6)
        srbit = self.sr & 1 if self.lsb else self.sr >> 7
        top = self.crc >> 31
        edit = [(1, 0), (1, 1), (0, 0), (0, 1), (0, srbit), (1, srbit),
                (0, top ^ self.crcinv), (1, top)][act]
        if release and self.ne:
            edit = (0, 1)
        if run_full:
            edit = (1, 0) if self.wire or self.retimed else (0, self.can & (1 - self.runlvl))
        return edit, bool(run_full)

    # -- one clock -----------------------------------------------------------------------------
    def step(self, src, peer_low, run, host_push=None, host_pop=False):
        pin, b, e = (src >> s & 1 for s in self.sel)
        a = 1 if self.opendrain and (self.mute or peer_low) else pin
        a1, b1, e1 = self.prev
        self.prev = (a, b, e)
        if not self.opendrain:
            self.mute = self.mcount = 0
        elif peer_low:
            self.mute, self.mcount = 1, 0
        else:
            if self.mcount >= 4 and (pin or self.mcount >= self.t[0]):
                self.mute = 0
            self.mcount = self.mcount + 1 & 0xfff
        can_push, can_pull = len(self.to_host) < 4, len(self.to_lane) > 0
        pushes, pulls = [], 0
        if run:
            pushes, pulls = self.clock(a, b, e, a1, b1, e1, can_push, can_pull)
        else:
            self.stop(a)
        if host_pop and self.to_host:
            self.to_host.popleft()
        if pulls:
            self.to_lane.popleft()
        self.to_host.extend(pushes)
        if host_push is not None and len(self.to_lane) + pulls < 4:
            self.to_lane.append(host_push)

    def clock(self, a, b, e, a1, b1, e1, can_push, can_pull):
        pushes, pulls = [], 0
        ir = self.prog[self.pc] if self.busy else 0
        isbit = self.busy and ir >> 15
        op = ir >> 12 if self.busy and not isbit else 0
        level_in = 1 - (a ^ self.level) if self.nrzi else a
        wire_d = self.out(a)                    # wire mode: the edit in force before this clock

        # What the cell timer does by itself this clock
        moved = self.resync and not self.oe and a != a1 and (a1 or not self.fallsync)
        ends = (self.cell == "second" and self.left == 0) or (moved and self.cell in ("second", "park"))
        halfway = self.cell == "first" and self.left == 0 and not moved
        released = self.stretch and self.cell == "stretch" and (b != self.lvl1 or not self.inbit)
        timed_wait = op == 1 and ir & 63
        cut = isbit and ((self.gate and e) or (self.startstop and a != a1 and b and b1))

        if self.ext:
            drives = isbit and not self.inbit and b == self.lvl1
            samples = isbit and self.inbit and b != self.lvl1
        else:
            drives = isbit and not self.inbit and (self.cell == "park" or (self.cell == "first" and not halfway) or ends)
            samples = isbit and self.inbit and (released if self.stretch else halfway)

        if cut:
            drives = samples = False
        if self.late:
            self.late[0] -= 1
            if not self.late[0]:
                self.d, self.late = self.late[1], None

        was_owned, was = self.owned, self.cell
        if self.cell == "first":
            if moved:
                self.left = self.t[0]
            elif halfway:
                self.cell, self.left = ("stretch" if self.stretch and self.inbit else "second"), self.t[1]
                if self.gen and self.owned:
                    self.c = 1 - self.lvl1
            else:
                self.left -= 1
        elif released:
            self.cell = "second"
        elif self.cell == "second" and not ends:
            self.left -= 1
        expired = op == 1 and ir & 0x1bf == 0x180 and (ends or self.cell == "park")
        if ends:
            self.cell, self.owned = "park", False
            if self.gen and was_owned and self.ret:
                self.c = self.lvl1
            if timed_wait and not was_owned:
                self.waited += 1
                expired = self.waited == ir & 63
        if (ends and moved) or (timed_wait and self.cell == "park"):
            self.begin_cell()

        done = False
        if isbit:
            done = self.bit(ir, a, level_in, drives, samples, was, ends)
            if cut:
                done, self.inbit, self.tail, self.edit = True, False, False, (1, 0)
            if done:
                self.to = int(bool(cut))
        elif op == 1:
            now, before = ((a, a1), (b, b1), (e, e1), (0, 0))[ir >> 7 & 3]
            hit = {0: not now and ir >> 7 & 3 != 3, 1: now, 2: before and not now,
                   3: now and not before}.get(ir >> 9 & 7, now != before)
            done = bool(hit or expired)
            if done:
                self.to = int(not hit)
                if hit and ir & 64:
                    self.begin_cell()
                    self.owned = False
                elif not was_owned:
                    self.cell = "park"
        elif op == 2:
            done = True
            if ir >> 7 & 1:
                self.late = None
            for i, name in enumerate(("d", "c", "x", "oe", "fl")):
                if ir >> (7 + i) & 1:
                    setattr(self, name, ir >> (1 + i) & 1)
            if ir & 64:
                self.ne = self.to = self.run = 0
                self.level = a
            if ir & 1:
                self.edit = (1, 0)
        elif op in (4, 5):
            done, pushes, pulls = self.move(ir, op, can_push, can_pull)
        elif op == 6:
            done = True
            v = (self.sr, self.rx, self.ry, self.ry)[ir >> 10 & 3]
            hit = v >= ir & M8 if ir & 0x200 else v == ir & M8
            self.eq = int(hit and (self.eq or not ir & 0x100))
        elif self.busy:
            done = not (op == 7 and ir >> 8 & 15 == 2)

        if not self.busy:
            self.busy = True
        elif done:
            self.busy, self.bits, self.waited = False, 0, 0
            self.pc = self.next_pc(ir, op, a, b, e, can_push, can_pull)
        if self.wire:
            self.d = wire_d
        return pushes, pulls

    def bit(self, ir, a, inp, drives, samples, was, ends):
        done = False
        if drives:
            self.inbit = True
            self.edit, self.stuffing = self.choose_edit(ir >> 7 & 7, ir >> 1 & 1)
            if not self.ext:
                self.owned = True
                if was != "first":
                    self.begin_cell()
                if self.gen:
                    self.c = self.lvl1
            if not self.wire and not self.retimed:
                v = self.out(inp)
                v = (self.d if v else 1 - self.d) if self.nrzi else v ^ self.manch
                if self.hold:
                    self.late = [20, v]
                    if self.diff:
                        self.c = 1 - v
                else:
                    self.drive_line(v)
        if samples:
            v = self.out(inp)
            self.inbit, self.level = False, a
            if self.retimed:
                self.drive_line((self.d if v else 1 - self.d) if self.nrzi else v)
            elif self.manch and not self.wire:
                self.d = v
            counted = ir >> 2 & 1 or self.stuffing
            if not counted or (self.usb and not inp):
                self.run = 0
            else:
                self.run = 1 if self.stuffing or inp != self.runlvl else self.run + 1 & 7
            self.runlvl = inp
            due = ir >> 2 & 1 and ((self.can and self.run == 5) or (self.usb and self.run == 6))
            if self.stuffing:
                done, self.tail = self.tail, False
            else:
                self.bits += 1
                full = self.bits % 32 == ir >> 10 & 31
                done, self.tail = full and not due, bool(full and due)
                act, keep, feed = ir >> 7 & 7, ir >> 6 & 1, ir >> 4 & 3
                if ir >> 3 & 1 and v != inp:
                    self.ne = 1
                if keep or act in (4, 5):
                    new = keep & inp
                    self.sr = new << 7 | self.sr >> 1 if self.lsb else (self.sr << 1 | new) & M8
                if act >= 6:
                    self.crc = self.crc << 1 & M32
                elif feed:
                    fed = (None, inp, v, inp ^ v)[feed]
                    self.crc = self.crc << 1 & M32 ^ (self.poly if self.crc >> 31 ^ fed else 0)
        return done

    def move(self, ir, op, can_push, can_pull):
        dst, imm = ir >> 9 & 7, op == 4
        pulls = not imm and ir >> 6 & 7 == 3
        pushes = dst == 3
        nonblock = not imm and ir >> 3 & 1
        stuck = (pulls and not can_pull) or (pushes and not can_push)
        if nonblock:
            self.to = int(stuck)
        if stuck:
            return bool(nonblock), [], 0
        src = ir & M8 if imm else (self.sr, self.rx, self.ry, self.to_lane[0] if pulls else 0,
                                   *[self.crc >> 24] * 4)[ir >> 6 & 7]
        if pushes:
            return True, [src], int(pulls)
        if dst == 4:
            self.crc = self.ones if src & 1 else 0
        elif dst < 3:
            old = (self.sr, self.rx, self.ry)[dst]
            how = ir >> 8 & 1 if imm else ir >> 4 & 3
            new = (src, old + src & M8, old ^ src, old & src)[how]
            setattr(self, ("sr", "rx", "ry")[dst], new)
        return True, [], int(pulls)

    def next_pc(self, ir, op, a, b, e, can_push, can_pull):
        follow, k, target = self.pc + 1 & M8, ir >> 8 & 15, ir & M8
        if op == 3:
            take = (1, self.eq, not self.eq, self.ne, not self.ne, self.to, a, not a, b, not b, e, not e,
                    self.rx, self.ry, not can_pull, not can_push)[k]
            if take and k == 12:
                self.rx -= 1
            if take and k == 13:
                self.ry -= 1
            return target if take else follow
        if op == 7:
            if k == 0:
                self.link = follow
                return target
            return {1: self.link, 3: self.sr}.get(k, follow)
        return follow


class Chip:
    """Lanes plus pin synchronisers and routing. Pin values are 8-bit integers."""

    def __init__(self, program, lanes=8):
        cfgs = program.lanes
        self.lanes = [Lane(cfgs[i].cfg, cfgs[i].words) if i in cfgs else Lane() for i in range(lanes)]
        self.pins = program.pins
        self.s1 = self.s2 = 0

    def step(self, ui, uio, run, push={}, pop=()):
        fl = [lane.fl for lane in self.lanes]
        low = [1 - lane.d for lane in self.lanes]
        for i, lane in enumerate(self.lanes):
            src = self.s2 | fl[i ^ 1] << 14 | fl[i ^ 2] << 15
            lane.step(src, low[i ^ 1], run >> i & 1, push.get(i), i in pop)
        self.s1, self.s2 = uio << 5 | ui >> 3, self.s1

    def outputs(self):
        """(uo without the host pin, uio_out, uio_oe)"""
        uo = uout = uoe = 0
        for pin, (sel, mode) in self.pins.items():
            lane = self.lanes[sel >> 2]
            v = (lane.d, lane.c, lane.x, 0)[sel & 3]
            if pin < 7:
                uo |= v << pin + 1
            else:
                uout |= (v if mode != 3 else 0) << pin - 7
                uoe |= (1, lane.oe, 1 - v)[mode - 1] << pin - 7
        return uo, uout, uoe
