#!/usr/bin/env python3
"""checks/documents-window-test.py: Sona Document Reader (sona-tools/sona-documents),
tested with a real multi-page PDF and real pdftotext on a hidden display:
  - opens a 3-page PDF with StartupWMClass sona-documents;
  - every menu bar menu has unique mnemonics;
  - Next Page (Control+Page_Down), Previous Page (Control+Page_Up);
  - Go to Page (Control+G) and Where Am I (Control+Shift+L);
  - cross-page Find (Control+F) jumps to the matching page;
  - Document Details (Alt+Enter);
  - remembers last page when reopening the same PDF.

    dbus-run-session -- PYTHON checks/documents-window-test.py SONA XVFB XDOTOOL WORK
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
    loader = importlib.machinery.SourceFileLoader("sona_documents", os.path.join(SONA, "sona-tools", "sona-documents"))
    doc = importlib.util.module_from_spec(importlib.util.spec_from_loader("sona_documents", loader))
    loader.exec_module(doc)

    REPORT = os.environ["REPORT"]

    def note(kind, data):
        with open(REPORT, "a", encoding="utf-8") as f:
            f.write(f"{kind} {json.dumps(data)}\n")

    orig_announce = doc.DocumentWindow.announce

    def patched_announce(self, text):
        note("said", text)
        orig_announce(self, text)

    doc.DocumentWindow.announce = patched_announce

    orig_build = doc.DocumentWindow._build_menus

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

    doc.DocumentWindow._build_menus = patched_build

    sys.argv = ["sona-documents", *sys.argv[3:]]
    sys.exit(doc.main())


def write_sample_pdf(path, page_texts):
    """Write a minimal valid multi-page PDF 1.4 readable by poppler pdftotext."""
    objects = []
    # 1: Catalog, 2: Pages, 3: Font
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    kids = " ".join(f"{4 + i * 2} 0 R" for i in range(len(page_texts)))
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(page_texts)} >>".encode("ascii"))
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    for i, text in enumerate(page_texts):
        page_num = 4 + i * 2
        content_num = page_num + 1
        escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream = f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode("ascii")
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_num} 0 R >>".encode("ascii")
        )
        objects.append(
            f"<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"\nendstream"
        )
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for idx, obj in enumerate(objects, 1):
        offsets.append(len(out))
        out.extend(f"{idx} 0 obj\n".encode("ascii"))
        out.extend(obj)
        out.extend(b"\nendobj\n")
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii"))
    with open(path, "wb") as f:
        f.write(out)


SONA, XVFB, XDOTOOL, WORK = sys.argv[1:5]
HOME = os.path.join(WORK, "home")
RUN = os.path.join(WORK, "run")
REPORT = os.path.join(WORK, "report")
os.makedirs(HOME, exist_ok=True)
os.makedirs(RUN, mode=0o700, exist_ok=True)

pdf_path = os.path.join(HOME, "manual.pdf")
write_sample_pdf(pdf_path, ["First page alpha content", "Second page beta keyword", "Third page gamma ending"])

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

    def type_text(text):
        subprocess.run([XDOTOOL, "type", "--clearmodifiers", "--delay", "25", text], env=X, check=False)
        time.sleep(0.15)

    def windows(pattern="Sona Document Reader"):
        return xdo("search", "--onlyvisible", "--name", pattern)

    env = {
        **X,
        "PATH": os.environ.get("PATH", ""),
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
    log_path = os.path.join(WORK, "documents.log")
    log = open(log_path, "w", encoding="utf-8")

    def launch():
        p = subprocess.Popen(
            [sys.executable, __file__, "--inside", SONA, pdf_path],
            env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
        )
        started.append(p)
        return p

    proc = launch()
    wids = wait(lambda: windows("^manual\\.pdf \\(Page 1 of 3\\) - Sona Document Reader$"), 20)
    check(bool(wids), "opens 3-page PDF on page 1")
    check(bool(xdo("search", "--onlyvisible", "--class", "^sona-documents$")),
          "window has StartupWMClass sona-documents")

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

        # Next and Previous page
        key("ctrl+Next")
        check(wait(lambda: windows("^manual\\.pdf \\(Page 2 of 3\\) - Sona Document Reader$")),
              "Control+Page_Down advances to page 2")
        key("ctrl+Prior")
        check(wait(lambda: windows("^manual\\.pdf \\(Page 1 of 3\\) - Sona Document Reader$")),
              "Control+Page_Up returns to page 1")

        # Go to Page 3
        key("ctrl+g")
        gwid = wait(lambda: windows("^Go to Page$"), 5)
        check(bool(gwid), "Control+G opens Go to Page dialog")
        if gwid:
            xdo("windowfocus", "--sync", gwid[-1])
            type_text("3")
            key("Return")
            wait(lambda: not windows("^Go to Page$"), 5)
        check(wait(lambda: windows("^manual\\.pdf \\(Page 3 of 3\\) - Sona Document Reader$")),
              "Go to Page moves to page 3")

        # Where Am I
        xdo("windowfocus", "--sync", wids[-1])
        key("ctrl+shift+L")
        check(wait(lambda: any("manual.pdf, page 3 of 3" in s for s in notes("said"))),
              "Where Am I announces page 3 of 3", notes("said")[-3:])

        # Cross-page Find jumps from page 3 to page 2
        key("ctrl+f")
        fwid = wait(lambda: windows("^Find$"), 5)
        check(bool(fwid), "Control+F opens Find dialog")
        if fwid:
            xdo("windowfocus", "--sync", fwid[-1])
            type_text("beta keyword")
            key("Return")
            wait(lambda: not windows("^Find$"), 5)
        check(wait(lambda: windows("^manual\\.pdf \\(Page 2 of 3\\) - Sona Document Reader$")),
              "cross-page Find jumps to page 2")
        check(wait(lambda: any("Found on page 2" in s for s in notes("said"))),
              "Find announces match on page 2", notes("said")[-3:])

        # Document Details
        xdo("windowfocus", "--sync", wids[-1])
        key("alt+Return")
        dwid = wait(lambda: windows("^Document Details$"), 5)
        check(bool(dwid), "Alt+Enter opens Document Details dialog")
        if dwid:
            xdo("windowfocus", "--sync", dwid[-1])
            key("Escape")
            wait(lambda: not windows("^Document Details$"), 5)

        # Quit cleanly and reopen to verify remembered page 2
        xdo("windowfocus", "--sync", wids[-1])
        key("ctrl+q")
        check(wait(lambda: proc.poll() is not None, 8), "Control+Q closes Sona Document Reader cleanly")

        proc2 = launch()
        wids2 = wait(lambda: windows("^manual\\.pdf \\(Page 2 of 3\\) - Sona Document Reader$"), 20)
        check(bool(wids2), "reopening remembers last reading page (page 2)")
        if wids2:
            xdo("windowfocus", "--sync", wids2[-1])
            key("ctrl+q")
            wait(lambda: proc2.poll() is not None, 8)

    log.close()
    err_lines = [ln for ln in read(log_path).splitlines() if "Traceback" in ln or "CRITICAL" in ln]
    check(not err_lines, "no Python tracebacks or GTK critical errors", err_lines[:4])
finally:
    for p in reversed(started):
        stop(p)

print(f"\n{len(failures)} failed" if failures else "\nall passed")
sys.exit(1 if failures else 0)
