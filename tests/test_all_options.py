"""Every menu option and every toolbar button: run it with the dialogs cancelled and again with the dialogs accepted
(defaults, files going to a temp folder). Nothing may raise, and the app must still respond afterwards."""
import os
import sys
import tempfile
import time
import traceback

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import pymupdf  # noqa: E402
from PySide6.QtWidgets import (QApplication, QDialog, QFileDialog, QInputDialog, QMessageBox, QMenu,  # noqa: E402
                               QToolButton)

import app as appmod  # noqa: E402

TMP = tempfile.mkdtemp(prefix="alloptions_")
SRC = os.path.join(TMP, "src.pdf")
d = pymupdf.open()
for i in range(4):
    pg = d.new_page()
    pg.insert_text((72, 100), f"Page {i + 1} The quick brown fox jumps over the lazy dog", fontsize=14)
    pg.insert_text((72, 140), "Confidential agreement 4711", fontsize=12)
d.save(SRC)

app = appmod.SignerApp([])
app.setOrganizationName("PDFSigner-test")
app.setApplicationName("PDF Signer all options")
app.setStyle("Fusion")
w = appmod.MainWindow()
w.resize(1360, 860)
w.show()

errors = []
def _hook(t, v, tb):
    errors.append("".join(traceback.format_exception(t, v, tb)))
    if not mode.get('running'):
        print(errors[-1], flush=True)


sys.excepthook = _hook

mode = {"accept": False}
counter = {"n": 0}
outn = {"i": 0}


def out(ext=".pdf"):
    outn["i"] += 1
    return os.path.join(TMP, f"out{outn['i']}{ext}")


def fake_dlg_exec(self):
    counter["n"] += 1
    if mode["accept"] and counter["n"] <= 2:
        return QDialog.Accepted
    return QDialog.Rejected


QDialog.exec = fake_dlg_exec
QMessageBox.exec = lambda self: 0
QMessageBox.clickedButton = lambda self: next((b for b in self.buttons() if mode["accept"] and
                                               self.buttonRole(b) != QMessageBox.RejectRole), None)
for name, ret in (("question", QMessageBox.Yes), ("warning", QMessageBox.Ok), ("information", QMessageBox.Ok),
                  ("critical", QMessageBox.Ok)):
    setattr(QMessageBox, name, staticmethod(lambda *a, _r=ret, **k: _r if mode["accept"] else QMessageBox.Cancel))
QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (out() if mode["accept"] else "", ""))
QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (SRC if mode["accept"] else "", ""))
QFileDialog.getOpenFileNames = staticmethod(lambda *a, **k: ([SRC] if mode["accept"] else [], ""))
QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: (tempfile.mkdtemp(dir=TMP) if mode["accept"] else ""))
QInputDialog.getText = staticmethod(lambda *a, **k: ("Chapter" if mode["accept"] else "", mode["accept"]))
QInputDialog.getInt = staticmethod(lambda *a, **k: (1, mode["accept"]))


def pump(n=6):
    for _ in range(n):
        app.processEvents()
        time.sleep(0.01)


def fresh():
    w.open_pdf(SRC, banner=False, confirm=False)
    for _ in range(100):
        pump(2)
        if w.page_items and w.page_items[0].rendered_zoom is not None:
            break
    pump(10)


passed = failed = 0
results = []


def run(label, fn, accept):
    print('..', label, accept, flush=True)
    global passed, failed
    mode["accept"] = accept
    counter["n"] = 0
    errors.clear()
    try:
        fn()
        pump(25)
        w.set_tool("select")
        w.update_state()
        pump(3)
    except Exception:
        errors.append(traceback.format_exc())
    if errors:
        failed += 1
        results.append(f"FAIL  {label} [{'accept' if accept else 'cancel'}]\n{errors[0].strip().splitlines()[-1]}")
        print(results[-1])
    else:
        passed += 1


def menu_actions():
    found = []

    def walk(menu, path):
        for a in menu.actions():
            if a.isSeparator():
                continue
            if a.menu():
                walk(a.menu(), path + [a.text()])
            else:
                found.append((" ▸ ".join(path + [a.text().replace("&", "")]), a))

    for top in w.menuBar().actions():
        walk(top.menu(), [top.text().replace("&", "")])
    return found


SKIP = {"Help ▸ About PDF Signer", "File ▸ Page Setup…"}
SKIP_ACCEPT = {"Sign ▸ Add Token Driver…"}      # would load a random file as a hardware driver   # native modal windows that tests cannot dismiss
MENU_COUNT = 0
fresh()
all_menu = menu_actions()
for path, _ in all_menu:
    pass
print(f"{len(all_menu)} menu options found")
for accept in (False, True) if not os.environ.get("BUTTONS_ONLY") else ():
    for idx, (path, _) in enumerate(all_menu):
        if path in SKIP or "Close Document" in path or "Open Recent" in path or "Enter Full Screen" in path:
            continue
        if accept and path in SKIP_ACCEPT:
            continue
        if path.startswith("Sign ▸ Sign Document"):
            continue                              # needs a token: covered by test_sign / test_locked_sign
        fresh()
        w.go_to_page(1)
        act = [a for p, a in menu_actions() if p == path][0]
        if act.isEnabled():
            run(path, act.trigger, accept)
        else:
            run(path + " (disabled: skipped)", lambda: None, accept)

# every button in the toolbar, the header, the rail, the status bar and the mode tabs
fresh()
buttons = [b for b in w.findChildren(QToolButton) if b.isVisibleTo(w) or b in w.tool_buttons.values()]
print(f"{len(buttons)} toolbar/rail/header buttons found")
for accept in (False, True):
    for b in buttons:
        label = "button: " + (b.text() or b.toolTip() or b.objectName() or "?")[:50]
        if not b.isEnabled():
            continue
        fresh()

        def go(b=b):
            if b.menu() is not None:
                b.menu().popup(b.mapToGlobal(b.rect().center()))
                for a in b.menu().actions()[:2]:
                    if not a.isSeparator():
                        a.trigger()
                b.menu().hide()
            else:
                b.click()
        run(label, go, accept)

for key in ("comment", "edit", "forms", "sign", "protect"):
    fresh()
    run(f"mode tab {key}", w.mode_tabs[key].click, False)

print(f"\n{passed} passed, {failed} failed")
for r in results:
    print(r)
sys.stdout.flush()
os._exit(1 if failed else 0)
