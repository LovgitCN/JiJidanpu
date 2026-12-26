"""集鸡蛋铺接单助手 · 订单管理页（PySide6）。

布局：上排「我的订单 / 抢单大厅 / 订单图片」三栏并排，下排「本地历史订单 /
订单收入」两个页签。数据全部来自 jdp_* 内核写的本地 JSON，页面每 3 秒对比
内容签名，只有内容真的变了才重建列表，避免打断点击与滚动。
"""

from __future__ import annotations

import json
import shutil
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from jdp_common import (
    IMG_DIR,
    IOG_FILE,
    ORDER_EMP_FILE,
    ORDER_FILE,
    ORDER_VIEW_MAP,
    as_list,
    money,
    read_json,
    short,
)
from jdp_data import INCOME_SPEC, attach_income_settle, build_rows
from jdp_pollers import HALL_POLLER
from jdp_site import rec_order_internal
from pyside_ui import (
    ClickCard,
    ImagePanel,
    Pager,
    VList,
    card,
    ghost,
    head,
    open_path,
    page_head,
    pill,
    toast,
)

PRIV_PREFIX = '私_'  # 私单目录前缀：历史订单扫描时要排除

# 各数据源按哪个时间字段倒序展示（大厅保持接口原始顺序）
_TIME_FIELDS = {
    'income': ('completeTime', 'createTime'),
    'orders': ('recOrderTime',),
}


def _time_key(item: dict[str, Any], fields: tuple[str, ...]) -> datetime:
    """把记录的时间字段解析成可比较的 datetime，取最新的一个。

    接口时间形如「11-01 19:49」不带年份：先按当年解析，解析出未来日期
    则回退一年（跨年老单）。解析失败返回 datetime.min（沉底）。
    """
    now = datetime.now()
    best = datetime.min
    for field in fields:
        text = str(item.get(field) or '').strip()
        for fmt in ('%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M', '%m-%d %H:%M'):
            try:
                dt = datetime.strptime(text, fmt)
            except ValueError:
                continue
            if dt.year == 1900:
                dt = dt.replace(year=now.year)
                if dt > now:
                    dt = dt.replace(year=now.year - 1)
            if dt > best:
                best = dt
            break
    return best


