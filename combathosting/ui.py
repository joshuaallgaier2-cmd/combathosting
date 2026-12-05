"""CombatHosting window."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
import zipfile
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QSize, QRectF, QLockFile
from PySide6.QtGui import QColor, QPainter, QGuiApplication, QTextCursor, QKeyEvent
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QFrame, QLabel, QPushButton, QHBoxLayout, QVBoxLayout, QGridLayout,
    QStackedWidget, QScrollArea, QPlainTextEdit, QLineEdit, QListWidget, QTreeWidget, QTreeWidgetItem,
    QMessageBox, QInputDialog, QFileDialog, QDialog, QFormLayout, QComboBox, QSpinBox, QCheckBox, QRadioButton,
    QButtonGroup, QProgressBar, QMenu, QToolButton,
)

from . import __version__, APP_NAME, REPO_SLUG
from . import core
from .core import Server, fmt_size
from . import theme as T

PAGES = [("Server", "server"), ("Console", "console"), ("Players", "players"), ("Mods", "mods"),
         ("Options", "options"), ("Backups", "backups"), ("Files", "files"), ("App", "app")]
LIST_FILES = {"whitelist": "whitelist.json", "ops": "ops.json", "bans": "banned-players.json"}


def choice(parent, title, text, buttons, styles=None) -> int:
    """Message with custom buttons. Returns the clicked index or -1."""
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setText(text)
    box.setIcon(QMessageBox.Icon.NoIcon)
    btns = []
    for i, b in enumerate(buttons):
        pb = box.addButton(b, QMessageBox.ButtonRole.AcceptRole if i == 0 else QMessageBox.ButtonRole.RejectRole)
        if styles and i < len(styles) and styles[i]:
            pb.setObjectName(styles[i])
        elif i == 0:
            pb.setObjectName("primary")
        btns.append(pb)
    box.setDefaultButton(btns[0])
    box.exec()
    c = box.clickedButton()
    return btns.index(c) if c in btns else -1


def msg(parent, text, title=APP_NAME):
    choice(parent, title, text, ["OK"])


def card(title=None):
    f = QFrame(); f.setObjectName("card")
    lay = QVBoxLayout(f); lay.setContentsMargins(16, 14, 16, 14); lay.setSpacing(8)
    if title:
        t = QLabel(title.upper()); t.setObjectName("cardtitle"); lay.addWidget(t)
    return f, lay


def heading(text):
    l = QLabel(text); l.setObjectName("h1"); l.setFont(T.font(20, True)); return l


def muted(text=""):
    l = QLabel(text); l.setObjectName("muted"); l.setWordWrap(True); return l


def btn(text, kind=None, slot=None, tip=None):
    b = QPushButton(text)
    if kind:
        b.setObjectName(kind)
    if slot:
        b.clicked.connect(slot)
    if tip:
        b.setToolTip(tip)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


def repolish(w):
    w.style().unpolish(w); w.style().polish(w)


def choose_root(parent, first_run, current=""):
    d = QDialog(parent); d.setWindowTitle("Welcome to CombatHosting" if first_run else "CombatHosting folder")
    d.setMinimumWidth(560)
    v = QVBoxLayout(d); v.setContentsMargins(24, 20, 24, 20); v.setSpacing(12)
    top = QHBoxLayout(); lg = QLabel(); lg.setPixmap(T.logo_pixmap(56)); top.addWidget(lg)
    h = QLabel("Welcome to CombatHosting!" if first_run else "Change the CombatHosting folder"); h.setFont(T.font(16, True)); top.addWidget(h, 1)
    v.addLayout(top)
    v.addWidget(muted("Choose the folder where your servers will live. Each folder inside it is one server, named after the server "
                      "(for example CombatHosting/Survival and CombatHosting/Creative)."))
    row = QHBoxLayout(); e = QLineEdit(current or str(core.default_root())); row.addWidget(e, 1)

    def browse():
        p = QFileDialog.getExistingDirectory(d, "Choose (or create) a folder for your servers", e.text())
        if p:
            if Path(p).name != APP_NAME:
                p = str(Path(p) / APP_NAME)
            e.setText(p)
    row.addWidget(btn("Browse...", "ghost", browse)); v.addLayout(row)
    bl = QHBoxLayout(); bl.addWidget(btn("Use this folder", "primary", d.accept)); bl.addWidget(btn("Quit" if first_run else "Cancel", None, d.reject))
    bl.addStretch(); v.addLayout(bl)
    if d.exec() != QDialog.DialogCode.Accepted:
        return None
    p = e.text().strip()
    try:
        Path(p).mkdir(parents=True, exist_ok=True)
        return str(Path(p).resolve())
    except Exception as ex:
        msg(parent, f"Couldn't create that folder: {ex}")
        return None


class NewServerDialog(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.root = win.cfg.root_folder
        self.result_dir = None
        self.prog = None
        self.setWindowTitle("New server")
        self.setMinimumWidth(620)
        v = QVBoxLayout(self); v.setContentsMargins(24, 20, 24, 20); v.setSpacing(10)
        v.addWidget(heading("New server"))
        form = QFormLayout(); form.setHorizontalSpacing(18); form.setVerticalSpacing(10)
        n, nm = 1, "My Server"
        while (Path(self.root) / nm).exists():
            n += 1; nm = f"My Server {n}"
        self.name = QLineEdit(nm); form.addRow("Server name", self.name)
        sw = QHBoxLayout(); self.van = QRadioButton("Vanilla"); self.fab = QRadioButton("Fabric (mods)"); self.van.setChecked(True)
        self.api = QCheckBox("Include Fabric API"); self.api.setChecked(True); self.api.setEnabled(False)
        g = QButtonGroup(self); g.addButton(self.van); g.addButton(self.fab)
        sw.addWidget(self.van); sw.addWidget(self.fab); sw.addSpacing(16); sw.addWidget(self.api); sw.addStretch()
        form.addRow("Software", sw)
        vr = QHBoxLayout(); self.ver = QComboBox(); self.ver.setEditable(True); self.ver.setMinimumWidth(200)
        self.snap = QCheckBox("Show snapshots"); vr.addWidget(self.ver); vr.addWidget(self.snap); vr.addStretch()
        form.addRow("Minecraft version", vr)
        tot = core.total_ram_gb()
        rr = QHBoxLayout(); self.ram = QSpinBox(); self.ram.setRange(1, max(2, tot - 2)); self.ram.setValue(max(1, min(4, tot - 4)))
        rr.addWidget(self.ram); rr.addWidget(muted(f"GB max. This computer has {tot} GB; 2-4 GB is plenty for a few friends.")); rr.addStretch()
        form.addRow("RAM", rr)
        self.seed = QLineEdit(); self.seed.setPlaceholderText("blank = random"); form.addRow("World seed", self.seed)
        pr = QHBoxLayout(); self.port = QSpinBox(); self.port.setRange(1, 65535); self.port.setValue(win.free_port())
        pr.addWidget(self.port); pr.addWidget(btn("Auto", "ghost", lambda: self.port.setValue(win.free_port())))
        pr.addWidget(muted("picked automatically: free and not used by your other servers")); pr.addStretch()
        form.addRow("Port", pr)
        v.addLayout(form)
        er = QHBoxLayout(); self.eula = QCheckBox("I accept the Minecraft EULA"); er.addWidget(self.eula)
        lk = QLabel('<a href="https://aka.ms/MinecraftEULA" style="color:%s">(read it)</a>' % T.ACCENT_L); lk.setOpenExternalLinks(True)
        er.addWidget(lk); er.addStretch(); v.addLayout(er)
        self.status = muted(""); v.addWidget(self.status)
        self.bar = QProgressBar(); self.bar.setVisible(False); v.addWidget(self.bar)
        bl = QHBoxLayout(); bl.addWidget(btn("Create server", "primary", self.start)); bl.addWidget(btn("Cancel", None, self.reject)); bl.addStretch()
        v.addLayout(bl)
        self.fab.toggled.connect(lambda c: (self.api.setEnabled(c), self.fill()))
        self.snap.toggled.connect(lambda _: self.fill())
        self.timer = QTimer(self); self.timer.timeout.connect(self.poll)
        QTimer.singleShot(50, self.fill)

    def fill(self):
        prev = self.ver.currentText()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            vs = core.fabric_versions(self.snap.isChecked()) if self.fab.isChecked() else core.mc_versions(self.snap.isChecked())
            self.ver.clear(); self.ver.addItems(vs)
            if prev in vs:
                self.ver.setCurrentText(prev)
            self.status.setText("")
        except Exception:
            self.status.setText("Couldn't load the version list (no internet?). You can type a version number.")
        finally:
            QApplication.restoreOverrideCursor()

    def options(self):
        """Validate the form. Returns the creation options or None."""
        name = self.name.text().strip()
        if not core.valid_server_name(name):
            return msg(self, "Use a name with letters, numbers, spaces, - or _ (up to 40 characters).")
        d = Path(self.root) / name
        if d.exists():
            return msg(self, f"There's already a folder called '{name}'. Pick another name.")
        ver = self.ver.currentText().strip()
        if not ver:
            return msg(self, "Choose a Minecraft version.")
        seed = self.seed.text().strip()
        if re.search(r"[^\x20-\x7E]", seed):
            return msg(self, "The seed can only use normal keyboard characters.")
        if not self.eula.isChecked():
            return msg(self, "You need to accept the Minecraft EULA to run a server. Tick the box (and read it with the link if you like).")
        port = self.port.value()
        why = core.port_problem(port, self.win.used_ports(None))
        if why:
            fp = core.next_free_port(port, self.win.used_ports(None))
            if choice(self, "Port is taken", f"{why}\n\nUse the free port {fp}, or go back and choose another one.",
                      [f"Use port {fp}", "Choose another port"]) != 0:
                return None
            port = fp; self.port.setValue(fp)
        ram = self.ram.value()
        return {"dir": str(d), "root": self.root, "version": ver, "fabric": self.fab.isChecked(), "fabric_api": self.api.isChecked(),
                "min_ram": min(2, ram), "max_ram": ram, "seed": seed, "port": port, "motd": name}

    def start(self):
        o = self.options()
        if not o:
            return
        for w in self.findChildren(QWidget):
            if w not in (self.status, self.bar):
                w.setEnabled(False)
        self.bar.setVisible(True); self.bar.setRange(0, 0)
        self.prog = {"status": "Starting...", "progress": -1, "done": False}
        self.dir = o["dir"]
        threading.Thread(target=core.create_server, args=(o, self.prog), daemon=True).start()
        self.timer.start(200)

    def poll(self):
        p = self.prog
        self.status.setText(str(p.get("status", "")))
        pr = p.get("progress", -1)
        if 0 <= pr <= 100:
            self.bar.setRange(0, 100); self.bar.setValue(pr)
        else:
            self.bar.setRange(0, 0)
        if p.get("done"):
            self.timer.stop()
            if p.get("error"):
                self.bar.setVisible(False); self.status.setText("Failed: " + p["error"])
                for w in self.findChildren(QWidget):
                    w.setEnabled(True)
                self.api.setEnabled(self.fab.isChecked())
                self.prog = None
            else:
                self.result_dir = self.dir
                if p.get("warn"):
                    msg(self, "The server was created, with one note:\n\n" + p["warn"])
                self.accept()

    def reject(self):
        if self.prog and not self.prog.get("done"):
            return
        super().reject()


class ImportDialog(QDialog):
    """Import a server folder: keep it in place or move it into the servers folder, and optionally choose its port."""

    def __init__(self, win, d: Path, root: Path, can_move: bool, existing, used: dict):
        super().__init__(win)
        self.win, self.d, self.root, self.used, self.existing = win, d, root, used, existing
        self.props = core.read_props(d)
        self.cur_port = core.parse_port(self.props.get("server-port", "25565")) or 25565
        self.running = bool(existing is not None and (existing.running or existing.external_pid))
        self.mode, self.port = "keep", None
        self.setWindowTitle("Import a server"); self.setMinimumWidth(600); self.setModal(True)
        v = QVBoxLayout(self); v.setContentsMargins(22, 20, 22, 18); v.setSpacing(12)
        h = QLabel(f"Import '{d.name}'"); h.setFont(T.font(16, True)); v.addWidget(h)
        v.addWidget(muted(str(d)))
        # --- where should it live
        c, l = card("Where should it live?")
        self.r_keep = QRadioButton("Keep it where it is"); self.r_keep.setChecked(True)
        l.addWidget(self.r_keep); l.addWidget(muted("CombatHosting uses the folder in place. Nothing is copied or moved."))
        self.r_move = QRadioButton("Move it into the CombatHosting servers folder")
        l.addWidget(self.r_move)
        l.addWidget(muted(f"The whole folder is moved to:\n{root / d.name}\nSo all your servers live in one place." if can_move
                          else "Not possible here: your servers folder is inside this folder."))
        self.r_move.setEnabled(can_move)
        if can_move and self.running:
            l.addWidget(muted("This server looks like it is running, so it can't be moved until it is stopped."))
        v.addWidget(c)
        # --- port
        c, l = card("Port")
        self.r_pkeep = QRadioButton(f"Keep the server's current port ({self.cur_port})"); self.r_pkeep.setChecked(True)
        l.addWidget(self.r_pkeep)
        pr = QHBoxLayout(); self.r_pset = QRadioButton("Choose a port:"); pr.addWidget(self.r_pset)
        self.spin = QSpinBox(); self.spin.setRange(1, 65535); self.spin.setValue(self.cur_port); self.spin.setEnabled(False); pr.addWidget(self.spin)
        self.b_free = btn("Suggest a free port", "ghost", self.suggest); self.b_free.setEnabled(False); pr.addWidget(self.b_free); pr.addStretch()
        l.addLayout(pr)
        self.note = QLabel(""); self.note.setWordWrap(True); self.note.setObjectName("portnote"); l.addWidget(self.note)
        self.b_use = btn("", "ghost", self.use_suggested); self.b_use.setVisible(False)
        ur = QHBoxLayout(); ur.addWidget(self.b_use); ur.addStretch(); l.addLayout(ur)
        v.addWidget(c)
        br = QHBoxLayout(); br.addStretch()
        br.addWidget(btn("Cancel", None, self.reject))
        self.b_ok = btn("Import", "primary", self.accept); br.addWidget(self.b_ok); v.addLayout(br)
        self.r_pset.toggled.connect(self.refresh); self.spin.valueChanged.connect(self.refresh)
        self.r_move.toggled.connect(self.refresh)
        self.suggested = 0
        self.refresh()

    def _problem(self):
        n = self.spin.value()
        # An unchanged port of a server that is running right now is its own, so don't bind-test it.
        return core.port_problem(n, self.used, self.props, skip_bind=(n == self.cur_port and self.running))

    def refresh(self, *_):
        choose = self.r_pset.isChecked()
        self.spin.setEnabled(choose); self.b_free.setEnabled(choose)
        self.b_ok.setText("Move and import" if self.r_move.isChecked() else "Import")
        self.b_use.setVisible(False); self.b_ok.setEnabled(True)
        if choose:
            why = self._problem()
            if why:
                self.suggested = core.next_free_port(self.spin.value(), self.used)
                self.note.setText(why + f"\nPick another port, or use the free port {self.suggested}.")
                self.note.setStyleSheet(f"color:{T.DANGER}")
                self.b_use.setText(f"Use port {self.suggested}"); self.b_use.setVisible(True); self.b_ok.setEnabled(False)
            else:
                self.note.setText(f"Port {self.spin.value()} is free. It will be written to server.properties.")
                self.note.setStyleSheet(f"color:{T.OK}")
        else:
            other = self.used.get(self.cur_port)
            if other:
                self.note.setText(f"Heads up: port {self.cur_port} is also set for your server '{other}'. Choose a port if you want to run both.")
                self.note.setStyleSheet(f"color:{T.WARN}")
            else:
                self.note.setText("")
        self._repolish()

    def _repolish(self):
        self.b_ok.style().unpolish(self.b_ok); self.b_ok.style().polish(self.b_ok)  # disabled look must follow the state

    def suggest(self):
        self.spin.setValue(core.next_free_port(self.spin.value() - 1 if self.spin.value() > 1 else 1, self.used))

    def use_suggested(self):
        self.spin.setValue(self.suggested)

    def accept(self):
        if self.r_pset.isChecked() and self._problem():
            return self.refresh()
        self.mode = "move" if self.r_move.isChecked() else "keep"
        self.port = self.spin.value() if self.r_pset.isChecked() else None
        super().accept()


class ServerChip(QPushButton):
    """A server in the top switcher bar: status dot, name, live status."""
    def __init__(self, win, srv):
        super().__init__()
        self.win, self.srv = win, srv
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(48)
        self.setFont(T.font(10, True))
        self.setFixedWidth(max(205 if srv.linked else 170, min(250, self.fontMetrics().horizontalAdvance(srv.name) + 70)))
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(lambda pt: win.server_menu(srv, self.mapToGlobal(pt)))
        self.clicked.connect(lambda: win.request_switch(srv))

    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        sel = self.win.cur is self.srv
        r = QRectF(self.rect()).adjusted(1, 2, -1, -2)
        p.setPen(QColor(T.BORDER) if (sel or self.underMouse()) else Qt.PenStyle.NoPen)
        p.setBrush(QColor(T.CARD2 if sel else (T.CARD if self.underMouse() else T.PANEL)))
        p.drawRoundedRect(r, 8, 8)
        if sel:
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor(T.ACCENT))
            p.drawRoundedRect(QRectF(r.left() + 10, r.bottom() - 3, r.width() - 20, 3), 1.5, 1.5)
        text, col = self.win.status_info(self.srv)
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor(col)); p.drawEllipse(QRectF(r.left() + 12, r.top() + 10, 9, 9))
        p.setPen(QColor(T.TEXT)); p.setFont(T.font(10, True))
        p.drawText(QRectF(r.left() + 28, r.top() + 4, r.width() - 34, 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(self.srv.name, Qt.TextElideMode.ElideRight, int(r.width() - 36)))
        p.setPen(QColor(T.MUTED)); p.setFont(T.font(8))
        sub = text + ("  (linked)" if self.srv.linked else "")
        p.drawText(QRectF(r.left() + 12, r.top() + 23, r.width() - 18, 16), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(sub, Qt.TextElideMode.ElideRight, int(r.width() - 20)))
        p.end()


class RailButton(QToolButton):
    def __init__(self, label, kind):
        super().__init__()
        self.kind = kind
        self.setText(label)
        self.setCheckable(True)
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        self.setIconSize(QSize(24, 24))
        self.setFixedSize(76, 60)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFont(T.font(8))
        self.setStyleSheet(f"""QToolButton {{ background: transparent; border: none; color: {T.MUTED}; border-left: 3px solid transparent; }}
            QToolButton:hover {{ background: {T.PANEL}; color: {T.TEXT}; }}
            QToolButton:checked {{ background: {T.PANEL}; color: {T.TEXT}; border-left: 3px solid {T.ACCENT}; }}""")
        self.toggled.connect(self._icon)
        self._icon(False)

    def _icon(self, on):
        self.setIcon(T.rail_icon(self.kind, T.ACCENT_L if on else T.MUTED))


class CmdLine(QLineEdit):
    """Command box: Up/Down recall earlier commands."""
    def __init__(self, win):
        super().__init__(); self.win = win

    def keyPressEvent(self, e: QKeyEvent):
        s = self.win.cur
        if s and e.key() == Qt.Key.Key_Up:
            if s.history:
                s.hist_index = max(0, s.hist_index - 1); self.setText(s.history[s.hist_index])
            return
        if s and e.key() == Qt.Key.Key_Down:
            s.hist_index = min(len(s.history), s.hist_index + 1)
            self.setText(s.history[s.hist_index] if s.hist_index < len(s.history) else "")
            return
        super().keyPressEvent(e)


class MainWindow(QMainWindow):
    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        self.servers = []
        self.cur = None
        self.page = "Server"
        self.tick = 0
        self.jobs = []
        self.chips = []
        self.close_after_stop = False
        self.force_close = False
        self.pending_update = None
        self.latest = None
        self.update_checking = False
        self._status_key = None
        self.ips = [("Same network", "192.168.1.50")] if os.environ.get("CH_DEMO_IPS") else core.local_ips()
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(T.app_icon())
        self.resize(1240, 820)
        self.setMinimumSize(1000, 680)
        self._build()
        self.scan()
        self.rebuild_chips()
        for s in self.servers:
            self._intro_log(s)
        first = next((s for s in self.servers if s.dir == cfg.last_server), None) or (self.servers[0] if self.servers else None)
        self.select(first)
        self.timer = QTimer(self); self.timer.timeout.connect(self.on_tick); self.timer.start(200)
        self.poller = core.PlayerPoller(lambda: list(self.servers)); self.poller.start()
        if cfg.check_updates and not os.environ.get("CH_NO_UPDATE_CHECK"):
            QTimer.singleShot(1500, lambda: self.start_update_check(False))

    # ------------------------------------------------ layout
    def _build(self):
        root = QWidget(); root.setObjectName("root"); self.setCentralWidget(root)
        outer = QVBoxLayout(root); outer.setContentsMargins(0, 0, 0, 0); outer.setSpacing(0)
        top = QFrame(); top.setObjectName("topbar"); top.setFixedHeight(66)
        tl = QHBoxLayout(top); tl.setContentsMargins(14, 6, 14, 6); tl.setSpacing(10)
        lg = QLabel(); lg.setPixmap(T.logo_pixmap(40)); tl.addWidget(lg)
        wm = QLabel(f'<span style="font-weight:700; letter-spacing:2px">COMBAT</span><span style="color:{T.ACCENT_L}; font-weight:700; letter-spacing:2px">HOSTING</span>')
        wm.setFont(T.font(12)); tl.addWidget(wm)
        sep = QFrame(); sep.setFixedSize(1, 36); sep.setStyleSheet(f"background:{T.BORDER}"); tl.addSpacing(6); tl.addWidget(sep); tl.addSpacing(4)
        self.chip_area = QScrollArea(); self.chip_area.setWidgetResizable(True); self.chip_area.setFrameShape(QFrame.Shape.NoFrame)
        self.chip_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.chip_area.setStyleSheet(f"QScrollArea, QScrollArea > QWidget > QWidget {{ background: {T.PANEL}; }}")
        self.chip_host = QWidget(); self.chip_lay = QHBoxLayout(self.chip_host); self.chip_lay.setContentsMargins(0, 0, 0, 0); self.chip_lay.setSpacing(6)
        self.chip_area.setWidget(self.chip_host); tl.addWidget(self.chip_area, 1)
        tl.addWidget(btn("+ New server", "primary", self.new_server, "Create a new server (downloads everything for you)"))
        tl.addWidget(btn("Import", "ghost", self.import_server, "Add a server folder you already have"))
        self.upd_btn = btn("Update available", "danger", lambda: self.offer_update(self.latest)); self.upd_btn.setVisible(False); tl.addWidget(self.upd_btn)
        cp = QToolButton(); cp.setIcon(T.rail_icon("copy", T.TEXT, 22)); cp.setToolTip("Copy join address"); cp.setAutoRaise(True)
        cp.clicked.connect(self.copy_main_addr); tl.addWidget(cp)
        fo = QToolButton(); fo.setIcon(T.rail_icon("folder", T.TEXT, 22)); fo.setToolTip("Open server folder"); fo.setAutoRaise(True)
        fo.clicked.connect(lambda: core.open_path(self.cur.dir if self.cur else self.cfg.root_folder)); tl.addWidget(fo)
        outer.addWidget(top)
        body = QHBoxLayout(); body.setContentsMargins(0, 0, 0, 0); body.setSpacing(0); outer.addLayout(body, 1)
        rail = QFrame(); rail.setObjectName("rail"); rail.setFixedWidth(78)
        rl = QVBoxLayout(rail); rl.setContentsMargins(0, 8, 0, 8); rl.setSpacing(2)
        self.rail_btns = {}
        for label, kind in PAGES:
            b = RailButton(label, kind); b.clicked.connect(lambda _=False, n=label: self.show_page(n)); rl.addWidget(b); self.rail_btns[label] = b
        rl.addStretch()
        vl = QLabel(f"v{__version__}"); vl.setObjectName("muted"); vl.setFont(T.font(8)); vl.setAlignment(Qt.AlignmentFlag.AlignCenter); rl.addWidget(vl)
        body.addWidget(rail)
        self.stack = QStackedWidget(); body.addWidget(self.stack, 1)
        self.pages = {}
        for label, _ in PAGES:
            w = getattr(self, f"_page_{label.lower()}")()
            self.pages[label] = w; self.stack.addWidget(w)
        self.empty = self._page_empty(); self.stack.addWidget(self.empty)

    def _scroll(self, inner):
        sa = QScrollArea(); sa.setWidgetResizable(True); sa.setFrameShape(QFrame.Shape.NoFrame); sa.setWidget(inner); return sa

    def _page_empty(self):
        w = QWidget(); v = QVBoxLayout(w); v.setContentsMargins(60, 60, 60, 60); v.setSpacing(14)
        lg = QLabel(); lg.setPixmap(T.logo_pixmap(96)); v.addWidget(lg)
        v.addWidget(heading("No servers yet"))
        v.addWidget(muted("Create your first server and CombatHosting downloads everything it needs.\nOr import a server folder you already have."))
        h = QHBoxLayout(); h.addWidget(btn("Create a server", "primary", self.new_server)); h.addWidget(btn("Import a server", "ghost", self.import_server)); h.addStretch()
        v.addLayout(h); v.addStretch(); return w

    def _page_server(self):
        inner = QWidget(); v = QVBoxLayout(inner); v.setContentsMargins(28, 22, 28, 22); v.setSpacing(16)
        hr = QHBoxLayout()
        tv = QVBoxLayout(); self.s_title = heading("Server"); self.s_sub = muted(""); tv.addWidget(self.s_title); tv.addWidget(self.s_sub); hr.addLayout(tv, 1)
        hr.addWidget(btn("Rename", "ghost", lambda: self.rename_server(self.cur)))
        self.s_power = btn("Start", "primary", self.toggle_power); self.s_power.setMinimumSize(150, 44); self.s_power.setFont(T.font(12, True)); hr.addWidget(self.s_power)
        v.addLayout(hr)
        g = QGridLayout(); g.setSpacing(14)
        c, l = card("Status"); self.s_status = QLabel("Offline"); self.s_status.setFont(T.font(15, True)); l.addWidget(self.s_status)
        self.s_status_note = muted(""); l.addWidget(self.s_status_note); l.addStretch(); g.addWidget(c, 0, 0)
        c, l = card("Players"); self.s_players = QLabel("-"); self.s_players.setFont(T.font(15, True)); l.addWidget(self.s_players)
        self.s_players_names = muted(""); l.addWidget(self.s_players_names)
        self.s_players_live = muted(""); self.s_players_live.setStyleSheet(f"color:{T.MUTED}; font-size:8pt"); l.addWidget(self.s_players_live); l.addStretch()
        l.addWidget(btn("Manage players", "ghost", lambda: self.show_page("Players"))); g.addWidget(c, 0, 1)
        c, l = card("Software"); self.s_soft = QLabel("-"); self.s_soft.setFont(T.font(13, True)); l.addWidget(self.s_soft)
        self.s_ver = muted(""); l.addWidget(self.s_ver); l.addStretch(); l.addWidget(btn("Mods", "ghost", lambda: self.show_page("Mods"))); g.addWidget(c, 0, 2)
        c, l = card("Join address"); self.addr_rows = []
        for kind, ip in self.ips:
            row = QHBoxLayout(); lab = QLabel(); lab.setFont(T.font(13, True)); lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            k = muted(kind); k.setFixedWidth(110); row.addWidget(k); row.addWidget(lab, 1)
            b = btn("Copy", "ghost"); b.setFixedWidth(80); row.addWidget(b); l.addLayout(row)
            b.clicked.connect(lambda _=False, lb=lab, bb=b: self.copy_text(lb.text(), bb))
            self.addr_rows.append((ip, lab))
        l.addWidget(muted("Friends outside your network need port forwarding on your router, or a VPN like Tailscale."))
        g.addWidget(c, 1, 0, 1, 2)
        c, l = card("Live usage"); self.s_cpu_l = QLabel("CPU  -"); l.addWidget(self.s_cpu_l); self.s_cpu = QProgressBar(); self.s_cpu.setRange(0, 100); l.addWidget(self.s_cpu)
        self.s_ram_l = QLabel("RAM  -"); l.addWidget(self.s_ram_l); self.s_ram = QProgressBar(); self.s_ram.setRange(0, 1000); l.addWidget(self.s_ram); l.addStretch()
        g.addWidget(c, 1, 2)
        c, l = card("Memory limit"); self.s_mem = QLabel("-"); self.s_mem.setFont(T.font(13, True)); l.addWidget(self.s_mem); l.addStretch()
        l.addWidget(btn("Change", "ghost", lambda: self.show_page("Options"))); g.addWidget(c, 2, 0)
        c, l = card("Automatic backups"); self.s_ab = QLabel("-"); self.s_ab.setWordWrap(True); self.s_ab.setFont(T.font(11, True)); l.addWidget(self.s_ab)
        self.s_ab_last = muted(""); l.addWidget(self.s_ab_last); l.addStretch()
        l.addWidget(btn("Backups", "ghost", lambda: self.show_page("Backups"))); g.addWidget(c, 2, 1)
        c, l = card("Folder"); self.s_dir = muted(""); self.s_dir.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse); l.addWidget(self.s_dir); l.addStretch()
        l.addWidget(btn("Open folder", "ghost", lambda: self.cur and core.open_path(self.cur.dir)))
        self.s_move = btn("Move into servers folder", "ghost", lambda: self.move_linked(self.cur)); l.addWidget(self.s_move); g.addWidget(c, 2, 2)
        for i in range(3):
            g.setColumnStretch(i, 1)
        v.addLayout(g); v.addStretch()
        return self._scroll(inner)

    def _page_console(self):
        w = QWidget(); v = QVBoxLayout(w); v.setContentsMargins(28, 22, 28, 22); v.setSpacing(10)
        self.c_title = heading("Console"); v.addWidget(self.c_title)
        self.log = QPlainTextEdit(); self.log.setReadOnly(True); self.log.setFont(T.font(10, mono=True)); self.log.setMaximumBlockCount(5000)
        self.log.setStyleSheet(f"QPlainTextEdit {{ background: {T.LOG_BG}; color: {T.TEXT}; border: 1px solid {T.BORDER}; border-radius: 12px; padding: 8px; }}")
        v.addWidget(self.log, 1)
        h = QHBoxLayout(); self.cmd = CmdLine(self); self.cmd.setFont(T.font(11, mono=True))
        self.cmd.setPlaceholderText("Type a command (e.g. op YourName, say hello). Up/Down = previous commands")
        self.cmd.returnPressed.connect(self.send_cmd); h.addWidget(self.cmd, 1)
        self.cmd_send = btn("Send", "primary", self.send_cmd); h.addWidget(self.cmd_send); v.addLayout(h)
        return w

    def _page_players(self):
        inner = QWidget(); v = QVBoxLayout(inner); v.setContentsMargins(28, 22, 28, 22); v.setSpacing(14)
        v.addWidget(heading("Players"))
        tr = QHBoxLayout(); self.wl_toggle = QCheckBox("Whitelist on (only listed players can join)")
        self.wl_toggle.clicked.connect(self.toggle_whitelist); tr.addWidget(self.wl_toggle); tr.addStretch(); v.addLayout(tr)
        g = QGridLayout(); g.setSpacing(14)
        self.plists = {}
        specs = [("online", "Online now", None), ("whitelist", "Whitelist", "Add"), ("ops", "Operators", "Make op"), ("bans", "Banned", "Ban")]
        for i, (key, title, addlabel) in enumerate(specs):
            c, l = card(title)
            lw = QListWidget(); lw.setMinimumHeight(180); l.addWidget(lw)
            self.plists[key] = lw
            if addlabel:
                h = QHBoxLayout(); e = QLineEdit(); e.setPlaceholderText("Player name"); h.addWidget(e, 1)
                b = btn(addlabel, "primary"); h.addWidget(b)
                rm = btn("Remove", "ghost"); h.addWidget(rm); l.addLayout(h)
                b.clicked.connect(lambda _=False, k=key, ed=e: self.player_add(k, ed))
                e.returnPressed.connect(lambda k=key, ed=e: self.player_add(k, ed))
                rm.clicked.connect(lambda _=False, k=key: self.player_remove(k))
            else:
                h = QHBoxLayout()
                for label, cmd in (("Kick", "kick"), ("Op", "op"), ("Ban", "ban")):
                    h.addWidget(btn(label, "ghost", lambda _=False, c=cmd: self.online_action(c)))
                h.addStretch(); l.addLayout(h)
            g.addWidget(c, i // 2, i % 2)
        v.addLayout(g)
        v.addWidget(muted("When the server is running, changes are sent as commands. When it's stopped, the list files are edited directly."))
        v.addStretch()
        return self._scroll(inner)

    def _page_mods(self):
        w = QWidget(); v = QVBoxLayout(w); v.setContentsMargins(28, 22, 28, 22); v.setSpacing(12)
        v.addWidget(heading("Mods"))
        self.m_note = muted(""); v.addWidget(self.m_note)
        self.m_list = QTreeWidget(); self.m_list.setHeaderLabels(["Mod file", "Size", "State"]); self.m_list.setRootIsDecorated(False)
        self.m_list.setColumnWidth(0, 520); v.addWidget(self.m_list, 1)
        h = QHBoxLayout()
        h.addWidget(btn("Enable / disable", "ghost", self.toggle_mod)); h.addWidget(btn("Add mod file...", "ghost", self.add_mod))
        h.addWidget(btn("Open mods folder", "ghost", lambda: self.open_rel("mods/")))
        h.addWidget(btn("Find mods on Modrinth", "primary", self.open_modrinth)); h.addStretch(); v.addLayout(h)
        v.addWidget(muted("Download the Fabric build for your Minecraft version and drop it in the mods folder. Changes apply after a restart."))
        return w

    def _page_options(self):
        inner = QWidget(); v = QVBoxLayout(inner); v.setContentsMargins(28, 22, 28, 22); v.setSpacing(14)
        v.addWidget(heading("Options"))
        g = QGridLayout(); g.setSpacing(14)
        c, l = card("Memory & Java"); f = QFormLayout()
        self.o_min = QSpinBox(); self.o_min.setRange(1, 256); self.o_max = QSpinBox(); self.o_max.setRange(1, 256)
        f.addRow("Min RAM (GB)", self.o_min); f.addRow("Max RAM (GB)", self.o_max)
        jr = QHBoxLayout(); self.o_java = QLineEdit(); self.o_java.setPlaceholderText("automatic"); jr.addWidget(self.o_java, 1)
        jr.addWidget(btn("...", "ghost", self.browse_java)); f.addRow("Java", jr)
        l.addLayout(f); self.o_java_note = muted(""); l.addWidget(self.o_java_note)
        l.addWidget(btn("Save memory && Java", "primary", self.save_mem)); g.addWidget(c, 0, 0)
        c, l = card("Automatic backups"); f = QFormLayout()
        self.o_ab = QCheckBox("Back up the world automatically while running"); f.addRow(self.o_ab)
        self.o_ab_int = QSpinBox(); self.o_ab_int.setRange(5, 1440); self.o_ab_int.setSuffix(" min"); f.addRow("Every", self.o_ab_int)
        self.o_ab_keep = QSpinBox(); self.o_ab_keep.setRange(1, 500); f.addRow("Keep newest", self.o_ab_keep)
        l.addLayout(f); l.addWidget(muted("Older automatic backups are deleted. Backups you make by hand are never deleted automatically."))
        l.addWidget(btn("Save backup schedule", "primary", self.save_backup_cfg)); g.addWidget(c, 0, 1)
        c, l = card("Server settings"); f = QFormLayout()
        self.o_motd = QLineEdit(); f.addRow("Message (MOTD)", self.o_motd)
        pr = QHBoxLayout(); self.o_port = QSpinBox(); self.o_port.setRange(1, 65535); pr.addWidget(self.o_port)
        pr.addWidget(btn("Pick a free port", "ghost", lambda: self.o_port.setValue(self.free_port(self.cur)))); pr.addStretch(); f.addRow("Port", pr)
        self.o_maxp = QSpinBox(); self.o_maxp.setRange(1, 1000); f.addRow("Max players", self.o_maxp)
        self.o_diff = QComboBox(); self.o_diff.addItems(["peaceful", "easy", "normal", "hard"]); f.addRow("Difficulty", self.o_diff)
        self.o_mode = QComboBox(); self.o_mode.addItems(["survival", "creative", "adventure", "spectator"]); f.addRow("Game mode", self.o_mode)
        self.o_pvp = QCheckBox("PvP"); self.o_hc = QCheckBox("Hardcore"); self.o_cb = QCheckBox("Command blocks"); self.o_online = QCheckBox("Online mode (check accounts)")
        cb = QGridLayout(); cb.addWidget(self.o_pvp, 0, 0); cb.addWidget(self.o_hc, 0, 1); cb.addWidget(self.o_cb, 1, 0); cb.addWidget(self.o_online, 1, 1); f.addRow(cb)
        self.o_view = QSpinBox(); self.o_view.setRange(2, 32); f.addRow("View distance", self.o_view)
        self.o_seed = QLineEdit(); self.o_seed.setReadOnly(True); f.addRow("Seed", self.o_seed)
        l.addLayout(f); l.addWidget(muted("Changes apply the next time the server starts."))
        l.addWidget(btn("Save server settings", "primary", self.save_props)); g.addWidget(c, 1, 0, 1, 2)
        g.setColumnStretch(0, 1); g.setColumnStretch(1, 1)
        v.addLayout(g); v.addStretch()
        return self._scroll(inner)

    def _page_backups(self):
        w = QWidget(); v = QVBoxLayout(w); v.setContentsMargins(28, 22, 28, 22); v.setSpacing(12)
        v.addWidget(heading("Backups"))
        self.b_note = muted(""); v.addWidget(self.b_note)
        self.b_list = QTreeWidget(); self.b_list.setHeaderLabels(["Backup", "Made", "Size", "Kind"]); self.b_list.setRootIsDecorated(False)
        self.b_list.setColumnWidth(0, 380); self.b_list.setColumnWidth(1, 180); v.addWidget(self.b_list, 1)
        h = QHBoxLayout()
        self.b_make = btn("Back up now", "primary", lambda: self.start_backup(self.cur, False)); h.addWidget(self.b_make)
        h.addWidget(btn("Restore", "ghost", self.restore_backup)); h.addWidget(btn("Delete", "danger", self.delete_backup))
        h.addWidget(btn("Open backups folder", "ghost", lambda: self.open_rel("backups/")))
        h.addWidget(btn("Schedule...", "ghost", lambda: self.show_page("Options"))); h.addStretch(); v.addLayout(h)
        return w

    def _page_files(self):
        inner = QWidget(); v = QVBoxLayout(inner); v.setContentsMargins(28, 22, 28, 22); v.setSpacing(12)
        v.addWidget(heading("Files"))
        self.f_dir = muted(""); v.addWidget(self.f_dir)
        g = QGridLayout(); g.setSpacing(10)
        items = [("Server folder", ""), ("World", "@world"), ("Mods", "mods"), ("Config", "config"), ("Logs", "logs"),
                 ("server.properties", "server.properties"), ("Latest log", "logs/latest.log"), ("Crash reports", "crash-reports")]
        for i, (label, rel) in enumerate(items):
            g.addWidget(btn(label, "ghost", lambda _=False, r=rel: self.open_rel(r)), i // 4, i % 4)
        v.addLayout(g)
        v.addWidget(muted("Tip: stop the server before editing world files by hand."))
        v.addStretch()
        return self._scroll(inner)

    def _page_app(self):
        inner = QWidget(); v = QVBoxLayout(inner); v.setContentsMargins(28, 22, 28, 22); v.setSpacing(14)
        v.addWidget(heading("App settings"))
        c, l = card("Servers folder"); self.a_root = muted(""); l.addWidget(self.a_root)
        h = QHBoxLayout(); h.addWidget(btn("Change folder...", "ghost", self.change_root)); h.addWidget(btn("Open", "ghost", lambda: core.open_path(self.cfg.root_folder))); h.addStretch(); l.addLayout(h)
        v.addWidget(c)
        c, l = card("Updates"); self.a_ver = QLabel(f"CombatHosting {__version__} for {core.OS_LABEL}"); self.a_ver.setFont(T.font(12, True)); l.addWidget(self.a_ver)
        self.a_upd = QCheckBox("Check for updates when the app starts"); self.a_upd.setChecked(self.cfg.check_updates)
        self.a_upd.toggled.connect(self.set_check_updates); l.addWidget(self.a_upd)
        h = QHBoxLayout(); h.addWidget(btn("Check now", "primary", lambda: self.start_update_check(True)))
        h.addWidget(btn("Release page", "ghost", lambda: webbrowser.open(f"https://github.com/{REPO_SLUG}/releases"))); h.addStretch(); l.addLayout(h)
        self.a_upd_status = muted(""); l.addWidget(self.a_upd_status)
        l.addWidget(muted("Updating restarts only this app. Your servers are stopped cleanly first, because closing the app stops the servers it runs."))
        v.addWidget(c)
        c, l = card("Shortcut"); l.addWidget(muted("Put a CombatHosting shortcut on your desktop."))
        h = QHBoxLayout(); h.addWidget(btn("Create desktop shortcut", "ghost", self.make_shortcut)); h.addStretch(); l.addLayout(h); v.addWidget(c)
        c, l = card("About"); l.addWidget(muted(f"Settings: {core.config_path()}\nSource: https://github.com/{REPO_SLUG}\nMIT licensed. Not affiliated with Mojang or Microsoft."))
        v.addWidget(c); v.addStretch()
        return self._scroll(inner)

    # ------------------------------------------------ server list
    def scan(self):
        """Find servers: every subfolder of the root (with a jar or server.properties) plus linked folders."""
        known = {s.dir: s for s in self.servers}
        found = []
        root = Path(self.cfg.root_folder)
        try:
            subs = sorted([d for d in root.iterdir() if d.is_dir() and not d.name.startswith(("_", "."))], key=lambda d: d.name.lower())
        except Exception:
            subs = []
        for d in subs:
            if any(d.glob("*.jar")) or (d / "server.properties").exists() or (d / "combathosting.json").exists():
                found.append((str(d), d.name, False))
        for x in self.cfg.linked:
            if Path(x["path"]).is_dir() and not any(f[0] == x["path"] for f in found):
                found.append((x["path"], x["name"] or Path(x["path"]).name, True))
        out = []
        for d, name, linked in found:
            s = known.pop(d, None) or Server(d, name, linked)
            s.name, s.linked = name, linked
            out.append(s)
        for s in known.values():  # vanished folders that are still running stay listed
            if s.running:
                out.append(s)
        self.servers = out

    def rebuild_chips(self):
        while self.chip_lay.count():
            it = self.chip_lay.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        self.chips = [ServerChip(self, s) for s in self.servers]
        for c in self.chips:
            self.chip_lay.addWidget(c)
        self.chip_lay.addStretch()

    def status_info(self, s):
        if s.running:
            if s.stopping:
                return "Stopping...", T.WARN
            n = s.online_count()
            if s.ready or n is not None:
                return (f"Online  {n} / {s.max_players()}" if n is not None else "Online"), T.OK
            return "Starting...", T.WARN
        if s.external_pid:
            label = "Running (left over)" if s.external_mine else "Running elsewhere"
            n = s.online_count()
            return (f"{label}  {n} / {s.max_players()}" if n is not None else label), T.EXT
        if s.java_job and not s.java_job.get("done"):
            return "Installing Java...", T.WARN
        return "Offline", T.DANGER

    def select(self, s):
        self.cur = s
        if s:
            self.cfg.last_server = s.dir; self.cfg.save()
            s.update_external()
        self.stack.setCurrentWidget(self.pages[self.page] if s else self.empty)
        for n, b in self.rail_btns.items():
            b.setEnabled(bool(s) or n == "App")
            b.setChecked(bool(s) and n == self.page)
        self.log.setPlainText("\n".join(s.log) if s else "")
        self.log.moveCursor(QTextCursor.MoveOperation.End)
        self.refresh_page()
        for c in self.chips:
            c.update()

    def show_page(self, name):
        if not self.cur and name != "App":
            return
        self.page = name
        self.stack.setCurrentWidget(self.pages[name])
        for n, b in self.rail_btns.items():
            b.setChecked(n == name)
        self.refresh_page()

    def used_ports(self, exclude):
        out = {}
        for s in self.servers:
            if s is not exclude:
                out.setdefault(s.port(), s.name)
        return out

    def free_port(self, exclude=None):
        used = self.used_ports(exclude)
        for p in range(25565, 25700):
            if p not in used and core.port_free(p):
                return p
        return 25565

    def request_switch(self, s):
        if s is self.cur:
            return
        c = self.cur
        if c and c.running and not c.stopping:
            r = choice(self, "Switch server",
                       f"'{c.name}' is running.\n\nWhat should happen to it when you switch to '{s.name}'?",
                       ["Stop it and switch", "Keep running in parallel", "Cancel"], ["danger", "primary", None])
            if r == 2 or r < 0:
                return
            if r == 0:
                self.stop_server(c)
        self.select(s)

    def server_menu(self, s, pos):
        m = QMenu(self)
        m.addAction("Open", lambda: self.request_switch(s))
        m.addAction("Rename...", lambda: self.rename_server(s))
        m.addAction("Open folder", lambda: core.open_path(s.dir))
        if s.linked:
            m.addSeparator(); m.addAction("Move into servers folder...", lambda: self.move_linked(s))
            m.addAction("Remove from list (keeps files)", lambda: self.unlink_server(s))
        m.exec(pos)

    def rename_server(self, s):
        if not s:
            return
        if s.running or s.external_pid:
            if not s.linked:
                return msg(self, "Stop the server before renaming it (its folder gets renamed).")
        name, ok = QInputDialog.getText(self, "Rename server", "New name:", text=s.name)
        name = name.strip()
        if not ok or not name or name == s.name:
            return
        if not core.valid_server_name(name):
            return msg(self, "Use letters, numbers, spaces, - or _ (up to 40 characters).")
        if s.linked:
            # Linked folders are never moved: only the display name changes.
            for x in self.cfg.linked:
                if x["path"] == s.dir:
                    x["name"] = name
            s.name = name; self.cfg.save()
        else:
            new = Path(s.dir).parent / name
            if new.exists():
                return msg(self, f"There's already a folder called '{name}'.")
            try:
                os.rename(s.dir, new)
            except Exception as e:
                return msg(self, f"Couldn't rename the folder (is a file open?): {e}")
            if self.cfg.last_server == s.dir:
                self.cfg.last_server = str(new)
            s.dir, s.name = str(new), name; self.cfg.save()
        self.scan(); self.rebuild_chips(); self.select(s)

    def move_linked(self, s):
        """Move an already-linked server into the servers folder (same safety checks as importing)."""
        if not s:
            return
        root = Path(self.cfg.root_folder).resolve(); d = Path(s.dir).resolve()
        if core._is_inside(root, d):
            return msg(self, "Your servers folder is inside this server's folder, so it can't be moved.")
        if choice(self, "Move server", f"Move '{s.name}' into the servers folder?\n\nFrom:\n{d}\nTo:\n{root / d.name}", ["Move", "Cancel"]) != 0:
            return
        self._move_into_root(d, root, s)

    def unlink_server(self, s):
        if s.running:
            return msg(self, "Stop it first.")
        if choice(self, "Remove", f"Remove '{s.name}' from CombatHosting?\n\nIts folder is NOT deleted:\n{s.dir}", ["Remove", "Cancel"], ["danger", None]) != 0:
            return
        self.cfg.linked = [x for x in self.cfg.linked if x["path"] != s.dir]; self.cfg.save()
        self.scan(); self.rebuild_chips(); self.select(self.servers[0] if self.servers else None)

    def import_server(self):
        p = QFileDialog.getExistingDirectory(self, "Choose an existing server folder", str(Path.home()))
        if not p:
            return
        d = Path(p).resolve()
        root = Path(self.cfg.root_folder).resolve()
        existing = next((s for s in self.servers if Path(s.dir).resolve() == d), None)
        if existing is not None and not existing.linked:
            return msg(self, "That server is already in the list.")
        if existing is None:
            if not (any(d.glob("*.jar")) or (d / "server.properties").exists()):
                if choice(self, "Import", "That folder has no server jar or server.properties. Import it anyway?", ["Import", "Cancel"]) != 0:
                    return
            if d.parent == root:
                self.scan(); self.rebuild_chips(); return
        if existing is not None:
            existing.update_external()
        dlg = ImportDialog(self, d, root, not core._is_inside(root, d), existing, self.used_ports(existing))
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        if dlg.mode == "move":
            self._move_into_root(d, root, existing, dlg.port)
        elif existing is not None:
            if dlg.port is not None:
                self._write_port(existing.path, dlg.port)
                self.refresh_page()
                msg(self, f"That server is already in the list. Its port was set to {dlg.port}.")
            else:
                msg(self, "That server is already in the list.")
        else:
            self._link_in_place(d, dlg.port)

    def _write_port(self, path, port):
        """Write server-port (keeping a .bak of server.properties). Returns '' or an error text."""
        try:
            f = Path(path) / "server.properties"
            if f.exists():
                shutil.copy2(f, str(f) + ".bak")
            core.set_server_port(path, port)
            return ""
        except Exception as e:
            msg(self, f"Couldn't write the port to server.properties: {e}")
            return str(e)

    def _link_in_place(self, d, port=None):
        name = d.name if core.valid_server_name(d.name) else "Imported server"
        self.cfg.linked.append({"path": str(d), "name": name}); self.cfg.save()
        extra = ""
        if port is not None and not self._write_port(d, port):
            extra = f"\n\nIts port is now {port} (written to server.properties; applies the next time it starts)."
        self.scan(); self.rebuild_chips()
        s = next((x for x in self.servers if x.dir == str(d)), None)
        if s:
            self._intro_log(s); self.request_switch(s)
            msg(self, f"'{name}' was added. Its files stay in:\n{d}{extra}\n\nIf it is already running from another program, CombatHosting shows it as 'Running elsewhere' and won't touch it.")

    def _ask_move_name(self, d, root):
        """Folder name to use inside the servers folder; asks when the name is taken. None = cancelled."""
        name = d.name
        if not (root / name).exists():
            return name
        sug = core.unique_folder_name(root, name)
        c = choice(self, "Name already used",
                   f"There is already a folder called '{name}' in the servers folder:\n{root / name}\n\nGive the moved server a different name?",
                   [f"Use '{sug}'", "Pick another name", "Cancel"], [None, "ghost", None])
        if c == 0:
            return sug
        if c != 1:
            return None
        while True:
            n, ok = QInputDialog.getText(self, "Name for the moved server", "New name (letters, numbers, spaces, - _ ( )):", text=sug)
            if not ok:
                return None
            n = n.strip()
            if not core.valid_server_name(n):
                msg(self, "That name isn't allowed. Use up to 40 letters, numbers, spaces, - _ ( ), starting with a letter or number.")
            elif (root / n).exists():
                msg(self, f"'{n}' is already used in the servers folder. Pick another name.")
            else:
                return n

    def _run_move(self, src, dst):
        """Run the move off the UI thread with a small busy dialog. Returns (warning, error)."""
        box = QDialog(self); box.setWindowTitle("Moving server"); box.setModal(True)
        box.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, False)
        lay = QVBoxLayout(box); lay.setContentsMargins(20, 18, 20, 18); lay.setSpacing(10)
        h = QLabel("Moving server..."); h.setFont(T.font(12, True)); lay.addWidget(h)
        lay.addWidget(muted("Please wait. Copying between drives can take a while for big worlds. Don't close CombatHosting."))
        bar = QProgressBar(); bar.setRange(0, 0); lay.addWidget(bar)
        box.setMinimumWidth(420)
        res = {}
        def work():
            try:
                res["warn"] = core.move_server_folder(src, dst)
            except Exception as e:
                res["err"] = str(e)
        th = threading.Thread(target=work, daemon=True); th.start()
        box.open()
        while th.is_alive():
            QApplication.processEvents(); time.sleep(0.03)
        box.close()
        return res.get("warn", ""), res.get("err", "")

    def _move_into_root(self, d, root, existing, port=None):
        reason = ""
        if existing is not None and existing.running:
            reason = "CombatHosting is running this server right now."
        elif existing is not None and existing.update_external():
            reason = f"This server is running outside CombatHosting (PID {existing.external_pid})."
        else:
            reason = core.folder_in_use(d)
        if reason:
            c = choice(self, "Can't move a running server",
                       f"{reason}\n\nMoving a server while it runs could damage its world, so CombatHosting won't move it. "
                       "Stop the server and try again, or add it where it is.",
                       ["Add it where it is" if existing is None else "OK", "Cancel"] if existing is None else ["OK"])
            if c == 0 and existing is None:
                self._link_in_place(d, port)
            return
        name = self._ask_move_name(d, root)
        if name is None:
            return
        new = root / name
        try:
            root.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        warn, err = self._run_move(d, new)
        if err:
            c = choice(self, "Couldn't move the server",
                       f"{err}\n\nYour server is still at:\n{d}",
                       ["Add it where it is", "Cancel"] if existing is None else ["OK"])
            if c == 0 and existing is None:
                self._link_in_place(d, port)
            return
        keep = [core._norm(d), core._norm(new)]
        self.cfg.linked = [x for x in self.cfg.linked if core._norm(x["path"]) not in keep]
        if core._norm(self.cfg.last_server or "x") == core._norm(d):
            self.cfg.last_server = str(new)
        self.cfg.save()
        self.scan(); self.rebuild_chips()
        s = next((x for x in self.servers if core._norm(x.dir) == core._norm(new)), None)
        if s:
            self._intro_log(s); self.request_switch(s)
        text = f"'{name}' was moved into your servers folder.\n\nNew location:\n{new}"
        if port is not None and not self._write_port(new, port):
            text += f"\n\nIts port is now {port}."
        if warn:
            text += "\n\n" + warn
        msg(self, text, "Server moved")

    def new_server(self):
        d = NewServerDialog(self)
        if d.exec() == QDialog.DialogCode.Accepted and d.result_dir:
            self.scan(); self.rebuild_chips()
            s = next((x for x in self.servers if x.dir == d.result_dir), None)
            if s:
                self._intro_log(s); self.request_switch(s); self.show_page("Server")

    def change_root(self):
        p = choose_root(self, False, self.cfg.root_folder)
        if p and p != self.cfg.root_folder:
            self.cfg.root_folder = p; self.cfg.save()
            self.scan(); self.rebuild_chips()
            if self.cur not in self.servers:
                self.select(self.servers[0] if self.servers else None)
            self.refresh_page()

    def _intro_log(self, s):
        if not s.log:
            s.log.append(f"[CombatHosting] {s.name}  -  {s.software()} {s.mc_version()}  -  {s.dir}")

    # ------------------------------------------------ page refresh
    def refresh_page(self):
        s = self.cur
        if not s:
            self.a_root.setText(self.cfg.root_folder)
            return
        p = self.page
        if p == "Server":
            self.refresh_server_page()
        elif p == "Console":
            self.c_title.setText(f"Console  -  {s.name}")
            self.cmd_send.setEnabled(s.running)
            self.cmd.setEnabled(s.running)
        elif p == "Players":
            self.refresh_players()
        elif p == "Mods":
            self.refresh_mods()
        elif p == "Options":
            self.refresh_options()
        elif p == "Backups":
            self.refresh_backups()
        elif p == "Files":
            self.f_dir.setText(s.dir)
        elif p == "App":
            self.a_root.setText(self.cfg.root_folder)

    def refresh_server_page(self):
        s = self.cur
        text, col = self.status_info(s)
        key = (s.dir, text, s.running, s.external_pid, s.stopping)
        self.s_title.setText(s.name)
        self.s_sub.setText(f"{s.software()}  -  Minecraft {s.mc_version()}" + ("  -  linked folder" if s.linked else ""))
        self.s_status.setText(text.split("  ")[0]); self.s_status.setStyleSheet(f"color:{col}")
        notes = ""
        if s.external_pid:
            notes = (f"Started by another program (PID {s.external_pid}). CombatHosting shows its stats but never stops it."
                     if not s.external_mine else f"Left over from an earlier CombatHosting session (PID {s.external_pid}).")
        elif s.running and not s.ready:
            notes = "Loading the world. The first start can take a minute."
        elif s.running:
            notes = f"Port {s.port()}"
        elif s.last_backup_msg:
            notes = ""
        self.s_status_note.setText(notes)
        if s.running and not s.stopping:
            self.s_power.setText("Stop"); self.s_power.setObjectName("danger"); self.s_power.setEnabled(True)
        elif s.stopping:
            self.s_power.setText("Stopping..."); self.s_power.setEnabled(False)
        elif s.external_pid and s.external_mine:
            self.s_power.setText("Force close"); self.s_power.setObjectName("danger"); self.s_power.setEnabled(True)
        elif s.external_pid:
            self.s_power.setText("Running elsewhere"); self.s_power.setObjectName("ghost"); self.s_power.setEnabled(False)
        elif s.java_job and not s.java_job.get("done"):
            self.s_power.setText("Installing Java"); self.s_power.setEnabled(False)
        else:
            self.s_power.setText("Start"); self.s_power.setObjectName("primary"); self.s_power.setEnabled(True)
        repolish(self.s_power)
        maxp = s.max_players()
        n = s.online_count()
        lv = s.live_info()
        if n is not None:
            names = s.players_now()
            self.s_players.setText(f"{n} / {maxp}")
            if n == 0:
                self.s_players_names.setText("Nobody online")
            elif names:
                self.s_players_names.setText(", ".join(names) + (f" +{n - len(names)} more" if n > len(names) else ""))
            else:
                self.s_players_names.setText(f"{n} online (this server doesn't share player names)")
            self.s_players_live.setText(f"Live from the server, updated {max(0, int(time.time() - lv['ts']))}s ago" if lv else "From the console log")
        else:
            self.s_players.setText(f"- / {maxp}")
            if s.running or s.external_pid:
                self.s_players_names.setText("Starting..." if s.running and not s.ready else "Waiting for the server to answer...")
            else:
                self.s_players_names.setText("Offline")
            self.s_players_live.setText("")
        self.s_soft.setText(s.software()); self.s_ver.setText(f"Minecraft {s.mc_version()}")
        port = s.port()
        for ip, lab in self.addr_rows:
            lab.setText(ip if port == 25565 else f"{ip}:{port}")
        live = s.running or s.external_pid
        tot = max(1, core.total_ram_gb())
        if live and s.ram:
            self.s_cpu_l.setText(f"CPU  {s.cpu:.1f}%"); self.s_cpu.setValue(int(s.cpu))
            lim = s.cfg["MaxRamGB"] * (1 << 30)
            self.s_ram_l.setText(f"RAM  {fmt_size(s.ram)}  of {s.cfg['MaxRamGB']} GB limit ({tot} GB in this computer)")
            self.s_ram.setValue(int(min(1000, s.ram * 1000 / max(1, lim))))
        else:
            self.s_cpu_l.setText("CPU  -"); self.s_cpu.setValue(0)
            self.s_ram_l.setText("RAM  -"); self.s_ram.setValue(0)
        self.s_mem.setText(f"{s.cfg['MinRamGB']} - {s.cfg['MaxRamGB']} GB")
        c = s.cfg
        self.s_ab.setText(f"Every {c['BackupIntervalMin']} min, keep {c['BackupKeep']}" if c["AutoBackup"] else "Off")
        self.s_ab_last.setText(s.last_backup_msg)
        self.s_dir.setText(s.dir); self.s_move.setVisible(bool(s.linked))

    def copy_text(self, text, b=None):
        QGuiApplication.clipboard().setText(text)
        if b:
            old = b.text(); b.setText("Copied!"); QTimer.singleShot(1400, lambda: b.setText(old))

    def copy_main_addr(self):
        if self.cur and self.addr_rows:
            self.copy_text(self.addr_rows[0][1].text() or self.addr_rows[0][0])
            self.statusBar().showMessage(f"Copied {self.addr_rows[0][1].text()}", 2500)

    # ------------------------------------------------ start / stop
    def toggle_power(self):
        s = self.cur
        if not s:
            return
        if s.running:
            self.stop_server(s)
        elif s.external_pid and s.external_mine:
            self.force_close_orphan(s)
        else:
            self.start_server(s)

    def start_server(self, s):
        if s.running or s.external_pid:
            return
        jar = s.jar()
        if not jar:
            return msg(self, f"No server .jar was found in\n{s.dir}")
        eula = s.path / "eula.txt"
        if not (eula.exists() and re.search(r"(?mi)^\s*eula\s*=\s*true", eula.read_text(errors="replace"))):
            if choice(self, "Minecraft EULA", "To run a server you must accept the Minecraft EULA (https://aka.ms/MinecraftEULA).\n\nDo you accept it?",
                      ["I accept", "Cancel"]) != 0:
                return
            eula.write_text(f"#Accepted in CombatHosting on {datetime.now():%Y-%m-%d %H:%M}\neula=true\n", encoding="ascii")
        port = s.port()
        used = self.used_ports(s)
        other = next((x for x in self.servers if x is not s and x.port() == port and (x.running or x.external_pid)), None)
        if other or not core.port_free(port):
            fp = self.free_port(s)
            who = f"'{other.name}'" if other else "another program"
            r = choice(self, "Port in use", f"Port {port} is already used by {who}.\n\nSwitch '{s.name}' to free port {fp}? (Friends then join with :{fp} on the address.)",
                       ["Use port %d" % fp, "Cancel"])
            if r != 0:
                return
            core.set_server_port(s.path, fp)
        java = self.pick_java(s)
        if not java:
            return
        s.cfg = core.read_srv_config(s.path)
        args = [f"-Xms{s.cfg['MinRamGB']}G", f"-Xmx{s.cfg['MaxRamGB']}G", "-jar", jar, "nogui"]
        if java["major"] >= 22:
            args.insert(2, "--enable-native-access=ALL-UNNAMED")
        try:
            s.proc.start(java["exe"], args, s.dir)
        except Exception as e:
            return msg(self, f"Couldn't start Java: {e}")
        s.ready = s.stopping = False; s.online = []; s.was_running = True
        s.last_auto_backup = time.time()
        pid = s.proc.proc.pid
        try:
            (s.path / "server.pid").write_text(f"{pid}\nCombatHosting\n", encoding="ascii")
        except Exception:
            pass
        s.stat_pid = pid; s._ps = None; s.stat_resolve_at = time.time() + 3
        self.append(s, f"[CombatHosting] Starting with Java {java['major']} ({java['exe']}), {s.cfg['MinRamGB']}-{s.cfg['MaxRamGB']} GB RAM, port {s.port()}")
        self.refresh_page(); self.update_chips()

    def pick_java(self, s):
        need = s.cfg.get("RequiredJava") or guess_java(s.mc_version())
        if s.cfg.get("JavaPath"):
            i = core.java_info(s.cfg["JavaPath"])
            if i:
                if not core.java_fits(i["major"], need):
                    if choice(self, "Java", f"The Java chosen in Options is Java {i['major']}, but Minecraft {s.mc_version()} needs Java {need}{'' if need <= 8 else '+'}. Start anyway?",
                              ["Start anyway", "Cancel"]) != 0:
                        return None
                return i
            msg(self, f"The Java in Options doesn't work:\n{s.cfg['JavaPath']}\nUsing automatic Java instead.")
        j = core.find_java(self.cfg.root_folder, need)
        if j:
            return j
        if choice(self, "Java needed", f"Minecraft {s.mc_version()} needs Java {need}, which isn't installed.\n\nDownload it now? (Eclipse Temurin, free, about 50 MB; stored in the CombatHosting folder)",
                  ["Download Java", "Cancel"]) == 0:
            job = {"status": f"Downloading Java {need}...", "progress": -1, "done": False}
            s.java_job = job

            def run():
                try:
                    core.install_java(self.cfg.root_folder, need, job)
                except Exception as e:
                    job["error"] = str(e)
                job["done"] = True
            threading.Thread(target=run, daemon=True).start()
            self.jobs.append(("java", s, job))
            self.append(s, f"[CombatHosting] Downloading Java {need}. The server starts automatically when it's ready.")
            self.refresh_page()
        return None

    def stop_server(self, s):
        if not s.running or s.stopping:
            return
        s.stopping = True
        s.stop_deadline = time.time() + 60
        self.append(s, "[CombatHosting] Stopping (saving the world)...")
        s.proc.send("stop")
        self.refresh_page(); self.update_chips()

    def force_close_orphan(self, s):
        if not s.external_mine:
            return
        if choice(self, "Force close", f"'{s.name}' was left running by an earlier CombatHosting session (PID {s.external_pid}).\n\nForce closing may lose the last few minutes of the world. Continue?",
                  ["Force close", "Cancel"], ["danger", None]) != 0:
            return
        try:
            import psutil
            p = psutil.Process(s.external_pid)
            if "java" in p.name().lower():
                for c in p.children(recursive=True):
                    c.kill()
                p.kill()
        except Exception as e:
            msg(self, f"Couldn't close it: {e}")
        s.update_external(); self.refresh_page()

    # ------------------------------------------------ console + timer
    def append(self, s, line):
        s.log.append(line)
        if len(s.log) > 5000:
            del s.log[:1000]
        if s is self.cur:
            self.log.appendPlainText(line)

    def send_cmd(self):
        s = self.cur
        t = self.cmd.text().strip()
        if not s or not t or not s.running:
            return
        t = t.lstrip("/")
        s.add_history(t)
        self.append(s, f"> {t}")
        s.proc.send(t)
        self.cmd.clear()
        if re.match(r"^(whitelist|op|deop|ban|pardon)\b", t):
            s.refresh_at = time.time() + 1.5

    def handle_line(self, s, line):
        if not s.ready and re.search(r"Done \([\d.,]+s\)!", line):
            s.ready = True
        m = re.search(r"\]: (\.?[A-Za-z0-9_]{1,16}) joined the game", line)
        if m and m.group(1) not in s.online:
            s.online.append(m.group(1))
        m = re.search(r"\]: (\.?[A-Za-z0-9_]{1,16}) left the game", line)
        if m and m.group(1) in s.online:
            s.online.remove(m.group(1))
        m = re.search(r"There are \d+ of a max of \d+ players online:\s*(.*)$", line)
        if m:
            s.online = [x.strip() for x in m.group(1).split(",") if x.strip()]
        if s.backup and not s.backup.get("saved") and re.search(r"Saved the game", line):
            s.backup["saved"] = True

    def update_chips(self):
        for c in self.chips:
            c.update()

    def on_tick(self):
        self.tick += 1
        now = time.time()
        for s in list(self.servers):
            n = 0
            q = s.proc.lines
            while n < 300:
                try:
                    line = q.get_nowait()
                except Exception:
                    break
                n += 1
                self.handle_line(s, line)
                self.append(s, line)
            if s.was_running and not s.running:
                self.on_exit(s)
            if s.running and s.stopping and now > s.stop_deadline:
                self.append(s, "[CombatHosting] The server didn't stop within 60 seconds; closing it.")
                s.proc.kill()
            if s.running and getattr(s, "stat_resolve_at", 0) and now > s.stat_resolve_at:
                s.stat_resolve_at = 0
                s.stat_pid = core.resolve_stat_pid(s.proc.proc.pid); s._ps = None
            if s.backup:
                self.backup_step(s)
            if s.refresh_at and now > s.refresh_at:
                s.refresh_at = 0
                if s is self.cur and self.page == "Players":
                    self.refresh_players()
        if self.tick % 10 == 0:
            for s in self.servers:
                if s.running or s.external_pid:
                    s.update_stats()
        if self.tick % 25 == 0:
            for s in self.servers:
                if not s.running:
                    s.update_external()
                c = s.cfg
                if s.running and s.ready and not s.stopping and c["AutoBackup"] and not s.backup and now - s.last_auto_backup > c["BackupIntervalMin"] * 60:
                    s.last_auto_backup = now
                    self.start_backup(s, True)
        for kind, s, job in list(self.jobs):
            if job.get("done"):
                self.jobs.remove((kind, s, job))
                if kind == "java":
                    s.java_job = None
                    if job.get("error"):
                        self.append(s, f"[CombatHosting] Java download failed: {job['error']}")
                        if s is self.cur:
                            msg(self, f"Java couldn't be downloaded:\n{job['error']}\n\nInstall Java yourself, or choose it in Options.")
                    else:
                        self.append(s, "[CombatHosting] Java is ready.")
                        self.start_server(s)
                elif kind == "update":
                    self.finish_update_download(job)
                elif kind == "check":
                    self.finish_update_check(job)
            elif kind == "java" and s is self.cur and self.tick % 5 == 0:
                pr = job.get("progress", -1)
                self.s_status_note.setText(str(job.get("status", "")) + (f" {pr}%" if 0 <= pr <= 100 else ""))
            elif kind == "update" and self.tick % 5 == 0:
                pr = job.get("progress", -1)
                self.a_upd_status.setText(str(job.get("status", "Downloading update...")) + (f" {pr}%" if 0 <= pr <= 100 else ""))
        if self.tick % 5 == 0:
            self.update_chips()
            if self.cur and self.page == "Server":
                self.refresh_server_page()
            elif self.cur and self.page == "Console":
                self.cmd_send.setEnabled(self.cur.running); self.cmd.setEnabled(self.cur.running)
            elif self.cur and self.page == "Backups" and self.tick % 25 == 0:
                self.b_make.setEnabled(not self.cur.backup)

    def on_exit(self, s):
        s.was_running = False
        code = s.proc.proc.returncode if s.proc.proc else None
        clean = s.stopping
        s.ready = s.stopping = False; s.online = []; s.stat_pid = 0; s.cpu = 0.0; s.ram = 0; s._ps = None
        if s.backup:
            s.backup = None
        try:
            pf = s.path / "server.pid"
            if pf.exists() and "CombatHosting" in pf.read_text(errors="replace"):
                pf.unlink()
        except Exception:
            pass
        self.append(s, "[CombatHosting] Server stopped." if clean or code == 0 else f"[CombatHosting] The server closed unexpectedly (exit code {code}). Check the console above.")
        if s is self.cur:
            self.refresh_page()
        self.update_chips()
        if self.close_after_stop and not any(x.running for x in self.servers):
            self.force_close = True
            QTimer.singleShot(200, self.close)
        if self.pending_update and not any(x.running for x in self.servers):
            self.do_apply_update()

    # ------------------------------------------------ players
    def refresh_players(self):
        s = self.cur
        self.wl_toggle.setChecked(s.prop("white-list", "false").lower() == "true")
        self.plists["online"].clear(); self.plists["online"].addItems(s.players_now())
        for key, f in LIST_FILES.items():
            lw = self.plists[key]; lw.clear()
            for e in core.read_json_list(s, f):
                if isinstance(e, dict) and e.get("name"):
                    lw.addItem(e["name"])

    def toggle_whitelist(self, on):
        s = self.cur
        if s.running:
            s.proc.send("whitelist on" if on else "whitelist off")
            self.append(s, f"> whitelist {'on' if on else 'off'}")
        core.save_props(s.path, {"white-list": "true" if on else "false"})

    def player_add(self, key, ed):
        s = self.cur
        name = ed.text().strip()
        if not re.match(r"^\.?[A-Za-z0-9_]{1,16}$", name):
            return msg(self, "That isn't a valid Minecraft name.")
        cmd = {"whitelist": "whitelist add", "ops": "op", "bans": "ban"}[key]
        if s.running:
            s.proc.send(f"{cmd} {name}"); self.append(s, f"> {cmd} {name}")
            s.refresh_at = time.time() + 1.5
        else:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                prof = core.mc_profile(name)
            finally:
                QApplication.restoreOverrideCursor()
            if not prof:
                return msg(self, f"Couldn't find the Minecraft account '{name}' (or no internet). Start the server and try again.")
            items = core.read_json_list(s, LIST_FILES[key])
            if any(isinstance(e, dict) and e.get("name", "").lower() == prof["name"].lower() for e in items):
                return msg(self, f"{prof['name']} is already on that list.")
            e = {"uuid": prof["uuid"], "name": prof["name"]}
            if key == "ops":
                e.update(level=4, bypassesPlayerLimit=False)
            elif key == "bans":
                e.update(created=datetime.now().strftime("%Y-%m-%d %H:%M:%S +0000"), source="CombatHosting", expires="forever", reason="Banned by an operator.")
            items.append(e)
            core.write_json_list(s, LIST_FILES[key], items)
            self.refresh_players()
        ed.clear()

    def player_remove(self, key):
        s = self.cur
        it = self.plists[key].currentItem()
        if not it:
            return msg(self, "Click a player in the list first.")
        name = it.text()
        cmd = {"whitelist": "whitelist remove", "ops": "deop", "bans": "pardon"}[key]
        if s.running:
            s.proc.send(f"{cmd} {name}"); self.append(s, f"> {cmd} {name}")
            s.refresh_at = time.time() + 1.5
        else:
            items = [e for e in core.read_json_list(s, LIST_FILES[key]) if not (isinstance(e, dict) and e.get("name") == name)]
            core.write_json_list(s, LIST_FILES[key], items)
            self.refresh_players()

    def online_action(self, cmd):
        s = self.cur
        it = self.plists["online"].currentItem()
        if not s.running or not it:
            return msg(self, "Click an online player first.")
        s.proc.send(f"{cmd} {it.text()}"); self.append(s, f"> {cmd} {it.text()}")
        s.refresh_at = time.time() + 1.5

    # ------------------------------------------------ mods
    def refresh_mods(self):
        s = self.cur
        self.m_list.clear()
        md = s.path / "mods"
        if not s.is_fabric():
            self.m_note.setText("This server runs Vanilla, which doesn't load mods. Create a Fabric server to use mods.")
        else:
            self.m_note.setText(f"Fabric server for Minecraft {s.mc_version()}. Mods live in {md}")
        if md.is_dir():
            for f in sorted(md.iterdir(), key=lambda p: p.name.lower()):
                if f.is_file() and (f.suffix == ".jar" or f.name.endswith(".jar.disabled")):
                    on = f.suffix == ".jar"
                    QTreeWidgetItem(self.m_list, [f.name, fmt_size(f.stat().st_size), "Enabled" if on else "Disabled"])

    def toggle_mod(self):
        s = self.cur
        it = self.m_list.currentItem()
        if not it:
            return msg(self, "Click a mod first.")
        f = s.path / "mods" / it.text(0)
        new = f.with_name(f.name[:-9]) if f.name.endswith(".disabled") else f.with_name(f.name + ".disabled")
        try:
            f.rename(new)
        except Exception as e:
            return msg(self, f"Couldn't change it (stop the server first?): {e}")
        self.refresh_mods()
        if s.running:
            self.statusBar().showMessage("Restart the server to apply mod changes.", 4000)

    def add_mod(self):
        s = self.cur
        fs, _ = QFileDialog.getOpenFileNames(self, "Choose mod .jar files", str(Path.home() / "Downloads"), "Mods (*.jar)")
        if not fs:
            return
        md = s.path / "mods"; md.mkdir(exist_ok=True)
        for f in fs:
            shutil.copy2(f, md / Path(f).name)
        self.refresh_mods()

    def open_modrinth(self):
        s = self.cur
        webbrowser.open(f"https://modrinth.com/mods?g=categories:fabric&v={s.mc_version()}&e=server" if s else "https://modrinth.com/mods")

    # ------------------------------------------------ options
    def refresh_options(self):
        s = self.cur
        s.cfg = core.read_srv_config(s.path)
        c = s.cfg
        self.o_min.setValue(c["MinRamGB"]); self.o_max.setValue(c["MaxRamGB"]); self.o_java.setText(c["JavaPath"])
        need = c.get("RequiredJava") or guess_java(s.mc_version())
        j = core.find_java(self.cfg.root_folder, need)
        self.o_java_note.setText(f"Minecraft {s.mc_version()} needs Java {need}{'' if need <= 8 else '+'}. Automatic choice: "
                                 + (f"Java {j['major']} ({j['exe']})" if j else "none installed yet (offered when you press Start)"))
        self.o_ab.setChecked(c["AutoBackup"]); self.o_ab_int.setValue(c["BackupIntervalMin"]); self.o_ab_keep.setValue(c["BackupKeep"])
        p = s.props()
        self.o_motd.setText(p.get("motd", "")); self.o_port.setValue(s.port())
        self.o_maxp.setValue(int(p.get("max-players", "20") or 20) if str(p.get("max-players", "20")).isdigit() else 20)
        self.o_diff.setCurrentText(p.get("difficulty", "normal") or "normal"); self.o_mode.setCurrentText(p.get("gamemode", "survival") or "survival")
        tb = lambda k, d: (p.get(k, d) or d).lower() == "true"
        self.o_pvp.setChecked(tb("pvp", "true")); self.o_hc.setChecked(tb("hardcore", "false")); self.o_cb.setChecked(tb("enable-command-block", "false"))
        self.o_online.setChecked(tb("online-mode", "true"))
        v = p.get("view-distance", "10"); self.o_view.setValue(int(v) if v.isdigit() else 10)
        self.o_seed.setText(p.get("level-seed", "") or "(random)")

    def browse_java(self):
        f, _ = QFileDialog.getOpenFileName(self, "Choose java" + (".exe" if core.IS_WIN else ""), "", "Java (java.exe)" if core.IS_WIN else "All files (*)")
        if f:
            i = core.java_info(f)
            if not i:
                return msg(self, "That doesn't look like a working Java.")
            self.o_java.setText(i["exe"])

    def save_mem(self):
        s = self.cur
        mn, mx = self.o_min.value(), self.o_max.value()
        if mn > mx:
            return msg(self, "Min RAM can't be more than Max RAM.")
        tot = core.total_ram_gb()
        if mx > tot - 2 and choice(self, "Memory", f"This computer has {tot} GB. Giving the server {mx} GB may slow everything down. Save anyway?", ["Save", "Cancel"]) != 0:
            return
        j = self.o_java.text().strip()
        if j and not core.java_info(j):
            return msg(self, "That Java path doesn't work.")
        s.cfg.update(MinRamGB=mn, MaxRamGB=mx, JavaPath=j)
        self.backup_file(s, "combathosting.json"); s.save_cfg()
        self.statusBar().showMessage("Saved. Applies on the next start." if s.running else "Saved.", 3000); self.refresh_options()

    def save_backup_cfg(self):
        s = self.cur
        s.cfg.update(AutoBackup=self.o_ab.isChecked(), BackupIntervalMin=self.o_ab_int.value(), BackupKeep=self.o_ab_keep.value())
        s.save_cfg(); s.last_auto_backup = time.time()
        self.statusBar().showMessage("Backup schedule saved.", 3000)

    def save_props(self):
        s = self.cur
        port = self.o_port.value()
        if port != s.port():
            used = self.used_ports(s)
            why = core.port_problem(port, used, s.props())
            if why:
                fp = core.next_free_port(port, used)
                if choice(self, "Port is taken", f"{why}\n\nUse the free port {fp}, or go back and choose another one.",
                          [f"Use port {fp}", "Choose another port"]) != 0:
                    return
                port = fp; self.o_port.setValue(fp)
        motd = self.o_motd.text()
        if re.search(r"[^\x20-\x7E\u00A0-\u00FF§]", motd):
            return msg(self, "The message can only use normal characters.")
        self.backup_file(s, "server.properties")
        core.set_server_port(s.path, port)
        core.save_props(s.path, {"motd": motd, "max-players": str(self.o_maxp.value()),
                                 "difficulty": self.o_diff.currentText(), "gamemode": self.o_mode.currentText(),
                                 "pvp": str(self.o_pvp.isChecked()).lower(), "hardcore": str(self.o_hc.isChecked()).lower(),
                                 "enable-command-block": str(self.o_cb.isChecked()).lower(), "online-mode": str(self.o_online.isChecked()).lower(),
                                 "view-distance": str(self.o_view.value())})
        self.statusBar().showMessage("Saved. Restart the server to apply." if s.running else "Saved.", 3000)

    def backup_file(self, s, name):
        """Keep one .bak copy of a settings file before CombatHosting changes it."""
        f = s.path / name
        try:
            if f.exists() and not (s.path / (name + ".bak")).exists():
                shutil.copy2(f, s.path / (name + ".bak"))
        except Exception:
            pass

    def open_rel(self, rel):
        s = self.cur
        if not s:
            return
        if rel == "@world":
            p = s.world_dir()
        elif rel.endswith("/"):
            p = s.path / rel.rstrip("/"); p.mkdir(exist_ok=True)
        else:
            p = s.path / rel if rel else s.path
        if not p.exists():
            return msg(self, f"{p.name} doesn't exist yet. It's created when the server runs.")
        core.open_path(p)

    # ------------------------------------------------ backups
    def refresh_backups(self):
        s = self.cur
        self.b_list.clear()
        c = s.cfg
        self.b_note.setText((f"Automatic: every {c['BackupIntervalMin']} min while running, newest {c['BackupKeep']} kept." if c["AutoBackup"] else "Automatic backups are off.")
                            + f"  World: {s.world_dir().name}.  " + (s.last_backup_msg or ""))
        bd = s.backup_dir()
        if bd.is_dir():
            for f in sorted(bd.glob("*.zip"), key=lambda p: p.stat().st_mtime, reverse=True):
                st = f.stat()
                QTreeWidgetItem(self.b_list, [f.name, datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"), fmt_size(st.st_size),
                                              "Automatic" if "-auto-" in f.name else "Manual"])
        self.b_make.setEnabled(not s.backup)

    def start_backup(self, s, auto):
        if not s or s.backup:
            return
        wd = s.world_dir()
        if not wd.is_dir():
            if not auto:
                msg(self, "There's no world to back up yet. Start the server once first.")
            return
        if s.external_pid and not auto:
            if choice(self, "Backup", "This server is running from another program, so CombatHosting can't pause saving. The backup may miss the last few seconds. Continue?",
                      ["Back up", "Cancel"]) != 0:
                return
        s.backup_dir().mkdir(exist_ok=True)
        name = f"{wd.name}-{'auto-' if auto else ''}{datetime.now():%Y-%m-%d_%H-%M-%S}.zip"
        s.backup = {"auto": auto, "dest": s.backup_dir() / name, "saved": not s.running, "t": time.time(), "zip": None}
        if s.running:
            s.proc.send("save-off"); s.proc.send("save-all flush")
            self.append(s, "[CombatHosting] Backup: saving the world...")
        if s is self.cur and self.page == "Backups":
            self.b_make.setEnabled(False)

    def backup_step(self, s):
        b = s.backup
        if b["zip"] is None:
            if b["saved"] or time.time() - b["t"] > 30:
                b["zip"] = {"done": False}
                threading.Thread(target=core.zip_world, args=(s.world_dir(), b["dest"], b["zip"]), daemon=True).start()
            return
        if not b["zip"]["done"]:
            return
        if s.running:
            s.proc.send("save-on")
        r = b["zip"]
        s.backup = None
        if r.get("error"):
            s.last_backup_msg = f"Last backup failed: {r['error']}"
            self.append(s, f"[CombatHosting] Backup failed: {r['error']}")
        else:
            s.last_backup_msg = f"Last backup {datetime.now():%H:%M}: {r.get('msg', '')}"
            self.append(s, f"[CombatHosting] Backup saved: {b['dest'].name} ({r.get('msg', '')})")
            if b["auto"]:
                autos = sorted(s.backup_dir().glob("*-auto-*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)
                for old in autos[s.cfg["BackupKeep"]:]:
                    try:
                        old.unlink()
                    except Exception:
                        pass
        if s is self.cur and self.page == "Backups":
            self.refresh_backups()

    def restore_backup(self):
        s = self.cur
        it = self.b_list.currentItem()
        if not it:
            return msg(self, "Click a backup first.")
        if s.running or s.external_pid:
            return msg(self, "Stop the server before restoring a backup.")
        z = s.backup_dir() / it.text(0)
        wd = s.world_dir()
        if choice(self, "Restore", f"Replace the current world with {z.name}?\n\nThe current world is kept as a copy next to it first.", ["Restore", "Cancel"], ["danger", None]) != 0:
            return
        keep = None
        try:
            if wd.exists():
                keep = wd.with_name(f"{wd.name}-before-restore-{datetime.now():%Y%m%d-%H%M%S}")
                os.rename(wd, keep)
            with zipfile.ZipFile(z) as zf:
                zf.extractall(wd)
            msg(self, "Restored." + (f" The previous world was kept as:\n{keep.name}" if keep else ""))
        except Exception as e:
            msg(self, f"Restore failed: {e}")

    def delete_backup(self):
        s = self.cur
        it = self.b_list.currentItem()
        if not it:
            return msg(self, "Click a backup first.")
        if choice(self, "Delete", f"Delete the backup {it.text(0)}? This can't be undone.", ["Delete", "Cancel"], ["danger", None]) == 0:
            try:
                (s.backup_dir() / it.text(0)).unlink()
            except Exception as e:
                msg(self, f"Couldn't delete it: {e}")
            self.refresh_backups()

    # ------------------------------------------------ app settings
    def set_check_updates(self, on):
        self.cfg.check_updates = on; self.cfg.save()

    def make_shortcut(self):
        exe = core.app_install_path()
        if not exe:
            return msg(self, "Shortcuts can be made from the packaged app only.")
        try:
            if core.IS_WIN:
                desk = subprocess.run(["powershell", "-NoProfile", "-Command", "[Environment]::GetFolderPath('Desktop')"], capture_output=True, text=True,
                                      creationflags=core.NO_WINDOW).stdout.strip() or str(Path.home() / "Desktop")
                lnk = Path(desk) / "CombatHosting.lnk"
                ps = (f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{lnk}');$s.TargetPath='{exe}';"
                      f"$s.WorkingDirectory='{exe.parent}';$s.IconLocation='{exe},0';$s.Description='CombatHosting';$s.Save()")
                subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True, creationflags=core.NO_WINDOW)
            elif core.IS_LINUX:
                desk = Path(subprocess.run(["xdg-user-dir", "DESKTOP"], capture_output=True, text=True).stdout.strip() or Path.home() / "Desktop")
                lnk = desk / "CombatHosting.desktop"
                lnk.write_text(f"[Desktop Entry]\nType=Application\nName=CombatHosting\nExec=\"{exe}\"\nTerminal=false\nCategories=Game;\n")
                os.chmod(lnk, 0o755)
            else:
                return msg(self, "On macOS, drag CombatHosting from Applications to the Dock.")
            msg(self, f"Shortcut created:\n{lnk}")
        except Exception as e:
            msg(self, f"Couldn't create the shortcut: {e}")

    # ------------------------------------------------ self-update
    def start_update_check(self, manual):
        if self.update_checking:
            return
        self.update_checking = True
        job = {"done": False, "manual": manual}
        if manual:
            self.a_upd_status.setText("Checking...")

        def run():
            try:
                job["info"] = core.check_latest_release()
            except Exception as e:
                job["error"] = str(e)
            job["done"] = True
        threading.Thread(target=run, daemon=True).start()
        self.jobs.append(("check", None, job))

    def finish_update_check(self, job):
        self.update_checking = False
        if job.get("error"):
            if job["manual"]:
                self.a_upd_status.setText(f"Couldn't check for updates: {job['error']}")
            return
        info = job["info"]
        if info["tag"] and core.is_newer(info["tag"]) and info["asset"]:
            self.latest = info
            self.upd_btn.setText(f"Update to {info['tag']}"); self.upd_btn.setVisible(True)
            self.a_upd_status.setText(f"{info['tag']} is available.")
            if job["manual"] or info["tag"] != self.cfg.skip_version:
                self.offer_update(info)
        elif job["manual"]:
            self.a_upd_status.setText(f"You have the latest version ({__version__}).")

    def offer_update(self, info):
        if not info:
            return
        running = [s.name for s in self.servers if s.running]
        warn = ("\n\nUpdating restarts only the CombatHosting app. Because closing the app stops the servers it runs, these will be stopped cleanly first: "
                + ", ".join(running) + ".") if running else "\n\nOnly the CombatHosting app restarts."
        if not core.frozen():
            return msg(self, f"CombatHosting {info['tag']} is out. You're running from source; download it from:\n{info['url']}")
        notes = (info["notes"] or "")[:600]
        r = choice(self, "Update available", f"CombatHosting {info['tag']} is available (you have {__version__}).\n\n{notes}{warn}",
                   ["Update now", "Later", "Skip this version"])
        if r == 2:
            self.cfg.skip_version = info["tag"]; self.cfg.save()
        if r != 0:
            return
        job = {"status": "Downloading update...", "progress": -1, "done": False}
        threading.Thread(target=core.download_update, args=(info, job), daemon=True).start()
        self.jobs.append(("update", None, job))
        self.upd_btn.setEnabled(False); self.upd_btn.setText("Downloading...")

    def finish_update_download(self, job):
        if job.get("error"):
            self.upd_btn.setEnabled(True); self.upd_btn.setText("Update available")
            self.a_upd_status.setText(f"Update failed: {job['error']}")
            return msg(self, f"The update couldn't be downloaded:\n{job['error']}")
        self.pending_update = job["staged"]
        running = [s for s in self.servers if s.running]
        if running:
            self.a_upd_status.setText("Stopping servers before restarting the app...")
            for s in running:
                self.stop_server(s)
        else:
            self.do_apply_update()

    def do_apply_update(self):
        staged, self.pending_update = self.pending_update, None
        try:
            core.apply_update(staged)
        except Exception as e:
            return msg(self, f"Couldn't install the update: {e}")
        self.force_close = True
        self.close()

    # ------------------------------------------------ closing
    def closeEvent(self, e):
        if self.force_close:
            self.timer.stop(); self.poller.stop()
            for s in self.servers:
                if s.was_running and not s.running:
                    s.was_running = False
                    try:
                        pf = s.path / "server.pid"
                        if pf.exists() and "CombatHosting" in pf.read_text(errors="replace"):
                            pf.unlink()
                    except Exception:
                        pass
            e.accept(); return
        running = [s for s in self.servers if s.running]
        if not running:
            e.accept(); return
        names = ", ".join(s.name for s in running)
        r = choice(self, "Close CombatHosting", f"These servers are running in CombatHosting: {names}\n\nClosing the app stops them (the worlds are saved first).",
                   ["Stop servers and close", "Cancel"], ["danger", None])
        e.ignore()
        if r != 0:
            return
        self.close_after_stop = True
        for s in running:
            self.stop_server(s)
        self.statusBar().showMessage("Stopping servers, the app closes when they're done...")


def guess_java(ver: str) -> int:
    """Java version Mojang requires for a Minecraft version, used when combathosting.json doesn't say."""
    nums = core.parse_ver(ver) or (0,)
    if nums[0] >= 26:
        return 25
    if nums[0] != 1 or len(nums) < 2:
        return 21
    minor = nums[1]; patch = nums[2] if len(nums) > 2 else 0
    if minor > 20 or (minor == 20 and patch >= 5):
        return 21
    if minor >= 18:
        return 17
    if minor == 17:
        return 16
    return 8


