"""集鸡蛋铺接单助手 · PySide6 公共界面件。

只放与业务无关的可复用控件：主题 QSS、卡片、指标、分页器、卡片列表、
订单图片面板、图片预览弹窗、浮层提示。业务页面（pyside_pages_*）复用这里。
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Callable, Sequence

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QImageReader, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from jdp_common import IMG_EXTS, img_dir_for

# --------------------------------------------------------------------------- #
# 主题：深色简洁风（单一 QSS，无任何自定义绘制）
# --------------------------------------------------------------------------- #
QSS = """
* { font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif; }
QWidget { color: #e6ebf5; font-size: 13px; }
QMainWindow, QDialog, QStackedWidget { background: #0d1017; }
QWidget#loginRoot { background: #0d1017; }
QWidget#scrollHost { background: transparent; }

/* ---------------- 结构 ---------------- */
QFrame#card {
    background: #161a23; border: 1px solid #232b39; border-radius: 14px;
}
QFrame#metricCard {
    background: #141821; border: 1px solid #232b39; border-radius: 12px;
}
QFrame#divider { background: #232b39; border: none; }
QWidget#sidebar { background: #11141b; border-right: 1px solid #1c2230; }

/* ---------------- 文字 ---------------- */
QLabel#brand { font-size: 15px; font-weight: 700; color: #f2f6ff; }
QLabel#brandSub { font-size: 11px; color: #5d687c; }
QLabel#pageTitle { font-size: 19px; font-weight: 700; color: #f2f6ff; }
QLabel#pageSub { font-size: 12px; color: #737e91; }
QLabel#cardTitle { font-size: 14px; font-weight: 600; color: #eaf0fb; }
QLabel#hint { color: #737e91; font-size: 12px; }
QLabel#itemTitle { font-size: 13px; color: #e6ebf5; }
QLabel#mono { color: #7c879b; font-size: 11.5px; font-family: Consolas, monospace; }
QLabel#metricValue { font-size: 22px; font-weight: 700; color: #f2f6ff; }
QLabel#metricLabel { font-size: 11.5px; color: #737e91; }
QLabel#sideUser { font-size: 12px; color: #a3adc0; }

QLabel#pillOk {
    background: #153327; color: #4ade80; border-radius: 9px;
    padding: 2px 9px; font-size: 11px;
}
QLabel#pillWarn {
    background: #33290f; color: #fbbf24; border-radius: 9px;
    padding: 2px 9px; font-size: 11px;
}
QLabel#pillInfo {
    background: #1b2740; color: #9db8ff; border-radius: 9px;
    padding: 2px 9px; font-size: 11px;
}
QLabel#toastOk {
    background: #153327; color: #b9f6d0; border: 1px solid #2c5a45;
    border-radius: 10px; padding: 9px 18px; font-size: 13px;
}
QLabel#toastErr {
    background: #3a2126; color: #ffc7cd; border: 1px solid #5c2f36;
    border-radius: 10px; padding: 9px 18px; font-size: 13px;
}

/* ---------------- 按钮 ---------------- */
QPushButton {
    background: #1b212c; border: 1px solid #262f3e; border-radius: 8px;
    padding: 7px 14px; color: #dbe3f0;
}
QPushButton:hover { background: #212936; border-color: #334054; }
QPushButton:pressed { background: #182029; }
QPushButton:disabled { color: #4e586b; border-color: #1d2531; }
QPushButton#primary {
    background: #5b8cff; border: none; color: #ffffff; font-weight: 600;
}
QPushButton#primary:hover { background: #6d9aff; }
QPushButton#primary:pressed { background: #4d7cf0; }
QPushButton#primary:disabled { background: #2a3550; color: #7c879b; }
QPushButton#ghost {
    background: transparent; border: none; color: #9db8ff; padding: 5px 9px;
}
QPushButton#ghost:hover { background: #1a2130; }
QPushButton#danger {
    background: transparent; border: none; color: #f87171; padding: 5px 9px;
}
QPushButton#danger:hover { background: #2c1b20; }
QPushButton#thumb {
    background: #0f131a; border: 1px solid #232b39; border-radius: 8px;
}
QPushButton#thumb:hover { border-color: #5b8cff; }

