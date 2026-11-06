#!/usr/bin/env python3
"""Hermes yüzü animasyon motoru (PC tarafı). 128x64 1-bit kare üretir.

- Yaylı (spring) yumuşak geçişler, mood değişiminde "pop" (squash & stretch)
- İnce göz kırpma, bakış kayması, nefes, kaşlar, göz parlaması, yanak kızarması
- Konuşurken doğal ağız hareketi, esneme, yorgunluk, müzik/uyku süslemeleri
- 4x süper-örnekleme ile çizilir, 128x64'e indirilir, eşiklenir (düzgün kenarlar)

CLI:  python face_render.py sheet [out.png]   -> tüm mimiklerin önizleme sayfası
      python face_render.py gif <mood> [out.gif] [tired]
"""
import math
import random
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont

SS = 4
W, H = 128, 64
BOT_THRESHOLD = 118


def P(v):
    return int(round(v * SS))


class Spring:
    __slots__ = ("x", "v", "t", "k", "z")

    def __init__(self, x, k=230.0, z=0.52):
        self.x, self.v, self.t, self.k, self.z = x, 0.0, x, k, z

    def step(self, dt):
        c = 2 * self.z * math.sqrt(self.k)
        n = max(1, int(dt / 0.006))
        h = dt / n
        for _ in range(n):
            a = self.k * (self.t - self.x) - c * self.v
            self.v += a * h
            self.x += self.v * h


BASE = dict(ew=24, eh=26, ey=31, lid=0.0, slant=0.0, cheek=0.0, bow=0.0, heart=0.0,
            brow_on=0.0, brow_y=7.0, brow_s=0.0, brow_a=0.0,
            mw=9.0, mc=3.0, mo=0.0, mx=0.0, my=53.0, blush=0.0, hl=1.0)

MOOD = {
    "idle": {},
    "happy": dict(eh=23, cheek=0.5, brow_on=1, brow_y=5, brow_s=-0.6, mw=14, mc=7, mo=0, my=52, blush=1),
    "thinking": dict(ew=22, eh=26, brow_on=1, brow_y=7, brow_a=3.2, mw=5, mc=0, mx=9, my=54),
    "talking": dict(mc=3, my=48),
    "sad": dict(ew=22, eh=26, slant=-0.55, lid=0.08, brow_on=1, brow_y=6, brow_s=-1.6,
                mw=8, mc=-4.5, my=56),
    "surprised": dict(ew=27, eh=31, ey=31, brow_on=1, brow_y=7, brow_s=-0.3,
                      mw=6, mc=0, mo=13, my=47),
    "sleepy": dict(eh=26, lid=0.5, mw=5, mc=0.5, my=54),
    "love": dict(eh=24, heart=1.0, mw=12, mc=7, mo=4, blush=1),
    "angry": dict(ew=24, eh=24, slant=0.65, lid=0.12, brow_on=1, brow_y=4, brow_s=2.6,
                  mw=9, mc=-3.5, my=55),
    "working": dict(ew=24, eh=17, ey=33, lid=0.14, slant=0.18, brow_on=1, brow_y=5, brow_s=0.9,
                    mw=6, mc=0, my=54),
    "music": dict(ew=22, eh=3, ey=30, bow=-1, mw=10, mc=5.5, my=46, blush=0.7, hl=0),
    "pet": dict(ew=22, eh=3, ey=30, bow=-1, mw=12, mc=8, my=47, blush=1, hl=0),
    "sleep": dict(ew=22, eh=3, ey=33, bow=1, mw=3, mc=0, my=49, blush=0.5, hl=0),
}
TIRED_LID = (0.0, 0.12, 0.24, 0.36)


def _font():
    for loader in (lambda: ImageFont.load_default_imagefont(), lambda: ImageFont.load_default()):
        try:
            return loader()
        except Exception:
            continue
    return None


FONT = _font()


