#!/usr/bin/env python3
"""checks/pictures-window-test.py: Sona Picture Viewer (sona-tools/sona-pictures),
tested with real keyboard input on a hidden display:
  - opens a real PNG image with StartupWMClass sona-pictures and announces dimensions;
  - every menu bar menu has unique mnemonics;
  - Right/Left arrows step between sibling images in the folder;
  - Rotate Right (Control+R), Zoom In, Fit to Window (Control+0);
  - Picture Details (Alt+Enter);
  - OCR (Control+T) with a stand-in tesseract opens a readable text dialog.

    dbus-run-session -- PYTHON checks/pictures-window-test.py SONA XVFB XDOTOOL WORK
"""

import importlib.machinery
import importlib.util
import json
import os
import re
import signal
import struct
import subprocess
import sys
import time
import zlib

if sys.argv[1] == "--inside":
    SONA = sys.argv[2]
    sys.dont_write_bytecode = True
    loader = importlib.machinery.SourceFileLoader("sona_pictures", os.path.join(SONA, "sona-tools", "sona-pictures"))
    pv = importlib.util.module_from_spec(importlib.util.spec_from_loader("sona_pictures", loader))
    loader.exec_module(pv)

    REPORT = os.environ["REPORT"]

    def note(kind, data):
        with open(REPORT, "a", encoding="utf-8") as f:
            f.write(f"{kind} {json.dumps(data)}\n")

    orig_announce = pv.PictureWindow.announce

    def patched_announce(self, text):
        note("said", text)
        orig_announce(self, text)

    pv.PictureWindow.announce = patched_announce

    orig_build = pv.PictureWindow._build_menus

    def patched_build(self):
        orig_build(self)
        menus = {}
        for top in self.menubar.get_children():
            sub = top.get_submenu()
            if sub:
                menus[top.get_label()] = [
                    it.get_label() for it in sub.get_children()
                    if hasattr(it, "get_label") and it.get_label()
                ]
        note("menus", menus)

    pv.PictureWindow._build_menus = patched_build

    sys.argv = ["sona-pictures", *sys.argv[3:]]
    sys.exit(pv.main())


def write_png(path, width, height, rgb=(40, 120, 200)):
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xffffffff)

    raw = b"".join(b"\x00" + bytes(rgb) * width for _ in range(height))
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(png)


SONA, XVFB, XDOTOOL, WORK = sys.argv[1:5]
HOME = os.path.join(WORK, "home")
BIN = os.path.join(WORK, "bin")
RUN = os.path.join(WORK, "run")
REPORT = os.path.join(WORK, "report")
os.makedirs(HOME, exist_ok=True)
os.makedirs(BIN, exist_ok=True)
os.makedirs(RUN, mode=0o700, exist_ok=True)

# Stand-in tesseract for OCR test
tess_path = os.path.join(BIN, "tesseract")
with open(tess_path, "w", encoding="utf-8") as f:
    f.write(f"#!{sys.executable}\nprint('Hello from Sona OCR test')\n")
os.chmod(tess_path, 0o755)

img1 = os.path.join(HOME, "alpha.png")
img2 = os.path.join(HOME, "beta.png")
write_png(img1, 120, 80, (200, 40, 40))
write_png(img2, 64, 96, (40, 200, 40))

failures = []
started = []


def check(ok, what, got=None):
    if ok:
        print(f"PASS {what}")
    else:
        failures.append(what)
        print(f"FAIL {what}" + ("" if got is None else f": {got!r}"))


def read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def notes(kind):
    out = []
    for ln in read(REPORT).splitlines():
        if ln.startswith(kind + " "):
            out.append(json.loads(ln[len(kind) + 1:]))
    return out


def wait(cond, seconds=10):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        got = cond()
        if got:
            return got
        time.sleep(0.1)
    return cond()


def stop(p):
    if p.poll() is None:
        try:
            p.send_signal(signal.SIGTERM)
            p.wait(timeout=3)
        except Exception:
            p.kill()


