#!/usr/bin/env python3
"""Hermes hook'larını kaydeder ve onay listesine ekler. Kullanım: python install_hooks.py [--dry-run]
Önce config.yaml'ı yedekler. Hermes kurulu olmalı (`hermes` komutu PATH'te)."""
import json, os, shutil, subprocess, sys, time
from pathlib import Path

root = Path(__file__).resolve().parent
hook = (root / "host" / "face_hook.py").as_posix()
py = Path(sys.executable).as_posix()
cmd = f"{py} {hook}"
events = ["pre_llm_call", "pre_tool_call", "post_tool_call", "on_stream_start",
          "post_llm_call", "api_request_error", "on_session_start", "post_api_request"]
dry = "--dry-run" in sys.argv
home = Path(os.environ.get("HERMES_HOME") or (Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local/share")) / "hermes"))
cfg = home / "config.yaml"
print("hermes home:", home, "| komut:", cmd)
if dry:
    sys.exit(0)
if cfg.exists():
    shutil.copy(cfg, root / "backup" / f"config.yaml.{int(time.time())}.bak") if (root / "backup").mkdir(exist_ok=True) is None else None
for ev in events:
    value = json.dumps([{"command": cmd, "timeout": 8}])
    subprocess.run(["hermes", "config", "set", f"hooks.{ev}", value, "--force"], check=True)
allow = home / "shell-hooks-allowlist.json"
data = json.loads(allow.read_text(encoding="utf-8")) if allow.exists() else {"approvals": []}
have = {(a["event"], a["command"]) for a in data["approvals"]}
for ev in events:
    if (ev, cmd) not in have:
        data["approvals"].append({"event": ev, "command": cmd})
allow.write_text(json.dumps(data, indent=2), encoding="utf-8")
subprocess.run(["hermes", "hooks", "doctor"])
