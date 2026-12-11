"""Fidget Stock - PC side.

Keeps the stock list in data/stock.json and serves it on port 8766:
  * http://localhost:8766/ is the stock list in the PC's browser.
  * The phone app (APK) syncs to http://<pc-ip>:8766/api/sync over home Wi-Fi,
    sending the code shown in the window in an X-Key header.

Changes arrive as small operations (add / delta / edit / del), each with a unique id,
so a change resent after a dropped connection is only applied once, and +/- taps made on
the phone and the PC at the same time both count.
"""
import base64
import json
import re
import os
import secrets
import shutil
import socket
import sys
import threading
import time
import tkinter as tk
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PORT = 8766
HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
STOCK = DATA / "stock.json"
CONFIG = DATA / "config.json"
BACKUPS = DATA / "backups"
PHOTOS = DATA / "photos"
STATIC = {"/": "index.html", "/index.html": "index.html", "/manifest.webmanifest": "manifest.webmanifest"}
TYPES = {".html": "text/html; charset=utf-8", ".png": "image/png", ".webmanifest": "application/manifest+json"}
SEEN_MAX = 20000

DATA.mkdir(exist_ok=True)
BACKUPS.mkdir(exist_ok=True)
PHOTOS.mkdir(exist_ok=True)
LOCK = threading.Lock()
last_phone = {"t": 0}


def load_key():
    try:
        return json.loads(CONFIG.read_text())["key"]
    except Exception:
        key = "".join(secrets.choice("ABCDEFGHJKMNPQRSTUVWXYZ23456789") for _ in range(6))
        CONFIG.write_text(json.dumps({"key": key}))
        return key


KEY = load_key()


def load_stock():
    try:
        d = json.loads(STOCK.read_text(encoding="utf-8"))
        d.setdefault("items", {})
        d.setdefault("seen", [])
        return d
    except FileNotFoundError:
        return {"items": {}, "seen": []}


def save_stock(d):
    today = BACKUPS / f"stock-{datetime.now():%Y-%m-%d}.json"
    if STOCK.exists() and not today.exists():
        shutil.copy2(STOCK, today)
        old = sorted(BACKUPS.glob("stock-*.json"))[:-60]
        for f in old:
            f.unlink(missing_ok=True)
    tmp = STOCK.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, STOCK)


def as_int(v, default=0):
    try:
        return max(0, int(float(v)))
    except Exception:
        return default


def clean(d, old=None):
    o = dict(old or {})
    for k, n in (("name", 60), ("cat", 40), ("type", 30), ("ph", 40)):
        if k in d:
            o[k] = str(d[k])[:n]
    for k in ("qty", "low"):
        if k in d:
            o[k] = as_int(d[k])
    o.setdefault("name", "Unnamed")
    o.setdefault("cat", "Other")
    o.setdefault("qty", 0)
    o.setdefault("low", 3)
    return o


def apply_ops(ops):
    with LOCK:
        d = load_stock()
        items, seen = d["items"], d["seen"]
        seen_set = set(seen)
        changed = False
        for o in ops if isinstance(ops, list) else []:
            if not isinstance(o, dict):
                continue
            oid, t, iid = str(o.get("oid", "")), o.get("t"), str(o.get("id", ""))[:80]
            if not oid or not iid or oid in seen_set:
                continue
            now = int(time.time() * 1000)
            at = o.get("at") if isinstance(o.get("at"), (int, float)) and 1.6e12 < o.get("at") <= now + 86400000 else now
            data = o.get("data") if isinstance(o.get("data"), dict) else {}
            if t == "add":
                items[iid] = clean(data)
            elif t == "delta" and iid in items:
                items[iid]["qty"] = max(0, as_int(items[iid].get("qty")) + int(o.get("d") or 0))
            elif t == "edit":
                items[iid] = clean(data, items.get(iid))
            elif t == "del":
                items.pop(iid, None)
            elif t == "photo":
                if iid not in items:
                    continue
                v = str(o.get("v") or "")[:40]
                img = str(o.get("img") or "")
                f = photo_path(iid)
                if v and img.startswith("data:image/jpeg;base64,"):
                    try:
                        raw = base64.b64decode(img.split(",", 1)[1])
                    except Exception:
                        continue
                    if len(raw) > 3_000_000 or raw[:2] != bytes([0xFF, 0xD8]):
                        continue
                    f.write_bytes(raw)
                    items[iid]["ph"] = v
                elif not v:
                    items[iid].pop("ph", None)
                else:
                    continue
            else:
                continue
            if iid in items:
                items[iid]["at"] = at
            seen.append(oid)
            seen_set.add(oid)
            changed = True
        if changed:
            d["seen"] = seen[-SEEN_MAX:]
            save_stock(d)
        return items


