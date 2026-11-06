// Hermes yüz kutusu. ESP32-S3 Super Mini + SSD1306 (I2C: SDA=GPIO8, SCL=GPIO9).
// USB seri (115200) komutları, satır sonu ile:
//   PING            -> PONG <fw>
//   MOOD <ad>       -> OK mood <ad>   (idle happy thinking talking sad surprised sleepy love angry)
//   SAY <metin>     -> OK say         (ekranın üst satırında en fazla 21 ASCII karakter)
//   TIRED <0-3>     -> OK tired n     (yorgunluk: kapaklar, esneme, ter)
//   MOOD working    -> islem yaparken: odakli gozler + donen simge
//   MOOD music      -> kulaklik takili, muzik dinliyor (SAY ile sarki adi)
//   MOOD sleep      -> gecelik + uyku takkesi, uyuyor (zzz)
//   TOUCHRAW        -> touch raw=.. base=.. touched=..  (GPIO4 dokunma pini; olaylar: "EVT TOUCH 1/0")
//   STATUS          -> mood=... tired=... fw=...
// PC kare akisi: 0xA5 0x5A + 1024 bayt (SSD1306 sayfa duzeni) -> ekrana basilir, ardindan 0x06 (ACK) gonderilir.
//   2.5 sn kare gelmezse ESP kendi (basit) animasyonuna doner.
// 15 dk komut gelmezse kendiliğinden uykuya geçer.
#include <Arduino.h>
#include <Wire.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>

static const int PIN_SDA = 8;
static const int PIN_SCL = 9;
static const uint8_t OLED_ADDR = 0x3C;
static const char *FW = "0.6.0";

static Adafruit_SSD1306 oled(128, 64, &Wire, -1);
#define W SSD1306_WHITE
#define B SSD1306_BLACK

enum Mood { IDLE, HAPPY, THINKING, TALKING, SAD, SURPRISED, SLEEPY, LOVE, ANGRY, WORKING, MUSIC, SLEEP, MOOD_COUNT };
static const char *MOOD_NAMES[MOOD_COUNT] = {
  "idle", "happy", "thinking", "talking", "sad", "surprised", "sleepy", "love", "angry", "working", "music", "sleep"};
static int tired = 0;
static unsigned long yawnUntil = 0, nextYawn = 0;

// Okşama: GPIO4 kapasitif dokunma (S3'te dokununca okuma ARTAR)
static const int PIN_TOUCH = 4;
static float touchBase = 0;
static uint32_t touchRaw = 0;
static bool touched = false;
static int tCnt = 0;
static unsigned long lastTouchPoll = 0, petReleaseMs = 0;
static Mood prevMood = IDLE;
static bool tstream = false;
static unsigned long tstreamUntil = 0, lastTStream = 0;

static Mood mood = IDLE;
static char caption[22] = "";
static unsigned long lastCmdMs = 0;
static unsigned long nextBlinkMs = 2000;
static unsigned long blinkEndMs = 0;
static unsigned long nextLookMs = 0;
static int lookX = 0, lookY = 0;
static float phase = 0;
static String line;

static const unsigned long IDLE_SLEEP_MS = 15UL * 60UL * 1000UL;
static const int EYE_Y = 26;
static const int EYE_L_X = 40, EYE_R_X = 88;
static const int MOUTH_X = 64, MOUTH_Y = 50;

// Kalın kuadratik eğri (ağız ve mutlu gözler için)
static void qCurve(int x0, int y0, int x1, int y1, int x2, int y2) {
  int px = x0, py = y0;
  for (int i = 1; i <= 12; i++) {
    float t = i / 12.0f, u = 1 - t;
    int x = (int)(u * u * x0 + 2 * u * t * x1 + t * t * x2);
    int y = (int)(u * u * y0 + 2 * u * t * y1 + t * t * y2);
    oled.drawLine(px, py, x, y, W);
    oled.drawLine(px, py + 1, x, y + 1, W);
    px = x; py = y;
  }
}

static void eyeBox(int cx, int cy, int w, int h) {
  oled.fillRoundRect(cx - w / 2 + lookX, cy - h / 2 + lookY, w, h, 4, W);
}

