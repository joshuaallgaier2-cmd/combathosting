"""CombatHosting look, matched to the combatlethality site: brand blue on soft charcoal (dark variant)."""
from PySide6.QtCore import Qt, QRectF, QPointF
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap, QBrush, QPolygonF, QPalette
import sys

# Palette shared with the combatlethality website (dark variant)
BG = "#141619"          # page background
RAIL = "#111316"        # side rail, a touch deeper than BG
PANEL = "#1C1F24"       # top bar / panels
CARD = "#1C1F24"        # cards
CARD2 = "#252930"       # secondary surface
BORDER = "#2B2F35"      # rgba(255,255,255,0.08) over CARD
TEXT = "#E6E8EC"
MUTED = "#949BA6"
ACCENT = "#3B5BDB"      # brand blue
ACCENT_L = "#748FFC"    # light blue (hover, links, icons on dark)
ACCENT_D = "#2B44B8"    # pressed / selection
DANGER = "#E03131"      # red: stopped / error
OK = "#2F9E44"          # green: running
WARN = "#E67700"        # orange: starting
EXT = "#748FFC"         # running elsewhere (light blue)
INPUT = "#17191D"       # text inputs / lists
LOG_BG = "#101215"

if sys.platform.startswith("win"):
    FAMILIES = ["SF Pro Display", "Plus Jakarta Sans", "Helvetica Neue", "Segoe UI", "Arial"]
    MONO = ["Cascadia Mono", "Consolas"]
elif sys.platform == "darwin":
    FAMILIES = ["SF Pro Display", "Plus Jakarta Sans", "Helvetica Neue", "Arial"]
    MONO = ["Menlo", "Monaco"]
else:
    FAMILIES = ["SF Pro Display", "Plus Jakarta Sans", "Helvetica Neue", "Cantarell", "Noto Sans", "DejaVu Sans", "Arial"]
    MONO = ["DejaVu Sans Mono", "Noto Mono", "Monospace"]


def font(size=10, bold=False, mono=False):
    f = QFont()
    f.setFamilies(MONO if mono else FAMILIES)
    f.setPointSizeF(size)
    if bold:
        f.setWeight(QFont.Weight.DemiBold)
    return f


