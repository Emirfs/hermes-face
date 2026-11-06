#!/usr/bin/env python3
"""Dokunma çalgısı: tek telin ham değerinden (UDP 47812) 'duygu/heyecan' çıkarıp canlı ses üretir.
Kimlik tanımaz; her dokunuş kendi tarzına göre farklı çalar.

  python touch_synth.py            # çal (Ctrl+C ile çık)
  python touch_synth.py --sim      # tel olmadan sahte dokunuşlarla ses + özellik testi
  python touch_synth.py --wav out.wav   # sahte dokunuşlardan WAV üret (dinlemeden doğrulama)

Özellikler (her 20 ms örnekten):
  güç      = tabandan sapma (ne kadar sıkı/geniş temas)        -> ses şiddeti + parlaklık
  hız      = temasın yükselme hızı (vuruş mu, süzülme mi)       -> vuruş sertliği (attack)
  heyecan  = son 1 sn'deki titreme/oynama                       -> vibrato derinliği + tremolo + hız
  süre     = temas süresi                                       -> nota yükselir (sakin), glissando
Nota: pentatonik; sakin temas alçak ve yumuşak, heyecanlı temas yüksek ve parlak.
"""
import collections
import math
import socket
import sys
import threading
import time

import numpy as np

SR = 44100
PENTA = [0, 2, 4, 7, 9]            # majör pentatonik
BASE_HZ = 196.0                    # G3


def note_hz(step):
    octave, idx = divmod(int(step), len(PENTA))
    return BASE_HZ * 2 ** ((PENTA[idx] + 12 * octave) / 12)


class Features:
    """Ham akıştan (50 Hz) özellik çıkarır."""

    def __init__(self):
        self.base = None
        self.win = collections.deque(maxlen=50)   # son 1 sn
        self.vals = collections.deque(maxlen=6)
        self.touched = False
        self.t_down = 0.0
        self.power = 0.0
        self.attack = 0.0
        self.excite = 0.0
        self.peak = 0.0
        self.event = None                          # "down" | "up"

    def feed(self, raw, now):
        self.event = None
        if self.base is None:
            self.base = float(raw)
            return
        dev = max(0.0, (raw - self.base) / max(self.base, 1.0))     # göreli sapma
        self.win.append(dev)
        if not self.touched:
            if dev < 0.02:
                self.base += (raw - self.base) / 60.0                 # taban takibi
            if dev > 0.06:
                self.touched = True
                self.t_down = now
                w = list(self.win)[-6:]
                self.attack = min(1.0, max(0.0, (w[-1] - w[0]) / 0.25))
                self.peak = dev
                self.event = "down"
        else:
            self.peak = max(self.peak, dev)
            if dev < 0.035:
                self.touched = False
                self.event = "up"
        self.power = min(1.0, dev / 0.35)
        w = np.array(self.win)
        if len(w) > 10 and self.touched:
            jitter = float(np.std(np.diff(w))) * 28           # hızlı oynama
            drift = float(np.std(w[-25:])) * 5 if len(w) >= 25 else 0
            self.excite = min(1.0, jitter + drift)
        else:
            self.excite *= 0.94


class Voice:
    """Tek sesli, sürekli sentezleyici (callback içinde üretir)."""

    def __init__(self):
        self.lock = threading.Lock()
        self.target_hz = 220.0
        self.hz = 220.0
        self.amp = 0.0
        self.amp_t = 0.0
        self.bright = 0.3
        self.vib_depth = 0.0
        self.vib_rate = 5.0
        self.trem = 0.0
        self.attack_rate = 0.02
        self.phase = 0.0
        self.vphase = 0.0
        self.noise = 0.0
        self.lp = 0.0

    def set(self, **kw):
        with self.lock:
            for k, v in kw.items():
                setattr(self, k, v)

    def render(self, n):
        with self.lock:
            hz0, hz1 = self.hz, self.target_hz
            a0, a1 = self.amp, self.amp_t
            bright, vd, vr, tr = self.bright, self.vib_depth, self.vib_rate, self.trem
            ar = self.attack_rate
            ph, vph, noise = self.phase, self.vphase, self.noise
        out = np.empty(n, dtype=np.float32)
        glide = 1 - math.exp(-n / (SR * 0.06))
        hz = hz0 + (hz1 - hz0) * glide
        amp = a0
        # genlik: hızlı atak, yavaş sönüm
        step = (a1 - a0)
        rate = ar if step > 0 else 0.004
        amp = a0 + max(-rate * n / 64, min(rate * n / 64, step))
        t = np.arange(n) / SR
        f = np.linspace(hz0, hz, n)
        vibrato = 1 + vd * 0.035 * np.sin(2 * math.pi * vr * t + vph)
        inc = 2 * math.pi * f * vibrato / SR
        phases = ph + np.cumsum(inc)
        # tını: parlaklıkla artan harmonikler (tek kaynaktan, nazik)
        b = bright
        wave = (np.sin(phases) + b * 0.55 * np.sin(2 * phases) + b * b * 0.4 * np.sin(3 * phases)
                + b * b * b * 0.25 * np.sin(4 * phases) + b * 0.12 * np.sin(0.5 * phases))
        wave /= (1 + 0.55 * b + 0.4 * b * b + 0.25 * b ** 3)
        env = np.linspace(a0, amp, n)
        trem = 1 - tr * 0.35 * (0.5 + 0.5 * np.sin(2 * math.pi * (6 + 4 * tr) * t + vph * 2))
        sig = wave * env * trem
        if noise > 0.001:  # heyecanda hafif nefes/hışırtı
            sig += np.random.randn(n) * noise * 0.04 * env
        out[:] = np.tanh(sig * 1.4) * 0.6
        with self.lock:
            self.hz = hz
            self.amp = amp
            self.phase = float((phases[-1]) % (2 * math.pi))
            self.vphase = float((vph + 2 * math.pi * vr * n / SR) % (2 * math.pi))
        return out