/* 侧边导航 */
QPushButton#side {
    background: transparent; border: none; border-radius: 9px;
    padding: 10px 14px; text-align: left; color: #a3adc0; font-size: 13.5px;
}
QPushButton#side:hover { background: #1a2030; color: #e6ebf5; }
QPushButton#side:checked {
    background: #1b2740; color: #cfdcff; font-weight: 600;
    border-left: 3px solid #5b8cff; padding-left: 11px;
}
QPushButton#nav { background: transparent; border: none; border-radius: 8px; padding: 7px 16px; }
QPushButton#nav:hover { background: #1a2030; }
QPushButton#nav:checked { background: #1b2740; color: #9db8ff; font-weight: 600; }

/* ---------------- 输入 ---------------- */
QLineEdit {
    background: #10141b; border: 1px solid #232b39; border-radius: 9px;
    padding: 8px 12px; color: #eaf0fb; selection-background-color: #5b8cff;
}
QLineEdit:hover { border-color: #2d3a4d; }
QLineEdit:focus { border-color: #5b8cff; }
QCheckBox { color: #a3adc0; spacing: 8px; }
QCheckBox::indicator {
    width: 15px; height: 15px; border-radius: 4px;
    border: 1px solid #2d3a4d; background: #10141b;
}
QCheckBox::indicator:hover { border-color: #5b8cff; }
QCheckBox::indicator:checked { background: #5b8cff; border-color: #5b8cff; }

/* ---------------- 列表 / 表格 ---------------- */
QListWidget { background: transparent; border: none; outline: none; }
QListWidget::item {
    background: #141821; border: 1px solid #232b39; border-radius: 10px;
    padding: 10px 12px; margin-bottom: 7px; color: #e6ebf5;
}
QListWidget::item:hover { border-color: #334054; }
QListWidget::item:selected { background: #1b2740; border-color: #5b8cff; }
QFrame#listItem {
    background: #141821; border: 1px solid #232b39; border-radius: 10px;
}
QFrame#listItem:hover { border-color: #334054; background: #171d27; }
QFrame#listItem[settle="ok"] { border-color: #24503c; }
QFrame#listItem[settle="warn"] { border-color: #4a3a17; }
QTabWidget::pane { border: none; background: transparent; }
QTabBar { background: transparent; }
QTabBar::tab {
    background: #141821; color: #8b95a8; padding: 7px 18px; margin-right: 6px;
    border-radius: 8px; border: 1px solid #232b39;
}
QTabBar::tab:hover { color: #cfd8e8; border-color: #334054; }
QTabBar::tab:selected {
    background: #1b2740; color: #cfdcff; border-color: #2f4570; font-weight: 600;
}
QTableWidget {
    background: #141821; border: 1px solid #232b39; border-radius: 10px;
    gridline-color: transparent; selection-background-color: #1b2740;
    alternate-background-color: #12161e;
}
QTableWidget::item { padding: 6px 10px; border: none; }
QTableWidget::item:selected { background: #1b2740; color: #f2f6ff; }
QHeaderView::section {
    background: #11151d; color: #8b95a8; border: none;
    border-bottom: 1px solid #232b39; padding: 8px 10px; font-size: 12px;
}
QTableCornerButton::section { background: #11151d; border: none; }
QProgressBar {
    background: #10141b; border: none; border-radius: 4px; height: 8px;
}
QProgressBar::chunk { background: #5b8cff; border-radius: 4px; }

/* ---------------- 滚动 ---------------- */
QScrollArea { border: none; background: transparent; }
QScrollBar:vertical { background: transparent; width: 9px; margin: 2px; }
QScrollBar::handle:vertical {
    background: #2b3648; border-radius: 4px; min-height: 32px;
}
QScrollBar::handle:vertical:hover { background: #3a4961; }
QScrollBar:horizontal { background: transparent; height: 9px; margin: 2px; }
QScrollBar::handle:horizontal { background: #2b3648; border-radius: 4px; min-width: 32px; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QToolTip {
    background: #181d27; color: #e6ebf5; border: 1px solid #2d3a4d;
    border-radius: 6px; padding: 5px 9px;
}
QSplitter::handle { background: transparent; }
"""


# --------------------------------------------------------------------------- #
# 基础小块
# --------------------------------------------------------------------------- #
def card(title: str = '') -> tuple[QFrame, QVBoxLayout]:
    """创建一个卡片容器，返回 (卡片, 内部布局)"""
    frame = QFrame()
    frame.setObjectName('card')
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(18, 16, 18, 16)
    lay.setSpacing(12)
    if title:
        lab = QLabel(title)
        lab.setObjectName('cardTitle')
        lay.addWidget(lab)
    return frame, lay


def page_head(lay: QVBoxLayout, title: str, sub: str = '',
              action: QWidget | None = None) -> QWidget:
    """页面标题区：大标题 + 副标题，可带右上角操作按钮；返回容器"""
    box = QWidget()
    box.setStyleSheet('background: transparent;')
    col = QVBoxLayout(box)
    col.setContentsMargins(2, 0, 0, 0)
    col.setSpacing(3)
    t = QLabel(title)
    t.setObjectName('pageTitle')
    col.addWidget(t)
    s = QLabel(sub)
    s.setObjectName('pageSub')
    col.addWidget(s)
    if action is None:
        lay.addWidget(box)
    else:
        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(box)
        row.addStretch(1)
        row.addWidget(action, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addLayout(row)
    box._sub = s  # noqa: SLF001  供页面刷新时改副标题
    return box


def divider() -> QFrame:
    """1px 分隔线"""
    line = QFrame()
    line.setObjectName('divider')
    line.setFixedHeight(1)
    return line


def data_table(headers: list[str], widths: list[int | None] | None = None) -> Any:
    """统一风格的数据表格：无网格线、隔行底色、行高 38、可指定固定列宽"""
    from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTableWidget  # noqa: PLC0415

    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    table.setShowGrid(False)
    table.setAlternatingRowColors(True)
    table.setWordWrap(False)
    table.verticalHeader().setVisible(False)
    table.verticalHeader().setDefaultSectionSize(38)
    head_view = table.horizontalHeader()
    head_view.setHighlightSections(False)
    head_view.setFixedHeight(34)
    widths = widths or []
    for col in range(len(headers)):
        width = widths[col] if col < len(widths) else None
        if width:
            head_view.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            table.setColumnWidth(col, width)
        else:
            head_view.setSectionResizeMode(col, QHeaderView.ResizeMode.Stretch)
    return table


def metric_card(label: str, value: str) -> QWidget:
    """独立指标卡：大号数值 + 标签（首页概览用）"""
    frame = QFrame()
    frame.setObjectName('metricCard')
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(16, 14, 16, 14)
    lay.setSpacing(4)
    v = QLabel(value)
    v.setObjectName('metricValue')
    t = QLabel(label)
    t.setObjectName('metricLabel')
    lay.addWidget(v)
    lay.addWidget(t)
    frame._value_label = v  # noqa: SLF001  供刷新时更新
    return frame


def head(lay: QVBoxLayout, title: str, hint: str = '') -> QLabel:
    """卡片标题行：左标题 + 右灰色说明，返回说明标签（供刷新时改文字）。"""
    row = QHBoxLayout()
    row.setSpacing(10)
    lab = QLabel(title)
    lab.setObjectName('cardTitle')
    row.addWidget(lab)
    row.addStretch(1)
    hint_lab = QLabel(hint)
    hint_lab.setObjectName('hint')
    row.addWidget(hint_lab)
    lay.addLayout(row)
    return hint_lab


def head_action(lay: QVBoxLayout, title: str, hint: str,
                action: QWidget) -> QLabel:
    """卡片标题行（带右侧操作按钮），返回说明标签"""
    row = QHBoxLayout()
    row.setSpacing(10)
    lab = QLabel(title)
    lab.setObjectName('cardTitle')
    row.addWidget(lab)
    row.addStretch(1)
    hint_lab = QLabel(hint)
    hint_lab.setObjectName('hint')
    row.addWidget(hint_lab)
    row.addWidget(action)
    lay.addLayout(row)
    return hint_lab


def metric(label: str, value: str) -> QWidget:
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(2)
    v = QLabel(value)
    v.setObjectName('metricValue')
    t = QLabel(label)
    t.setObjectName('metricLabel')
    lay.addWidget(v)
    lay.addWidget(t)
    box._value_label = v  # noqa: SLF001  供刷新时更新
    return box


def pill(text: str, kind: str = 'info') -> QLabel:
    """状态胶囊：ok=绿 / warn=黄 / info=蓝"""
    lab = QLabel(text)
    lab.setObjectName({'ok': 'pillOk', 'warn': 'pillWarn'}.get(kind, 'pillInfo'))
    return lab


def ghost(text: str = '', icon: QIcon | None = None) -> QPushButton:
    btn = QPushButton(text)
    btn.setObjectName('ghost')
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    if icon is not None:
        btn.setIcon(icon)
    return btn


def open_path(path: Path) -> bool:
    """用系统默认方式打开文件/文件夹（Windows 资源管理器）"""
    try:
        os.startfile(str(path))  # noqa: S606 - Windows 打开
        return True
    except OSError:
        return False


def toast(widget: QWidget, text: str, ok: bool = True) -> None:
    """窗口底部浮出一条 2.4 秒提示，不打断操作。"""
    win = widget.window()
    if win is None:
        return
    lab = QLabel(str(text), win)
    lab.setObjectName('toastOk' if ok else 'toastErr')
    lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lab.adjustSize()
    lab.move(max(12, (win.width() - lab.width()) // 2),
             max(12, win.height() - lab.height() - 26))
    lab.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
    lab.show()
    lab.raise_()
    QTimer.singleShot(2400, lab.deleteLater)


# --------------------------------------------------------------------------- #
# 卡片列表 / 分页器
# --------------------------------------------------------------------------- #
class ClickCard(QFrame):
    """可点击的列表卡片"""

    clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName('listItem')
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mouseReleaseEvent(self, event) -> None:  # noqa: ANN001 - Qt 事件
        if event.button() == Qt.MouseButton.LeftButton and \
                self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class VList(QScrollArea):
    """垂直卡片列表：内容签名不变时不重建，避免定时刷新打断点击交互。"""

    def __init__(self, spacing: int = 6) -> None:
        super().__init__()
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._host = QWidget()
        self._host.setObjectName('scrollHost')
        self._lay = QVBoxLayout(self._host)
        self._lay.setContentsMargins(0, 0, 4, 0)
        self._lay.setSpacing(spacing)
        self._lay.addStretch(1)
        self.setWidget(self._host)
        self._sig: str | None = None

    def render(self, sig: str, items: Sequence[Any],
               builder: Callable[[Any], QWidget], empty: str = '暂无数据') -> None:
        if sig == self._sig:
            return
        self._sig = sig
        self._clear()
        if not items:
            self._lay.insertStretch(0, 1)
            lab = QLabel(empty)
            lab.setObjectName('hint')
            lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._lay.insertWidget(1, lab)
            return
        for item in items:
            self._lay.insertWidget(self._lay.count() - 1, builder(item))

    def reset(self) -> None:
        """清空签名，强制下次 render 重建"""
        self._sig = None

    def _clear(self) -> None:
        while self._lay.count() > 1:
            holder = self._lay.takeAt(0)
            w = holder.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()


class Pager(QWidget):
    """列表底部分页：上一页 / 第 x 页 / 下一页"""

    changed = Signal(int)

    def __init__(self, per: int = 6) -> None:
        super().__init__()
        self.per = per
        self.page = 1
        self.pages = 1
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        lay.addStretch(1)
        self.btn_prev = ghost('‹')
        self.btn_prev.setFixedWidth(32)
        self.lbl = QLabel('1 / 1')
        self.lbl.setObjectName('hint')
        self.btn_next = ghost('›')
        self.btn_next.setFixedWidth(32)
        lay.addWidget(self.btn_prev)
        lay.addWidget(self.lbl)
        lay.addWidget(self.btn_next)
        lay.addStretch(1)
        self.btn_prev.clicked.connect(lambda: self.goto(self.page - 1))
        self.btn_next.clicked.connect(lambda: self.goto(self.page + 1))

    def set_total(self, total: int) -> None:
        """按总条数重算页数，并把当前页夹到有效范围（不触发 changed）"""
        self.pages = max(1, (total + self.per - 1) // self.per)
        self.page = min(max(1, self.page), self.pages)
        self._sync()

    def goto(self, page: int) -> None:
        page = min(max(1, page), self.pages)
        if page == self.page:
            self._sync()
            return
        self.page = page
        self._sync()
        self.changed.emit(page)

    def reset(self) -> None:
        self.page = 1
        self._sync()

    def _sync(self) -> None:
        self.lbl.setText(f'{self.page} / {self.pages}')
        self.btn_prev.setEnabled(self.page > 1)
        self.btn_next.setEnabled(self.page < self.pages)


# --------------------------------------------------------------------------- #
# 图片：本地订单图片面板
# --------------------------------------------------------------------------- #
def order_images(order_id: str) -> list[Path]:
    """列出订单本地图片文件（与 jdp_order_images 同规则，但不依赖 NiceGUI）"""
    if not order_id:
        return []
    folder = img_dir_for(order_id)
    if not folder.exists():
        return []
    try:
        return sorted(p for p in folder.glob('*') if p.suffix.lower() in IMG_EXTS)
    except OSError:
        return []


def load_thumb(path: Path, width: int = 104, height: int = 80) -> QPixmap | None:
    """按目标尺寸解码缩略图（比先解码原图再缩放快很多）"""
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)
    size = reader.size()
    if size.isValid():
        reader.setScaledSize(size.scaled(QSize(width, height),
                                         Qt.AspectRatioMode.KeepAspectRatio))
    img = reader.read()
    if img.isNull():
        return None
    return QPixmap.fromImage(img)


class PreviewDialog(QDialog):
    """大图预览：复制图片 / 删除 / 关闭"""

    deleted = Signal()

    def __init__(self, path: Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.path = path
        self.setWindowTitle(path.name)
        self.resize(760, 620)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(10)

        row = QHBoxLayout()
        title = QLabel(path.name)
        title.setObjectName('cardTitle')
        row.addWidget(title)
        row.addStretch(1)
        row.addWidget(QLabel(f'{path.parent.name}'))
        lay.addLayout(row)

        img = QLabel()
        img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pix = QPixmap(str(path))
        if pix.isNull():
            img.setText('图片无法加载')
        else:
            img.setPixmap(pix.scaled(720, 500, Qt.AspectRatioMode.KeepAspectRatio,
                                     Qt.TransformationMode.SmoothTransformation))
        lay.addWidget(img, 1)

        btns = QHBoxLayout()
        btns.addStretch(1)
        self.btn_copy = ghost('复制图片')
        self.btn_copy.clicked.connect(self._copy)
        self.btn_open = ghost('打开文件夹')
        self.btn_open.clicked.connect(lambda: open_path(path.parent))
        self.btn_del = ghost('删除')
        self.btn_del.setObjectName('danger')
        self.btn_del.clicked.connect(self._delete)
        close = QPushButton('关闭')
        close.clicked.connect(self.close)
        for b in (self.btn_copy, self.btn_open, self.btn_del, close):
            btns.addWidget(b)
        lay.addLayout(btns)

    def _copy(self) -> None:
        pix = QPixmap(str(self.path))
        if pix.isNull():
            toast(self, '图片复制失败', ok=False)
            return
        QApplication.clipboard().setPixmap(pix)
        toast(self, '图片已复制到剪贴板')

    def _delete(self) -> None:
        ans = QMessageBox.question(self, '删除图片',
                                   f'删除「{self.path.name}」？删除后不可恢复。')
        if ans != QMessageBox.StandardButton.Yes:
            return
        try:
            self.path.unlink()
        except OSError as exc:
            toast(self, f'删除失败：{exc}', ok=False)
            return
        self.deleted.emit()
        self.close()


class ImagePanel(QWidget):
    """订单图片面板：缩略图网格 + 预览，目录有变化时自动刷新"""

    def __init__(self, per_row: int = 4) -> None:
        super().__init__()
        self.order_id = ''
        self.per_row = per_row
        self._sig: str | None = None
        self._files: list[Path] = []

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        row = QHBoxLayout()
        row.setSpacing(8)
        title = QLabel('订单图片')
        title.setObjectName('cardTitle')
        row.addWidget(title)
        self.hint = QLabel('点击左侧订单查看图片')
        self.hint.setObjectName('hint')
        row.addWidget(self.hint)
        row.addStretch(1)
        self.btn_open = ghost('打开文件夹')
        self.btn_open.clicked.connect(self._open_folder)
        self.btn_refresh = ghost('刷新')
        self.btn_refresh.clicked.connect(self.force_refresh)
        row.addWidget(self.btn_open)
        row.addWidget(self.btn_refresh)
        lay.addLayout(row)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        host = QWidget()
        host.setObjectName('scrollHost')
        self.grid = QGridLayout(host)
        self.grid.setContentsMargins(0, 0, 4, 0)
        self.grid.setSpacing(8)
        self.grid.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.scroll.setWidget(host)
        lay.addWidget(self.scroll, 1)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(2500)

    # ---- 对外 ----
    def set_order(self, order_id: str) -> None:
        self.order_id = order_id
        self.force_refresh()

    def force_refresh(self) -> None:
        self._sig = None
        self.refresh()

    def refresh(self) -> None:
        if not self.order_id:
            self._files = []
            self._render_empty('点击左侧订单查看图片')
            self.btn_open.setEnabled(False)
            return
        files = order_images(self.order_id)
        sig = '|'.join(f'{p.name}:{_mtime(p)}' for p in files)
        if sig == self._sig:
            return
        self._sig = sig
        self._files = files
        self.btn_open.setEnabled(True)
        if not files:
            self._render_empty(f'{self.order_id}  本地暂无图片')
            return
        self._clear()
        self.grid.setRowStretch(0, 0)
        self.grid.setColumnStretch(0, 0)
        for idx, path in enumerate(files):
            btn = QPushButton()
            btn.setObjectName('thumb')
            btn.setFixedSize(112, 88)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            pm = load_thumb(path)
            if pm is not None:
                btn.setIcon(QIcon(pm))
                btn.setIconSize(QSize(104, 80))
            else:
                btn.setText(path.suffix)
            btn.setToolTip(f'{path.name}\n点击预览')
            btn.clicked.connect(lambda _=False, p=path: self._preview(p))
            self.grid.addWidget(btn, idx // self.per_row, idx % self.per_row)
        self.hint.setText(f'{len(files)} 张图片')

    # ---- 内部 ----
    def _preview(self, path: Path) -> None:
        dlg = PreviewDialog(path, self)
        dlg.deleted.connect(self.force_refresh)
        dlg.exec()
        self.force_refresh()

    def _open_folder(self) -> None:
        if not self.order_id:
            return
        folder = img_dir_for(self.order_id)
        folder.mkdir(parents=True, exist_ok=True)
        if not open_path(folder):
            toast(self, '打开文件夹失败', ok=False)

    def _render_empty(self, text: str) -> None:
        self._clear()
        lab = QLabel(text)
        lab.setObjectName('hint')
        lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.grid.addWidget(lab, 0, 0, 1, self.per_row)
        self.grid.setRowStretch(0, 1)
        self.grid.setColumnStretch(0, 1)
        self.hint.setText('')

    def _clear(self) -> None:
        while self.grid.count():
            holder = self.grid.takeAt(0)
            w = holder.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()


def _mtime(path: Path) -> int:
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return 0