QSS = f"""
* {{ color: {TEXT}; }}
QMainWindow, QWidget#root {{ background: {BG}; }}
QWidget#content, QStackedWidget, QScrollArea, QScrollArea > QWidget > QWidget {{ background: {BG}; }}
QFrame#topbar {{ background: {PANEL}; border-bottom: 1px solid {BORDER}; }}
QFrame#rail {{ background: {RAIL}; border-right: 1px solid {BORDER}; }}
QFrame#card {{ background: {CARD}; border: 1px solid {BORDER}; border-radius: 14px; }}
QLabel {{ background: transparent; }}
QLabel#h1 {{ font-size: 22pt; font-weight: 600; }}
QLabel#cardtitle {{ color: {MUTED}; font-size: 8.5pt; font-weight: 600; letter-spacing: 1px; }}
QLabel#muted {{ color: {MUTED}; }}
QLabel#big {{ font-size: 15pt; font-weight: 600; }}
QPushButton {{ background: {CARD2}; border: 1px solid {BORDER}; border-radius: 10px; padding: 8px 16px; }}
QPushButton:hover {{ background: #2D323A; }}
QPushButton:pressed {{ background: #20242A; }}
QPushButton:disabled {{ color: #6B7380; background: #1F2227; }}
QPushButton#primary {{ background: {ACCENT}; color: #FFFFFF; border: none; font-weight: 600; }}
QPushButton#primary:hover {{ background: {ACCENT_L}; }}
QPushButton#primary:pressed {{ background: {ACCENT_D}; }}
QPushButton#primary:disabled {{ background: #232A44; color: #7C86A8; }}
QPushButton#danger {{ background: {DANGER}; color: white; border: none; font-weight: 600; }}
QPushButton#danger:hover {{ background: #E85050; }}
QPushButton#ghost {{ background: transparent; border: 1px solid {BORDER}; }}
QPushButton#ghost:hover {{ background: {CARD2}; }}
QLineEdit, QSpinBox, QComboBox, QPlainTextEdit {{ background: {INPUT}; border: 1px solid {BORDER}; border-radius: 8px; padding: 5px 7px; selection-background-color: {ACCENT}; selection-color: #FFFFFF; }}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus {{ border: 1px solid {ACCENT_L}; }}
QComboBox QAbstractItemView {{ background: {CARD}; border: 1px solid {BORDER}; selection-background-color: {ACCENT_D}; }}
QListWidget, QTreeWidget {{ background: {INPUT}; border: 1px solid {BORDER}; border-radius: 10px; outline: none; }}
QListWidget::item, QTreeWidget::item {{ padding: 4px; }}
QListWidget::item:selected, QTreeWidget::item:selected {{ background: {ACCENT_D}; color: white; }}
QHeaderView::section {{ background: {CARD2}; color: {MUTED}; border: none; padding: 5px; }}
QCheckBox::indicator, QRadioButton::indicator {{ width: 16px; height: 16px; }}
QProgressBar {{ background: {INPUT}; border: 1px solid {BORDER}; border-radius: 5px; height: 10px; text-align: center; color: transparent; }}
QProgressBar::chunk {{ background: {ACCENT_L}; border-radius: 4px; }}
QScrollBar:vertical {{ background: transparent; width: 10px; }}
QScrollBar::handle:vertical {{ background: {BORDER}; border-radius: 5px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 8px; }}
QScrollBar::handle:horizontal {{ background: {BORDER}; border-radius: 4px; }}
QToolTip {{ background: {CARD2}; color: {TEXT}; border: 1px solid {BORDER}; }}
QMessageBox, QDialog {{ background: {PANEL}; }}
QMenu {{ background: {CARD}; border: 1px solid {BORDER}; border-radius: 10px; padding: 4px; }}
QMenu::item:selected {{ background: {ACCENT_D}; }}
"""


def palette() -> QPalette:
    """Fusion palette so native-drawn bits (checkboxes, selection, spin arrows) use the brand blue instead of the OS accent."""
    pal = QPalette()
    for role, col in ((QPalette.Window, BG), (QPalette.WindowText, TEXT), (QPalette.Base, INPUT), (QPalette.AlternateBase, CARD),
                      (QPalette.Text, TEXT), (QPalette.Button, CARD2), (QPalette.ButtonText, TEXT), (QPalette.ToolTipBase, CARD2),
                      (QPalette.ToolTipText, TEXT), (QPalette.Highlight, ACCENT), (QPalette.HighlightedText, "#FFFFFF"),
                      (QPalette.Link, ACCENT_L), (QPalette.PlaceholderText, MUTED),
                      (QPalette.Mid, "#4A515C"), (QPalette.Dark, "#4A515C"), (QPalette.Light, "#3A404A")):
        pal.setColor(role, QColor(col))
    return pal


def logo_pixmap(size=64) -> QPixmap:
    """Shield with crossed swords, drawn from scratch."""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    s = size / 64.0
    shield = QPainterPath()
    shield.moveTo(32 * s, 3 * s)
    shield.lineTo(57 * s, 11 * s)
    shield.cubicTo(57 * s, 36 * s, 48 * s, 52 * s, 32 * s, 61 * s)
    shield.cubicTo(16 * s, 52 * s, 7 * s, 36 * s, 7 * s, 11 * s)
    shield.closeSubpath()
    p.fillPath(shield, QColor(CARD2))
    p.setPen(QPen(QColor(ACCENT_L), 3 * s))
    p.drawPath(shield)
    for ang in (45, -45):
        p.save()
        p.translate(32 * s, 32 * s)
        p.rotate(ang)
        blade = QPolygonF([QPointF(-2.6 * s, 10 * s), QPointF(-2.6 * s, -16 * s), QPointF(0, -21 * s), QPointF(2.6 * s, -16 * s), QPointF(2.6 * s, 10 * s)])
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#E9ECEF"))
        p.drawPolygon(blade)
        p.setBrush(QColor(ACCENT))
        p.drawRoundedRect(QRectF(-8 * s, 9 * s, 16 * s, 3.5 * s), 1.5 * s, 1.5 * s)
        p.setBrush(QColor(DANGER))
        p.drawRoundedRect(QRectF(-2 * s, 12.5 * s, 4 * s, 8 * s), 1 * s, 1 * s)
        p.restore()
    p.end()
    return pm


