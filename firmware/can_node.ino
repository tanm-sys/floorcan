/*
 * Remote Appliance Control Using CAN Bus — node firmware
 * Walchand Institute of Technology, Solapur — E&TC 2026-27
 *
 * Flash this SAME sketch on both boards. Change NODE_ID per board:
 *   Floor 1 -> NODE_ID 253   (PEER_ID 254)
 *   Floor 2 -> NODE_ID 254   (PEER_ID 253)
 *
 * Frame format (11-bit CAN ID = 0x100 | target node ID):
 *   data[0] = target node id      data[1] = sender node id
 *   data[2] = relay number (1-2)  data[3] = state (0/1)
 *   data[4] = type (0=CMD, 1=ACK of applied state)
 *
 * Requires Arduino-ESP32 core 3.x (ESP-IDF 5.x TWAI driver).
 */

#include <Arduino.h>
#include "driver/twai.h"

static const uint8_t NODE_ID = 253;   // flash 254 on the second board
static const uint8_t PEER_ID = 254;

/* ---- Pin map ----------------------------------------------------------
 * NOTE: the synopsis diagram uses GPIO 22/25/26/27/32/33 — a CLASSIC-ESP32
 * pinout. On ESP32-S3 those pins do not exist or are in-package flash pins.
 * Use the correct block for your board. Both blocks are valid on their
 * respective chips.
 */
#if defined(CONFIG_IDF_TARGET_ESP32S3)
  static const uint8_t PIN_TX = 4,  PIN_RX = 5;      // TWAI -> SN65HVD230 CTX/CRX
  static const uint8_t PIN_BTN[4] = {6, 7, 15, 16};  // buttons to GND (INPUT_PULLUP)
  static const uint8_t PIN_RELAY[2] = {38, 39};      // via 2N2222 driver to relay IN1/IN2
  static const uint8_t PIN_ACK_LED = 40;             // "command applied" confirm LED
#elif defined(CONFIG_IDF_TARGET_ESP32)  // classic ESP32 DevKit — original spec pins
  static const uint8_t PIN_TX = 21, PIN_RX = 22;
  static const uint8_t PIN_BTN[4] = {32, 33, 27, 14};
  static const uint8_t PIN_RELAY[2] = {25, 26};
  static const uint8_t PIN_ACK_LED = 2;              // onboard LED on most devkits
#else
  #error "No TWAI pin map for this target"
#endif

/* button i (0..3): bit0 picks state, bit1 picks relay channel.
 * btn0 -> relay1 ON   btn1 -> relay1 OFF
 * btn2 -> relay2 ON   btn3 -> relay2 OFF                          */
static const uint32_t DEBOUNCE_MS = 40;
static const uint16_t CAN_ID_TO_PEER = 0x100 | PEER_ID;
static const uint16_t CAN_ID_TO_ME   = 0x100 | NODE_ID;

static bool lastBtn[4] = {HIGH, HIGH, HIGH, HIGH};
static uint32_t lastBtnMs[4] = {0, 0, 0, 0};
static uint32_t ackLedUntil = 0;

static void sendFrame(uint8_t target, uint8_t relay, uint8_t state, uint8_t type) {
  twai_message_t msg = {};
  msg.identifier       = 0x100 | target;     // content-addressed: target lives in the ID
  msg.data_length_code = 5;
  msg.data[0] = target;
  msg.data[1] = NODE_ID;
  msg.data[2] = relay;
  msg.data[3] = state;
  msg.data[4] = type;

  if (twai_transmit(&msg, pdMS_TO_TICKS(100)) == ESP_OK) {
    Serial.printf("[%u] TX id=0x%03X dlc=5 [%02X %02X %02X %02X %02X] %s -> node %u relay %u = %s\n",
                  NODE_ID, msg.identifier, msg.data[0], msg.data[1], msg.data[2], msg.data[3], msg.data[4],
                  type ? "ACK" : "CMD", target, relay, state ? "ON" : "OFF");
  } else {
    Serial.printf("[%u] TX FAILED (bus error / no ACK)\n", NODE_ID);
  }
}

