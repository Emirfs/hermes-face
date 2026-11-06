#!/usr/bin/env python3
"""Hermes yüz companion servisi.

ESP32-S3 (SSD1306 yüz firmware'i) portunu tek başına tutar; 127.0.0.1:47811 üzerinden
satır-JSON komut alır. Hermes hook'ları (face_hook.py) ve face.py bu servise bağlanır.

Protokol (her satır bir JSON, cevap bir JSON satırı):
  {"cmd":"event","event":"thinking","tool":"terminal","text":"kullanıcı mesajı"}
  {"cmd":"event","event":"speaking"}
  {"cmd":"event","event":"done","text":"asistan cevabı"}
  {"cmd":"event","event":"error"}
  {"cmd":"mood","name":"happy"} | {"cmd":"say","text":"..."} | {"cmd":"status"} | {"cmd":"stop"}
"""
import datetime
import glob
import json
import os
import re
import socket
import socketserver
import subprocess
import sys
import threading
import time
from pathlib import Path

import serial
import serial.tools.list_ports

sys.path.insert(0, str(Path(__file__).resolve().parent))
from face_render import FaceEngine  # noqa: E402

HOST, PORT = "127.0.0.1", 47811
BAUD = 115200
MOODS = {"idle", "happy", "thinking", "talking", "sad", "surprised", "sleepy", "love", "angry", "working", "music", "sleep", "pet"}
HERE = Path(__file__).resolve().parent.parent
LOG = HERE / "face_daemon.log"
THINK_TIMEOUT = 180   # düşünme bu kadar sn olay gelmezse idle'a dön
SETTLE_SECONDS = 7    # cevap sonrası duygu bu kadar sn kalır
WORK_QUIET = 40       # son araç olayından bu kadar sn içinde "konuşma" olayı yok sayılır
CONFIG = HERE / "face_config.json"
# Bağlam doluluğu -> yorgunluk eşikleri (oran): 1. hafif, 2. yorgun, 3. bitkin
FATIGUE_STEPS = (0.30, 0.55, 0.80)


_CFG_CACHE = [0.0, None]


def load_config():
    now = time.time()
    if _CFG_CACHE[1] is not None and now - _CFG_CACHE[0] < 1.0:
        return _CFG_CACHE[1]
    cfg = _load_config()
    _CFG_CACHE[0], _CFG_CACHE[1] = now, cfg
    return cfg