static void eyeLine(int cx, int cy) {
  oled.fillRect(cx - 8 + lookX, cy + lookY, 16, 2, W);
}

static void eyeHappy(int cx, int cy) {
  qCurve(cx - 9, cy + 4, cx, cy - 8, cx + 9, cy + 4);
}

static void eyeHeart(int cx, int cy) {
  oled.fillCircle(cx - 4, cy - 2, 4, W);
  oled.fillCircle(cx + 4, cy - 2, 4, W);
  oled.fillTriangle(cx - 8, cy - 1, cx + 8, cy - 1, cx, cy + 8, W);
}

// Üst kapak: iki üçgenle eğik bir çizgi üstünü siyaha boyar (öfke)
static void angryLid(int cx, int cy, bool left) {
  int yl = left ? cy - 6 : cy - 1;
  int yr = left ? cy - 1 : cy - 6;
  oled.fillTriangle(cx - 12, cy - 16, cx + 12, cy - 16, cx + 12, yr, B);
  oled.fillTriangle(cx - 12, cy - 16, cx + 12, yr, cx - 12, yl, B);
}

static void drawEyes(bool blink) {
  int lx = EYE_L_X, rx = EYE_R_X;
  switch (mood) {
    case MUSIC: {
      int bob = (int)(sin(phase * 0.8f) * 2);
      qCurve(lx - 9, EYE_Y + 4 + bob, lx, EYE_Y - 8 + bob, lx + 9, EYE_Y + 4 + bob);
      qCurve(rx - 9, EYE_Y + 4 + bob, rx, EYE_Y - 8 + bob, rx + 9, EYE_Y + 4 + bob);
      return;
    }
    case SLEEP:
      qCurve(lx - 9, EYE_Y + 3, lx, EYE_Y + 10, lx + 9, EYE_Y + 3);
      qCurve(rx - 9, EYE_Y + 3, rx, EYE_Y + 10, rx + 9, EYE_Y + 3);
      return;
    case HAPPY:
      eyeHappy(lx, EYE_Y); eyeHappy(rx, EYE_Y); return;
    case LOVE:
      eyeHeart(lx, EYE_Y); eyeHeart(rx, EYE_Y); return;
    case SLEEPY:
      eyeLine(lx, EYE_Y + 4); eyeLine(rx, EYE_Y + 4); return;
    case SURPRISED:
      oled.fillCircle(lx, EYE_Y, 11, W); oled.fillCircle(rx, EYE_Y, 11, W);
      oled.fillCircle(lx, EYE_Y, 3, B); oled.fillCircle(rx, EYE_Y, 3, B);
      return;
    case SAD:
      eyeBox(lx, EYE_Y + 3, 16, 16); eyeBox(rx, EYE_Y + 3, 16, 16);
      // damla: yavaşça aşağı süzülür
      oled.fillCircle(rx + 10, EYE_Y + 14 + (int)fmod(phase * 3, 12), 1, W);
      return;
    case ANGRY:
      eyeBox(lx, EYE_Y, 20, 14); eyeBox(rx, EYE_Y, 20, 14);
      angryLid(lx, EYE_Y, true); angryLid(rx, EYE_Y, false);
      return;
    default:
      break;
  }
  if (blink) { eyeLine(lx, EYE_Y); eyeLine(rx, EYE_Y); return; }
  if (mood == WORKING) { eyeBox(lx, EYE_Y + 2, 18, 14); eyeBox(rx, EYE_Y + 2, 18, 14); return; }
  eyeBox(lx, EYE_Y, 18, 24);
  eyeBox(rx, EYE_Y, 18, 24);
}

