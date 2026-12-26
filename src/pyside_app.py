"""集鸡蛋铺接单助手 · PySide6 界面入口

布局：左侧固定侧边栏（品牌 / 导航 / 账号 / 启动游戏）+ 右侧内容区，
每个页面顶部统一「大标题 + 副标题」，卡片圆角统一，全部使用 Qt 原生控件。

页面拆分：
    pyside_ui.py              主题 QSS / 卡片 / 分页 / 图片面板等公共件
    pyside_pages_orders.py    订单管理（我的订单 / 抢单大厅 / 历史 / 收入）
    pyside_pages_private.py   私单（本地图片库）
    pyside_pages_wuwa.py      鸣潮（库街区账号 / 签到 / 今日数据）
    pyside_pages_settings.py  设置（置顶 / 大厅提醒 / 微信群监听）
"""

from __future__ import annotations

import base64
import os
import sys
import threading
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QPushButton,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

import auth
import jdp_common
import jdp_data
import jdp_game
from jdp_common import ICON_FILE, IOG_FILE, ORDER_FILE, SETTINGS, as_list, money, read_json, save_settings
from jdp_pollers import HALL_POLLER, MY_ORDER_POLLER
from pyside_pages_orders import OrdersPage, confirm_grab
from pyside_pages_private import PrivatePage
from pyside_pages_settings import SettingsPage
from pyside_pages_wuwa import WuwaPage
from pyside_ui import (
    QSS,
    ClickCard,
    Pager,
    VList,
    card,
    divider,
    ghost,
    head,
    head_action,
    metric_card,
    page_head,
    pill,
    toast,
)

APP_NAME = '集鸡蛋铺接单助手'


def window_title() -> str:
    """窗口标题：用 JDP_DATA_DIR 覆盖数据目录时带上目录名，便于区分多套数据"""
    data_dir = os.environ.get('JDP_DATA_DIR')
    return f'{APP_NAME} · {Path(data_dir).name}' if data_dir else APP_NAME


# 侧边导航（顺序与下方 self.pages 一一对应）
NAV_ITEMS = ['首页', '订单管理', '私单', '鸣潮', '设置']


# --------------------------------------------------------------------------- #
# 登录窗口
# --------------------------------------------------------------------------- #
class LoginWindow(QWidget):
    login_done = Signal(bool, str)

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName('loginRoot')
        self.setWindowTitle(f'{window_title()} · 登录')
        self.setFixedSize(460, 480)
        self.login_done.connect(self._on_login_done)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(40, 36, 40, 36)

        frame, lay = card()
        outer.addWidget(frame)
        lay.setContentsMargins(30, 28, 30, 26)
        lay.setSpacing(12)

        brand = QLabel('集鸡蛋铺')
        brand.setObjectName('pageTitle')
        lay.addWidget(brand)
        sub = QLabel('接单助手 · 请先登录账号')
        sub.setObjectName('pageSub')
        lay.addWidget(sub)
        lay.addSpacing(10)

        saved_user = str(SETTINGS.get('login_username') or '')
        saved_pwd = _decode_pwd(str(SETTINGS.get('login_password') or ''))

        label = QLabel('账号')
        label.setObjectName('hint')
        lay.addWidget(label)
        self.edit_user = QLineEdit(saved_user)
        self.edit_user.setPlaceholderText('用户名')
        self.edit_user.setMinimumHeight(36)
        lay.addWidget(self.edit_user)

        label = QLabel('密码')
        label.setObjectName('hint')
        lay.addWidget(label)
        self.edit_pwd = QLineEdit(saved_pwd)
        self.edit_pwd.setPlaceholderText('密码')
        self.edit_pwd.setEchoMode(QLineEdit.EchoMode.Password)
        self.edit_pwd.setMinimumHeight(36)
        lay.addWidget(self.edit_pwd)
        self.edit_pwd.returnPressed.connect(self._start_login)

        self.chk_remember = QCheckBox('记住账号密码')
        self.chk_remember.setChecked(bool(saved_user))
        lay.addWidget(self.chk_remember)

        self.btn_login = QPushButton('登 录')
        self.btn_login.setObjectName('primary')
        self.btn_login.setMinimumHeight(40)
        self.btn_login.clicked.connect(self._start_login)
        lay.addSpacing(6)
        lay.addWidget(self.btn_login)

        self.lbl_status = QLabel('')
        self.lbl_status.setObjectName('hint')
        self.lbl_status.setWordWrap(True)
        lay.addWidget(self.lbl_status)
        lay.addStretch(1)

    def _start_login(self) -> None:
        user = self.edit_user.text().strip()
        pwd = self.edit_pwd.text()
        if not user or not pwd:
            self.lbl_status.setText('请输入用户名和密码')
            return
        self.btn_login.setEnabled(False)
        self.lbl_status.setText('正在登录...')

        def worker() -> None:
            ok, msg, _cookies = auth.login(user, pwd,
                                           save_cookie=self.chk_remember.isChecked())
            self.login_done.emit(ok, msg or '')

        threading.Thread(target=worker, daemon=True).start()

    def _on_login_done(self, ok: bool, msg: str) -> None:
        if ok:
            if self.chk_remember.isChecked():
                SETTINGS['login_username'] = self.edit_user.text().strip()
                SETTINGS['login_password'] = base64.b64encode(
                    self.edit_pwd.text().encode('utf-8')).decode('ascii')
            else:
                SETTINGS['login_username'] = ''
                SETTINGS['login_password'] = ''
            save_settings()
            self.lbl_status.setText('登录成功')
            self.close()
            open_main()
        else:
            self.lbl_status.setText(f'登录失败：{msg}')
            self.btn_login.setEnabled(True)


