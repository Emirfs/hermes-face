#!/usr/bin/env python3
"""Hermes yüz kontrolü: ESP32-S3 Super Mini + SSD1306 (USB seri).

Kullanım:
  python face.py ports
  python face.py ping
  python face.py mood happy|idle|thinking|talking|sad|surprised|sleepy|love|angry
  python face.py say "ASCII metin"        (en fazla 21 karakter, ASCII)
  python face.py status
  python face.py demo                     (tüm mimikleri sırayla gösterir)
  --port COM12  verilirse otomatik taramayı atlar
"""
import argparse
import sys
import time

import serial
import serial.tools.list_ports

MOODS = ["idle", "happy", "thinking", "talking", "sad", "surprised", "sleepy", "love", "angry", "working", "music", "sleep", "pet"]
BAUD = 115200
PROBE_PORTS_HINT = ("USB", "CP210", "CH34", "Silicon Labs", "JTAG")


def candidate_ports():
    out = []
    for p in serial.tools.list_ports.comports():
        desc = (p.description or "") + " " + (p.hwid or "")
        if "Bluetooth" in desc or "BTHENUM" in desc:
            continue
        if any(h.lower() in desc.lower() for h in PROBE_PORTS_HINT):
            out.append(p)
    return out


def open_port(port):
    s = serial.Serial(port, BAUD, timeout=0.6)
    # DTR/RTS'i sürme: ESP32-S3 USB-CDC'de reset tetiklenmesin
    s.dtr = False
    s.rts = False
    time.sleep(0.2)
    s.reset_input_buffer()
    return s


def send(s, text, wait=0.8):
    s.write((text + "\n").encode("ascii", errors="replace"))
    s.flush()
    end = time.time() + wait
    buf = b""
    while time.time() < end:
        buf += s.read(256)
        if b"\n" in buf and (b"OK" in buf or b"ERR" in buf or b"PONG" in buf or b"mood=" in buf):
            break
    return buf.decode("ascii", errors="replace").strip()


def find_face(explicit=None):
    ports = [explicit] if explicit else [p.device for p in candidate_ports()]
    for port in ports:
        try:
            s = open_port(port)
            reply = send(s, "PING", wait=1.0)
            s.close()
            if "PONG" in reply:
                return port
        except (serial.SerialException, OSError):
            continue
    return None


def with_face(port_arg, fn):
    port = find_face(port_arg)
    if not port:
        print("ESP bulunamadı. ESP32-S3 USB'ye takılı mı? `face.py ports` ile kontrol et.")
        return 2
    s = open_port(port)
    try:
        return fn(s, port)
    finally:
        s.close()


def daemon(msg):
    """Companion servisi çalışıyorsa komutu ona ilet (port serviste açık kalır)."""
    import json
    import socket
    try:
        with socket.create_connection(("127.0.0.1", 47811), timeout=0.8) as c:
            c.sendall((json.dumps(msg) + "\n").encode())
            c.settimeout(2.0)
            return json.loads(c.recv(2048).decode())
    except (OSError, ValueError):
        return None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("ports")
    sub.add_parser("ping")
    sub.add_parser("status")
    sub.add_parser("demo")
    m = sub.add_parser("mood")
    m.add_argument("name", choices=MOODS)
    sy = sub.add_parser("say")
    sy.add_argument("text")
    t = sub.add_parser("tired")
    t.add_argument("level", type=int, choices=[0, 1, 2, 3])
    sub.add_parser("touch")
    sub.add_parser("daemon-status")
    sub.add_parser("daemon-stop")
    a = ap.parse_args()

    if a.cmd == "daemon-status":
        print(daemon({"cmd": "status"}) or "servis çalışmıyor")
        return 0
    if a.cmd == "tired":
        print(daemon({"cmd": "tired", "level": a.level}) or "servis çalışmıyor")
        return 0
    if a.cmd == "touch":
        print(daemon({"cmd": "touch"}) or "servis çalışmıyor")
        return 0
    if a.cmd == "daemon-stop":
        print(daemon({"cmd": "stop"}) or "servis çalışmıyor")
        return 0
    if not a.port:  # servis varsa ona yönlendir
        if a.cmd in ("ping", "status") and (r := daemon({"cmd": "status"})):
            print(r)
            return 0 if r.get("connected") else 2
        if a.cmd == "mood" and (r := daemon({"cmd": "mood", "name": a.name})):
            print(r)
            return 0
        if a.cmd == "say" and (r := daemon({"cmd": "say", "text": a.text})):
            print(r)
            return 0
        if a.cmd == "demo" and daemon({"cmd": "status"}):
            for mood in MOODS:
                print(mood, daemon({"cmd": "mood", "name": mood}))
                time.sleep(2.5)
            daemon({"cmd": "mood", "name": "idle"})
            return 0

    if a.cmd == "ports":
        for p in serial.tools.list_ports.comports():
            print(f"{p.device}\t{p.description}\t{p.hwid}")
        return 0

    if a.cmd == "ping":
        return with_face(a.port, lambda s, port: (print(f"{port}: {send(s, 'PING')}"), 0)[1])

    if a.cmd == "status":
        return with_face(a.port, lambda s, port: (print(send(s, "STATUS")), 0)[1])

    if a.cmd == "mood":
        return with_face(a.port, lambda s, port: (print(send(s, f"MOOD {a.name}")), 0)[1])

    if a.cmd == "say":
        text = a.text.encode("ascii", errors="replace").decode("ascii")[:21]
        return with_face(a.port, lambda s, port: (print(send(s, f"SAY {text}")), 0)[1])

    if a.cmd == "demo":
        def run(s, port):
            for mood in MOODS:
                print(send(s, f"MOOD {mood}"))
                time.sleep(2.5)
            send(s, "MOOD idle")
            return 0
        return with_face(a.port, run)

    return 1


if __name__ == "__main__":
    sys.exit(main())
