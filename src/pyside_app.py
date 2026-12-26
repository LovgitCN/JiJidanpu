"""集鸡蛋铺接单助手 · PySide6 界面入口

设计原则：
- 界面只用 Qt 原生控件 + 一份精简 QSS，不做自定义绘制（毛玻璃/背景图等全部舍弃）
- 业务内核完全复用 jdp_* 模块：轮询器写 JSON，界面定时读文件，两层零耦合
- 内存目标：去掉 WebView2 后从 ~530MB 降到 150MB 以内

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

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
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
from jdp_common import (
    ICON_FILE,
    IOG_FILE,
    ORDER_FILE,
    SETTINGS,
    as_list,
    money,
    read_json,
    save_settings,
)
from jdp_pollers import HALL_POLLER, MY_ORDER_POLLER
from pyside_pages_orders import OrdersPage
from pyside_pages_private import PrivatePage
from pyside_pages_settings import SettingsPage
from pyside_pages_wuwa import WuwaPage
from pyside_ui import QSS, card, ghost, metric, toast

APP_NAME = '集鸡蛋铺接单助手'


def window_title() -> str:
    """窗口标题：用 JDP_DATA_DIR 覆盖数据目录时带上目录名，便于区分多套数据"""
    data_dir = os.environ.get('JDP_DATA_DIR')
    return f'{APP_NAME} · {Path(data_dir).name}' if data_dir else APP_NAME


# 顶部导航（顺序与下方 self.pages 一一对应）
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
        self.setFixedSize(420, 400)
        self.login_done.connect(self._on_login_done)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(48, 40, 48, 32)
        layout.setSpacing(14)

        title = QLabel('登录')
        f = QFont()
        f.setPointSize(17)
        f.setBold(True)
        title.setFont(f)
        layout.addWidget(title)
        sub = QLabel('集鸡蛋铺接单助手')
        sub.setObjectName('hint')
        layout.addWidget(sub)
        layout.addSpacing(8)

        saved_user = str(SETTINGS.get('login_username') or '')
        saved_pwd = _decode_pwd(str(SETTINGS.get('login_password') or ''))

        self.edit_user = QLineEdit(saved_user)
        self.edit_user.setPlaceholderText('用户名')
        self.edit_pwd = QLineEdit(saved_pwd)
        self.edit_pwd.setPlaceholderText('密码')
        self.edit_pwd.setEchoMode(QLineEdit.EchoMode.Password)
        self.chk_remember = QCheckBox('记住账号密码')
        self.chk_remember.setChecked(bool(saved_user))

        layout.addWidget(self.edit_user)
        layout.addWidget(self.edit_pwd)
        layout.addWidget(self.chk_remember)
        layout.addSpacing(6)

        self.btn_login = QPushButton('登 录')
        self.btn_login.setObjectName('primary')
        self.btn_login.setMinimumHeight(38)
        self.btn_login.clicked.connect(self._start_login)
        layout.addWidget(self.btn_login)

        self.lbl_status = QLabel('')
        self.lbl_status.setObjectName('hint')
        layout.addWidget(self.lbl_status)
        layout.addStretch(1)

        self.edit_pwd.returnPressed.connect(self._start_login)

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
# 首页
# --------------------------------------------------------------------------- #
class HomePage(QWidget):
    def __init__(self) -> None:
        super().__init__()
        outer = QHBoxLayout(self)
        outer.setContentsMargins(16, 14, 16, 14)
        outer.setSpacing(12)

        # ---- 左栏：我的订单 + 统计 ----
        left = QVBoxLayout()
        left.setSpacing(12)
        c1, l1 = card('我的订单')
        row = QHBoxLayout()
        row.setSpacing(28)
        self.m_total = metric('总金额', '¥0.00')
        self.m_verify = metric('验收中', '¥0.00')
        self.m_grind = metric('代肝中', '¥0.00')
        for m in (self.m_total, self.m_verify, self.m_grind):
            row.addWidget(m)
        row.addStretch(1)
        l1.addLayout(row)

        self.order_list = QListWidget()
        self.order_list.setMinimumHeight(220)
        l1.addWidget(self.order_list, 1)
        left.addWidget(c1, 1)

        self.lbl_hint = QLabel('数据每 3 秒自动刷新')
        self.lbl_hint.setObjectName('hint')
        left.addWidget(self.lbl_hint)
        left_box = QWidget()
        left_box.setLayout(left)
        left_box.setMinimumWidth(420)
        outer.addWidget(left_box, 1)

        # ---- 右栏：抢单大厅 ----
        c2, l2 = card('抢单大厅')
        self.hall_count = QLabel('—')
        self.hall_count.setObjectName('hint')
        l2.addWidget(self.hall_count)

        self.hall_list = QListWidget()
        l2.addWidget(self.hall_list, 1)

        pager = QHBoxLayout()
        pager.setSpacing(4)
        pager.addStretch(1)
        self.btn_prev = ghost('‹')
        self.btn_prev.setFixedWidth(34)
        self.btn_next = ghost('›')
        self.btn_next.setFixedWidth(34)
        self.lbl_page = QLabel('1 / 1')
        self.lbl_page.setObjectName('hint')
        self.btn_prev.clicked.connect(lambda: self._goto(self._page - 1))
        self.btn_next.clicked.connect(lambda: self._goto(self._page + 1))
        pager.addWidget(self.btn_prev)
        pager.addWidget(self.lbl_page)
        pager.addWidget(self.btn_next)
        pager.addStretch(1)
        l2.addLayout(pager)
        outer.addWidget(c2, 1)

        self._page = 1
        self._per = 6
        self._hall_items: list[dict] = []

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(3000)
        self.refresh()

    def refresh(self) -> None:
        # 我的订单统计
        try:
            amt = jdp_data.my_order_amounts()
            self.m_total._value_label.setText(f'¥{amt["total"]:,.2f}')  # noqa: SLF001
            self.m_verify._value_label.setText(  # noqa: SLF001
                f'¥{amt["verify"]:,.2f}  {amt["verify_count"]}单')
            self.m_grind._value_label.setText(  # noqa: SLF001
                f'¥{amt["grind"]:,.2f}  {amt["grind_count"]}单')
        except Exception:  # noqa: BLE001
            pass

        # 我的订单列表
        try:
            orders = as_list(read_json(ORDER_FILE))
            self._render_orders(orders[:20])
        except Exception:  # noqa: BLE001
            pass

        # 抢单大厅
        try:
            items = as_list(read_json(IOG_FILE))
            self._hall_items = [x for x in items if str(x.get('project') or '').strip()]
            self.hall_count.setText(f'{len(self._hall_items)} 条可用订单')
            self._render_hall()
        except Exception:  # noqa: BLE001
            pass

    def _render_orders(self, orders: list[dict]) -> None:
        self.order_list.clear()
        if not orders:
            it = QListWidgetItem('暂无订单数据')
            it.setFlags(Qt.ItemFlag.NoItemFlags)
            self.order_list.addItem(it)
            return
        for o in orders:
            title = str(o.get('project') or '-')
            sub = f'{o.get("orderId", "")}   {o.get("orderSta", "")}   ¥{o.get("recFee", "")}'
            it = QListWidgetItem(f'{title}\n{sub}')
            it.setToolTip(title)
            it.setSizeHint(QSize(0, 56))
            self.order_list.addItem(it)

    def _render_hall(self) -> None:
        pages = max(1, (len(self._hall_items) + self._per - 1) // self._per)
        self._page = min(max(1, self._page), pages)
        start = (self._page - 1) * self._per
        chunk = self._hall_items[start:start + self._per]

        self.hall_list.clear()
        for o in chunk:
            title = str(o.get('project') or '-')
            oid = str(o.get('orderId') or '')
            price = money(o.get('recFee'))
            it = QListWidgetItem(f'{title}\n{oid}    ¥{price}')
            it.setToolTip(title)
            it.setSizeHint(QSize(0, 58))
            it.setData(Qt.ItemDataRole.UserRole, oid)
            self.hall_list.addItem(it)

        self.lbl_page.setText(f'{self._page} / {pages}')
        self.btn_prev.setEnabled(self._page > 1)
        self.btn_next.setEnabled(self._page < pages)

    def _goto(self, page: int) -> None:
        self._page = page
        self._render_hall()


# --------------------------------------------------------------------------- #
# 主窗口
# --------------------------------------------------------------------------- #
class MainWindow(QMainWindow):
    game_done = Signal(bool, str)

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(window_title())
        self.resize(1280, 820)
        self.tray: QSystemTrayIcon | None = None
        self.game_done.connect(self._on_game_done)

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # 顶部导航
        nav_bar = QWidget()
        nav_bar.setFixedHeight(56)
        nav = QHBoxLayout(nav_bar)
        nav.setContentsMargins(16, 8, 16, 8)
        nav.setSpacing(4)

        self.stack = QStackedWidget()
        self.nav_btns: list[QPushButton] = []
        for idx, label in enumerate(NAV_ITEMS):
            btn = QPushButton(label)
            btn.setObjectName('nav')
            btn.setCheckable(True)
            btn.setChecked(idx == 0)
            btn.clicked.connect(lambda _=False, i=idx: self.switch(i))
            nav.addWidget(btn)
            self.nav_btns.append(btn)
        nav.addStretch(1)

        self.btn_game = ghost('启动游戏')
        self.btn_game.clicked.connect(self._launch_game)
        nav.addWidget(self.btn_game)

        self.lbl_user = QLabel('未登录')
        self.lbl_user.setObjectName('hint')
        nav.addWidget(self.lbl_user)

        root.addWidget(nav_bar)
        root.addWidget(self.stack, 1)

        self.pages: list[QWidget] = [HomePage(), OrdersPage(), PrivatePage(),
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
            self.lbl_user.setText(f'{ov["name"]} · {ov["account"]}')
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
