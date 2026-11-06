#!/usr/bin/env python3
"""Spotify gözcüsü: Hermes'in KENDİ venv Python'u ile çalışır.

Hermes'in Spotify eklentisini (SpotifyClient) kullanır; token yenilemeyi Hermes yapar,
bu betik token'a dokunmaz/yazdırmaz. Çalan şarkıyı ../spotify_status.json dosyasına yazar.
Yüz servisi (127.0.0.1:47811) kapanırsa kendiliğinden çıkar.

Çalıştırma (face_daemon başlatır): <hermes-venv-python> spotify_probe.py
"""
import glob
import importlib.util
import json
import os
import socket
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(HERE), "spotify_status.json")
CMD = os.path.join(os.path.dirname(HERE), "spotify_cmd.json")
POLL = 10


def daemon_alive():
    try:
        socket.create_connection(("127.0.0.1", 47811), timeout=0.5).close()
        return True
    except OSError:
        return False


def write(obj):
    obj["ts"] = time.time()
    tmp = OUT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f)
    os.replace(tmp, OUT)


def load_client():
    home = os.environ.get("HERMES_HOME") or os.path.expandvars(r"%LOCALAPPDATA%\hermes")
    pats = glob.glob(os.path.join(home, "installs", "*", "environments", "*", "workspace", "plugin-sources", "spotify-*"))
    for d in pats:
        if os.path.exists(os.path.join(d, "spotify_client.py")):
            ws = os.path.dirname(os.path.dirname(d))
            if ws not in sys.path:
                sys.path.insert(0, ws)
            spec = importlib.util.spec_from_file_location(
                "hermes_spotify_plugin", os.path.join(d, "__init__.py"),
                submodule_search_locations=[d])
            mod = importlib.util.module_from_spec(spec)
            sys.modules["hermes_spotify_plugin"] = mod
            spec.loader.exec_module(mod)
            client_mod = importlib.import_module("hermes_spotify_plugin.spotify_client")
            return client_mod.SpotifyClient()
    raise RuntimeError("spotify eklentisi bulunamadı")


def poll(client):
    try:
        st = client.get_currently_playing() or {}
        item = st.get("item") or {}
        artists = ", ".join(a.get("name", "") for a in item.get("artists", []))
        write({"playing": bool(st.get("is_playing")) and bool(item),
               "title": item.get("name", ""), "artist": artists})
    except Exception as e:
        write({"playing": False, "error": f"{type(e).__name__}: {e}"[:200]})


def run_command(client, last_id):
    """spotify_cmd.json: {"id": n, "cmd": "next"|"toggle"} - id değişince bir kez çalıştır."""
    try:
        with open(CMD, encoding="utf-8") as f:
            c = json.load(f)
    except (OSError, ValueError):
        return last_id
    if c.get("id") == last_id or time.time() - c.get("ts", 0) > 15:
        return c.get("id", last_id)
    try:
        if c.get("cmd") == "next":
            client.request("POST", "/me/player/next")
        elif c.get("cmd") == "toggle":
            st = client.get_currently_playing() or {}
            if st.get("is_playing"):
                client.request("PUT", "/me/player/pause")
            else:
                client.request("PUT", "/me/player/play")
    except Exception as e:
        write({"playing": False, "error": f"cmd {c.get('cmd')}: {type(e).__name__}: {e}"[:200]})
    return c.get("id")


def main():
    try:
        client = load_client()
    except Exception as e:
        write({"playing": False, "error": f"load: {e!r}"[:200]})
        return 1
    last_id, last_poll, last_alive = None, 0.0, time.time()
    try:
        with open(CMD, encoding="utf-8") as f:  # açılışta eski komutu yeniden çalıştırma
            last_id = json.load(f).get("id")
    except (OSError, ValueError):
        pass
    while True:
        now = time.time()
        if now - last_alive > 5:
            if not daemon_alive():
                return 0
            last_alive = now
        new_id = run_command(client, last_id)
        if new_id != last_id:
            last_id, last_poll = new_id, 0.0  # komuttan sonra durumu hemen yenile
            time.sleep(0.8)
        if now - last_poll >= POLL:
            poll(client)
            last_poll = now
        time.sleep(0.4)


if __name__ == "__main__":
    sys.exit(main())