def app_icon() -> QIcon:
    ic = QIcon()
    for sz in (16, 24, 32, 48, 64, 128, 256):
        ic.addPixmap(logo_pixmap(sz))
    return ic


def rail_icon(kind: str, color: str = TEXT, size: int = 26) -> QIcon:
    """Simple line icons for the side rail."""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor(color), 2.0)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    k = size / 26.0
    def R(x, y, w, h, r=2):
        p.drawRoundedRect(QRectF(x * k, y * k, w * k, h * k), r * k, r * k)
    def L(x1, y1, x2, y2):
        p.drawLine(QPointF(x1 * k, y1 * k), QPointF(x2 * k, y2 * k))
    if kind == "server":
        R(4, 4, 18, 7); R(4, 15, 18, 7)
        p.setBrush(QColor(color)); p.drawEllipse(QPointF(8 * k, 7.5 * k), 1.2 * k, 1.2 * k); p.drawEllipse(QPointF(8 * k, 18.5 * k), 1.2 * k, 1.2 * k)
    elif kind == "console":
        R(3, 4, 20, 18); L(7, 10, 10, 13); L(10, 13, 7, 16); L(12, 17, 17, 17)
    elif kind == "players":
        p.drawEllipse(QPointF(10 * k, 9 * k), 3.5 * k, 3.5 * k); p.drawArc(QRectF(3 * k, 14 * k, 14 * k, 12 * k), 0, 180 * 16)
        p.drawEllipse(QPointF(18 * k, 10 * k), 2.6 * k, 2.6 * k); L(20, 16, 23, 20)
    elif kind == "mods":
        R(4, 9, 13, 13); R(9, 4, 13, 13)
    elif kind == "options":
        L(4, 7, 22, 7); L(4, 13, 22, 13); L(4, 19, 22, 19)
        p.setBrush(QColor(BG)); p.drawEllipse(QPointF(9 * k, 7 * k), 2.2 * k, 2.2 * k); p.drawEllipse(QPointF(17 * k, 13 * k), 2.2 * k, 2.2 * k); p.drawEllipse(QPointF(11 * k, 19 * k), 2.2 * k, 2.2 * k)
    elif kind == "backups":
        R(4, 5, 18, 5, 1); R(5, 10, 16, 11, 1); L(10, 14, 16, 14)
    elif kind == "files":
        path = QPainterPath(); path.moveTo(3 * k, 7 * k); path.lineTo(10 * k, 7 * k); path.lineTo(12 * k, 9 * k); path.lineTo(23 * k, 9 * k)
        path.lineTo(23 * k, 21 * k); path.lineTo(3 * k, 21 * k); path.closeSubpath(); p.drawPath(path)
    elif kind == "app":
        p.drawEllipse(QPointF(13 * k, 13 * k), 9 * k, 9 * k); L(13, 12, 13, 18)
        p.setBrush(QColor(color)); p.drawEllipse(QPointF(13 * k, 8.5 * k), 1.1 * k, 1.1 * k)
    elif kind == "copy":
        R(8, 8, 13, 14); R(4, 4, 13, 14)
    elif kind == "folder":
        path = QPainterPath(); path.moveTo(3 * k, 7 * k); path.lineTo(10 * k, 7 * k); path.lineTo(12 * k, 9 * k); path.lineTo(23 * k, 9 * k)
        path.lineTo(23 * k, 21 * k); path.lineTo(3 * k, 21 * k); path.closeSubpath(); p.drawPath(path)
    p.end()
    return QIcon(pm)