class Instrument:
    def __init__(self):
        self.f = Features()
        self.v = Voice()
        self.step = 4.0
        self.note_idx = 4
        self.log = []

    def update(self, raw, now):
        f, v = self.f, self.v
        f.feed(raw, now)
        if f.event == "down":
            # sert/heyecanlı vuruş yüksek nota; yumuşak temas alçak
            self.note_idx = int(round(1 + f.attack * 5 + f.power * 3))
            v.set(target_hz=note_hz(self.note_idx), attack_rate=0.006 + 0.14 * f.attack)
            self.log.append(("down", round(f.attack, 2), round(f.power, 2), self.note_idx))
        if f.touched:
            dur = now - f.t_down
            # uzun, sakin temas yavaşça yükselir (glissando); heyecan notayı oynatır
            idx = self.note_idx + min(4.0, dur * 0.8) * (1 - f.excite)
            v.set(target_hz=note_hz(idx) * (1 + (f.excite - 0.2) * 0.01),
                  amp_t=0.12 + 0.75 * f.power,
                  bright=min(1.0, 0.15 + 0.5 * f.power + 0.5 * f.excite),
                  vib_depth=min(1.0, f.excite * 1.6), vib_rate=4.5 + 4.5 * f.excite,
                  trem=f.excite, noise=f.excite)
        else:
            v.set(amp_t=0.0, vib_depth=0.0, trem=0.0)


def live(port=47812):
    sd = __import__("sounddevice")
    inst = Instrument()
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", port))
    sock.settimeout(0.5)

    def cb(out, frames, t, status):
        out[:, 0] = inst.v.render(frames)

    def daemon_on():
        try:
            with socket.create_connection(("127.0.0.1", 47811), timeout=0.5) as c:
                c.sendall(b'{"cmd":"tstream","on":true}\n')
                c.settimeout(0.5)
                c.recv(64)
        except OSError:
            print("yüz servisi çalışmıyor")

    with sd.OutputStream(samplerate=SR, channels=1, blocksize=512, dtype="float32", callback=cb, latency="low"):
        print("Çalgı hazır: tele dokun. Ctrl+C ile çık.")
        last = 0
        while True:
            if time.time() - last > 2:
                daemon_on()
                last = time.time()
            try:
                data, _ = sock.recvfrom(64)
                inst.update(int(data), time.time())
            except socket.timeout:
                pass
            except ValueError:
                pass


def simulate(inst, script, dt=0.02):
    """script: [(süre sn, ham_fonksiyon(t)) ...] -> sahte ham akış, özellik/nota günlüğü ve ses üretir."""
    chunks, t, base = [], 0.0, 22000.0
    n_per = int(SR * dt)
    for dur, fn in script:
        for i in range(int(dur / dt)):
            raw = base * (1 + fn(i * dt))
            inst.update(raw, t)
            chunks.append(inst.v.render(n_per))
            t += dt
    return np.concatenate(chunks)


def scenarios():
    rng = np.random.default_rng(1)
    calm = lambda t: 0.12 * min(1, t / 0.5) + 0.004 * rng.standard_normal()                 # yavaş, sakin
    tap = lambda t: (0.32 if t < 0.12 else 0.0) + 0.003 * rng.standard_normal()              # sert vuruş
    nerv = lambda t: 0.22 + 0.08 * math.sin(t * 38) + 0.05 * rng.standard_normal()           # titrek heyecan
    idle = lambda t: 0.003 * rng.standard_normal()
    return [(1.0, idle), (2.0, calm), (0.8, idle), (0.6, tap), (0.8, idle), (2.5, nerv), (1.0, idle)]


def main():
    if "--sim" in sys.argv or "--wav" in sys.argv:
        inst = Instrument()
        audio = simulate(inst, scenarios())
        print("olaylar (down, vuruş sertliği, güç, nota):", inst.log)
        print("tepe genlik:", round(float(np.abs(audio).max()), 3), "süre sn:", round(len(audio) / SR, 1))
        if "--wav" in sys.argv:
            import wave
            path = sys.argv[sys.argv.index("--wav") + 1]
            with wave.open(path, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(SR)
                w.writeframes((audio * 32767).astype("<i2").tobytes())
            print("yazıldı:", path)
        else:
            __import__("sounddevice").play(audio, SR, blocking=True)
        return 0
    try:
        live()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