class FaceEngine:
    def __init__(self, seed=None):
        self.rng = random.Random(seed)
        self.s = {k: Spring(v) for k, v in BASE.items()}
        self.lx = Spring(0, k=110, z=0.8)
        self.ly = Spring(0, k=110, z=0.8)
        self.mood = "idle"
        self.tired = 0
        self.caption = ""
        self.title = ""
        self.t = 0.0
        self.next_blink = 1.8
        self.blink_t = None
        self.blink_dbl = False
        self.next_look = 1.0
        self.next_yawn = 22.0
        self.yawn_until = 0.0
        self.next_syl = 0.0
        self.syl = 0.0
        self.mood_t = 0.0
        self.smile_phase = self.rng.random() * 6
        self.bond = 50.0
        self.show_bond_until = 0.0
        self.gaze_on = False
        self.gx = self.gy = 0.0

    # ---------- durum ----------
    def set_state(self, mood, tired=0, caption="", title="", bond=None, show_bond_for=0.0):
        if bond is not None:
            self.bond = bond
        if show_bond_for > 0:
            self.show_bond_until = self.t + show_bond_for
        if mood not in MOOD:
            mood = "idle"
        if mood != self.mood:
            self.mood = mood
            self.mood_t = self.t
            self._pop()
        self.tired = max(0, min(3, int(tired)))
        self.caption = caption or ""
        self.title = title or ""

    def set_gaze(self, gx, gy, active):
        """İmleç bakışı: gx,gy -1..1 (ekran konumu), active: imleç yakın zamanda hareket etti."""
        self.gx, self.gy, self.gaze_on = gx, gy, bool(active)

    def _pop(self):
        """Mimik değişince hafif sıkışma/gerilme (kauçuk gibi)."""
        self.s["eh"].v -= 90
        self.s["ew"].v += 55
        self.s["mc"].v += 40
        self.s["brow_y"].v -= 25

    # ---------- zamanlayıcılar ----------
    def _targets(self):
        tgt = dict(BASE)
        tgt.update(MOOD[self.mood])
        tgt["lid"] = min(0.8, tgt["lid"] + TIRED_LID[self.tired])
        if self.tired >= 1 and self.mood in ("idle", "talking", "thinking", "working"):
            tgt["eh"] *= 1 - 0.04 * self.tired
        # esneme
        if self.t < self.yawn_until and self.mood in ("idle", "thinking"):
            tgt.update(mo=17, mw=7.5, mc=0, my=47, eh=BASE["eh"] * 0.45, lid=0.25)
        # sevgi ölçeri: çok sevilen daha çok gülümser, ihmal edilen hafif somurtur
        if self.mood in ("idle", "talking", "thinking", "working"):
            k = (self.bond - 50.0) / 50.0
            tgt["mc"] += k * 1.6
            if self.bond < 25:
                tgt["lid"] = min(0.8, tgt["lid"] + 0.06)
            if self.bond > 75 and self.mood == "idle":
                tgt["blush"] = 0.4
        # nefes / gülümseme dalgalanması
        if self.mood == "idle":
            tgt["mc"] += math.sin(self.t * 0.9 + self.smile_phase) * 1.1
        # konuşma
        if self.mood == "talking":
            if self.t >= self.next_syl:
                self.syl = self.rng.choice((1.5, 4, 6.5, 9, 11, 5, 2.5))
                self.next_syl = self.t + self.rng.uniform(0.08, 0.17)
            tgt["mo"] = self.syl
            tgt["mw"] = 5.5 + self.syl * 0.4
            tgt["mc"] = 1.5
        if self.mood == "sleep":
            tgt["mo"] = 2.5 + math.sin(self.t * 1.4) * 2.2
        return tgt

    def _schedule(self, dt):
        r = self.rng
        # göz kırpma
        if self.mood not in ("music", "sleep", "love") and self.blink_t is None and self.t >= self.next_blink:
            self.blink_t = 0.0
            self.blink_dbl = r.random() < 0.15
            self.next_blink = self.t + r.uniform(2.0, 5.0) + self.tired * 1.2
        if self.blink_t is not None:
            self.blink_t += dt
            if self.blink_t > 0.22 + self.tired * 0.08:
                self.blink_t = None
                if self.blink_dbl:
                    self.next_blink = self.t + 0.12
                    self.blink_dbl = False
        # bakış
        if self.mood == "thinking":
            self.lx.t = 6 + math.sin(self.t * 0.8) * 3
            self.ly.t = -6
        elif self.mood == "working":
            self.lx.t = math.sin(self.t * 2.2) * 7
            self.ly.t = 2
        elif self.gaze_on and self.mood in ("idle", "talking", "happy", "surprised", "sad", "angry"):
            self.lx.t = max(-1.0, min(1.0, self.gx)) * 7.5
            self.ly.t = max(-1.0, min(1.0, self.gy)) * 4.2
            self.next_look = self.t + 0.8
        elif self.mood in ("idle", "talking", "sleepy", "happy", "surprised", "sad", "angry"):
            if self.t >= self.next_look:
                self.next_look = self.t + r.uniform(1.2, 3.6)
                far = r.random() < 0.35
                self.lx.t = r.uniform(-6, 6) if far else r.uniform(-2, 2)
                self.ly.t = r.uniform(-3, 3) if far else r.uniform(-1, 1)
        else:
            self.lx.t = self.ly.t = 0
        # esneme zamanı
        if self.tired >= 2 and self.mood == "idle" and self.t >= self.next_yawn:
            self.yawn_until = self.t + 1.9
            self.next_yawn = self.t + (24 if self.tired == 2 else 12) + r.uniform(0, 9)

    def blink_amount(self):
        if self.blink_t is None:
            return 0.0
        t = self.blink_t
        close, hold = 0.07, 0.04 + self.tired * 0.04
        if t < close:
            return t / close
        if t < close + hold:
            return 1.0
        return max(0.0, 1.0 - (t - close - hold) / 0.12)

    def update(self, dt):
        dt = min(dt, 0.1)
        self.t += dt
        self._schedule(dt)
        tgt = self._targets()
        for k, sp in self.s.items():
            sp.t = tgt[k]
            if self.mood == "talking" and k in ("mo", "mw"):
                sp.k = 700.0
            else:
                sp.k = 230.0
            sp.step(dt)
        self.lx.step(dt)
        self.ly.step(dt)

    # ---------- çizim ----------
    def render(self):
        S = {k: sp.x for k, sp in self.s.items()}
        img = Image.new("L", (W * SS, H * SS), 0)
        d = ImageDraw.Draw(img)
        t = self.t
        bob = math.sin(t * (1.1 if self.tired < 2 else 0.7)) * 0.7
        if self.mood == "music":
            bob += math.sin(t * 6.0) * 1.6
            S["blush"] = 0.7
        if self.mood == "sleep":
            bob = math.sin(t * 1.4) * 0.9
        blink = self.blink_amount()
        lx, ly = self.lx.x, self.ly.x

        self._back_overlays(d, bob)
        for side in (-1, 1):
            self._eye(d, S, side, lx, ly, bob, blink)
        self._brows(d, S, lx, ly, bob)
        self._mouth(d, S, bob)
        self._front_overlays(d, S, bob)

        small = img.resize((W, H), Image.BOX).point(lambda p: 255 if p >= BOT_THRESHOLD else 0)
        self._pixel_layer(small, S, bob)
        if self.mood == "pet":  # mırıldanma titremesi
            small = ImageChops.offset(small, int(round(math.sin(self.t * 22) * 0.9)), 0)
        return small

    # --- yardımcılar ---
    def _line(self, d, pts, width, fill=255):
        pp = [(P(x), P(y)) for x, y in pts]
        d.line(pp, fill=fill, width=P(width), joint="curve")
        r = P(width) / 2
        for x, y in (pp[0], pp[-1]):
            d.ellipse([x - r, y - r, x + r, y + r], fill=fill)

    def _eye(self, d, S, side, lx, ly, bob, blink):
        cx = 64 + side * 27 + lx
        cy = S["ey"] + bob + ly * 0.7
        ew, eh = S["ew"], S["eh"]
        if S["heart"] > 0.05:
            s = 10.5 * S["heart"] * (1 + 0.1 * math.sin(self.t * 7))
            hcx, hcy = 64 + side * 27, cy - 1
            for dx in (-0.52, 0.52):
                r = s * 0.58
                d.ellipse([P(hcx + dx * s - r), P(hcy - 0.3 * s - r), P(hcx + dx * s + r), P(hcy - 0.3 * s + r)], fill=255)
            d.polygon([(P(hcx - 1.07 * s), P(hcy - 0.05 * s)), (P(hcx + 1.07 * s), P(hcy - 0.05 * s)),
                       (P(hcx), P(hcy + 1.05 * s))], fill=255)
            return
        if abs(S["bow"]) > 0.05 and eh <= 8:
            pts = []
            for i in range(13):
                u = -1 + i / 6
                pts.append((cx + u * ew * 0.5, cy + S["bow"] * 4.5 * (1 - u * u) + (-1.5 if S["bow"] < 0 else -2)))
            self._line(d, pts, 2.8)
            return
        eh_eff = max(2.0, eh * (1 - blink * 0.93))
        r = min(ew, eh_eff) * 0.36
        top = cy - eh_eff / 2
        d.rounded_rectangle([P(cx - ew / 2), P(top), P(cx + ew / 2), P(cy + eh_eff / 2)], radius=P(r), fill=255)
        # üst kapak
        inner = -side
        lid = S["lid"] * eh_eff
        dep_in = max(0.0, lid + S["slant"] * eh_eff * 0.5)
        dep_out = max(0.0, lid - S["slant"] * eh_eff * 0.5)
        xl, xr = cx - ew / 2 - 2, cx + ew / 2 + 2
        dl, dr = (dep_in, dep_out) if inner < 0 else (dep_out, dep_in)
        if max(dl, dr) > 0.2:
            d.polygon([(P(xl), P(top - 4)), (P(xr), P(top - 4)), (P(xr), P(top + dr)), (P(xl), P(top + dl))], fill=0)
        # mutlu: alttan kavis (yanak)
        if S["cheek"] > 0.03:
            R = ew * 0.95
            ccy = cy + eh_eff / 2 + R - S["cheek"] * eh_eff * 0.95
            d.ellipse([P(cx - R * 1.15), P(ccy - R), P(cx + R * 1.15), P(ccy + R)], fill=0)
        # parlama
        if S["hl"] > 0.05 and eh_eff > 12:
            k = S["hl"] * min(1.0, eh_eff / 26)
            hx, hy = cx - ew * 0.16 + lx * 0.15, cy - eh_eff * 0.2
            rr = 2.5 * k
            d.ellipse([P(hx - rr), P(hy - rr), P(hx + rr), P(hy + rr)], fill=0)
            r2 = 1.2 * k
            d.ellipse([P(cx + ew * 0.17 - r2), P(cy + eh_eff * 0.2 - r2), P(cx + ew * 0.17 + r2), P(cy + eh_eff * 0.2 + r2)], fill=0)
        # yorgun: göz altı torbası
        if self.tired >= 1 and eh_eff > 8:
            by = cy + eh_eff / 2 + 2.5
            self._line(d, [(cx - 7, by), (cx, by + 1.4), (cx + 7, by)], 1.3)

    def _brows(self, d, S, lx, ly, bob):
        if S["brow_on"] < 0.5:
            return
        top_min = 8 if self.caption and self.mood != "music" else 3
        for side in (-1, 1):
            cx = 64 + side * 27 + lx * 0.6
            cy = S["ey"] + bob + ly * 0.5
            by = cy - S["eh"] / 2 - S["brow_y"]
            lift = S["brow_a"] if side == 1 else 0
            xo, xi = cx + side * 10.5, cx - side * 10.5
            yo = by - S["brow_s"] * 0.9 - lift
            yi = by + S["brow_s"] * 2.0 - lift
            yo, yi = max(top_min, yo), max(top_min, yi)
            self._line(d, [(xo, yo), ((xo + xi) / 2, (yo + yi) / 2 - 0.8), (xi, yi)], 2.3 * min(1.0, S["brow_on"]))

    def _mouth(self, d, S, bob):
        mw, mc, mo = max(1.0, S["mw"]), S["mc"], max(0.0, S["mo"])
        cx, my = 64 + S["mx"], S["my"] + bob * 0.8
        up = lambda u: my + mc * (0.65 - u * u) * (0.55 if mo > 1.5 else 1.0)
        n = 15
        us = [-1 + 2 * i / (n - 1) for i in range(n)]
        if mo > 1.2 and mw <= 7:  # yuvarlak "o" ağız
            rx, ry = mw, mo / 2
            ccy = my + mo / 2 - 1
            d.ellipse([P(cx - rx), P(ccy - ry), P(cx + rx), P(ccy + ry)], fill=255)
            if mo > 8:
                d.ellipse([P(cx - rx + 1.7), P(ccy - ry + 1.7), P(cx + rx - 1.7), P(ccy + ry - 1.7)], fill=0)
                d.ellipse([P(cx - rx * 0.5), P(ccy + ry * 0.15), P(cx + rx * 0.5), P(ccy + ry - 1.5)], fill=255)
            return
        if mo > 1.2:
            top = [(cx + u * mw, up(u)) for u in us]
            bot = [(cx + u * mw, up(u) + mo * max(0.0, 1 - u * u) ** 0.5) for u in reversed(us)]
            d.polygon([(P(x), P(y)) for x, y in top + bot], fill=255)
            if mo > 6.5:
                ti = [(cx + u * mw * 0.86, up(u) + 1.9) for u in us]
                bi = [(cx + u * mw * 0.86, up(u) + mo * max(0.0, 1 - u * u) ** 0.5 - 1.9) for u in reversed(us)]
                d.polygon([(P(x), P(y)) for x, y in ti + bi], fill=0)
                tw = mw * 0.5
                ty = up(0) + mo - 2.9
                d.ellipse([P(cx - tw), P(ty - 2.0), P(cx + tw), P(ty + 2.6)], fill=255)
            return
        self._line(d, [(cx + u * mw, up(u)) for u in us], 2.3)

    # --- süslemeler ---
    def _back_overlays(self, d, bob):
        if self.mood == "music":
            cup_y = 24 + bob * 0.5
            for x0 in (0, 119):
                d.rounded_rectangle([P(x0), P(cup_y), P(x0 + 9), P(cup_y + 22)], radius=P(3.5), fill=255)
            pts = []
            for i in range(25):
                a = math.pi * (1 - i / 24)
                pts.append((64 + 59 * math.cos(a), cup_y + 6 - 31 * math.sin(a)))
            self._line(d, pts, 2.6)
        if self.mood == "sleep":
            # uyku takkesi: kıvrık, ucunda ponpon
            d.polygon([(P(32), P(13)), (P(40), P(6)), (P(62), P(1.5)), (P(86), P(3)), (P(104), P(8)),
                       (P(116), P(16)), (P(120), P(26)), (P(110), P(22)), (P(100), P(13))], fill=255)
            d.rounded_rectangle([P(24), P(11), P(104), P(16.5)], radius=P(2.5), fill=255)
            for sx in (40, 56, 72, 88):  # kumaş deseni
                d.ellipse([P(sx - 1.4), P(7 - (sx - 40) * 0.01), P(sx + 1.4), P(9.8)], fill=0)
            d.ellipse([P(115), P(21), P(125), P(31)], fill=255)

    def _front_overlays(self, d, S, bob):
        t = self.t
        m = self.mood
        if m == "thinking":
            n = int(t * 2.2) % 4
            for i in range(3):
                r = 1.9 if i < n else 0.8
                d.ellipse([P(104 + i * 7 - r), P(3.2 - r), P(104 + i * 7 + r), P(3.2 + r)], fill=255)
        if m == "working":
            head = int(t * 10) % 8
            for i in range(8):
                a = i * math.pi / 4 - math.pi / 2
                trail = (head - i) % 8
                r = (2.0 - trail * 0.25) if trail < 5 else 0.6
                x, y = 116 + 6 * math.cos(a), 9 + 6 * math.sin(a)
                d.ellipse([P(x - r), P(y - r), P(x + r), P(y + r)], fill=255)
        if m == "music":
            for k in range(2):
                ph = (t * 0.9 + k * 0.5) % 1.0
                ny = 50 - ph * 38
                nx = (19 if k == 0 else 109) + math.sin(ph * 7 + k) * 3
                if ph < 0.85:
                    d.ellipse([P(nx - 2.4), P(ny - 1.8), P(nx + 2.4), P(ny + 1.8)], fill=255)
                    self._line(d, [(nx + 2, ny), (nx + 2, ny - 8), (nx + 5, ny - 6)], 1.3)
        if m == "happy":
            for (sx, sy, ph) in ((111, 10, 0.0), (15, 14, 1.7)):
                s = 2.2 + 1.8 * (0.5 + 0.5 * math.sin(t * 5 + ph))
                d.polygon([(P(sx), P(sy - s)), (P(sx + s * 0.28), P(sy - s * 0.28)), (P(sx + s), P(sy)),
                           (P(sx + s * 0.28), P(sy + s * 0.28)), (P(sx), P(sy + s)), (P(sx - s * 0.28), P(sy + s * 0.28)),
                           (P(sx - s), P(sy)), (P(sx - s * 0.28), P(sy - s * 0.28))], fill=255)
        if m in ("love", "pet"):
            for k in range(3 if m == "pet" else 2):
                ph = (t * (0.8 if m == "pet" else 0.55) + k * (0.34 if m == "pet" else 0.5)) % 1.0
                hx, hy = (108, 18, 64)[k] + math.sin(ph * 6) * 3, (40 if k < 2 else 16) - ph * 34
                if ph < 0.9:
                    s = 4.2 if m == "pet" else 2.6
                    for dx in (-0.5, 0.5):
                        d.ellipse([P(hx + dx * s - s * 0.55), P(hy - s * 0.55), P(hx + dx * s + s * 0.55), P(hy + s * 0.55)], fill=255)
                    d.polygon([(P(hx - s * 1.05), P(hy + s * 0.1)), (P(hx + s * 1.05), P(hy + s * 0.1)), (P(hx), P(hy + s * 1.2))], fill=255)
        if m == "sad":
            ph = (t * 0.45) % 1.0
            if ph < 0.8:
                ty = 40 + ph * 20
                d.polygon([(P(97), P(ty - 4)), (P(94.6), P(ty)), (P(99.4), P(ty))], fill=255)
                d.ellipse([P(94.6), P(ty - 2.2), P(99.4), P(ty + 2.6)], fill=255)
        if m == "angry":
            ax, ay = 112, 11
            for dx, dy in ((-1.2, -3.5), (1.2, -3.5)):
                self._line(d, [(ax + dx * 1.0 - 3, ay + dy), (ax + dx * 1.0 + 3, ay + dy)], 1.2)
            for dx in (-1.2, 1.2):
                self._line(d, [(ax + dx, ay - 4.5), (ax + dx * 0.9, ay + 4.5)], 1.2)
        if m == "surprised":
            for a in (-0.6, 0, 0.6):
                x0, y0 = 111 + math.sin(a) * 4, 11 - math.cos(a) * 4
                self._line(d, [(x0, y0), (x0 + math.sin(a) * 3.5, y0 - math.cos(a) * 3.5)], 1.3)
        if m == "sleep":
            # üstüne çekilmiş battaniye (festonlu kenar)
            d.rectangle([P(0), P(61), P(128), P(64)], fill=255)
            for bx in range(2, 132, 8):
                d.ellipse([P(bx - 4.2), P(57.8), P(bx + 4.2), P(64.6)], fill=255)
        if t < self.show_bond_until:  # sevgi ölçeri: 5 kalp
            filled = int(round(self.bond / 20.0))
            for i in range(5):
                hx, hy, s = 44 + i * 10, 5.5, 3.0
                if i < filled:
                    for dx in (-0.5, 0.5):
                        d.ellipse([P(hx + dx * s - s * 0.55), P(hy - s * 0.55), P(hx + dx * s + s * 0.55), P(hy + s * 0.55)], fill=255)
                    d.polygon([(P(hx - s * 1.05), P(hy + s * 0.1)), (P(hx + s * 1.05), P(hy + s * 0.1)), (P(hx), P(hy + s * 1.25))], fill=255)
                else:
                    self._line(d, [(hx - s, hy - s * 0.2), (hx - s * 0.5, hy - s * 0.8), (hx, hy - s * 0.2),
                                   (hx + s * 0.5, hy - s * 0.8), (hx + s, hy - s * 0.2), (hx, hy + s * 1.1), (hx - s, hy - s * 0.2)], 0.9)
        if self.tired >= 3 and m not in ("music", "sleep"):
            ph = (t * 0.7) % 1.0
            sy = 10 + ph * 14
            if ph < 0.85:
                d.polygon([(P(106), P(sy - 4.5)), (P(103.8), P(sy)), (P(108.2), P(sy))], fill=255)
                d.ellipse([P(103.8), P(sy - 2), P(108.2), P(sy + 2.4)], fill=255)

    def _pixel_layer(self, img, S, bob):
        """1x piksel katmanı: yanak kızarması (dither), metinler."""
        dr = ImageDraw.Draw(img)
        dr.fontmode = "1"
        if S["blush"] > 0.3:
            for cx in (15, 113):
                for yy in range(-3, 4):
                    for xx in range(-6, 7):
                        if (xx / 6.2) ** 2 + (yy / 3.3) ** 2 <= 1 and (xx + yy + cx) % 2 == 0:
                            dr.point((cx + xx, 46 + yy + int(bob)), fill=255)
        if FONT is None:
            return
        if self.mood == "music" and self.title:
            txt = self.title[:21]
            w = dr.textlength(txt, font=FONT)
            dr.rectangle([int(64 - w / 2) - 1, 55, int(64 + w / 2) + 1, 63], fill=0)
            dr.text((int(64 - w / 2), 54), txt, fill=255, font=FONT)
        elif self.caption and self.mood not in ("music", "sleep"):
            dr.text((0, -1), self.caption[:21], fill=255, font=FONT)
        if self.mood == "sleep":
            for k, ch in enumerate("zzZ"):
                ph = (self.t * 0.28 + k * 0.33) % 1.0
                dr.text((6 + k * 6 + int(math.sin(ph * 6) * 2), int(50 - ph * 36)), ch, fill=255, font=FONT)
        if self.mood == "sleepy":
            for k, ch in enumerate("zZ"):
                ph = (self.t * 0.3 + k * 0.45) % 1.0
                dr.text((104 + k * 8, int(30 - ph * 24)), ch, fill=255, font=FONT)

    # ---------- çıktı ----------
    @staticmethod
    def pack(img):
        px = img.tobytes()
        out = bytearray(1024)
        for y in range(H):
            row = px[y * W:(y + 1) * W]
            base, b = (y >> 3) * W, 1 << (y & 7)
            for x in range(W):
                if row[x]:
                    out[base + x] |= b
        return bytes(out)


