// ============================================
// ChatBot Serial — command-driven face + hand
// ============================================
// Listens on Serial (9600 baud) and exposes the
// LCD and servo as primitive operations. No
// hard-coded expressions — the host decides
// what to draw and where to point.
//
// PROTOCOL (newline-terminated, ASCII):
//   FACE_CLEAR
//   FACE_TEXT <row> <col> <text...>
//   FACE_CHAR <slot 0-7> <b0 b1 b2 b3 b4 b5 b6 b7>   (hex bytes)
//   FACE_PUT  <row> <col> <slot 0-7>
//   FACE_BACKLIGHT ON|OFF
//   HAND <angle 0-180> <speed-ms 1-50>
//   PING
//
// REPLIES:
//   OK
//   PONG          (only to PING)
//   ERR <reason>
//
// WIRING (unchanged from chatbot_face_and_hand):
//   LCD: SDA=A4, SCL=A5, I2C addr 0x27
//   Servo: signal=pin 9
// ============================================

#include <Wire.h>
#include <LiquidCrystal_I2C.h>
#include <Servo.h>

LiquidCrystal_I2C lcd(0x27, 16, 2);
Servo handServo;

const int SERVO_PIN = 9;
const int BAUD = 9600;
const int LINE_BUF = 96;

char lineBuf[LINE_BUF];
int  lineLen = 0;

void replyOK()                  { Serial.println(F("OK")); }
void replyErr(const char* why)  { Serial.print(F("ERR ")); Serial.println(why); }

// Parse one hex byte from `s` (e.g. "1F"). Returns -1 on failure.
int parseHexByte(const char* s) {
  auto h = [](char c) -> int {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return 10 + (c - 'a');
    if (c >= 'A' && c <= 'F') return 10 + (c - 'A');
    return -1;
  };
  int hi = h(s[0]); int lo = h(s[1]);
  if (hi < 0 || lo < 0) return -1;
  return (hi << 4) | lo;
}

void smoothMove(int target, int speedMs) {
  int current = handServo.read();
  if (current < target) {
    for (int p = current; p <= target; p++) { handServo.write(p); delay(speedMs); }
  } else {
    for (int p = current; p >= target; p--) { handServo.write(p); delay(speedMs); }
  }
}

// ---------- command handlers ----------

void cmdFaceClear() {
  lcd.clear();
  replyOK();
}

// FACE_TEXT <row> <col> <rest-of-line is the text>
void cmdFaceText(char* args) {
  // args looks like: "0 0 hello world"
  char* p = args;
  int row = strtol(p, &p, 10);
  int col = strtol(p, &p, 10);
  while (*p == ' ') p++;
  if (row < 0 || row > 1 || col < 0 || col > 15) { replyErr("bad_pos"); return; }
  lcd.setCursor(col, row);
  lcd.print(p);
  replyOK();
}

// FACE_CHAR <slot> <b0> .. <b7>
void cmdFaceChar(char* args) {
  char* p = args;
  int slot = strtol(p, &p, 10);
  if (slot < 0 || slot > 7) { replyErr("bad_slot"); return; }
  byte rows[8];
  for (int i = 0; i < 8; i++) {
    while (*p == ' ') p++;
    if (*p == '\0') { replyErr("short_bitmap"); return; }
    char hb[3] = { p[0], p[1], '\0' };
    int v = parseHexByte(hb);
    if (v < 0) { replyErr("bad_hex"); return; }
    rows[i] = (byte)v;
    p += 2;
  }
  lcd.createChar((uint8_t)slot, rows);
  replyOK();
}

// FACE_PUT <row> <col> <slot>
void cmdFacePut(char* args) {
  char* p = args;
  int row  = strtol(p, &p, 10);
  int col  = strtol(p, &p, 10);
  int slot = strtol(p, &p, 10);
  if (row < 0 || row > 1 || col < 0 || col > 15) { replyErr("bad_pos");  return; }
  if (slot < 0 || slot > 7)                       { replyErr("bad_slot"); return; }
  lcd.setCursor(col, row);
  lcd.write((uint8_t)slot);
  replyOK();
}

void cmdFaceBacklight(char* args) {
  while (*args == ' ') args++;
  if (!strncmp(args, "ON", 2))       { lcd.backlight();   replyOK(); }
  else if (!strncmp(args, "OFF", 3)) { lcd.noBacklight(); replyOK(); }
  else                                 replyErr("bad_arg");
}

// HAND <angle> <speed>
void cmdHand(char* args) {
  char* p = args;
  int angle = strtol(p, &p, 10);
  int speed = strtol(p, &p, 10);
  if (angle < 0 || angle > 180) { replyErr("bad_angle"); return; }
  if (speed < 1 || speed > 50)  { replyErr("bad_speed"); return; }
  smoothMove(angle, speed);
  replyOK();
}

// ---------- dispatch ----------

void dispatch(char* line) {
  // Find first space to split command from args.
  char* space = strchr(line, ' ');
  char* args = (char*)"";
  if (space) { *space = '\0'; args = space + 1; }

  if      (!strcmp(line, "PING"))           Serial.println(F("PONG"));
  else if (!strcmp(line, "FACE_CLEAR"))     cmdFaceClear();
  else if (!strcmp(line, "FACE_TEXT"))      cmdFaceText(args);
  else if (!strcmp(line, "FACE_CHAR"))      cmdFaceChar(args);
  else if (!strcmp(line, "FACE_PUT"))       cmdFacePut(args);
  else if (!strcmp(line, "FACE_BACKLIGHT")) cmdFaceBacklight(args);
  else if (!strcmp(line, "HAND"))           cmdHand(args);
  else                                      replyErr("unknown_cmd");
}

void setup() {
  Serial.begin(BAUD);
  lcd.init();
  lcd.backlight();
  handServo.attach(SERVO_PIN);
  handServo.write(90);
  lcd.print(F("robot-io ready"));
  Serial.println(F("READY"));
}

void loop() {
  while (Serial.available()) {
    char c = (char)Serial.read();
    if (c == '\r') continue;
    if (c == '\n') {
      lineBuf[lineLen] = '\0';
      if (lineLen > 0) dispatch(lineBuf);
      lineLen = 0;
    } else if (lineLen < LINE_BUF - 1) {
      lineBuf[lineLen++] = c;
    } else {
      // overflow — drop the line and report
      lineLen = 0;
      replyErr("line_too_long");
    }
  }
}
