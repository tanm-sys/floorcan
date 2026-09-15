#!/usr/bin/env python3
"""
CAN bus simulation core for the 2-node remote-appliance-control project.

This is a real CAN model, not a pipe: standard-format frames are built down to
the stuffed bitstream (SOF/ID/RTR/control/data/CRC-15/ACK/EOF), arbitration is
resolved bit-by-bit with dominant-wins semantics, the ACK slot is driven by
every non-transmitting node, and TEC/error-passive/bus-off are tracked.

CLI:   python3 can_sim.py            -> scripted demo, prints both node consoles
Serve: python3 can_sim.py --serve    -> same model exposed over SSE/POST for the
                                       animated schematic (index.html)
"""

import json, queue, threading, time, sys

# ---------------------------------------------------------------- frame ----

def crc15(bits):
    reg = 0
    for b in bits:
        nxt = b ^ (reg >> 14)
        reg = (reg << 1) & 0x7FFF
        if nxt:
            reg ^= 0x4599
    return reg

class Frame:
    """Standard-format CAN 2.0A data frame."""
    def __init__(self, ident, data):
        assert 0 <= ident <= 0x7FF and len(data) <= 8
        self.id, self.data = ident, list(data)

    def _unstuffed(self):
        b = [0]                                        # SOF
        b += [(self.id >> i) & 1 for i in range(10, -1, -1)]
        b += [0, 0, 0]                                 # RTR, IDE, r0
        b += [(len(self.data) >> i) & 1 for i in range(3, -1, -1)]
        for byte in self.data:
            b += [(byte >> i) & 1 for i in range(7, -1, -1)]
        self._crc = crc15(b)
        b += [(self._crc >> i) & 1 for i in range(14, -1, -1)]
        return b

    def bitstream(self):
        """Returns [(bit, field)] with bit-stuffing applied over SOF..CRC."""
        out, run, last = [], 0, None
        for b in self._unstuffed():
            out.append((b, "data"))
            run = run + 1 if b == last else 1
            last = b
            if run == 5:                               # stuff bit
                out.append((1 - b, "stuff")); run, last = 0, 1 - b
        out += [(1, "delim"), (None, "ack"), (1, "delim")] + [(1, "eof")] * 7 + [(1, "ifs")] * 3
        return out

    def candump(self):
        return f"  can0  {self.id:03X}   [{len(self.data)}]  " + " ".join(f"{b:02X}" for b in self.data)

# ------------------------------------------------------------------ node ----

BTN_MAP = lambda i: ((i >> 1) + 1, 0 if (i & 1) else 1)   # btn -> (relay, state)

class Node:
    """Mirrors can_node.ino: hardware filter on ID, payload check, ACK-back."""
    def __init__(self, nid, bus):
        self.id, self.bus = nid, bus
        self.filter_id = 0x100 | nid
        self.peer = 254 if nid == 253 else 253
        self.relays = [0, 0]
        self.ack_led = 0
        self.tec = 0
        self.state = "error-active"          # error-active | error-passive | bus-off
        self.txq = queue.Queue()
        self.log_lines = []
        self.log(f"[{nid}] node up - TWAI 250kbps, accept ID=0x{self.filter_id:03X}")

    def log(self, s):
        self.log_lines.append(s); self.bus.emit({"t": "log", "node": self.id, "line": s})

    # -- app side (same as firmware loop) --
    def press(self, btn):
        relay, state = BTN_MAP(btn)
        self.txq.put(Frame(0x100 | self.peer, [self.peer, self.id, relay, state, 0]))
        self.bus.kick()

    def set_tec(self, v):
        self.tec = max(0, v)
        self.state = "bus-off" if self.tec >= 256 else \
                     "error-passive" if self.tec >= 128 else "error-active"

    def on_wire_frame(self, f, acked):
        """Called for every frame on the bus (physical reality). Acceptance
        filter drops non-matching IDs exactly like the TWAI hardware filter."""
        if f.id != self.filter_id or len(f.data) < 5:
            return
        t, s, relay, st, typ = f.data[:5]
        if t != self.id or not 1 <= relay <= 2:
            return
        if typ == 0:
            self.relays[relay - 1] = st
            self.log(f"[{self.id}] RX id=0x{f.id:03X} from node {s} -> RELAY{relay} = {'ON' if st else 'OFF'} (sending ACK)")
            self.bus.emit({"t": "relay", "node": self.id, "relay": relay, "state": st})
            self.txq.put(Frame(0x100 | s, [s, self.id, relay, st, 1]))
        else:
            self.ack_led = 1
            self.log(f"[{self.id}] RX ACK: node {s} applied relay{relay} = {'ON' if st else 'OFF'}")
            self.bus.emit({"t": "ackled", "node": self.id})
        self.bus.kick()

# ------------------------------------------------------------------- bus ----

