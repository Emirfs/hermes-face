#!/usr/bin/env python3
"""Doom'u indirir (doom/ klasörü): Chocolate Doom 3.1.0 (Windows) + shareware doom1.wad (MD5 doğrulanır)."""
import hashlib, urllib.request, zipfile
from pathlib import Path
d = Path(__file__).resolve().parent / "doom"
d.mkdir(exist_ok=True)
zp = d / "choc.zip"
urllib.request.urlretrieve("https://github.com/chocolate-doom/chocolate-doom/releases/download/chocolate-doom-3.1.0/chocolate-doom-3.1.0-win32.zip", zp)
zipfile.ZipFile(zp).extractall(d)
wad = d / "doom1.wad"
urllib.request.urlretrieve("https://raw.githubusercontent.com/nneonneo/universal-doom/main/DOOM1.WAD", wad)
md5 = hashlib.md5(wad.read_bytes()).hexdigest()
assert md5 == "f0cefca49926d00903cf57551d901abe", f"WAD MD5 uyuşmuyor: {md5}"
(d / "doom.cfg").write_text("screenblocks 11\nshow_endoom 0\nshow_diskicon 0\n")
(d / "choc.cfg").write_text("fullscreen 0\nwindow_width 640\nwindow_height 400\nsnd_musicdevice 0\nuse_mouse 0\nforce_software_renderer 1\n")
print("Doom hazır. Başlat: python host/doom_stream.py")
