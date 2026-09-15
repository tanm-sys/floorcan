#!/usr/bin/env python3
"""Serves the animated schematic and bridges it to the live CAN bus model.

  GET  /            -> index.html (the schematic IS the simulation surface)
  GET  /events      -> SSE stream of real bus events (arb/ack/relay/log/...)
  POST /press?node=N&btn=B -> inject a button press on node N
"""

import json, queue, threading, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from can_sim import Bus, Frame, Node

bus = Bus(bit_time=0.004)
NODES = {253: Node(253, bus), 254: Node(254, bus)}
for n in NODES.values():
    bus.attach(n)

clients = []

def broadcast():
    while True:
        ev = bus.events.get()
        for q in list(clients):
            q.put(ev)

threading.Thread(target=bus.run_forever, daemon=True).start()
threading.Thread(target=broadcast, daemon=True).start()

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def _send(self, code, body=b"", ctype="text/plain"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        p = urllib.parse.urlparse(self.path)
        if p.path == "/":
            self._send(200, (Path(__file__).parent / "index.html").read_bytes(), "text/html")
        elif p.path == "/events":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            q = queue.Queue(); clients.append(q)
            # sync current node state so a late-joining page isn't stale
            sync = {"t": "sync", "nodes": {n.id: {"relays": n.relays, "tec": n.tec,
                                                  "state": n.state,
                                                  "plugged": n in bus.nodes}
                                           for n in NODES.values()}}
            try:
                self.wfile.write(f"data: {json.dumps(sync)}\n\n".encode())
                self.wfile.flush()
                while True:
                    ev = q.get()
                    self.wfile.write(f"data: {json.dumps(ev)}\n\n".encode())
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass
            finally:
                clients.remove(q)
        else:
            self._send(404)

    def do_POST(self):
        p = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(p.query)
        try:
            if p.path == "/press":
                node, btn = int(q["node"][0]), int(q["btn"][0])
                if node not in NODES or not 0 <= btn <= 3:
                    return self._send(400, b"bad node/btn")
                NODES[node].press(btn)
                return self._send(200, b"ok")
            if p.path == "/plug":                          # detach/reattach a node
                node, on = int(q["node"][0]), q["on"][0] == "1"
                if node not in NODES:
                    return self._send(400, b"bad node")
                n = NODES[node]
                if on and n not in bus.nodes: bus.attach(n)
                if not on and n in bus.nodes: bus.nodes.remove(n)
                bus.emit({"t": "plug", "node": node, "on": on})
                bus.kick()
                return self._send(200, b"ok")
            if p.path == "/clash":                         # both nodes TX same slot
                for n in NODES.values():
                    if n.state != "bus-off":
                        n.txq.put(Frame(0x100 | n.peer, [n.peer, n.id, 1, 1, 0]))
                bus.kick()
                return self._send(200, b"ok")
            self._send(404)
        except (KeyError, ValueError):
            self._send(400, b"bad params")

def main(port=8765):
    print(f"animated schematic -> http://localhost:{port}")
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()

if __name__ == "__main__":
    main()