// Yorgunluk: ust kapak, goz altı torbası, ter damlasi
static void drawTired(bool blink) {
  if (!tired || blink) return;
  if (mood != IDLE && mood != THINKING && mood != TALKING && mood != WORKING && mood != SAD) return;
  int h = (mood == WORKING) ? 14 : (mood == SAD ? 16 : 24);
  int cy = (mood == WORKING) ? EYE_Y + 2 : (mood == SAD ? EYE_Y + 3 : EYE_Y);
  static const int LID[4] = {0, 4, 8, 12};
  int lid = min(LID[tired], h / 2 - 1);
  int top = cy - h / 2 + lookY;
  for (int side = 0; side < 2; side++) {
    int cx = (side ? EYE_R_X : EYE_L_X) + lookX;
    oled.fillRect(cx - 11, top - 2, 22, lid + 2, B);
    int by = cy + h / 2 + 2 + lookY;
    oled.drawLine(cx - 8, by, cx - 2, by + 1, W);
    oled.drawLine(cx + 2, by + 1, cx + 8, by, W);
  }
  if (tired >= 3) {
    int dy = (int)fmod(phase * 0.6f, 10);
    oled.fillCircle(EYE_R_X + 18, 12 + dy, 2, W);
    oled.fillTriangle(EYE_R_X + 16, 12 + dy, EYE_R_X + 20, 12 + dy, EYE_R_X + 18, 7 + dy, W);
  }
}

static void drawMouth() {
  int mx = MOUTH_X, my = MOUTH_Y;
  if (millis() < yawnUntil && (mood == IDLE || mood == THINKING)) {  // esneme
    oled.fillRoundRect(mx - 7, my - 8, 14, 17, 7, W);
    return;
  }
  switch (mood) {
    case MUSIC: {
      int sway = (int)(sin(phase * 0.4f) * 2);
      qCurve(mx - 8 + sway, my - 1, mx + sway, my + 6, mx + 8 + sway, my - 1);
      return;
    }
    case SLEEP:
      oled.fillCircle(mx, my + 1, 1 + (int)(1.4f + sin(phase * 0.15f) * 1.4f), W);
      return;
    case WORKING:
      oled.fillRect(mx - 5 + (int)(sin(phase * 0.5f) * 2), my, 10, 2, W); return;
    case HAPPY:
    case LOVE:
      qCurve(mx - 12, my - 2, mx, my + 8, mx + 12, my - 2); return;
    case SAD:
      qCurve(mx - 10, my + 5, mx, my - 4, mx + 10, my + 5); return;
    case TALKING: {
      int h = 3 + (int)(7 * fabs(sin(phase * 1.6f)));
      oled.fillRoundRect(mx - 8, my - h / 2, 16, h, 4, W);
      return;
    }
    case SURPRISED:
      oled.fillCircle(mx, my, 5, W); return;
    case SLEEPY:
      oled.fillRect(mx - 3, my, 6, 2, W); return;
    case ANGRY:
      oled.drawLine(mx - 10, my + 3, mx - 5, my - 2, W);
      oled.drawLine(mx - 5, my - 2, mx, my + 3, W);
      oled.drawLine(mx, my + 3, mx + 5, my - 2, W);
      oled.drawLine(mx + 5, my - 2, mx + 10, my + 3, W);
      return;
    case THINKING:
      oled.fillRect(mx - 5, my + (int)(sin(phase * 0.7f) * 1.5f), 10, 2, W); return;
    default:  // IDLE
      qCurve(mx - 6, my, mx, my + 3, mx + 6, my); return;
  }
}