def _decode_pwd(raw: str) -> str:
    if not raw:
        return ''
    try:
        return base64.b64decode(raw.encode('utf-8')).decode('utf-8')
    except (ValueError, UnicodeDecodeError):
        return ''


# --------------------------------------------------------------------------- #
# 首页：概览指标 + 我的订单 + 抢单大厅
# --------------------------------------------------------------------------- #
class HomePage(QWidget):
    open_orders = Signal()  # 请求切到订单管理页

    def __init__(self) -> None:
        super().__init__()
        self.hall_kw = ''
        self._hall_rows: list[dict] = []

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(16)

        page_head(outer, '首页', '接单概览 · 数据每 3 秒自动刷新')

        metrics = QHBoxLayout()
        metrics.setSpacing(14)
        self.m_total = metric_card('总金额', '¥0.00')
        self.m_verify = metric_card('验收中', '¥0.00')
        self.m_grind = metric_card('代肝中', '¥0.00')
        self.m_hall = metric_card('大厅在架', '0 条')
        for m in (self.m_total, self.m_verify, self.m_grind, self.m_hall):
            metrics.addWidget(m, 1)
        outer.addLayout(metrics)

        body = QHBoxLayout()
        body.setSpacing(16)

        # 我的订单
        c1, l1 = card()
        btn_more = ghost('查看全部')
        btn_more.clicked.connect(self.open_orders.emit)
        self.orders_hint = head_action(l1, '我的订单', '共 0 条', btn_more)
        self.orders_list = VList()
        l1.addWidget(self.orders_list, 1)
        body.addWidget(c1, 1)

        # 抢单大厅
        c2, l2 = card()
        self.hall_hint = head(l2, '抢单大厅', '共 0 条')
        self.hall_search = QLineEdit()
        self.hall_search.setPlaceholderText('搜索项目 / 游戏 / 单号')
        self.hall_search.textChanged.connect(self._on_search)
        l2.addWidget(self.hall_search)
        self.hall_list = VList()
        l2.addWidget(self.hall_list, 1)
        self.hall_pager = Pager(6)
        self.hall_pager.changed.connect(lambda _p: (self.hall_list.reset(), self.refresh()))
        l2.addWidget(self.hall_pager)
        body.addWidget(c2, 1)

        outer.addLayout(body, 1)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(3000)
        self.refresh()

    def _on_search(self, text: str) -> None:
        self.hall_kw = str(text or '')
        self.hall_list.reset()
        self.hall_pager.reset()
        self.refresh()

    def refresh(self) -> None:
        # 统计
        try:
            amt = jdp_data.my_order_amounts()
            self.m_total._value_label.setText(f'¥{amt["total"]:,.2f}')  # noqa: SLF001
            self.m_verify._value_label.setText(  # noqa: SLF001
                f'¥{amt["verify"]:,.2f} · {amt["verify_count"]}单')
            self.m_grind._value_label.setText(  # noqa: SLF001
                f'¥{amt["grind"]:,.2f} · {amt["grind_count"]}单')
        except Exception:  # noqa: BLE001
            pass

        # 我的订单（最新 8 条）
        try:
            orders = as_list(read_json(ORDER_FILE))
            rows = [{
                'oid': str(o.get('orderId') or ''),
                'view': str(o.get('orderIdView') or '') or str(o.get('orderId') or ''),
                'proj': str(o.get('project') or ''),
                'sta': str(o.get('orderSta') or ''),
                'fee': money(o.get('recFee')),
            } for o in reversed(orders[-8:])]
            self.orders_hint.setText(f'共 {len(orders)} 条')
            self.orders_list.render(str(rows), rows, self._build_order_row,
                                    empty='暂无订单数据')
        except Exception:  # noqa: BLE001
            pass

        # 抢单大厅
        try:
            items = as_list(read_json(IOG_FILE))
            kw = self.hall_kw.strip().lower()
            if kw:
                items = [x for x in items
                         if any(kw in str(v).lower() for v in x.values())]
            self.m_hall._value_label.setText(f'{len(items)} 条')  # noqa: SLF001
            self.hall_hint.setText(f'共 {len(items)} 条')
            self.hall_pager.set_total(len(items))
            per = self.hall_pager.per
            start = (self.hall_pager.page - 1) * per
            rows = [{
                'oid': str(x.get('orderId') or ''),
                'view': (str(x.get('orderIdView') or '') or str(x.get('jionOrder') or '')
                         or str(x.get('orderId') or '')),
                'proj': str(x.get('project') or ''),
                'game': str(x.get('gameName') or ''),
                'fee': money(x.get('recFee')),
            } for x in items[start:start + per]]
            self._hall_rows = rows
            self.hall_list.render(str(rows), rows, self._build_hall_row,
                                  empty='大厅暂时没有数据')
        except Exception:  # noqa: BLE001
            pass

    def _build_order_row(self, r: dict) -> QWidget:
        box = ClickCard()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(5)
        title = QLabel(r['proj'] or '-')
        title.setObjectName('itemTitle')
        title.setWordWrap(True)
        lay.addWidget(title)
        row = QHBoxLayout()
        row.setSpacing(8)
        oid = QLabel(r['view'])
        oid.setObjectName('mono')
        row.addWidget(oid)
        if r['sta']:
            row.addWidget(pill(r['sta'], 'info'))
        row.addStretch(1)
        row.addWidget(pill(r['fee']))
        lay.addLayout(row)
        box.setToolTip('点击进入订单管理')
        box.clicked.connect(self.open_orders.emit)
        return box

    def _build_hall_row(self, r: dict) -> QWidget:
        box = ClickCard()
        lay = QHBoxLayout(box)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(10)

        body = QWidget()
        body.setStyleSheet('background: transparent;')
        bl = QVBoxLayout(body)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(5)
        title = QLabel(r['proj'] or '-')
        title.setObjectName('itemTitle')
        title.setWordWrap(True)
        bl.addWidget(title)
        row = QHBoxLayout()
        row.setSpacing(8)
        game = QLabel(r['game'] or r['view'])
        game.setObjectName('mono')
        row.addWidget(game)
        row.addStretch(1)
        row.addWidget(pill(r['fee']))
        bl.addLayout(row)
        lay.addWidget(body, 1)

        btn = QPushButton('抢单')
        btn.setObjectName('primary')
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setFixedSize(62, 30)
        btn.clicked.connect(
            lambda _=False, oid=r['oid']: confirm_grab(self, oid, self._on_grab_done))
        lay.addWidget(btn)
        box.setToolTip('点击进入订单管理查看图片')
        box.clicked.connect(self.open_orders.emit)
        return box

    def _on_grab_done(self, ok: bool, msg: str) -> None:
        toast(self, msg or ('抢单成功' if ok else '抢单失败'), ok=ok)
        if ok:
            threading.Thread(target=HALL_POLLER.force_poll, daemon=True).start()
            self.hall_list.reset()
            self.refresh()