static void onFrame(const twai_message_t &m) {
  // Hardware filter already dropped frames not addressed to us; verify payload too.
  if (m.data_length_code < 5 || m.data[0] != NODE_ID) return;

  uint8_t sender = m.data[1], relay = m.data[2], state = m.data[3], type = m.data[4];
  if (relay < 1 || relay > 2) return;

  if (type == 0) {                       // CMD: act, then confirm back to sender
    digitalWrite(PIN_RELAY[relay - 1], state ? HIGH : LOW);
    Serial.printf("[%u] RX id=0x%03X from node %u -> RELAY%u = %s (sending ACK)\n",
                  NODE_ID, m.identifier, sender, relay, state ? "ON" : "OFF");
    sendFrame(sender, relay, state, 1);
  } else {                               // ACK of our earlier command: hold confirm LED ~200 ms
    digitalWrite(PIN_ACK_LED, HIGH);
    ackLedUntil = millis() + 200;
    Serial.printf("[%u] RX ACK: node %u applied relay%u = %s\n",
                  NODE_ID, sender, relay, state ? "ON" : "OFF");
  }
}

void setup() {
  Serial.begin(115200);
  for (uint8_t i = 0; i < 4; i++) pinMode(PIN_BTN[i], INPUT_PULLUP);
  for (uint8_t i = 0; i < 2; i++) { pinMode(PIN_RELAY[i], OUTPUT); digitalWrite(PIN_RELAY[i], LOW); }
  pinMode(PIN_ACK_LED, OUTPUT); digitalWrite(PIN_ACK_LED, LOW);

  // TWAI: normal mode, 250 kbit/s (good for ~250 m trunk; use 125k for a full building)
  twai_general_config_t g = TWAI_GENERAL_CONFIG_DEFAULT((gpio_num_t)PIN_TX, (gpio_num_t)PIN_RX, TWAI_MODE_NORMAL);
  twai_timing_config_t  t = TWAI_TIMING_CONFIG_250KBITS();
  // Hardware acceptance filter: pass ONLY frames whose 11-bit ID == 0x100|NODE_ID.
  twai_filter_config_t  f = { .acceptance_code = (uint32_t)CAN_ID_TO_ME << 21,
                              .acceptance_mask = ~((uint32_t)0x7FF << 21),
                              .single_filter   = true };

  if (twai_driver_install(&g, &t, &f) != ESP_OK || twai_start() != ESP_OK) {
    Serial.printf("[%u] TWAI init FAILED\n", NODE_ID);
    while (true) delay(1000);
  }
  twai_reconfigure_alerts(TWAI_ALERT_BUS_OFF | TWAI_ALERT_BUS_RECOVERED |
                          TWAI_ALERT_ERR_PASS | TWAI_ALERT_TX_FAILED |
                          TWAI_ALERT_RX_DATA, NULL);

  Serial.printf("[%u] node up — TWAI 250kbps TX=%u RX=%u, accept ID=0x%03X\n",
                NODE_ID, PIN_TX, PIN_RX, CAN_ID_TO_ME);
}

void loop() {
  uint32_t now = millis();
  for (uint8_t i = 0; i < 4; i++) {
    bool lvl = digitalRead(PIN_BTN[i]);
    if (lvl != lastBtn[i] && now - lastBtnMs[i] > DEBOUNCE_MS) {
      lastBtn[i] = lvl; lastBtnMs[i] = now;
      if (lvl == LOW) {                    // press edge (active-low)
        sendFrame(PEER_ID, (i >> 1) + 1, (i & 1) ? 0 : 1, 0);
      }
    }
  }

  if ((int32_t)(millis() - ackLedUntil) > 0) digitalWrite(PIN_ACK_LED, LOW);

  twai_message_t rx;
  while (twai_receive(&rx, 0) == ESP_OK) onFrame(rx);

  // Bus-off recovery: after initiate_recovery the driver waits for 128x11
  // recessive bits, then raises BUS_RECOVERED in *stopped* state — only then
  // may twai_start() be called again.
  uint32_t alerts;
  if (twai_read_alerts(&alerts, 0) == ESP_OK) {
    if (alerts & TWAI_ALERT_BUS_OFF) {
      Serial.printf("[%u] BUS-OFF -> initiating recovery\n", NODE_ID);
      twai_initiate_recovery();
    }
    if (alerts & TWAI_ALERT_BUS_RECOVERED) {
      Serial.printf("[%u] bus recovered -> restarting\n", NODE_ID);
      twai_start();
    }
  }
}