static void drawFrame() {
  oled.clearDisplay();
  oled.setTextSize(1);
  oled.setTextColor(W);
  if (caption[0]) {
    oled.setCursor(0, 0);
    oled.print(caption);
  }
  if (mood == THINKING) {  // üç nokta, sırayla yanar
    int n = ((int)(phase * 0.5f) % 4);
    for (int i = 0; i < n && i < 3; i++) oled.fillRect(100 + i * 8, 2, 3, 3, W);
  }
  if (mood == SLEEPY) {
    oled.setTextSize(2);
    oled.setCursor(108, 4);
    oled.print("z");
    oled.setTextSize(1);
  }
  if (mood == MUSIC) {  // kulaklik + yuzen notalar
    qCurve(6, 36, 64, -14, 121, 36);
    oled.fillRoundRect(0, 26, 9, 22, 3, W);
    oled.fillRoundRect(119, 26, 9, 22, 3, W);
    for (int k = 0; k < 2; k++) {
      int ny = 56 - (int)fmod(phase * 1.6f + k * 22, 44);
      int nx = k ? 112 : 20;
      oled.fillCircle(nx, ny, 2, W);
      oled.drawLine(nx + 2, ny, nx + 2, ny - 7, W);
      oled.drawLine(nx + 2, ny - 7, nx + 5, ny - 5, W);
    }
  }
  if (mood == SLEEP) {  // uyku takkesi, gecelik yakasi, zzz
    oled.fillTriangle(34, 13, 96, 13, 110, 4, W);
    oled.fillRect(32, 12, 66, 3, W);
    oled.fillCircle(112, 5, 3, W);
    oled.drawLine(42, 63, 64, 56, W);
    oled.drawLine(64, 56, 86, 63, W);
    oled.fillCircle(64, 60, 1, W);
    oled.setTextSize(1);
    for (int k = 0; k < 3; k++) {
      int zy = 52 - (int)fmod(phase * 0.7f + k * 14, 42);
      oled.setCursor(104 + k * 6, zy);
      oled.print(k == 2 ? "Z" : "z");
    }
  }
  if (mood == WORKING) {  // donen simge
    int head = ((int)(phase * 0.8f)) % 8;
    for (int i = 0; i < 8; i++) {
      float a = i * 0.7854f;
      int px = 118 + (int)(cos(a) * 6), py = 8 + (int)(sin(a) * 6);
      if (i == head) oled.fillCircle(px, py, 1, W);
      else oled.drawPixel(px, py, W);
    }
  }
  bool blink = millis() < blinkEndMs || millis() < yawnUntil;
  drawEyes(blink);
  drawTired(blink);
  drawMouth();
  oled.display();
}

static void pollTouch(unsigned long now) {
  if (now - lastTouchPoll < 20) return;
  lastTouchPoll = now;
  touchRaw = touchRead(PIN_TOUCH);
  if (tstream) {
    if (now > tstreamUntil) tstream = false;
    else if (now - lastTStream >= 20) { lastTStream = now; Serial.printf("T %u\n", (unsigned)touchRaw); }
  }
  if (touchBase == 0) { touchBase = (float)touchRaw; return; }
  bool hi = touchRaw > touchBase * 1.07f + 30;
  bool lo = touchRaw < touchBase * 1.04f + 30;
  if (!touched) {
    if (hi) tCnt++; else { tCnt = 0; touchBase += ((float)touchRaw - touchBase) / 50.0f; }
    if (tCnt >= 3) {
      touched = true; tCnt = 0; petReleaseMs = 0;
      Serial.println("EVT TOUCH 1");
      prevMood = mood; mood = LOVE; lastCmdMs = now;
    }
  } else {
    if (lo) tCnt++; else tCnt = 0;
    if (tCnt >= 5) {
      touched = false; tCnt = 0; petReleaseMs = now;
      Serial.println("EVT TOUCH 0");
    }
  }
}

static int findMood(const String &name) {
  for (int i = 0; i < MOOD_COUNT; i++) {
    if (name.equalsIgnoreCase(MOOD_NAMES[i])) return i;
  }
  return -1;
}

static void processLine(String l) {
  l.trim();
  if (!l.length()) return;
  lastCmdMs = millis();
  String cmd = l, arg = "";
  int sp = l.indexOf(' ');
  if (sp >= 0) { cmd = l.substring(0, sp); arg = l.substring(sp + 1); arg.trim(); }
  cmd.toUpperCase();

  if (cmd == "PING") {
    Serial.printf("PONG %s\n", FW);
  } else if (cmd == "MOOD") {
    int m = findMood(arg);
    if (m < 0) { Serial.println("ERR mood"); return; }
    mood = (Mood)m;
    Serial.printf("OK mood %s\n", MOOD_NAMES[m]);
  } else if (cmd == "TSTREAM") {  // TSTREAM 1: 3 sn boyunca 50 Hz "T <ham>" akisi (yenilenmezse durur)
    if (arg.toInt()) { tstream = true; tstreamUntil = millis() + 3000; } else tstream = false;
  } else if (cmd == "TOUCHRAW") {
    Serial.printf("touch raw=%u base=%.0f touched=%d\n", (unsigned)touchRaw, touchBase, touched ? 1 : 0);
  } else if (cmd == "TIRED") {
    int n = arg.toInt();
    if (n < 0 || n > 3) { Serial.println("ERR tired"); return; }
    tired = n;
    Serial.printf("OK tired %d\n", n);
  } else if (cmd == "SAY") {
    strncpy(caption, arg.c_str(), 21);
    caption[21] = 0;
    Serial.println("OK say");
  } else if (cmd == "STATUS") {
    Serial.printf("mood=%s tired=%d fw=%s\n", MOOD_NAMES[mood], tired, FW);
  } else {
    Serial.println("ERR unknown");
  }
}