# --------------------------------------------------------------------------- #
# 主窗口：左侧栏 + 内容区
# --------------------------------------------------------------------------- #
class MainWindow(QMainWindow):
    game_done = Signal(bool, str)

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(window_title())
        self.resize(1320, 860)
        self.tray: QSystemTrayIcon | None = None
        self.game_done.connect(self._on_game_done)

        central = QWidget()
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        root.addWidget(self._build_sidebar())

        content = QWidget()
        content_lay = QVBoxLayout(content)
        content_lay.setContentsMargins(24, 20, 24, 20)
        content_lay.setSpacing(0)
        self.stack = QStackedWidget()
        content_lay.addWidget(self.stack)
        root.addWidget(content, 1)

        self.home = HomePage()
        self.home.open_orders.connect(lambda: self.switch(1))
        self.pages: list[QWidget] = [self.home, OrdersPage(), PrivatePage(),
                                     WuwaPage(), SettingsPage()]
        for page in self.pages:
            self.stack.addWidget(page)

        self._refresh_user()
        HALL_POLLER.start()
        MY_ORDER_POLLER.start()
        self._init_tray()
        if SETTINGS.get('always_on_top'):
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
            self.show()

    # ---- 侧边栏 ----
    def _build_sidebar(self) -> QWidget:
        bar = QWidget()
        bar.setObjectName('sidebar')
        bar.setFixedWidth(212)
        lay = QVBoxLayout(bar)
        lay.setContentsMargins(14, 20, 14, 16)
        lay.setSpacing(4)

        brand_box = QWidget()
        brand_box.setStyleSheet('background: transparent;')
        bl = QVBoxLayout(brand_box)
        bl.setContentsMargins(6, 0, 6, 0)
        bl.setSpacing(2)
        brand = QLabel('集鸡蛋铺')
        brand.setObjectName('brand')
        sub = QLabel('接单助手')
        sub.setObjectName('brandSub')
        bl.addWidget(brand)
        bl.addWidget(sub)
        lay.addWidget(brand_box)
        lay.addSpacing(18)

        self.nav_btns: list[QPushButton] = []
        for idx, label in enumerate(NAV_ITEMS):
            btn = QPushButton(label)
            btn.setObjectName('side')
            btn.setCheckable(True)
            btn.setChecked(idx == 0)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, i=idx: self.switch(i))
            lay.addWidget(btn)
            self.nav_btns.append(btn)

        lay.addStretch(1)
        lay.addWidget(divider())
        lay.addSpacing(10)

        self.lbl_user = QLabel('未登录')
        self.lbl_user.setObjectName('sideUser')
        self.lbl_user.setWordWrap(True)
        lay.addWidget(self.lbl_user)
        lay.addSpacing(8)

        self.btn_game = QPushButton('启动游戏')
        self.btn_game.setObjectName('primary')
        self.btn_game.setMinimumHeight(34)
        self.btn_game.clicked.connect(self._launch_game)
        lay.addWidget(self.btn_game)
        return bar

    def switch(self, idx: int) -> None:
        for i, btn in enumerate(self.nav_btns):
            btn.setChecked(i == idx)
        self.stack.setCurrentIndex(idx)
        refresh = getattr(self.pages[idx], 'refresh', None)
        if callable(refresh):
            try:
                refresh()
            except Exception:  # noqa: BLE001 - 刷新失败不阻断切页
                pass

    def _refresh_user(self) -> None:
        try:
            ov = jdp_data.overview()
            self.lbl_user.setText(f'{ov["name"]}\n{ov["account"]}')
        except Exception:  # noqa: BLE001
            self.lbl_user.setText('未登录')

    # ---- 启动游戏 ----
    def _launch_game(self) -> None:
        self.btn_game.setEnabled(False)
        toast(self, '正在启动鸣潮…')

        def worker() -> None:
            try:
                ok, msg = jdp_game.launch_game()
            except Exception as exc:  # noqa: BLE001
                ok, msg = False, f'启动失败：{exc}'
            self.game_done.emit(bool(ok), str(msg or ''))

        threading.Thread(target=worker, daemon=True).start()

    def _on_game_done(self, ok: bool, msg: str) -> None:
        self.btn_game.setEnabled(True)
        toast(self, msg or ('已启动' if ok else '启动失败'), ok=ok)

    # ---- 托盘 ----
    def _init_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        icon = QIcon(str(ICON_FILE)) if ICON_FILE.exists() else self.windowIcon()
        self.tray = QSystemTrayIcon(icon, self)
        self.tray.setToolTip(APP_NAME)
        menu = QMenu()
        act_show = menu.addAction('显示主窗口')
        act_show.triggered.connect(self._show_from_tray)
        menu.addSeparator()
        act_exit = menu.addAction('退出程序')
        act_exit.triggered.connect(self._quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_tray_click)
        self.tray.show()

    def _on_tray_click(self, reason) -> None:  # noqa: ANN001 - Qt 枚举
        if reason in (QSystemTrayIcon.ActivationReason.Trigger,
                      QSystemTrayIcon.ActivationReason.DoubleClick):
            self._show_from_tray()

    def _show_from_tray(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _quit(self) -> None:
        jdp_common.SHUTTING_DOWN = True
        if self.tray is not None:
            self.tray.hide()
        QApplication.quit()

    def closeEvent(self, event) -> None:  # noqa: ANN001 - Qt 事件
        # 有托盘时关闭按钮 = 最小化到托盘；退出请用托盘右键菜单
        if self.tray is not None:
            event.ignore()
            self.hide()
            self.tray.showMessage(APP_NAME, '已最小化到托盘，右键图标可退出',
                                  QSystemTrayIcon.MessageIcon.Information, 1500)
            return
        self._quit()
        super().closeEvent(event)


# --------------------------------------------------------------------------- #
# 启动
# --------------------------------------------------------------------------- #
_windows: list[QMainWindow] = []


def open_main() -> None:
    win = MainWindow()
    _windows.append(win)
    win.show()


def main() -> None:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)  # 关窗进托盘，不退出进程
    app.setStyleSheet(QSS)
    if ICON_FILE.exists():
        app.setWindowIcon(QIcon(str(ICON_FILE)))
    app.setFont(QFont('Microsoft YaHei UI', 9))

    if auth.is_logged_in():
        open_main()
    else:
        login = LoginWindow()
        login.show()

    sys.exit(app.exec())


if __name__ == '__main__':
    main()
