"""集鸡蛋铺接单助手 · 私单页（PySide6）。

与平台订单无关的私活单：每单在 images/私_<名称>/ 下建一个文件夹，图片只存
本地（添加 / 预览 / 复制 / 删除），不与网站交互。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import time
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from jdp_common import IMG_DIR, img_dir_for
from pyside_ui import (
    PreviewDialog,
    card,
    ghost,
    load_thumb,
    open_path,
    order_images,
    page_head,
    toast,
)

PRIV_PREFIX = '私_'  # 私单文件夹统一前缀（与平台订单的纯数字目录区分开）
_COLS = 3  # 列表每行卡片数


def _sanitize_name(name: str) -> str:
    """私单名称清洗：去掉非法文件名字符与首尾空白"""
    return re.sub(r'[\\/:*?"<>|]', '_', str(name or '')).strip()


def _note_path(fid: str) -> Path:
    """私单备注文件：存在私单文件夹内，跟随文件夹一起删除"""
    return img_dir_for(fid) / 'note.json'


def _load_note(fid: str) -> str:
    try:
        data = json.loads(_note_path(fid).read_text(encoding='utf-8'))
        return str(data.get('note') or '')
    except (OSError, ValueError):
        return ''


def _save_note(fid: str, note: str) -> bool:
    try:
        _note_path(fid).write_text(json.dumps({'note': str(note or '')},
                                              ensure_ascii=False), encoding='utf-8')
        return True
    except OSError:
        return False


def private_orders() -> list[dict]:
    """扫描 images/私_* 文件夹，返回 [{id, name, count, latest, note}]（最新在前）"""
    items: list[dict] = []
    if not IMG_DIR.exists():
        return items
    for d in IMG_DIR.iterdir():
        if not (d.is_dir() and d.name.startswith(PRIV_PREFIX)):
            continue
        files = order_images(d.name)
        try:
            latest = max((f.stat().st_mtime for f in files), default=d.stat().st_mtime)
        except OSError:
            latest = 0.0
        items.append({
            'id': d.name,
            'name': d.name[len(PRIV_PREFIX):],
            'count': len(files),
            'latest': latest,
            'cover': files[0] if files else None,
            'note': _load_note(d.name),
        })
    items.sort(key=lambda x: -x['latest'])
    return items


class PrivatePage(QWidget):
    """私单管理：列表（新建 / 搜索 / 打开 / 删除）+ 详情（图片库 / 备注）"""

    def __init__(self) -> None:
        super().__init__()
        self.sel: str = ''  # 当前打开的私单文件夹 id
        self.query = ''
        self._list_sig: str | None = None

        self.stack = QStackedWidget()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(14)
        page_head(outer, '私单', '本地私有订单 · 每单一个文件夹，图片只存本地')
        outer.addWidget(self.stack)
        self.stack.addWidget(self._build_list_view())
        self.stack.addWidget(self._build_detail_view())

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(4000)
        self._refresh_list()

    # ------------------------------------------------------------------ #
    # 列表视图
    # ------------------------------------------------------------------ #
    def _build_list_view(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        c, cl = card()
        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.edit_name = QLineEdit()
        self.edit_name.setPlaceholderText('私单名称，如：直播打 3.7 图')
        self.edit_name.setFixedWidth(280)
        self.edit_name.returnPressed.connect(self._create)
        self.edit_search = QLineEdit()
        self.edit_search.setPlaceholderText('搜索')
        self.edit_search.setFixedWidth(180)
        self.edit_search.textChanged.connect(self._on_search)
        btn_new = QPushButton('新建私单')
        btn_new.setObjectName('primary')
        btn_new.clicked.connect(self._create)
        bar.addWidget(self.edit_name)
        bar.addWidget(btn_new)
        bar.addWidget(self.edit_search)
        bar.addStretch(1)
        self.lbl_count = QLabel('共 0 个')
        self.lbl_count.setObjectName('hint')
        bar.addWidget(self.lbl_count)
        cl.addLayout(bar)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        host = QWidget()
        host.setObjectName('scrollHost')
        self.grid = QGridLayout(host)
        self.grid.setContentsMargins(0, 0, 4, 0)
        self.grid.setSpacing(12)
        self.grid.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.scroll.setWidget(host)
        cl.addWidget(self.scroll, 1)
        lay.addWidget(c, 1)
        return page

    def _on_search(self, text: str) -> None:
        self.query = str(text or '')
        self._refresh_list()

    def _create(self) -> None:
        name = _sanitize_name(self.edit_name.text())
        if not name:
            toast(self, '请先填写私单名称', ok=False)
            return
        folder = IMG_DIR / (PRIV_PREFIX + name)
        if folder.exists():
            toast(self, '已存在同名私单，已直接打开', ok=False)
            self.edit_name.clear()
            self._open(folder.name)
            return
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            toast(self, f'创建失败：{exc}', ok=False)
            return
        toast(self, f'私单「{name}」已创建')
        self.edit_name.clear()
        self._open(folder.name)

    def _refresh_list(self) -> None:
        items = private_orders()
        q = self.query.strip().lower()
        if q:
            items = [it for it in items if q in it['name'].lower() or q in it['note'].lower()]
        self.lbl_count.setText(f'共 {len(items)} 个')
        sig = json.dumps([[it['id'], it['count'], it['latest'], it['note']]
                          for it in items], ensure_ascii=False)
        if sig == self._list_sig:
            return  # 内容没变不重建，避免打断点击与滚动
        self._list_sig = sig
        self._clear_grid(self.grid)
        if not items:
            lab = QLabel('还没有私单，先建一个吧' if not self.query else '没有匹配的私单')
            lab.setObjectName('hint')
            lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.grid.addWidget(lab, 0, 0)
            return
        for idx, it in enumerate(items):
            self.grid.addWidget(self._build_card(it), idx // _COLS, idx % _COLS)
        for col in range(_COLS):
            self.grid.setColumnStretch(col, 1)

    def _build_card(self, it: dict) -> QWidget:
        frame, lay = card()
        frame.setMinimumWidth(240)
        frame.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

        cover_path: Path | None = it['cover']
        cover = QLabel()
        cover.setFixedHeight(110)
        cover.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cover.setCursor(Qt.CursorShape.PointingHandCursor)
        cover.setStyleSheet('background:#14161c; border-radius:6px;')
        pm = load_thumb(cover_path, 250, 106) if cover_path is not None else None
        if pm is not None:
            cover.setPixmap(pm)
        else:
            cover.setText('无图片')
            cover.setObjectName('hint')
        lay.addWidget(cover)

        name = QLabel(it['name'])
        name.setObjectName('itemTitle')
        name.setWordWrap(True)
        lay.addWidget(name)

        latest = time.strftime('%m-%d %H:%M', time.localtime(it['latest']))
        meta = QLabel(f"{it['count']} 张 · {latest}")
        meta.setObjectName('hint')
        lay.addWidget(meta)

        if it['note']:
            note = QLabel(it['note'])
            note.setObjectName('hint')
            note.setWordWrap(True)
            note.setToolTip(it['note'])
            lay.addWidget(note)

        row = QHBoxLayout()
        row.setSpacing(4)
        btn_view = ghost('查看')
        btn_view.clicked.connect(lambda _=False, fid=it['id']: self._open(fid))
        btn_dir = ghost('文件夹')
        btn_dir.clicked.connect(lambda _=False, fid=it['id']: self._open_folder(fid))
        btn_del = ghost('删除')
        btn_del.setObjectName('danger')
        btn_del.clicked.connect(
            lambda _=False, fid=it['id'], nm=it['name']: self._confirm_delete(fid, nm))
        row.addWidget(btn_view)
        row.addWidget(btn_dir)
        row.addStretch(1)
        row.addWidget(btn_del)
        lay.addLayout(row)

        cover.mouseReleaseEvent = (  # type: ignore[method-assign]
            lambda _e, fid=it['id']: self._open(fid))
        return frame

    # ------------------------------------------------------------------ #
    # 详情视图
    # ------------------------------------------------------------------ #
    def _build_detail_view(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        frame, fl = card()

        row = QHBoxLayout()
        row.setSpacing(8)
        btn_back = ghost('← 返回列表')
        btn_back.clicked.connect(self._back)
        self.detail_title = QLabel('私单')
        self.detail_title.setObjectName('cardTitle')
        self.detail_hint = QLabel('0 张图片')
        self.detail_hint.setObjectName('hint')
        row.addWidget(btn_back)
        row.addWidget(self.detail_title)
        row.addWidget(self.detail_hint)
        row.addStretch(1)
        btn_add = QPushButton('添加图片')
        btn_add.setObjectName('primary')
        btn_add.clicked.connect(self._add_images)
        btn_dir = ghost('打开文件夹')
        btn_dir.clicked.connect(lambda: self._open_folder(self.sel))
        btn_del = ghost('删除私单')
        btn_del.setObjectName('danger')
        btn_del.clicked.connect(
            lambda: self._confirm_delete(self.sel, self.detail_title.text()))
        row.addWidget(btn_add)
        row.addWidget(btn_dir)
        row.addWidget(btn_del)
        fl.addLayout(row)

        note_row = QHBoxLayout()
        note_row.setSpacing(8)
        self.edit_note = QLineEdit()
        self.edit_note.setPlaceholderText('备注：客户要求、进度、价格等…（失焦自动保存）')
        self.edit_note.editingFinished.connect(self._save_note)
        note_row.addWidget(self.edit_note, 1)
        fl.addLayout(note_row)

        self.detail_scroll = QScrollArea()
        self.detail_scroll.setWidgetResizable(True)
        self.detail_scroll.setFrameShape(QFrame.Shape.NoFrame)
        host = QWidget()
        host.setObjectName('scrollHost')
        self.thumb_grid = QGridLayout(host)
        self.thumb_grid.setContentsMargins(0, 0, 4, 0)
        self.thumb_grid.setSpacing(8)
        self.thumb_grid.setAlignment(
            Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.detail_scroll.setWidget(host)
        fl.addWidget(self.detail_scroll, 1)

        lay.addWidget(frame, 1)
        return page

    def _open(self, fid: str) -> None:
        self.sel = fid
        self._refresh_detail()
        self.stack.setCurrentIndex(1)

    def _back(self) -> None:
        self.sel = ''
        self.stack.setCurrentIndex(0)
        self._refresh_list()

    def _refresh_detail(self) -> None:
        fid = self.sel
        if not fid:
            return
        name = fid[len(PRIV_PREFIX):] if fid.startswith(PRIV_PREFIX) else fid
        files = order_images(fid)
        self.detail_title.setText(name)
        self.detail_hint.setText(f'{len(files)} 张图片')
        if not self.edit_note.hasFocus():  # 正在输入时不要把用户内容刷掉
            note = _load_note(fid)
            if self.edit_note.text() != note:
                self.edit_note.setText(note)

        self._clear_grid(self.thumb_grid)
        if not files:
            lab = QLabel('还没有图片：点「添加图片」把图片加进来')
            lab.setObjectName('hint')
            lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.thumb_grid.addWidget(lab, 0, 0)
            return
        per_row = 5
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
            self.thumb_grid.addWidget(btn, idx // per_row, idx % per_row)

    def _add_images(self) -> None:
        if not self.sel:
            return
        paths, _ = QFileDialog.getOpenFileNames(
            self, '选择图片', str(Path.home()),
            '图片文件 (*.png *.jpg *.jpeg *.webp *.gif *.bmp);;所有文件 (*.*)')
        if not paths:
            return
        folder = img_dir_for(self.sel)
        folder.mkdir(parents=True, exist_ok=True)
        saved = 0
        for src in paths:
            src_path = Path(src)
            stem, ext = os.path.splitext(src_path.name)
            target = folder / f'{stem}{ext}'
            i = 1
            while target.exists():
                target = folder / f'{stem}_{i}{ext}'
                i += 1
            try:
                shutil.copy2(src_path, target)
                saved += 1
            except OSError:
                continue
        toast(self, f'已添加 {saved} 张图片' if saved else '图片添加失败', ok=bool(saved))
        self._refresh_detail()

    def _preview(self, path: Path) -> None:
        dlg = PreviewDialog(path, self)
        dlg.deleted.connect(self._refresh_detail)
        dlg.exec()
        self._refresh_detail()

    def _save_note(self) -> None:
        if not self.sel:
            return
        note = self.edit_note.text().strip()
        if note == _load_note(self.sel):
            return
        if _save_note(self.sel, note):
            toast(self, '备注已保存')
        else:
            toast(self, '备注保存失败', ok=False)

    def _open_folder(self, fid: str) -> None:
        if not fid:
            return
        folder = img_dir_for(fid)
        folder.mkdir(parents=True, exist_ok=True)
        if not open_path(folder):
            toast(self, '打开文件夹失败', ok=False)

    def _confirm_delete(self, fid: str, name: str) -> None:
        if not fid:
            return
        ans = QMessageBox.question(
            self, '删除私单',
            f'删除私单「{name}」？\n\n文件夹及其全部图片将被永久删除，不可恢复。')
        if ans != QMessageBox.StandardButton.Yes:
            return
        shutil.rmtree(img_dir_for(fid), ignore_errors=True)
        toast(self, f'私单「{name}」已删除')
        if self.sel == fid:
            self.sel = ''
            self.stack.setCurrentIndex(0)
        self._refresh_list()

    # ------------------------------------------------------------------ #
    # 定时刷新：私单目录可能被外部（资源管理器）改动
    # ------------------------------------------------------------------ #
    def _tick(self) -> None:
        if self.stack.currentIndex() == 0:
            self._refresh_list()
        elif self.sel:
            self._refresh_detail()

    @staticmethod
    def _clear_grid(grid: QGridLayout) -> None:
        while grid.count():
            holder = grid.takeAt(0)
            w = holder.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