class OrdersPage(QWidget):
    """订单管理页：我的订单 / 抢单大厅 / 图片 / 历史订单 / 订单收入"""

    def __init__(self) -> None:
        super().__init__()
        self.keyword = ''
        self.hall_kw = ''
        self._income_sig: str | None = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(14)

        page_head(outer, '订单管理', '我的订单 / 抢单大厅 / 本地历史 / 订单收入')

        # ---------------- 工具条 ----------------
        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.edit_kw = QLineEdit()
        self.edit_kw.setPlaceholderText('搜索我的订单 / 订单收入')
        self.edit_kw.setFixedWidth(260)
        self.edit_kw.textChanged.connect(self._on_kw)
        self.edit_hall_kw = QLineEdit()
        self.edit_hall_kw.setPlaceholderText('大厅搜索')
        self.edit_hall_kw.setFixedWidth(200)
        self.edit_hall_kw.textChanged.connect(self._on_hall_kw)
        self.lbl_tip = QLabel('数据每 3 秒自动刷新')
        self.lbl_tip.setObjectName('hint')
        bar.addWidget(self.edit_kw)
        bar.addWidget(self.edit_hall_kw)
        bar.addStretch(1)
        bar.addWidget(self.lbl_tip)
        btn_refresh = ghost('立即刷新')
        btn_refresh.clicked.connect(self.refresh)
        bar.addWidget(btn_refresh)
        outer.addLayout(bar)

        # ---------------- 上排三栏 ----------------
        top = QSplitter(Qt.Orientation.Horizontal)
        top.setChildrenCollapsible(False)
        top.setHandleWidth(12)

        # 我的订单
        c1, l1 = card()
        self.orders_hint = head(l1, '我的订单', '共 0 条')
        self.orders_list = VList()
        l1.addWidget(self.orders_list, 1)
        self.orders_pager = Pager(5)
        self.orders_pager.changed.connect(self._on_orders_page)
        l1.addWidget(self.orders_pager)
        top.addWidget(c1)

        # 抢单大厅
        c2, l2 = card()
        self.hall_hint = head(l2, '抢单大厅', '共 0 条')
        self.hall_list = VList()
        l2.addWidget(self.hall_list, 1)
        self.hall_pager = Pager(5)
        self.hall_pager.changed.connect(self._on_hall_page)
        l2.addWidget(self.hall_pager)
        top.addWidget(c2)

        # 订单图片
        c3, l3 = card()
        self.img_panel = ImagePanel()
        l3.addWidget(self.img_panel, 1)
        top.addWidget(c3)
        top.setSizes([420, 420, 500])
        outer.addWidget(top, 5)

        # ---------------- 下排页签 ----------------
        c4, l4 = card()
        self.tabs = QTabWidget()
        l4.addWidget(self.tabs, 1)

        hist_tab = QWidget()
        hl = QVBoxLayout(hist_tab)
        hl.setContentsMargins(8, 8, 8, 8)
        hl.setSpacing(8)
        hrow = QHBoxLayout()
        self.hist_hint = QLabel('共 0 条')
        self.hist_hint.setObjectName('hint')
        hrow.addWidget(self.hist_hint)
        hrow.addStretch(1)
        btn_clean = ghost('清理已清算')
        btn_clean.clicked.connect(self._confirm_batch_delete)
        hrow.addWidget(btn_clean)
        hl.addLayout(hrow)
        self.hist_list = VList()
        hl.addWidget(self.hist_list, 1)
        self.hist_pager = Pager(4)
        self.hist_pager.changed.connect(self._on_hist_page)
        hl.addWidget(self.hist_pager)
        self.tabs.addTab(hist_tab, '本地历史订单')

        income_tab = QWidget()
        il = QVBoxLayout(income_tab)
        il.setContentsMargins(8, 8, 8, 8)
        self.income_hint = QLabel('共 0 条记录')
        self.income_hint.setObjectName('hint')
        il.addWidget(self.income_hint)
        self.income_table = QTableWidget()
        self.income_table.setColumnCount(len(INCOME_SPEC))
        self.income_table.setHorizontalHeaderLabels([label for _f, label in INCOME_SPEC])
        self.income_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.income_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows)
        self.income_table.verticalHeader().setVisible(False)
        self.income_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch)
        il.addWidget(self.income_table, 1)
        self.tabs.addTab(income_tab, '订单收入')
        c4.setMaximumHeight(300)
        outer.addWidget(c4, 3)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(3000)
        self.refresh()

    # ------------------------------------------------------------------ #
    # 搜索 / 翻页
    # ------------------------------------------------------------------ #
    def _on_kw(self, text: str) -> None:
        self.keyword = str(text or '')
        self.orders_list.reset()
        self.hist_list.reset()
        self._income_sig = None
        self.orders_pager.reset()
        self.refresh()

    def _on_hall_kw(self, text: str) -> None:
        self.hall_kw = str(text or '')
        self.hall_list.reset()
        self.hall_pager.reset()
        self.refresh()

    def _on_orders_page(self, _page: int) -> None:
        self.orders_list.reset()
        self.refresh()

    def _on_hall_page(self, _page: int) -> None:
        self.hall_list.reset()
        self.refresh()

    def _on_hist_page(self, _page: int) -> None:
        self.hist_list.reset()
        self.refresh()

    # ------------------------------------------------------------------ #
    # 刷新
    # ------------------------------------------------------------------ #
    def refresh(self) -> None:
        for fn in (self._refresh_orders, self._refresh_hall,
                   self._refresh_hist, self._refresh_income):
            try:
                fn()
            except Exception:  # noqa: BLE001 - 单块失败不影响其他块
                pass

    def _filtered(self, path: Path, fields: tuple[str, ...],
                  kw: str | None = None) -> list[dict]:
        items = as_list(read_json(path))
        text = (kw if kw is not None else self.keyword).strip().lower()
        if text:
            items = [item for item in items
                     if any(text in str(value).lower() for value in item.values())]
        if fields:
            items.sort(key=lambda item: _time_key(item, fields), reverse=True)
        return items

    # ---- 我的订单 ----
    def _refresh_orders(self) -> None:
        items = self._filtered(ORDER_FILE, _TIME_FIELDS['orders'])
        rows = [{
            'oid': str(o.get('orderId') or ''),
            'view': str(o.get('orderIdView') or '') or str(o.get('orderId') or ''),
            'proj': str(o.get('project') or ''),
            'fee': money(o.get('recFee')),
        } for o in items]
        self.orders_hint.setText(f'共 {len(rows)} 条')
        self.orders_pager.set_total(len(rows))
        per = self.orders_pager.per
        start = (self.orders_pager.page - 1) * per
        page_rows = rows[start:start + per]
        sig = json.dumps(page_rows, ensure_ascii=False)
        self.orders_list.render(sig, page_rows, self._build_order_item,
                                empty='暂无订单数据')

    def _build_order_item(self, r: dict) -> QWidget:
        box = ClickCard()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(4)
        title = QLabel(r['proj'] or '-')
        title.setObjectName('itemTitle')
        title.setWordWrap(True)
        lay.addWidget(title)
        row = QHBoxLayout()
        row.setSpacing(6)
        oid = QLabel(short(r['view'], 20))
        oid.setObjectName('mono')
        row.addWidget(oid)
        row.addStretch(1)
        row.addWidget(pill(r['fee']))
        lay.addLayout(row)
        oid_tip = f'单号 {r["view"]}'
        box.setToolTip(f'{oid_tip}\n点击查看订单图片')
        if r['oid']:
            box.clicked.connect(lambda oid=r['oid']: self.img_panel.set_order(oid))
        return box

    # ---- 抢单大厅 ----
    def _refresh_hall(self) -> None:
        items = self._filtered(IOG_FILE, (), kw=self.hall_kw)
        rows = [{
            'oid': str(i.get('orderId') or ''),
            'view': (str(i.get('orderIdView') or '') or str(i.get('jionOrder') or '')
                     or str(i.get('orderId') or '')),
            'proj': str(i.get('project') or ''),
            'game': str(i.get('gameName') or ''),
            'fee': money(i.get('recFee')),
        } for i in items]
        self.hall_hint.setText(f'共 {len(rows)} 条')
        self.hall_pager.set_total(len(rows))
        per = self.hall_pager.per
        start = (self.hall_pager.page - 1) * per
        page_rows = rows[start:start + per]
        sig = json.dumps(page_rows, ensure_ascii=False)
        self.hall_list.render(sig, page_rows, self._build_hall_item,
                              empty='大厅暂时没有数据')

    def _build_hall_item(self, r: dict) -> QWidget:
        box = ClickCard()
        lay = QHBoxLayout(box)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(8)

        body = QWidget()
        body.setStyleSheet('background: transparent;')
        bl = QVBoxLayout(body)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(4)
        title = QLabel(r['proj'] or '-')
        title.setObjectName('itemTitle')
        title.setWordWrap(True)
        bl.addWidget(title)
        row = QHBoxLayout()
        row.setSpacing(6)
        oid = QLabel(short(r['view'], 18))
        oid.setObjectName('mono')
        row.addWidget(oid)
        row.addStretch(1)
        row.addWidget(pill(r['fee']))
        bl.addLayout(row)
        lay.addWidget(body, 1)

        btn = QPushButton('抢单')
        btn.setObjectName('primary')
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setFixedWidth(64)
        btn.clicked.connect(
            lambda _=False, oid=r['oid']: confirm_grab(self, oid, self._on_grab_done))
        lay.addWidget(btn)

        box.setToolTip(f'{r["game"]}\n点击查看订单图片')
        if r['oid']:
            box.clicked.connect(lambda oid=r['oid']: self.img_panel.set_order(oid))
        return box

    def _on_grab_done(self, ok: bool, msg: str) -> None:
        toast(self, msg or ('抢单成功' if ok else '抢单失败'), ok=ok)
        if ok:
            # 抢到的订单会从大厅消失 → 立即强刷大厅缓存并重建列表
            threading.Thread(target=HALL_POLLER.force_poll, daemon=True).start()
            self.hall_list.reset()
            self.orders_list.reset()
            self.hist_list.reset()
            self.refresh()

    # ---- 本地历史订单 ----
    def _hist_rows(self) -> list[dict]:
        """本地历史订单：以本地图片目录为准（目录名=显示单号），
        再与本地记录校验结算状态（收入记录 settingSta）。"""
        try:
            dirs = sorted((d for d in IMG_DIR.iterdir()
                           if d.is_dir() and not d.name.startswith(PRIV_PREFIX)),
                          key=lambda d: d.stat().st_mtime, reverse=True) \
                if IMG_DIR.exists() else []
        except OSError:
            dirs = []
        emp_map: dict[str, dict] = {}
        for item in as_list(read_json(ORDER_EMP_FILE)):
            oid = str(item.get('orderId') or '')
            if oid:
                emp_map.setdefault(oid, item)
        order_map = {str(o.get('orderId') or ''): o
                     for o in as_list(read_json(ORDER_FILE))}
        view2real: dict[str, str] = {}
        for item in list(order_map.values()) + list(emp_map.values()):
            view = str(item.get('orderIdView') or '')
            oid = str(item.get('orderId') or '')
            if view and oid:
                view2real.setdefault(view, oid)
        for view, oid in ORDER_VIEW_MAP.items():
            view2real.setdefault(view, oid)

        rows: list[dict] = []
        keyword = self.keyword.strip().lower()
        for d in dirs:
            vid = d.name
            oid = view2real.get(vid, vid)
            emp = emp_map.get(oid) or {}
            order = order_map.get(oid) or {}
            sta = str(emp.get('settingSta') or '').strip().upper()
            settle = '已清算' if sta == 'Y' else '未清算' if sta == 'N' else '无记录'
            proj = (str(emp.get('dlProject') or '') or str(emp.get('project') or '')
                    or str(order.get('project') or ''))
            fee_raw = emp.get('recFee') or order.get('recFee')
            row = {
                'vid': vid,
                'proj': proj or '-',
                'fee': money(fee_raw) if fee_raw else '-',
                'settle': settle,
            }
            if keyword and not any(keyword in str(v).lower() for v in row.values()):
                continue
            rows.append(row)
        return rows

    def _refresh_hist(self) -> None:
        rows = self._hist_rows()
        self.hist_hint.setText(f'共 {len(rows)} 条')
        self.hist_pager.set_total(len(rows))
        per = self.hist_pager.per
        start = (self.hist_pager.page - 1) * per
        page_rows = rows[start:start + per]
        sig = json.dumps(page_rows, ensure_ascii=False)
        self.hist_list.render(sig, page_rows, self._build_hist_item,
                              empty='本地还没有订单图片目录')

    def _build_hist_item(self, r: dict) -> QWidget:
        kind = {'已清算': 'ok', '未清算': 'warn'}.get(r['settle'], 'info')
        box = ClickCard()
        box.setProperty('settle', kind)
        lay = QHBoxLayout(box)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(8)

        body = QWidget()
        body.setStyleSheet('background: transparent;')
        bl = QVBoxLayout(body)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(4)
        title = QLabel(r['proj'] or '-')
        title.setObjectName('itemTitle')
        title.setWordWrap(True)
        bl.addWidget(title)
        row = QHBoxLayout()
        row.setSpacing(6)
        vid = QLabel(short(r['vid'], 20))
        vid.setObjectName('mono')
        row.addWidget(vid)
        row.addWidget(pill(r['settle'], kind))
        row.addStretch(1)
        row.addWidget(pill(r['fee']))
        bl.addLayout(row)
        lay.addWidget(body, 1)

        btn_open = ghost('打开')
        btn_open.clicked.connect(lambda _=False, v=r['vid']: self._open_hist_dir(v))
        btn_del = ghost('删除')
        btn_del.setObjectName('danger')
        btn_del.clicked.connect(
            lambda _=False, v=r['vid'], p=r['proj']: self._confirm_delete_hist(v, p))
        lay.addWidget(btn_open)
        lay.addWidget(btn_del)

        box.clicked.connect(lambda v=r['vid']: self.img_panel.set_order(v))
        box.setToolTip('点击查看订单图片')
        return box

    def _open_hist_dir(self, vid: str) -> None:
        folder = IMG_DIR / vid
        if not folder.exists():
            toast(self, '目录不存在（可能已删除）', ok=False)
            return
        open_path(folder)

    def _confirm_delete_hist(self, vid: str, proj: str) -> None:
        ans = QMessageBox.question(
            self, '删除历史订单',
            f'删除「{proj or vid}」？\n\n将删除本地订单图片目录和收入记录，'
            '不影响平台数据，删除后不可恢复。')
        if ans != QMessageBox.StandardButton.Yes:
            return
        self._delete_hist(vid)

    def _delete_hist(self, vid: str) -> None:
        real = ORDER_VIEW_MAP.get(vid, vid)
        folder = IMG_DIR / vid
        if folder.exists():
            shutil.rmtree(folder, ignore_errors=True)
        self._drop_income_records(lambda item: (
            str(item.get('orderId') or '') != real
            and str(item.get('orderIdView') or '') != vid))
        toast(self, '已删除本地订单')
        self.hist_list.reset()
        self._income_sig = None
        self.refresh()

    def _confirm_batch_delete(self) -> None:
        """批量删除全部已清算的历史订单（本地图片目录 + 收入记录）"""
        emp_items = as_list(read_json(ORDER_EMP_FILE))
        settled_ids = {str(i.get('orderId') or '') for i in emp_items
                       if str(i.get('settingSta') or '').strip().upper() == 'Y'}
        settled_ids.discard('')
        if not settled_ids:
            toast(self, '没有已清算的历史订单', ok=False)
            return
        view2real: dict[str, str] = {}
        for item in as_list(read_json(ORDER_FILE)) + emp_items:
            view = str(item.get('orderIdView') or '')
            oid = str(item.get('orderId') or '')
            if view and oid:
                view2real.setdefault(view, oid)
        for view, oid in ORDER_VIEW_MAP.items():
            view2real.setdefault(view, oid)
        target_dirs: list[str] = []
        if IMG_DIR.exists():
            for d in IMG_DIR.iterdir():
                if d.is_dir() and view2real.get(d.name, d.name) in settled_ids:
                    target_dirs.append(d.name)
        ans = QMessageBox.question(
            self, '批量清理已清算订单',
            f'共 {len(settled_ids)} 条已清算记录'
            + (f'、{len(target_dirs)} 个本地图片目录' if target_dirs else '（无本地图片目录）')
            + '\n\n将删除对应的本地图片目录和收入记录，不影响平台数据。')
        if ans != QMessageBox.StandardButton.Yes:
            return
        for name in target_dirs:
            shutil.rmtree(IMG_DIR / name, ignore_errors=True)
        removed = self._drop_income_records(
            lambda item: str(item.get('orderId') or '') not in settled_ids)
        toast(self, f'已清理 {len(target_dirs)} 个本地目录、{removed} 条收入记录')
        self.hist_list.reset()
        self._income_sig = None
        self.refresh()

    def _drop_income_records(self, keep_fn) -> int:  # noqa: ANN001 - 谓词
        """按谓词过滤收入记录并落盘（临时文件替换，防止读到半个文件）"""
        items = as_list(read_json(ORDER_EMP_FILE))
        kept = [item for item in items if keep_fn(item)]
        if len(kept) == len(items):
            return 0
        try:
            tmp = ORDER_EMP_FILE.with_suffix('.json.tmp')
            tmp.write_text(json.dumps(kept, ensure_ascii=False, indent=2),
                           encoding='utf-8')
            tmp.replace(ORDER_EMP_FILE)
        except OSError:
            return 0
        return len(items) - len(kept)

    # ---- 订单收入 ----
    def _refresh_income(self) -> None:
        items = self._filtered(ORDER_EMP_FILE, _TIME_FIELDS['income'])
        attach_income_settle(items)
        _columns, rows = build_rows(items, INCOME_SPEC, full_fields={'dlProject'})
        self.income_hint.setText(f'共 {len(rows)} 条记录')
        sig = json.dumps(rows, ensure_ascii=False, default=str)
        if sig == self._income_sig:
            return
        self._income_sig = sig
        self.income_table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, (field, _label) in enumerate(INCOME_SPEC):
                cell = QTableWidgetItem(str(row.get(field) or ''))
                cell.setToolTip(str(row.get(field) or ''))
                self.income_table.setItem(r, c, cell)


