#!/usr/bin/env python3
"""Doom'u OLED'de oyna: Chocolate Doom penceresini yakalar, 128x64'e küçültür/dither eder,
yüz servisine (127.0.0.1:47811) kare olarak yollar. Doom kapanınca yüz geri gelir.

  python doom_stream.py            # oyunu başlatır ve akıtır
Kontroller (PC klavyesi, Doom penceresi odakta): oklar yürü/dön, Ctrl ateş, Space aç, Shift koş, Esc menü.
"""
import ctypes
import json
import socket
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

from PIL import Image, ImageChops, ImageFilter, ImageOps

ROOT = Path(__file__).resolve().parent.parent
DOOM = ROOT / "doom"
sys.path.insert(0, str(Path(__file__).resolve().parent))
from face_render import FaceEngine  # noqa: E402

user32 = ctypes.windll.user32
user32.SetProcessDPIAware()
WIN_W, WIN_H = 640, 400
ACCEPT_INJECTED = "--accept-injected" in sys.argv  # yalnız test için
DEBUG = "--debug" in sys.argv


def send(msg):
    try:
        with socket.create_connection(("127.0.0.1", 47811), timeout=0.5) as s:
            s.sendall((json.dumps(msg) + "\n").encode())
            s.settimeout(0.5)
            s.recv(64)
        return True
    except OSError:
        return False


def find_window(pid, timeout=15):
    found = []
    cb_t = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, _):
        p = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
        if p.value == pid and user32.IsWindowVisible(hwnd):
            found.append(hwnd)
        return True
    end = time.time() + timeout
    while time.time() < end:
        found.clear()
        user32.EnumWindows(cb_t(cb), 0)
        if found:
            return found[0]
        time.sleep(0.3)
    return None


def client_bbox(hwnd):
    rc = wintypes.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(rc))
    pt = wintypes.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    return (pt.x, pt.y, pt.x + rc.right, pt.y + rc.bottom)


gdi32 = ctypes.windll.gdi32


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD)]


def grab_window(hwnd):
    """PrintWindow ile pencere içeriğini al (başka pencere üstünde olsa da çalışır)."""
    rc = wintypes.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(rc))
    w, h = rc.right, rc.bottom
    if w < 50 or h < 50:
        return None
    wrc = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(wrc))
    pt = wintypes.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    off_x, off_y = pt.x - wrc.left, pt.y - wrc.top
    ww, wh = wrc.right - wrc.left, wrc.bottom - wrc.top
    hdc = user32.GetDC(0)
    mdc = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, ww, wh)
    old = gdi32.SelectObject(mdc, bmp)
    ok = user32.PrintWindow(hwnd, mdc, 2)  # PW_RENDERFULLCONTENT
    bi = BITMAPINFOHEADER()
    bi.biSize, bi.biWidth, bi.biHeight, bi.biPlanes, bi.biBitCount = ctypes.sizeof(bi), ww, -wh, 1, 32
    buf = ctypes.create_string_buffer(ww * wh * 4)
    gdi32.GetDIBits(mdc, bmp, 0, wh, buf, ctypes.byref(bi), 0)
    gdi32.SelectObject(mdc, old)
    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(mdc)
    user32.ReleaseDC(0, hdc)
    if not ok:
        return None
    img = Image.frombuffer("RGBA", (ww, wh), buf, "raw", "BGRA", 0, 1).convert("RGB")
    return img.crop((off_x, off_y, off_x + w, off_y + h))


def force_foreground(hwnd, tries=5):
    """Windows'un odak kilidini aşıp pencereyi öne al (Alt tuşu hilesi + AttachThreadInput)."""
    for _ in range(tries):
        if user32.GetForegroundWindow() == hwnd:
            return True
        fg = user32.GetForegroundWindow()
        cur = ctypes.windll.kernel32.GetCurrentThreadId()
        fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
        user32.keybd_event(0x12, 0, 0, 0)          # Alt basılı
        if fg_tid and fg_tid != cur:
            user32.AttachThreadInput(cur, fg_tid, True)
        user32.ShowWindow(hwnd, 9)                 # SW_RESTORE
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
        if fg_tid and fg_tid != cur:
            user32.AttachThreadInput(cur, fg_tid, False)
        user32.keybd_event(0x12, 0, 2, 0)          # Alt bırak
        time.sleep(0.25)
    return user32.GetForegroundWindow() == hwnd


