#!/usr/bin/env python3
"""Hazır firmware'i ESP32-S3'e yükler (4MB flash). Kullanım: python flash.py [COMx] [--yes]
Yazmadan önce tüm flash'ın yedeğini backup/ altına alır. Yüz servisi çalışıyorsa önce durdurur."""
import subprocess, sys, time
from pathlib import Path
import serial.tools.list_ports

root = Path(__file__).resolve().parent
fw = sorted((root / "firmware").glob("v*"))[-1]
args = [a for a in sys.argv[1:] if not a.startswith("--")]
port = args[0] if args else None
if not port:
    cand = [p.device for p in serial.tools.list_ports.comports() if p.vid == 0x303A]
    if len(cand) != 1:
        sys.exit(f"ESP32-S3 USB portu bulunamadı/birden fazla: {cand}. Port ver: python flash.py COM5")
    port = cand[0]
if "--yes" not in sys.argv:
    if input(f"{port} kartının firmware'i {fw.name} ile DEĞİŞECEK (yedek alınır). Devam? [e/H] ").lower() != "e":
        sys.exit("iptal")
subprocess.run([sys.executable, str(root / "host" / "face.py"), "daemon-stop"], capture_output=True)
time.sleep(1.5)
(root / "backup").mkdir(exist_ok=True)
bak = root / "backup" / f"flash_{port}_{int(time.time())}.bin"
subprocess.run([sys.executable, "-m", "esptool", "--port", port, "read-flash", "0", "0x400000", str(bak)], check=True)
print("yedek:", bak)
subprocess.run([sys.executable, "-m", "esptool", "--port", port, "--chip", "esp32s3", "write-flash", "-z",
                "--flash-mode", "dio", "--flash-size", "4MB",
                "0x0", str(fw / "bootloader.bin"), "0x8000", str(fw / "partitions.bin"),
                "0xe000", str(fw / "boot_app0.bin"), "0x10000", str(fw / "firmware.bin")], check=True)
print("tamam. Servisi başlatmak için bir Hermes sohbeti aç ya da: python host/face_daemon.py")