# --------------------------------------------------------------------------- #
# 大厅抢单（首页与订单管理页共用）
# --------------------------------------------------------------------------- #
class _GrabWorker(QObject):
    """承载抢单结果信号：后台线程 emit，UI 线程接收"""

    done = Signal(bool, str)


def _hall_info(order_id: str) -> dict[str, Any]:
    for item in as_list(read_json(IOG_FILE)):
        if str(item.get('orderId') or '') == order_id:
            return item
    return {}


def confirm_grab(parent: QWidget, order_id: str, on_done) -> None:  # noqa: ANN001 - 回调
    """二次确认后在后台抢单，完成后在 UI 线程回调 on_done(ok, msg)。"""
    if not order_id:
        return
    info = _hall_info(order_id)
    game = str(info.get('gameName') or '-')
    project = str(info.get('project') or '-')
    text = (f'{game} · {project}\n\n价格 {money(info.get("recFee"))} · '
            f'单号 {short(order_id, 26)}\n抢单后订单会进入「我的订单」，确认抢单？')
    if QMessageBox.question(parent, '确认抢单', text) != QMessageBox.StandardButton.Yes:
        return
    toast(parent, '正在抢单，请稍候…')

    worker = _GrabWorker(parent)

    def _finish(ok: bool, msg: str) -> None:
        worker.deleteLater()
        on_done(bool(ok), str(msg))

    worker.done.connect(_finish)

    def _work() -> None:
        try:
            ok, msg = rec_order_internal(order_id)
        except Exception as exc:  # noqa: BLE001 - 异常也回 UI 提示
            ok, msg = False, f'抢单异常：{exc}'
        worker.done.emit(bool(ok), str(msg or ''))

    threading.Thread(target=_work, daemon=True).start()
