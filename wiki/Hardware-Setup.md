# Hardware

## Bill of materials (2 nodes, ~₹2,500)

| Part | Qty | Approx. price | Notes |
|---|---|---|---|
| ESP32 devkit (classic or S3) | 2 | ₹550 each | both have an on-chip TWAI controller |
| SN65HVD230 CAN transceiver module | 2 | ₹100-150 each | 3.3 V part, matches ESP32 logic directly |
| 120 Ω resistor, 1% | 2 | ₹5 | bus termination, one at each end |
| 2-channel 5 V relay module | 2 | ₹120 each | see the trigger note below |
| Tactile push buttons | 8 | ₹40 | momentary, to GND |
| LEDs + 200 Ω resistors | few | ₹30 | demo loads + ACK confirm LED |
| 2N2222 transistors + 1 kΩ resistors | 4 | ₹20 | only if your relays are 5 V-trigger |
| Twisted pair cable | as needed | — | one pair of a CAT5 offcut works fine |
| Breadboard, jumpers | — | — | — |

## Wiring per node

```
ESP32            SN65HVD230 module
-----            -----------------
TX pin  -------> CTX        (note: TX goes to CTX; do NOT cross it like a UART)
RX pin  <------- CRX
3V3     -------> 3V3        (never 5 V — the HVD230 is a 3.3 V part)
GND     -------> GND
GPIOs   <------- buttons (other leg to GND, firmware uses INPUT_PULLUP)
GPIOs   -------> relay IN1 / IN2 (through NPN drivers for 5 V modules)
GPIO    -------> ACK confirm LED + 200 Ω
```

Bus side — both wires run straight through to every node:

```
node1.CANH ─────────────── node2.CANH      (straight through)
node1.CANL ─────────────── node2.CANL      (straight through)
120 Ω across CANH-CANL at EACH end of the trunk
node1.GND  ─────────────── node2.GND       (third wire, see below)
```

## Things that will bite you

**Termination.** Exactly two 120 Ω resistors, one at each *physical end* of the
trunk. Powered off, CANH-CANL should measure ~60 Ω. Note that many generic
HVD230 modules ship with a 120 Ω already populated between CANH and CANL:
measure yours before adding more, since four resistors gives ~40 Ω and
overloads the drivers.

**The third wire.** CAN is differential and will often work on the bench with
just CANH/CANL. It stops being reliable the moment the two boards run off
different supplies: the HVD230's common-mode window is only −2 V to +7 V. Run a
GND wire alongside the pair. Costs nothing, saves an afternoon.

**5 V relay modules on 3.3 V logic.** The common optocoupled boards are
active-low: with IN at 3.3 V, about 1.7 V stays across the opto LED chain, so
the relay never fully releases. Either buy 3.3 V-trigger modules, or drive each
IN pin through a 2N2222: GPIO → 1 kΩ → base, emitter to GND, collector to IN.
Also add a pull-up on IN so relays don't chatter during boot.

**RS pin (pin 8 on the HVD230).** GND = high-speed mode, resistor to GND =
slope control (gentler edges, less EMI, slower max rate), high = standby.
Most breakout boards already tie it to GND. If comms is dead, check this first.

**Pin map.** Covered in the README. Short version: GPIO 22-25 do not exist on
ESP32-S3 and 26-33 are in-package flash lines. The sketch compiles the right
block automatically.

## Bit rate vs. bus length

| Bit rate | Max trunk length |
|---|---|
| 1 Mbit/s | ~25-40 m |
| 500 kbit/s | ~100 m |
| 250 kbit/s (our default) | ~250 m |
| 125 kbit/s | ~500 m |
| 50 kbit/s | ~1 km |

Rule of thumb: bit-rate(Mbps) × length(m) ≤ 50. A ten-storey trunk is ~40 m
plus stubs; 250 kbps has huge margin and a button press is one 8-byte frame.
Keep per-floor stub drops short (≤0.3 m at high rates).

## Scaling past the bench

Honest list of what a real install needs that the prototype skips:

- **Isolated transceivers** (for example, TI ISO1050 or ADI ADM3053). Different
  floors sit on different earth points, possibly different mains phases;
  non-isolated HVD230s will see ground differences far beyond ±7 V.
- **Protection**: CAN-specific TVS (PESD1CAN/SM712), optional common-mode
  choke, split termination (2×60 Ω + 4.7 nF to GND).
- **Shielded twisted pair**, shield earthed at one point only, run in its own
  conduit away from mains (IS 732 segregation).
- **Mains-rated relays/contactors**: the SRD-05VDC "10 A" rating is resistive;
  derate hard for fans/motors/LED drivers. 230 V work is electrician work.
- **Local power** per node.
- **No security on CAN** — anyone with bus access can inject frames. A keyed
  payload field would be a stretch goal at best.