class Bus:
    """Differential two-wire bus. Arbitration = bitwise dominant-wins."""
    def __init__(self, bit_time=0.004, trace=print):
        self.nodes, self.pending = [], {}
        self.bit_time, self.trace = bit_time, trace
        self.events = queue.Queue()
        self.lock = threading.Lock()
        self._needs_run = threading.Event()

    def attach(self, node): self.nodes.append(node)
    def log(self, s): self.emit({"t": "log", "node": None, "line": s})
    def emit(self, ev): self.events.put(ev)
    def kick(self): self._needs_run.set()

    # pull one queued frame per node into the arbitration pool
    def _pool(self):
        for n in self.nodes:
            if n not in self.pending and not n.txq.empty():
                self.pending[n] = n.txq.get()
        return self.pending

    def run_forever(self):
        while True:
            self._needs_run.wait(0.2); self._needs_run.clear()
            with self.lock:
                while self._pool():
                    self._arbitrate()

    def _arbitrate(self):
        self._pool()
        contenders = [n for n in self.pending if n.state != "bus-off"]
        if not contenders:
            for n in self.pending:
                n.log(f"[{n.id}] TX aborted - bus-off")
            self.pending.clear(); return
        arbbits = {n: [(self.pending[n].id >> i) & 1 for i in range(10, -1, -1)] + [0]
                   for n in contenders}                       # ID + RTR
        alive = list(contenders)
        for pos in range(12):                                 # dominant (0) wins
            level = 0 if any(arbbits[n][pos] == 0 for n in alive) else 1
            alive = [n for n in alive if arbbits[n][pos] == level]
            if len(alive) == 1: break
        winner = alive[0]
        losers = [n for n in contenders if n is not winner]   # retry next slot
        f = self.pending.pop(winner)
        self.emit({"t": "arb", "winner": winner.id, "losers": [n.id for n in losers],
                   "id": f.id, "dlc": len(f.data), "data": f.data, "bits": f.bitstream()})
        self._clock(f)

        active = [n for n in self.nodes if n.state != "bus-off"]
        acked = len(active) > 1                               # ACK slot driven by others
        self.emit({"t": "ack", "id": f.id, "by": [n.id for n in active if n is not winner], "ok": acked})
        if acked:
            winner.set_tec(winner.tec - 1)
            self.trace(f.candump())
            for n in active:                                  # every node sees it; filters decide
                n.on_wire_frame(f, acked)
        else:
            winner.set_tec(winner.tec + 8)
            self.emit({"t": "noack", "node": winner.id, "tec": winner.tec, "state": winner.state})
            winner.log(f"[{winner.id}] TX FAILED - no ACK (TEC={winner.tec}, {winner.state})")
            self.pending[winner] = f                          # hardware auto-retransmits
            if winner.state == "bus-off":
                self.pending.pop(winner)
                t = threading.Timer(1.0, self._recover, args=(winner,)); t.daemon = True; t.start()
        self.emit({"t": "state", "nodes": {n.id: {"tec": n.tec, "state": n.state}
                                           for n in self.nodes}})

    def _recover(self, n):
        n.set_tec(0)
        n.log(f"[{n.id}] bus-off recovery complete, rejoined bus")
        self.emit({"t": "recovered", "node": n.id})
        self.emit({"t": "state", "nodes": {x.id: {"tec": x.tec, "state": x.state}
                                           for x in self.nodes}})
        self.kick()

    def _clock(self, f):                                      # pace bits for the visualizer
        time.sleep(len(f.bitstream()) * self.bit_time)

# ------------------------------------------------------------------- demo ----

def drain(bus):
    """Print pending bus events in console order."""
    while not bus.events.empty():
        ev = bus.events.get()
        if ev["t"] == "log":
            print(ev["line"])

def demo():
    bus = Bus(bit_time=0)
    n1, n2 = Node(253, bus), Node(254, bus)
    bus.attach(n1); bus.attach(n2); drain(bus)

    print("=== console: node 253 (floor 1) / node 254 (floor 2) ===\n")

    print("-- press: node253 btn0 (relay1 ON @ node254) --")
    n1.press(0);  bus._arbitrate(); drain(bus)                # CMD
    bus._arbitrate(); drain(bus)                              # returned ACK
    time.sleep(0.05)
    print("-- press: node254 btn2 (relay2 ON @ node253) --")
    n2.press(2);  bus._arbitrate(); drain(bus)
    bus._arbitrate(); drain(bus)
    time.sleep(0.05)

    print("\n-- arbitration test: both press the same instant --")
    n1.txq.put(Frame(0x1FE, [254, 253, 1, 0, 0]))             # 253 -> 254 (id 0x1FE)
    n2.txq.put(Frame(0x1FD, [253, 254, 2, 1, 0]))             # 254 -> 253 (id 0x1FD wins)
    bus._arbitrate(); drain(bus)                              # winner: 0x1FD
    print("   (lower identifier 0x1FD won; 0x1FE retried next slot)")
    bus._arbitrate(); drain(bus)                              # retried CMD
    bus._arbitrate(); drain(bus)                              # ACK
    bus._arbitrate(); drain(bus)

    print("\n-- fault test: node254 unplugged, node253 tries to send --")
    bus.nodes.remove(n2)
    n1.txq.put(Frame(0x1FE, [254, 253, 1, 1, 0]))
    for _ in range(33):
        bus._arbitrate()
    drain(bus)

    print("\n=== final node state ===")
    for n in (n1, n2):
        print(f" node {n.id}: relays={n.relays} TEC={n.tec} state={n.state}")

if __name__ == "__main__":
    if "--serve" in sys.argv:
        import server; server.main()
    else:
        demo()