try:
    read_fd, write_fd = os.pipe()
    started.append(subprocess.Popen(
        [XVFB, "-displayfd", str(write_fd), "-screen", "0", "1280x900x24", "-nolisten", "tcp"],
        pass_fds=(write_fd,), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
    os.close(write_fd)
    with os.fdopen(read_fd) as f:
        number = f.readline().strip()
    assert number.isdigit() and (number != "0" or os.environ.get("NIX_BUILD_TOP")), number
    X = {"DISPLAY": f":{number}"}

    def xdo(*args):
        return subprocess.run([XDOTOOL, *args], env=X, capture_output=True, text=True).stdout.split()

    def key(*keys):
        for k in keys:
            subprocess.run([XDOTOOL, "key", "--clearmodifiers", k], env=X, check=False)
            time.sleep(0.15)

    def windows(pattern="Sona Picture Viewer"):
        return xdo("search", "--onlyvisible", "--name", pattern)

    env = {
        **X,
        "PATH": BIN + ":" + os.environ.get("PATH", ""),
        "HOME": HOME,
        "XDG_RUNTIME_DIR": RUN,
        "XDG_CONFIG_HOME": os.path.join(HOME, ".config"),
        "XDG_DATA_DIRS": os.environ.get("XDG_DATA_DIRS", ""),
        "DBUS_SESSION_BUS_ADDRESS": os.environ["DBUS_SESSION_BUS_ADDRESS"],
        "GI_TYPELIB_PATH": os.environ.get("GI_TYPELIB_PATH", ""),
        "REPORT": REPORT,
        "PYTHONDONTWRITEBYTECODE": "1",
        "NO_AT_BRIDGE": "1",
        "GDK_BACKEND": "x11",
        "GSETTINGS_BACKEND": "memory",
        "LANG": "C.UTF-8",
    }
    log_path = os.path.join(WORK, "pictures.log")
    log = open(log_path, "w", encoding="utf-8")
    proc = subprocess.Popen(
        [sys.executable, __file__, "--inside", SONA, img1],
        env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
    )
    started.append(proc)

    wids = wait(lambda: windows("^alpha\\.png - Sona Picture Viewer$"), 20)
    check(bool(wids), "opens first picture with expected title")
    check(bool(xdo("search", "--onlyvisible", "--class", "^sona-pictures$")),
          "window has StartupWMClass sona-pictures")
    check(wait(lambda: any("alpha.png, 120 by 80 pixels, 1 of 2." in s for s in notes("said"))),
          "announces image name, dimensions, and folder position", notes("said")[-3:])

    # Verify unique mnemonics in every menu bar menu
    all_menus = wait(lambda: notes("menus"), 5)
    check(bool(all_menus), "menu bar menus recorded")
    if all_menus:
        for menu_name, items in all_menus[-1].items():
            letters = [m.group(1).lower() for it in items for m in [re.search(r"_([A-Za-z0-9])", it)] if m]
            check(len(letters) == len(items) and len(letters) == len(set(letters)),
                  f"menu {menu_name} has unique mnemonics", (items, letters))

    if wids:
        xdo("windowfocus", "--sync", wids[-1])
        time.sleep(0.25)

        # Next and previous sibling images
        key("Right")
        check(wait(lambda: windows("^beta\\.png - Sona Picture Viewer$")),
              "Right arrow moves to beta.png")
        check(wait(lambda: any("beta.png, 64 by 96 pixels, 2 of 2." in s for s in notes("said"))),
              "announces second image dimensions and position", notes("said")[-3:])
        key("Left")
        check(wait(lambda: windows("^alpha\\.png - Sona Picture Viewer$")),
              "Left arrow returns to alpha.png")

        # Rotate and zoom
        key("ctrl+r")
        check(wait(lambda: any("Rotated right. Now at 90 degrees." in s for s in notes("said"))),
              "Control+R rotates right", notes("said")[-3:])
        key("ctrl+equal")
        check(wait(lambda: any("Zoom " in s for s in notes("said"))),
              "Control+Equal zooms in", notes("said")[-3:])
        key("ctrl+0")
        check(wait(lambda: any("Fit to window" in s for s in notes("said"))),
              "Control+0 fits to window", notes("said")[-3:])

        # Picture details dialog
        key("alt+Return")
        dwid = wait(lambda: windows("^Picture Details$"), 5)
        check(bool(dwid), "Alt+Enter opens Picture Details dialog")
        if dwid:
            xdo("windowfocus", "--sync", dwid[-1])
            key("Escape")
            wait(lambda: not windows("^Picture Details$"), 5)

        # OCR dialog
        xdo("windowfocus", "--sync", wids[-1])
        key("ctrl+t")
        owid = wait(lambda: windows("^Text in alpha\\.png$"), 8)
        check(bool(owid), "Control+T runs OCR and opens readable text dialog")
        if owid:
            xdo("windowfocus", "--sync", owid[-1])
            key("Escape")
            wait(lambda: not windows("^Text in alpha\\.png$"), 5)

        # Quit cleanly
        xdo("windowfocus", "--sync", wids[-1])
        key("ctrl+q")
        check(wait(lambda: proc.poll() is not None, 8), "Control+Q closes Sona Picture Viewer cleanly")

    log.close()
    err_lines = [ln for ln in read(log_path).splitlines() if "Traceback" in ln or "CRITICAL" in ln]
    check(not err_lines, "no Python tracebacks or GTK critical errors", err_lines[:4])
finally:
    for p in reversed(started):
        stop(p)

print(f"\n{len(failures)} failed" if failures else "\nall passed")
sys.exit(1 if failures else 0)