def _load_config():
    cfg = {"context_tokens": 200000,
           "gaze": True,                      # gözler fare imlecini takip eder
           "away_after": 480,                 # PC başında değilsin: uyuklar (sn)
           "sleep_after": 2700,               # uzun yokluk: uyur (sn)
           "late_nudge": True,                # gece 00-05 arası hâlâ çalışıyorsan hatırlat
           "night": "23:00-07:00",            # her gün uyku
           "breaks": ["12:30-13:30"],         # hafta içi mola uykusu
           "spotify": True,
           "touch_actions": DEFAULT_TOUCH_ACTIONS}
    try:
        cfg.update(json.loads(CONFIG.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    return cfg


def used_tokens(usage):
    """usage sözlüğünden bağlama giren toplam token (anahtar adları sağlayıcıya göre değişir)."""
    if not isinstance(usage, dict):
        return 0
    g = lambda k: int(usage.get(k) or 0) if isinstance(usage.get(k), (int, float)) else 0
    base = g("prompt_tokens") or g("input_tokens")
    extra = g("cache_read_input_tokens") + g("cache_creation_input_tokens")
    if g("prompt_tokens") and extra and g("prompt_tokens") >= extra:
        extra = 0  # prompt_tokens zaten önbelleği içeriyor
    return base + extra


SPOTIFY_FILE = HERE / "spotify_status.json"
SPOTIFY_CMD = HERE / "spotify_cmd.json"
STATE_FILE = HERE / "face_state.json"
TOUCH_HOLD = 0.35      # bu süreden uzun dokunuş = okşama
TOUCH_MULTI = 0.5      # ardışık dokunuşlar arası pencere (çift/üçlü)
DEFAULT_TOUCH_ACTIONS = {"2": "next", "3": "toggle", "4": "tickle"}


def load_state():
    try:
        d = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        return float(d.get("bond", 50.0)), float(d.get("last_touch", 0.0))
    except (OSError, ValueError):
        return 50.0, 0.0


def save_state(bond, last_touch):
    try:
        STATE_FILE.write_text(json.dumps({"bond": round(bond, 2), "last_touch": last_touch}), encoding="utf-8")
    except OSError:
        pass


def spotify_command(cmd):
    try:
        SPOTIFY_CMD.write_text(json.dumps({"id": int(time.time() * 1000), "cmd": cmd, "ts": time.time()}), encoding="utf-8")
    except OSError:
        pass


def in_window(spec, now):
    try:
        a, b = spec.split("-")
        t0 = datetime.time.fromisoformat(a.strip())
        t1 = datetime.time.fromisoformat(b.strip())
    except ValueError:
        return False
    t = now.time()
    return (t0 <= t < t1) if t0 <= t1 else (t >= t0 or t < t1)


def sleep_time(now=None):
    now = now or datetime.datetime.now()
    cfg = load_config()
    if cfg.get("night") and in_window(cfg["night"], now):
        return True
    if now.weekday() < 5:
        return any(in_window(w, now) for w in cfg.get("breaks", []))
    return False


def spotify_now():
    """(çalıyor mu, başlık) - gözcü dosyası 40 sn'den eskiyse çalmıyor sayılır."""
    if not load_config().get("spotify", True):
        return False, ""
    try:
        d = json.loads(SPOTIFY_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False, ""
    if time.time() - d.get("ts", 0) > 40 or not d.get("playing"):
        return False, ""
    return True, d.get("title", "")


def log(msg):
    try:
        with LOG.open("a", encoding="utf-8") as f:
            f.write(time.strftime("%H:%M:%S ") + msg + "\n")
        if LOG.stat().st_size > 200_000:
            LOG.write_text("", encoding="utf-8")
    except OSError:
        pass


def ascii_caption(text, n=21):
    tr = str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")
    s = text.translate(tr).encode("ascii", "replace").decode().replace("?", " ")
    return re.sub(r"\s+", " ", s).strip()[:n]


# ---------- duygu çıkarımı ----------
SAD = ("hata", "başarısız", "basarisiz", "olmadı", "olmadi", "maalesef", "error", "failed",
       "fail", "❌", "sorun var", "çalışmıyor", "calismiyor", "bulunamadı", "bulunamadi",
       "timeout", "exception", "traceback")
HAPPY = ("tamam", "hazır", "hazir", "başarı", "basari", "çalışıyor", "calisiyor", "✅", "doğrulandı",
         "dogrulandi", "done", "success", "yüklendi", "yuklendi", "bitti", "oldu", "harika", "👍", "🎉")
SURPRISE = ("şaşırtıcı", "ilginç", "ilginc", "vay", "wow", "beklenmedik", "?!", "😮", "garip")
LOVE = ("teşekkür", "tesekkur", "sağ ol", "sag ol", "seviyorum", "aferin", "❤", "🥰", "canım", "canim")
ANGRY = ("tehlike", "yasak", "güvenlik uyarısı", "guvenlik uyarisi", "🚫")


def sentiment(text):
    t = (text or "").lower()
    if any(w in t for w in LOVE):
        return "love"
    if any(w in t for w in ANGRY):
        return "angry"
    if any(w in t for w in SAD):
        return "sad"
    if any(w in t for w in SURPRISE):
        return "surprised"
    if any(w in t for w in HAPPY) or t.rstrip().endswith("!"):
        return "happy"
    return "happy" if len(t) < 400 else "idle"


# ---------- ESP bağlantısı ----------
class Face:
    def __init__(self):
        self.lock = threading.Lock()
        self.ser = None
        self.port = None
        self.mood = "idle"
        self.caption = ""
        self.last_error = ""
        self.tired = 0
        self.used = 0
        self.fps = 0.0
        self.rxbuf = b""
        self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.tstream_until = 0.0
        self.last_touch = ""
        self.override = None  # (kare baytları, zaman): dış kaynak (Doom vb.) kareleri

    def send_frame(self, data):
        """Kareyi yaz (0xA5 0x5A + 1024 bayt). Bağlantı yoksa False."""
        with self.lock:
            if not self.ser:
                return False
            try:
                self.ser.write(b"\xa5\x5a" + data)
                return True
            except (serial.SerialException, OSError) as e:
                log(f"kare yazma hatası: {e}")
                try:
                    self.ser.close()
                except Exception:
                    pass
                self.ser = None
                return False

    def read_acks(self):
        """ESP'den gelen ACK (0x06) sayısı; 'EVT TOUCH n' olaylarını işler, diğer satırları yutar."""
        with self.lock:
            if not self.ser:
                return 0
            try:
                n = self.ser.in_waiting
                data = self.ser.read(n) if n else b""
            except (serial.SerialException, OSError):
                self.ser = None
                return 0
        acks = data.count(b"\x06")
        if data:
            self.rxbuf = (self.rxbuf + data.replace(b"\x06", b""))[-512:]
            *lines, self.rxbuf = self.rxbuf.split(b"\n")
            for ln in lines:
                ln = ln.strip()
                if ln.startswith(b"EVT TOUCH"):
                    try:
                        brain.touch(ln.endswith(b"1"))
                    except Exception as e:
                        log(f"touch hatası: {e!r}")
                elif ln.startswith(b"T ") and self.udp:
                    try:
                        self.udp.sendto(ln[2:], ("127.0.0.1", 47812))
                    except OSError:
                        pass
                elif ln.startswith(b"touch raw"):
                    self.last_touch = ln.decode("ascii", "replace")
        return acks

    def set_tired(self, n):
        n = max(0, min(3, int(n)))
        if n == self.tired:
            return
        self.tired = n
        with self.lock:
            self._write(f"TIRED {n}")

    def _candidates(self):
        out = []
        for p in serial.tools.list_ports.comports():
            blob = f"{p.description} {p.hwid}".lower()
            if "bluetooth" in blob or "bthenum" in blob:
                continue
            if p.vid == 0x303A or "cp210" in blob or "usb" in blob:
                out.append(p.device)
        # 303A (ESP32-S3 USB) önce
        out.sort(key=lambda d: 0 if any(p.device == d and p.vid == 0x303A
                                        for p in serial.tools.list_ports.comports()) else 1)
        return out

    def _open(self, port):
        s = serial.Serial()
        s.port, s.baudrate, s.timeout = port, BAUD, 0.5
        s.dtr, s.rts = False, False
        s.open()
        time.sleep(1.2)  # açılışta reset olabilir
        s.reset_input_buffer()
        s.write(b"PING\n")
        end, buf = time.time() + 2.5, b""
        while time.time() < end and b"PONG" not in buf:
            buf += s.read(64)
        if b"PONG" not in buf:
            s.close()
            raise serial.SerialException("PONG yok")
        return s

    def connect(self):
        with self.lock:
            if self.ser:
                return True
            for port in self._candidates():
                try:
                    self.ser = self._open(port)
                    self.port = port
                    log(f"bağlandı {port}")
                    self._write(f"MOOD {self.mood}")
                    self._write(f"TIRED {self.tired}")
                    if self.caption:
                        self._write(f"SAY {self.caption}")
                    return True
                except (serial.SerialException, OSError) as e:
                    self.last_error = f"{port}: {e}"
            return False

    def _write(self, line):
        if not self.ser:
            return False
        if line == "MOOD pet":  # firmware 'pet' bilmez: aşık yüz yedek
            line = "MOOD love"
        try:
            self.ser.write((line + "\n").encode("ascii", "replace"))
            self.ser.flush()
            return True
        except (serial.SerialException, OSError) as e:
            log(f"yazma hatası: {e}")
            try:
                self.ser.close()
            except Exception:
                pass
            self.ser = None
            return False

    def set_mood(self, name):
        if name not in MOODS:
            return False
        self.mood = name
        with self.lock:
            self._write(f"MOOD {name}")
        return True

    def say(self, text):
        self.caption = ascii_caption(text)
        with self.lock:
            self._write(f"SAY {self.caption}")

    def drain(self):
        with self.lock:
            if self.ser:
                try:
                    if self.ser.in_waiting:
                        self.ser.read(self.ser.in_waiting)
                except (serial.SerialException, OSError):
                    self.ser = None


face = Face()


# ---------- davranış zamanlayıcısı ----------
import ctypes  # noqa: E402
from ctypes import wintypes  # noqa: E402

_u32 = ctypes.windll.user32
_k32 = ctypes.windll.kernel32
_k32.GetTickCount.restype = ctypes.c_uint


class _LASTINPUT(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]


class Presence:
    """İmleç konumu ve son girdi zamanı (içerik okumaz: tuş/pencere/ekran içeriği görülmez)."""

    def __init__(self):
        self.gx = self.gy = 0.0
        self.last_move = 0.0
        self._pos = (0, 0)
        self.idle = 0.0

    def sample(self):
        pt = wintypes.POINT()
        if _u32.GetCursorPos(ctypes.byref(pt)):
            vx, vy = _u32.GetSystemMetrics(76), _u32.GetSystemMetrics(77)
            vw, vh = max(1, _u32.GetSystemMetrics(78)), max(1, _u32.GetSystemMetrics(79))
            self.gx = (pt.x - vx) / vw * 2 - 1
            self.gy = (pt.y - vy) / vh * 2 - 1
            if abs(pt.x - self._pos[0]) + abs(pt.y - self._pos[1]) > 3:
                self.last_move = time.time()
                self._pos = (pt.x, pt.y)
        li = _LASTINPUT()
        li.cbSize = ctypes.sizeof(li)
        if _u32.GetLastInputInfo(ctypes.byref(li)):
            self.idle = ((_k32.GetTickCount() - li.dwTime) & 0xFFFFFFFF) / 1000.0

    @property
    def gaze_active(self):
        return time.time() - self.last_move < 6.0


presence = Presence()


class Gestures:
    """Tek tel üzerinden dokunuş çözümü: kısa dokunuş (boop), 2/3/4 ardışık dokunuş (eylem), uzun temas (okşama)."""

    def __init__(self, brain):
        self.brain = brain
        self.lock = threading.Lock()
        self.down_at = None
        self.pet_since = None
        self.taps = 0
        self.hold_timer = None
        self.tap_timer = None

    @staticmethod
    def _cancel(t):
        if t:
            t.cancel()

    def event(self, down):
        now = time.time()
        with self.lock:
            if down:
                if self.down_at is not None:
                    return
                self.down_at = now
                self._cancel(self.tap_timer)
                self.hold_timer = threading.Timer(TOUCH_HOLD, self._hold)
                self.hold_timer.daemon = True
                self.hold_timer.start()
                return
            if self.down_at is None:
                return
            self.down_at = None
            self._cancel(self.hold_timer)
            if self.pet_since:
                secs, self.pet_since = now - self.pet_since, None
                self.taps = 0
                self.brain.pet_end(secs)
                return
            self.taps += 1
            self.brain.boop()
            self.tap_timer = threading.Timer(TOUCH_MULTI, self._resolve)
            self.tap_timer.daemon = True
            self.tap_timer.start()

    def _hold(self):
        with self.lock:
            if self.down_at is None:
                return
            self.pet_since = time.time()
            self.taps = 0
        self.brain.pet_start()

    def _resolve(self):
        with self.lock:
            n, self.taps = self.taps, 0
        if n >= 2:
            self.brain.tap_action(n)


class Brain:
    def __init__(self):
        self.lock = threading.Lock()
        self.deadline = None      # (zaman, aksiyon)
        self.state = "idle"
        self.since = time.time()
        self.generation = 0
        self.last_tool = 0.0
        self.hold_until = 0.0
        self.petting = False
        self.awake_until = 0.0
        self.bond, self.last_touch = load_state()
        self.show_bond_for = 0.0
        self.gain_log = []
        self.last_save = time.time()
        self.gest = Gestures(self)
        self.away_level = 0           # 0 başında, 1 uyuklıyor, 2 uyuyor
        self.away_since = 0.0
        self.active_since = None
        self.last_nudge = 0.0
        self.sent_at = 0.0

    def _later(self, seconds, fn):
        self.generation += 1
        gen = self.generation

        def run():
            time.sleep(seconds)
            with self.lock:
                if gen == self.generation:
                    fn()
        threading.Thread(target=run, daemon=True).start()

    def _set(self, state, caption=None):
        self.state = state
        self.since = time.time()
        self.sent_at = time.time()
        face.set_mood(state)
        if caption is not None:
            face.say(caption)

    def handle(self, ev):
        kind = ev.get("event")
        with self.lock:
            if self.petting and kind != "usage":
                return True  # okşanırken diğer olaylar yüzü bozmaz
            if kind == "usage":
                used = used_tokens(ev.get("usage"))
                if not used:
                    log(f"usage okunamadı: {str(ev.get('usage'))[:200]}")
                    return False
                face.used = used
                ratio = used / max(1, load_config()["context_tokens"])
                level = sum(ratio >= t for t in FATIGUE_STEPS)
                if level != face.tired:
                    log(f"yorgunluk {face.tired}->{level} (kullanılan {used}, oran {ratio:.2f})")
                face.set_tired(level)
                return True
            if kind == "working":
                self.last_tool = time.time()
                self._work(ev.get("tool"))
            elif kind == "thinking":
                tool = ev.get("tool")
                text = (ev.get("text") or "").lower()
                if not tool and any(w in text for w in LOVE):
                    self._set("love", "")
                    self._later(2.0, lambda: self._think(None))
                else:
                    self._think(tool)
            elif kind == "speaking":
                if time.time() - self.last_tool < WORK_QUIET:
                    return True  # işlem sürerken konuşma değil, çalışma görünümü
                self._set("talking", "")
                self._later(THINK_TIMEOUT, lambda: self._ambient())
            elif kind == "done":
                text = ev.get("text") or ""
                final = sentiment(text)
                talk_for = min(8.0, 1.0 + len(text) / 60.0)
                self._set("talking", "")
                self._later(talk_for, lambda: self._settle(final))
            elif kind == "error":
                self._set("sad", "ups hata")
                self._later(SETTLE_SECONDS, lambda: self._ambient())
            elif kind == "start":
                self._set("happy", "")
                self._later(3.0, lambda: self._ambient())
            else:
                return False
        return True

    def ambient_target(self):
        if sleep_time() and time.time() >= self.awake_until:
            return "sleep", ""
        playing, title = spotify_now()
        if playing:
            return "music", ascii_caption("> " + title) if title else ""
        if self.away_level >= 2:
            return "sleep", ""
        if self.away_level == 1:
            return "sleepy", ""
        return "idle", ""

    def presence_update(self, idle):
        """1 Hz: yokluk seviyesi, geri dönünce karşılama, gece geç saat hatırlatması."""
        cfg = load_config()
        now = time.time()
        level = 2 if idle >= cfg["sleep_after"] else (1 if idle >= cfg["away_after"] else 0)
        with self.lock:
            if level > self.away_level:
                if self.away_level == 0:
                    self.away_since = now - idle
                self.away_level = level
            elif level == 0 and self.away_level > 0 and idle < 4:
                away_for = now - self.away_since
                self.away_level = 0
                self._welcome(away_for)
            if idle < 60:
                if self.active_since is None:
                    self.active_since = now
            else:
                self.active_since = None
            hour = datetime.datetime.now().hour
            if (cfg.get("late_nudge") and 0 <= hour < 5 and self.active_since and now - self.active_since > 600
                    and now - self.last_nudge > 3600 and self.state in ("idle", "sleep", "music", "sleepy")
                    and not self.petting):
                self.last_nudge = now
                self.generation += 1
                self._set("sleepy", "gec oldu")
                self._later(6.0, self._ambient)

    def _welcome(self, away_for):
        if self.petting or self.state in ("working", "thinking", "talking", "pet", "love"):
            return
        self.generation += 1
        hour = datetime.datetime.now().hour
        if away_for > 5400:
            self.add_bond(1.0)
            if 5 <= hour < 11:
                self._set("love", "gunaydin!")
            else:
                self._set("love", "ozledim!")
            self._later(3.2, self._ambient)
        else:
            self._set("happy", "hos geldin")
            self._later(2.6, self._ambient)

    def _ambient(self):
        mood, cap = self.ambient_target()
        self._set(mood, cap)

    def tick(self):
        """Etkinlik yokken ortam hâlini (uyku/müzik/idle) günceller."""
        now = time.time()
        if self.last_touch and now - self.last_touch > 2 * 3600:   # 2 saat sonra saatte -1
            self.bond = max(0.0, self.bond - 4.0 / 3600)
        if now - self.last_save > 600:
            self.save()
        with self.lock:
            if self.state not in ("idle", "music", "sleep", "sleepy") or time.time() < self.hold_until:
                return
            mood, cap = self.ambient_target()
            stale = mood in ("music", "sleep") and time.time() - self.sent_at > 240
            if mood != self.state or (mood == "music" and cap != face.caption) or stale:
                self._set(mood, cap)

    def touch(self, down):
        self.gest.event(bool(down))

    # --- sevgi ölçeri ---
    def add_bond(self, amount):
        """Saatte en çok +15: spam okşamayla şişirilemez."""
        now = time.time()
        self.gain_log = [(t, a) for t, a in self.gain_log if now - t < 3600]
        room = max(0.0, 15.0 - sum(a for _, a in self.gain_log))
        gain = min(amount, room)
        if gain > 0:
            self.gain_log.append((now, gain))
            self.bond = min(100.0, self.bond + gain)

    def _touched(self):
        now = time.time()
        gap = now - self.last_touch if self.last_touch else 0
        self.last_touch = now
        if sleep_time() and now >= self.awake_until:
            self.awake_until = now + 600  # geceyse 10 dk uyanık kal
        return gap

    def pet_start(self):
        with self.lock:
            self.generation += 1
            gap = self._touched()
            self.petting = True
            self.show_bond_for = 0
            if gap > 4 * 3600 or (self.bond < 25 and gap > 3600):
                self.bond = min(100.0, self.bond + 4)       # özledim / hatırladın
                self._set("surprised", "")
                self._later(0.7, lambda: (self._set("love", ""), self._later(1.8, lambda: self._set("pet", "") if self.petting else self._ambient())))
            else:
                self._set("pet", "")

    def pet_end(self, secs):
        with self.lock:
            self.generation += 1
            self.petting = False
            self.add_bond(1.0 + min(secs, 6.0) * 1.2)
            self.show_bond_for = 2.6
            self.save()
            self._later(2.6, self._ambient)

    def boop(self):
        with self.lock:
            if self.petting:
                return
            self.generation += 1
            self._touched()
            self.add_bond(0.4)
            self.show_bond_for = 2.2
            self._set("happy", "")
            self._later(1.4, self._ambient)

    def tap_action(self, n):
        action = load_config().get("touch_actions", DEFAULT_TOUCH_ACTIONS).get(str(min(n, 4)), "")
        if not action or action == "off":
            return
        with self.lock:
            if self.petting:
                return
            self.generation += 1
            if action == "next":
                spotify_command("next")
                self._set("happy", "next >>")
            elif action == "toggle":
                spotify_command("toggle")
                self._set("happy", "play/pause")
            elif action == "tickle":
                self.add_bond(1.0)
                self._set("love", "hihi")
            self._later(1.6, self._ambient)

    def save(self):
        save_state(self.bond, self.last_touch)
        self.last_save = time.time()

    def _work(self, tool):
        self._set("working", ascii_caption(tool) if tool else "")
        self._later(THINK_TIMEOUT, lambda: self._ambient())

    def _think(self, tool):
        self._set("thinking", ascii_caption(f"~ {tool}") if tool else "")
        self._later(THINK_TIMEOUT, lambda: self._ambient())

    def _settle(self, mood):
        self._set(mood, "")
        self._later(SETTLE_SECONDS, lambda: self._ambient())


brain = Brain()


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        line = self.rfile.readline(65536)
        try:
            msg = json.loads(line.decode("utf-8", "replace"))
        except ValueError:
            self._reply({"ok": False, "error": "json"})
            return
        cmd = msg.get("cmd")
        try:
            if cmd == "event":
                self._reply({"ok": brain.handle(msg), "connected": bool(face.ser)})
            elif cmd == "mood":
                with brain.lock:
                    brain.generation += 1  # bekleyen otomatik geçişleri iptal et
                    brain.hold_until = time.time() + 20
                    ok = face.set_mood(msg.get("name", ""))
                self._reply({"ok": ok})
            elif cmd == "frame":
                raw = bytes.fromhex(msg.get("hex", ""))
                if len(raw) == 1024:
                    face.override = (raw, time.time())
                    self._reply({"ok": True})
                else:
                    self._reply({"ok": False, "error": "len"})
            elif cmd == "tstream":  # çalgı: akışı sürdür (her 2 sn yenile)
                face.tstream_until = time.time() + 5 if msg.get("on") else 0
                self._reply({"ok": True})
            elif cmd == "touch":
                if msg.get("down") is not None:
                    brain.touch(bool(msg["down"]))  # test
                else:
                    with face.lock:
                        face._write("TOUCHRAW")
                    time.sleep(0.4)
                self._reply({"ok": True, "touch": face.last_touch})
            elif cmd == "tired":
                face.set_tired(int(msg.get("level", 0)))
                self._reply({"ok": True, "tired": face.tired})
            elif cmd == "say":
                face.say(msg.get("text", ""))
                self._reply({"ok": True})
            elif cmd == "status":
                self._reply({"ok": True, "connected": bool(face.ser), "port": face.port,
                             "mood": face.mood, "tired": face.tired, "fps": round(face.fps, 1), "bond": round(brain.bond, 1), "away": brain.away_level, "idle_s": round(presence.idle),
                             "gaze": [round(presence.gx, 2), round(presence.gy, 2), presence.gaze_active], "used_tokens": face.used, "state": brain.state, "caption": face.caption,
                             "last_error": face.last_error})
            elif cmd == "stop":
                self._reply({"ok": True})
                threading.Timer(0.4, lambda: os._exit(0)).start()
            else:
                self._reply({"ok": False, "error": "cmd"})
        except Exception as e:  # servis ayakta kalsın
            log(f"handler hatası: {e!r}")
            self._reply({"ok": False, "error": str(e)})

    def _reply(self, obj):
        try:
            self.wfile.write((json.dumps(obj) + "\n").encode())
        except OSError:
            pass


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = False
    daemon_threads = True


def find_probe_python():
    home = os.environ.get("HERMES_HOME") or os.path.expandvars(r"%LOCALAPPDATA%\hermes")
    for d in glob.glob(os.path.join(home, "installs", "*", "environments", "*", "workspace",
                                    "plugin-sources", "spotify-*")):
        env = os.path.dirname(os.path.dirname(os.path.dirname(d)))
        py = os.path.join(env, "venv", "Scripts", "python.exe")
        if os.path.exists(py):
            return py
    return None


def ambient_loop():
    probe = None
    py = find_probe_python()
    while True:
        try:
            if py and load_config().get("spotify", True) and (probe is None or probe.poll() is not None):
                probe = subprocess.Popen([py, str(HERE / "host" / "spotify_probe.py")],
                                         creationflags=0x08000000, stdin=subprocess.DEVNULL,
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                log("spotify gözcüsü başladı")
            brain.tick()
        except Exception as e:
            log(f"ambient hatası: {e!r}")
        time.sleep(4 if probe and probe.poll() is None else 30)


def render_loop():
    """30 fps animasyon: kareyi PC'de çiz, ESP'ye gönder (ACK ile hız ayarlı)."""
    eng = FaceEngine()
    last = time.time()
    inflight, sent_at, frames, fps_t = False, 0.0, 0, time.time()
    last_pres = 0
    last_ts = 0
    while True:
        t0 = time.time()
        try:
            dt, last = t0 - last, t0
            title = face.caption if face.mood == "music" else ""
            sb = brain.show_bond_for
            brain.show_bond_for = 0
            eng.set_state(face.mood, face.tired, face.caption, title, bond=brain.bond, show_bond_for=sb)
            if face.tstream_until > t0 and int(t0 * 2) != last_ts:
                last_ts = int(t0 * 2)
                with face.lock:
                    face._write("TSTREAM 1")
            presence.sample()
            eng.set_gaze(presence.gx, presence.gy, load_config().get("gaze", True) and presence.gaze_active)
            now_s = int(t0)
            if now_s != last_pres:
                last_pres = now_s
                brain.presence_update(presence.idle)
            eng.update(dt)
            if face.ser:
                if face.read_acks():
                    inflight = False
                if not inflight or t0 - sent_at > 0.15:
                    ov = face.override
                    if ov and t0 - ov[1] < 0.5:
                        data = ov[0]
                    else:
                        data = FaceEngine.pack(eng.render())
                    if face.send_frame(data):
                        inflight, sent_at = True, t0
                        frames += 1
            else:
                inflight = False
            if t0 - fps_t >= 30:
                face.fps = frames / (t0 - fps_t)
                frames, fps_t = 0, t0
        except Exception as e:
            log(f"render hatası: {e!r}")
            time.sleep(1)
        time.sleep(max(0.0, 1 / 30 - (time.time() - t0)))


def reconnect_loop():
    while True:
        if not face.ser:
            if face.connect():
                continue
            time.sleep(3)
        else:
            # ESP kopmuşsa bir sonraki yazmada fark edilir; ping ile erken yakala
            with face.lock:
                if face.ser:
                    try:
                        face.ser.write(b"\n")
                    except (serial.SerialException, OSError):
                        log("bağlantı koptu")
                        try:
                            face.ser.close()
                        except Exception:
                            pass
                        face.ser = None
            time.sleep(2)


def main():
    try:
        srv = Server((HOST, PORT), Handler)
    except OSError:
        print("servis zaten çalışıyor")
        return 0
    log("servis başladı")
    threading.Thread(target=reconnect_loop, daemon=True).start()
    threading.Thread(target=ambient_loop, daemon=True).start()
    threading.Thread(target=render_loop, daemon=True).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