class KeyForwarder:
    """Düşük seviyeli klavye kancası: yakalama açıkken tuşları yutar ve Doom penceresine mesaj olarak yollar
    (pencere odakta olmak zorunda değil)."""
    WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP = 0x100, 0x101, 0x104, 0x105
    PASS = {0x5B, 0x5C}            # Win tuşları her zaman sistemde kalır
    GENERIC = {0xA0: 0x10, 0xA1: 0x10, 0xA2: 0x11, 0xA3: 0x11, 0xA4: 0x12, 0xA5: 0x12}

    class KBD(ctypes.Structure):
        _fields_ = [("vk", wintypes.DWORD), ("scan", wintypes.DWORD), ("flags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("extra", ctypes.c_void_p)]

    def __init__(self, hwnd):
        self.hwnd = hwnd
        self.capture = True
        self.down = set()
        self.hook = None
        self.thread_id = None
        import threading
        self.t = threading.Thread(target=self._run, daemon=True)
        self.t.start()

    def _post(self, msg, vk, scan, ext, repeat):
        vk = self.GENERIC.get(vk, vk)
        lp = 1 | (scan << 16) | ((1 << 24) if ext else 0)
        if msg in (self.WM_KEYUP, self.WM_SYSKEYUP):
            lp |= (1 << 30) | (1 << 31)
        elif repeat:
            lp |= (1 << 30)
        user32.PostMessageW(self.hwnd, msg, vk, lp)

    def release_all(self):
        for vk, scan, ext in list(self.down):
            self._post(self.WM_KEYUP, vk, scan, ext, False)
        self.down.clear()

    @staticmethod
    def dbg(msg):
        if "--debug" in sys.argv:
            with open(ROOT / "doom_hook.log", "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%H:%M:%S')} {msg}\n")

    def _worker(self):
        """Kancadan gelen olayları işler (kanca içinde ağır iş yapılmaz; Windows geç kancayı kaldırır)."""
        while True:
            ev = self.q.get()
            self.dbg(f"worker ev={ev} capture={self.capture}")
            if ev is None:
                return
            kind, wp, vk, scan, ext = ev
            if kind == "toggle":
                if not self.capture:
                    self.release_all()
                print("klavye yakalama:", "AÇIK (oyuna gidiyor)" if self.capture else "KAPALI (PC'de)", flush=True)
                continue
            key = (self.GENERIC.get(vk, vk), scan, ext)
            if wp in (self.WM_KEYDOWN, self.WM_SYSKEYDOWN):
                rep = key in self.down
                self.down.add(key)
                self._post(wp, vk, scan, ext, rep)
            else:
                self.down.discard(key)
                self._post(wp, vk, scan, ext, False)

    def _install(self):
        PROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
        user32.SetWindowsHookExW.argtypes = [ctypes.c_int, PROC, wintypes.HINSTANCE, wintypes.DWORD]
        user32.SetWindowsHookExW.restype = wintypes.HHOOK
        KBD = self.KBD
        q = self.q

        def proc(n, wp, lp):
            # Kanca yalnızca yakalama AÇIKKEN kurulu; her tuş yutulur (geçirme yolu yok:
            # bu kurulumda "geçirme" kancayı öldürüyordu). Çıkış: Ctrl+Shift+Q.
            if n == 0:
                k = ctypes.cast(lp, ctypes.POINTER(KBD)).contents
                if DEBUG:
                    self.dbg(f"hook wp={hex(wp)} vk={hex(k.vk)} h={self.hook}")
                q.put(("key", wp, k.vk, k.scan, bool(k.flags & 1)))
                return 1
            return 0

        self._proc = PROC(proc)  # referansı tut
        self.hook = user32.SetWindowsHookExW(13, self._proc, None, 0)
        self.capture = bool(self.hook)
        self.dbg(f"install hook={self.hook} err={ctypes.windll.kernel32.GetLastError()}")

    def _uninstall(self):
        if self.hook:
            user32.UnhookWindowsHookEx(self.hook)
            self.hook = None
        self.capture = False

    def _run(self):
        import queue
        import threading
        self.q = queue.SimpleQueue()
        threading.Thread(target=self._worker, daemon=True).start()
        self.thread_id = ctypes.windll.kernel32.GetCurrentThreadId()
        self._install()
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        self._uninstall()

    def stop(self):
        try:
            if self.thread_id:
                user32.PostThreadMessageW(self.thread_id, 0x12, 0, 0)  # WM_QUIT: kancayı kaldırır
            self.q.put(None)
        except Exception:
            pass
        self.release_all()
        if self.hook:
            user32.UnhookWindowsHookEx(self.hook)
        if self.thread_id:
            user32.PostThreadMessageW(self.thread_id, 0x12, 0, 0)  # WM_QUIT


def hide_window(hwnd):
    """Pencereyi PC ekranında görünmez + tıklama geçirgen yap; odak/klavye ve yakalama çalışır kalır."""
    GWL_EXSTYLE, WS_EX_LAYERED, WS_EX_TRANSPARENT, LWA_ALPHA = -20, 0x80000, 0x20, 0x2
    get = user32.GetWindowLongPtrW
    get.restype = ctypes.c_ssize_t
    ex = get(hwnd, GWL_EXSTYLE)
    user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, ex | WS_EX_LAYERED | WS_EX_TRANSPARENT)
    user32.SetLayeredWindowAttributes(hwnd, 0, 1, LWA_ALPHA)


def to_bw(img):
    """Doom karesi -> 128x64 1-bit: koyu eşleme + Floyd-Steinberg + kenar vurgusu (yapı okunur kalır)."""
    g = img.convert("L").resize((128, 64), Image.LANCZOS)
    ac = ImageOps.autocontrast(g, cutoff=1)
    base = ac.point(lambda p: int(255 * (p / 255) ** 1.8)).convert("1").convert("L")
    edges = g.filter(ImageFilter.FIND_EDGES).point(lambda p: 255 if p > 30 else 0)
    return ImageChops.lighter(base, edges).convert("1")


def to_frame(img):
    return FaceEngine.pack(to_bw(img).convert("L"))


def main():
    exe = DOOM / "chocolate-doom.exe"
    if not exe.exists():
        print("doom/chocolate-doom.exe yok")
        return 2
    env = dict(__import__("os").environ, SDL_VIDEO_WINDOW_POS="40,40")
    cmd = [str(exe), "-iwad", str(DOOM / "doom1.wad"), "-window", "-geometry", f"{WIN_W}x{WIN_H}",
           "-config", str(DOOM / "doom.cfg"), "-extraconfig", str(DOOM / "choc.cfg"), "-nograbmouse", "-warp", "1", "1", "-skill", "3"]
    proc = subprocess.Popen(cmd, cwd=str(DOOM), env=env)
    hwnd = find_window(proc.pid)
    if not hwnd:
        print("Doom penceresi bulunamadı")
        proc.terminate()
        return 3
    if "--visible" not in sys.argv:
        hide_window(hwnd)
    import os
    import threading

    def watchdog():  # Doom kapanınca süreç (ve klavye kancası) ne olursa olsun 2 sn içinde ölsün
        while proc.poll() is None:
            time.sleep(0.5)
        time.sleep(2)
        os._exit(0)
    threading.Thread(target=watchdog, daemon=True).start()
    keys = None if "--no-keys" in sys.argv else KeyForwarder(hwnd)
    print("Doom başladı; OLED'e akıtılıyor. Klavye oyuna yönleniyor (pencere gerekmez).")
    print("Ctrl+Shift+Q: çık ve klavyeyi geri ver | oyunda Esc > Quit")
    frames, t_fps = 0, time.time()
    while proc.poll() is None:
        t0 = time.time()
        # acil çıkış: Ctrl+Shift+Q
        held = {k[0] for k in keys.down} if keys else set()
        if (keys and {0x11, 0x10, 0x51} <= held) or (not keys and user32.GetAsyncKeyState(0x11) & 0x8000
                and user32.GetAsyncKeyState(0x10) & 0x8000 and user32.GetAsyncKeyState(0x51) & 0x8000):
            proc.terminate()
            break
        try:
            img = grab_window(hwnd)
            if img is not None:
                if frames == 40 and "--snap" in sys.argv:
                    img.save(ROOT / "doom_snap.png")
                    to_bw(img).convert("L").resize((512, 256), Image.NEAREST).save(ROOT / "doom_snap_oled.png")
                if send({"cmd": "frame", "hex": to_frame(img).hex()}):
                    frames += 1
        except Exception as e:
            print("hata:", e)
        time.sleep(max(0.0, 1 / 28 - (time.time() - t0)))
    if keys:
        keys.stop()
    print(f"Doom kapandı. Gönderilen kare: {frames}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
