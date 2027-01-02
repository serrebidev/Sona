#!/usr/bin/env python3
"""checks/terminal-window-test.py: Sona Terminal (sona-tools/sona-terminal),
tested on a hidden display:
  - launches with --working-directory, --title, and -- command;
  - verifies StartupWMClass sona-terminal and custom title;
  - verifies the command actually runs in the requested working directory;
  - verifies every menu bar menu has unique mnemonics;
  - tests New Tab (Control+Shift+T), Bigger Text, Reset Text Size, Close Tab
    (Control+Shift+W), and Quit (Control+Shift+Q).

    dbus-run-session -- PYTHON checks/terminal-window-test.py SONA XVFB XDOTOOL WORK
"""

import importlib.machinery
import importlib.util
import json
import os
import re
import signal
import subprocess
import sys
import time

if sys.argv[1] == "--inside":
    SONA = sys.argv[2]
    sys.dont_write_bytecode = True
    loader = importlib.machinery.SourceFileLoader("sona_terminal", os.path.join(SONA, "sona-tools", "sona-terminal"))
    tm = importlib.util.module_from_spec(importlib.util.spec_from_loader("sona_terminal", loader))
    loader.exec_module(tm)

    REPORT = os.environ["REPORT"]

    def note(kind, data):
        with open(REPORT, "a", encoding="utf-8") as f:
            f.write(f"{kind} {json.dumps(data)}\n")

    orig_announce = tm.TerminalWindow.announce

    def patched_announce(self, text):
        note("said", text)
        orig_announce(self, text)

    tm.TerminalWindow.announce = patched_announce

    orig_build = tm.TerminalWindow._build_menus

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

    tm.TerminalWindow._build_menus = patched_build

    sys.argv = ["sona-terminal", *sys.argv[3:]]
    sys.exit(tm.main())

SONA, XVFB, XDOTOOL, WORK = sys.argv[1:5]
HOME = os.path.join(WORK, "home")
TARGET_DIR = os.path.join(HOME, "ProjectDir")
RUN = os.path.join(WORK, "run")
REPORT = os.path.join(WORK, "report")
PWD_OUT = os.path.join(WORK, "pwd.txt")
os.makedirs(TARGET_DIR, exist_ok=True)
os.makedirs(RUN, mode=0o700, exist_ok=True)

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
            time.sleep(0.2)

    def windows(pattern="My Term"):
        return xdo("search", "--onlyvisible", "--name", pattern)

    env = {
        **X,
        "PATH": os.environ.get("PATH", ""),
        "HOME": HOME,
        "SHELL": "/bin/sh",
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
    log_path = os.path.join(WORK, "terminal.log")
    log = open(log_path, "w", encoding="utf-8")
    proc = subprocess.Popen(
        [sys.executable, __file__, "--inside", SONA,
         f"--working-directory={TARGET_DIR}", "--title", "My Term",
         "--", "sh", "-c", f"pwd > {PWD_OUT}; sleep 30"],
        env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
    )
    started.append(proc)

    wids = wait(lambda: windows("^My Term$"), 20)
    check(bool(wids), "opens with custom --title")
    check(bool(xdo("search", "--onlyvisible", "--class", "^sona-terminal$")),
          "window has StartupWMClass sona-terminal")
    check(wait(lambda: read(PWD_OUT).strip() == TARGET_DIR, 10),
          "command ran in --working-directory", read(PWD_OUT).strip())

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

        # Bigger text and Reset text size
        key("ctrl+equal")
        check(wait(lambda: any("Text size 115 percent." in s for s in notes("said"))),
              "Control+Equal enlarges text", notes("said")[-3:])
        key("ctrl+0")
        check(wait(lambda: any("Text size 100 percent." in s for s in notes("said"))),
              "Control+0 resets text size", notes("said")[-3:])

        # New tab and close tab
        key("ctrl+shift+T")
        check(wait(lambda: any("Tab 2 of 2." in s for s in notes("said"))),
              "Control+Shift+T opens a second tab", notes("said")[-3:])
        key("ctrl+shift+W")
        check(wait(lambda: any("Tab closed." in s for s in notes("said"))),
              "Control+Shift+W closes the tab", notes("said")[-3:])

        # Quit cleanly
        key("ctrl+shift+Q")
        check(wait(lambda: proc.poll() is not None, 8), "Control+Shift+Q closes Sona Terminal cleanly")

    log.close()
    err_lines = [ln for ln in read(log_path).splitlines() if "Traceback" in ln or "CRITICAL" in ln]
    check(not err_lines, "no Python tracebacks or GTK critical errors", err_lines[:4])
finally:
    for p in reversed(started):
        stop(p)

print(f"\n{len(failures)} failed" if failures else "\nall passed")
sys.exit(1 if failures else 0)