# ---------------- önizleme ----------------
def _scaled(img, k=4):
    return img.resize((W * k, H * k), Image.NEAREST).convert("RGB")


def simulate(mood, seconds=2.6, tired=0, fps=30, seed=3, caption="", title=""):
    eng = FaceEngine(seed)
    eng.set_state("idle", tired)
    for _ in range(int(0.8 * fps)):
        eng.update(1 / fps)
    eng.set_state(mood, tired, caption, title)
    frames = []
    for _ in range(int(seconds * fps)):
        eng.update(1 / fps)
        frames.append(eng.render())
    return frames


def sheet(path, tired=0):
    moods = list(MOOD)
    cols, k = 3, 3
    cw, ch = W * k + 8, H * k + 8
    rows = (len(moods) + cols - 1) // cols
    out = Image.new("RGB", (cols * cw, rows * ch), (30, 30, 40))
    for i, m in enumerate(moods):
        cap = "~ terminal" if m in ("working", "thinking") else ""
        title = "> Prelude to a Soul" if m == "music" else ""
        fr = simulate(m, 2.4, tired, caption=cap, title=title)
        tile = _scaled(fr[-1], k)
        tint = Image.new("RGB", tile.size, (20, 40, 70))
        tile = Image.composite(Image.new("RGB", tile.size, (150, 215, 255)), tint, tile.convert("L").point(lambda p: 255 if p else 0))
        out.paste(tile, ((i % cols) * cw + 4, (i // cols) * ch + 4))
    out.save(path)
    return path


def gif(mood, path, tired=0):
    fr = simulate(mood, 3.0, tired, caption="~ terminal" if mood == "working" else "",
                  title="> Prelude to a Soul" if mood == "music" else "")
    imgs = [_scaled(f, 3) for f in fr]
    imgs[0].save(path, save_all=True, append_images=imgs[1:], duration=33, loop=0)
    return path


if __name__ == "__main__":
    here = Path(__file__).resolve().parent.parent
    if len(sys.argv) > 1 and sys.argv[1] == "sheet":
        t = int(sys.argv[3]) if len(sys.argv) > 3 else 0
        print(sheet(sys.argv[2] if len(sys.argv) > 2 else str(here / "preview_sheet.png"), t))
    elif len(sys.argv) > 2 and sys.argv[1] == "gif":
        print(gif(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else str(here / f"preview_{sys.argv[2]}.gif"),
                  int(sys.argv[4]) if len(sys.argv) > 4 else 0))


def strip(mood, path, n=10, step=3, tired=0, seconds=2.0, **kw):
    fr = simulate(mood, seconds, tired, **kw)
    sel = fr[::step][:n]
    k = 2
    out = Image.new("RGB", (W * k * 5 + 12, (H * k + 4) * ((len(sel) + 4) // 5)), (30, 30, 40))
    for i, f in enumerate(sel):
        out.paste(_scaled(f, k), ((i % 5) * (W * k + 3), (i // 5) * (H * k + 4)))
    out.save(path)
    return path
