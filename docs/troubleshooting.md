# Troubleshooting

Ordered by how often each one is actually the cause.

## "Nothing happens" — no CAN traffic at all

1. **CANH/CANL swapped** between the two transceivers. Top cause. H→H, L→L.
2. **CTX/CRX crossed.** CTX connects to the MCU *TX* pin, CRX to *RX*. Unlike
   UART there is no crossover — TX to TX-labelled.
3. **Transceiver at 5 V.** The HVD230 is a 3.3 V part. Feeding it 5 V is the
   fast way to need a new one.
4. **Termination missing or doubled.** Unpowered, measure CANH-CANL: want
   ~60 Ω (two 120 Ω in parallel). ~120 Ω = one end missing; ~40 Ω = extra
   resistors (many modules ship one populated, so check yours).
5. **No common ground.** CANH/CANL alone between two separately-powered boards
   is flaky at best. Add the GND wire.
6. **Bit rates differ.** Both sketches must use the same
   `TWAI_TIMING_CONFIG_xxxKBITS()`.
7. **Wrong pin map.** On ESP32-S3, GPIO 22-25 don't exist and 26-33 are flash
   lines, so the sketch fails at `twai_driver_install`. The firmware picks the
   right block by target; if you hand-edited pins, check them against the
   table in the README.
8. **RS pin floating.** Most modules tie it, some don't. RS must be low
   (GND) or slope-controlled; left floating/high the transceiver sits in
   standby and never drives the bus.

## "One node sends, the other never reacts"

- The receiving node's acceptance filter: it only passes `0x100 | own_id`.
  Check `NODE_ID`/`PEER_ID` on both boards actually point at each other.
- Payload byte 0 must equal the receiver's ID too (we check it in software as
  well). Mixing up sender/target order in `data[]` does this.

## "Works for a while, then node goes silent"

That is the error machinery doing its job — watch the serial log:

- `TX FAILED - no ACK` repeating → the peer is down, unplugged, or the bus is
  broken. TEC climbs +8 per retry.
- TEC ≥ 128 → `error-passive`; ≥ 256 → `bus-off`, then the node recovers
  itself once the bus is back (firmware handles the recovery sequence).
- A transceiver stuck driving dominant kills the whole bus until power-cycled;
  that is a hardware fault, so power-cycle the module.

## Relay chatters / never releases / triggers on boot

- 5 V optocoupled module on 3.3 V logic; see the NPN driver note in
  `docs/hardware.md`. This is the classic symptom.
- Relay IN wired to a strapping pin → twitches during boot. Use the pins in
  the table (38/39 on S3, 25/26 on classic) and a pull-up on IN.

## Sim-specific

- Page loads but buttons do nothing → the SSE stream dropped; check the
  candump strip for "link lost", reload.
- Server starts but browser can't connect → you're on the wrong port, or a
  firewall swallowed localhost (see windows-setup.md).