static uint8_t fbuf[1024];
static uint16_t fpos = 0;
static uint8_t fstate = 0;  // 0 metin, 1 A5 goruldu, 2 kare topluyor
static bool fready = false;
static unsigned long lastFrameMs = 0, lastRxMs = 0;

static void handleSerial() {
  unsigned long now = millis();
  if (fstate == 2 && now - lastRxMs > 250) fstate = 0;  // yarim kalan kareyi at
  while (Serial.available()) {
    int c = Serial.read();
    lastRxMs = now;
    if (fstate == 2) {
      fbuf[fpos++] = (uint8_t)c;
      if (fpos == sizeof(fbuf)) { fready = true; fstate = 0; }
      continue;
    }
    if (fstate == 1) {
      fstate = 0;
      if (c == 0x5A) { fstate = 2; fpos = 0; continue; }
    }
    if (c == 0xA5 && line.length() == 0) { fstate = 1; continue; }
    if (c == '\n' || c == '\r') {
      processLine(line);
      line = "";
    } else if (line.length() < 80) {
      line += (char)c;
    }
  }
}

void setup() {
  Serial.setRxBufferSize(4096);
  Serial.begin(115200);
  unsigned long t0 = millis();
  while (!Serial && millis() - t0 < 2000) delay(10);

  Wire.begin(PIN_SDA, PIN_SCL);
  Wire.setClock(800000);
  if (!oled.begin(SSD1306_SWITCHCAPVCC, OLED_ADDR)) {
    Serial.println("ERR oled");
    while (true) delay(1000);
  }
  randomSeed(analogRead(1));
  lastCmdMs = millis();
  Serial.printf("READY %s\n", FW);
}

void loop() {
  handleSerial();
  unsigned long now = millis();
  pollTouch(now);
  if (!touched && petReleaseMs && now - petReleaseMs > 2000) {
    if (mood == LOVE) mood = prevMood;
    petReleaseMs = 0;
  }
  phase += 0.25f;

  if (now > nextBlinkMs && now > blinkEndMs && mood != SLEEPY && mood != SURPRISED && mood != MUSIC && mood != SLEEP) {
    blinkEndMs = now + 140 + tired * 100;
    nextBlinkMs = now + 1800 + tired * 1200 + random(3500);
  }

  if (now > nextLookMs) {
    nextLookMs = now + 900 + random(1800);
    if (mood == IDLE || mood == TALKING) {
      lookX = (int)random(-2, 3);
      lookY = (int)random(-1, 2);
    }
  }
  if (tired >= 2 && mood == IDLE && now > nextYawn) {
    if (nextYawn != 0) yawnUntil = now + 1800;
    nextYawn = now + (tired == 2 ? 30000UL : 15000UL) + random(10000);
  }
  if (mood == WORKING) {
    lookX = (int)(sin(phase * 0.45f) * 6);
    lookY = 2;
  } else if (mood == THINKING) {
    lookY = -6;
    lookX = (int)(sin(phase * 0.3f) * 4);
  } else if (mood != IDLE && mood != TALKING) {
    lookX = 0; lookY = 0;
  }

  if (mood != SLEEPY && now - lastCmdMs > IDLE_SLEEP_MS) mood = SLEEPY;

  if (fready) {
    memcpy(oled.getBuffer(), fbuf, sizeof(fbuf));
    oled.display();
    Serial.write((uint8_t)0x06);
    lastFrameMs = millis();
    fready = false;
  }
  if (lastFrameMs && millis() - lastFrameMs < 2500) {  // PC kare akisi var: kendi cizimimizi atla
    delay(1);
    return;
  }
  drawFrame();
  delay(30);
}