def main():
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME); app.setOrganizationName(APP_NAME)
    app.setStyle("Fusion")
    app.setPalette(T.palette())
    app.setStyleSheet(T.QSS); app.setFont(T.font(10))
    app.setWindowIcon(T.app_icon())
    shots = os.environ.get("CH_SCREENSHOT_DIR")
    core.config_dir().mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(core.config_dir() / "app.lock"))
    if not shots and not lock.tryLock(100):
        msg(None, "CombatHosting is already open.")
        return 0
    core.cleanup_old_update()
    cfg = core.AppConfig.load()
    if not cfg.root_folder or not Path(cfg.root_folder).is_dir():
        if shots:
            cfg.root_folder = str(core.default_root()); Path(cfg.root_folder).mkdir(parents=True, exist_ok=True)
        else:
            p = choose_root(None, not cfg.root_folder, cfg.root_folder)
            if not p:
                return 0
            cfg.root_folder = p
        cfg.save()
    w = MainWindow(cfg)
    if shots:
        return screenshot_mode(app, w, shots)
    w.show()
    return app.exec()


def screenshot_mode(app, w, out):
    """Render each page to PNG without showing the window on screen (used for tests and the README)."""
    Path(out).mkdir(parents=True, exist_ok=True)
    pages = [p for p in os.environ.get("CH_SHOTPAGES", ",".join(n for n, _ in PAGES)).split(",") if p]
    w.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    w.move(-3000, -3000); w.show()
    state = {"i": 0}

    def step():
        if state["i"] < len(pages):
            p = pages[state["i"]]
            if w.cur or p == "App":
                w.show_page(p)
            QTimer.singleShot(1200, lambda: (w.grab().save(str(Path(out) / f"{state['i']:02d}-{p.lower()}.png")), state.update(i=state["i"] + 1), step()))
        else:
            w.force_close = True; w.close(); app.quit()
    QTimer.singleShot(int(os.environ.get("CH_SHOT_DELAY", "3000")), step)
    return app.exec()