def photo_path(iid):
    return PHOTOS / (re.sub(r"[^A-Za-z0-9_-]", "_", iid)[:80] + ".jpg")


def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def local(self):
        return self.client_address[0] in ("127.0.0.1", "::1")

    def send(self, code, body, ctype="application/json"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/api/info":
            if not self.local():
                return self.send(403, {"error": "forbidden"})
            return self.send(200, {"addr": f"{lan_ip()}:{PORT}", "key": KEY})
        if path.startswith("/photo/") and path.endswith(".jpg"):
            if not self.local() and self.headers.get("X-Key", "").strip().upper() != KEY:
                return self.send(403, {"error": "wrong code"})
            from urllib.parse import unquote
            f = photo_path(unquote(path[7:-4]))
            if not f.is_file():
                return self.send(404, b"Not found", "text/plain")
            return self.send(200, f.read_bytes(), "image/jpeg")
        name = STATIC.get(path)
        if not name and path.startswith("/icons/") and path.count("/") == 2 and path.endswith(".png"):
            name = path[1:]
        f = HERE / name if name else None
        if not f or not f.is_file():
            return self.send(404, b"Not found", "text/plain")
        self.send(200, f.read_bytes(), TYPES.get(f.suffix, "application/octet-stream"))

    def do_POST(self):
        if self.path.split("?")[0] != "/api/sync":
            return self.send(404, {"error": "not found"})
        if not self.local() and self.headers.get("X-Key", "").strip().upper() != KEY:
            return self.send(403, {"error": "wrong code"})
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(min(n, 5_000_000)) or b"{}")
        except Exception:
            return self.send(400, {"error": "bad request"})
        items = apply_ops(body.get("ops", []))
        if not self.local():
            last_phone["t"] = time.time()
        self.send(200, {"items": items, "now": int(time.time() * 1000)})


def main():
    try:
        server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    except OSError:
        # Already running: just open the stock list.
        webbrowser.open(f"http://localhost:{PORT}/")
        return
    threading.Thread(target=server.serve_forever, daemon=True).start()

    root = tk.Tk()
    root.title("Fidget Stock")
    root.configure(bg="#ffe4ee")
    root.resizable(False, False)
    ico = HERE / "fidget_stock.ico"
    if ico.exists():
        try:
            root.iconbitmap(str(ico))
        except Exception:
            pass
    ink, soft, berry = "#3a1830", "#8a5a78", "#c2185b"
    tk.Label(root, text="Fidget Stock", font=("Segoe UI", 20, "bold"), bg="#ffe4ee", fg=ink).pack(padx=24, pady=(18, 2), anchor="w")
    tk.Label(root, text="Keep this open so your phone can sync.\nOn the phone: Computer link → type these in once.",
             font=("Segoe UI", 10), bg="#ffe4ee", fg=soft, justify="left").pack(padx=24, anchor="w")
    box = tk.Frame(root, bg="white")
    box.pack(padx=24, pady=12, fill="x")
    addr_var = tk.StringVar(value=f"{lan_ip()}:{PORT}")
    for label, var in (("PC address", addr_var), ("Code", tk.StringVar(value=KEY))):
        tk.Label(box, text=label, font=("Segoe UI", 10, "bold"), bg="white", fg=soft).pack(padx=14, pady=(10, 0), anchor="w")
        tk.Entry(box, textvariable=var, font=("Segoe UI", 18, "bold"), fg=ink, relief="flat", bd=0,
                 readonlybackground="white", state="readonly", width=20).pack(padx=14, pady=(0, 6), anchor="w")
    status = tk.Label(root, text="", font=("Segoe UI", 10), bg="#ffe4ee", fg=soft)
    status.pack(padx=24, anchor="w")
    tk.Button(root, text="Open stock list", font=("Segoe UI", 12, "bold"), bg=berry, fg="white", relief="flat",
              activebackground="#a3134c", activeforeground="white", padx=16, pady=6,
              command=lambda: webbrowser.open(f"http://localhost:{PORT}/")).pack(padx=24, pady=(10, 20), anchor="w")

    def tick():
        addr_var.set(f"{lan_ip()}:{PORT}")
        t = last_phone["t"]
        status.config(text="Phone last synced: " + (datetime.fromtimestamp(t).strftime("%a %d %b, %I:%M %p") if t else "not yet this session"))
        root.after(5000, tick)

    tick()
    if "--no-browser" not in sys.argv:
        webbrowser.open(f"http://localhost:{PORT}/")
    root.mainloop()
    server.shutdown()


if __name__ == "__main__":
    main()
