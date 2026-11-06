#!/usr/bin/env python3
"""Hermes shell hook -> yüz servisi. Yalnız stdlib; hızlı ve hata vermez (stdout her zaman {}).

Hermes stdin'e JSON verir (hook_event_name, tool_name, extra{user_message, assistant_response}).
Servis çalışmıyorsa kendisi başlatır.
"""
import json
import os
import socket
import subprocess
import sys
import time

HOST, PORT = "127.0.0.1", 47811
HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable
PYW = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")


def send(msg, tries=1):
    for i in range(tries):
        try:
            with socket.create_connection((HOST, PORT), timeout=0.6) as s:
                s.sendall((json.dumps(msg) + "\n").encode())
                s.settimeout(1.0)
                return s.recv(256)
        except OSError:
            time.sleep(0.25)
    return None


def start_daemon():
    exe = PYW if os.path.exists(PYW) else PY
    flags = 0x00000008 | 0x00000200 | 0x08000000  # DETACHED | NEW_PROCESS_GROUP | NO_WINDOW
    subprocess.Popen([exe, os.path.join(HERE, "face_daemon.py")], creationflags=flags,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     close_fds=True)


def main():
    try:
        payload = json.load(sys.stdin)
    except Exception:
        payload = {}
    event = payload.get("hook_event_name", "")
    extra = payload.get("extra") or {}
    msg = None
    if event == "pre_llm_call":
        msg = {"cmd": "event", "event": "thinking", "text": str(extra.get("user_message") or "")[:400]}
    elif event in ("pre_tool_call", "post_tool_call"):
        msg = {"cmd": "event", "event": "working", "tool": payload.get("tool_name") or "tool"}
    elif event == "post_api_request":
        msg = {"cmd": "event", "event": "usage", "usage": extra.get("usage")}
    elif event == "on_stream_start":
        msg = {"cmd": "event", "event": "speaking"}
    elif event == "post_llm_call":
        msg = {"cmd": "event", "event": "done", "text": str(extra.get("assistant_response") or "")[:1500]}
    elif event == "api_request_error":
        msg = {"cmd": "event", "event": "error"}
    elif event == "on_session_start":
        msg = {"cmd": "event", "event": "start"}
    if msg:
        if send(msg) is None:
            try:
                start_daemon()
            except OSError:
                pass
            send(msg, tries=12)
    sys.stdout.write("{}\n")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        sys.stdout.write("{}\n")
        sys.exit(0)
