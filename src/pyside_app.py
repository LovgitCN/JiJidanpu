"""集鸡蛋铺接单助手 · PySide6 界面（简洁原生控件版）

设计原则：
- 界面只用 Qt 原生控件 + 一份精简 QSS，不做自定义绘制（毛玻璃/背景图等全部舍弃）
- 业务内核完全复用 jdp_* 模块：轮询器写 JSON，界面定时读文件，两层零耦合
- 内存目标：去掉 WebView2 后从 ~530MB 降到 150MB 以内
"""

from __future__ import annotations

import base64
import sys
import threading

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

import auth
import jdp_data
from jdp_common import ICON_FILE, IOG_FILE, SETTINGS, as_list, money, read_json, save_settings
from jdp_pollers import HALL_POLLER, MY_ORDER_POLLER

APP_NAME = '集鸡蛋铺接单助手'

# --------------------------------------------------------------------------- #
# 主题：深色简洁风（单一 QSS，无任何自定义绘制）
# --------------------------------------------------------------------------- #
QSS = """
* { font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif; }
QWidget { color: #d8dee9; font-size: 13px; }
QMainWindow, QDialog, QStackedWidget { background: #14161c; }
QWidget#loginRoot { background: #14161c; }
QFrame#card {
    background: #1c1f27; border: 1px solid #262b36; border-radius: 10px;
}
QLabel#cardTitle { font-size: 14px; font-weight: 600; color: #eef2f8; }
QLabel#hint { color: #7b8494; font-size: 12px; }
QLabel#metricValue { font-size: 17px; font-weight: 600; color: #eef2f8; }
QLabel#metricLabel { font-size: 11px; color: #7b8494; }
QPushButton {
    background: #242a35; border: 1px solid #2e3542; border-radius: 7px;
    padding: 6px 14px; color: #d8dee9;
}
QPushButton:hover { background: #2b3240; }
QPushButton:disabled { color: #5a6270; }
QPushButton#primary {
    background: #3d6ff2; border: none; color: #ffffff; font-weight: 600;
}
QPushButton#primary:hover { background: #4a7bf5; }
QPushButton#primary:disabled { background: #2b3a5c; color: #8a94a6; }
QPushButton#nav { background: transparent; border: none; border-radius: 8px; padding: 7px 16px; }
QPushButton#nav:hover { background: #232833; }
QPushButton#nav:checked { background: #2a3550; color: #9db8ff; font-weight: 600; }
QLineEdit {
    background: #1a1e26; border: 1px solid #2e3542; border-radius: 8px;
    padding: 9px 12px; color: #e8ecf4; selection-background-color: #3d6ff2;
}
QLineEdit:focus { border-color: #3d6ff2; }
QCheckBox { color: #9aa4b4; spacing: 7px; }
QCheckBox::indicator {
    width: 15px; height: 15px; border-radius: 4px;
    border: 1px solid #2e3542; background: #1a1e26;
}
QCheckBox::indicator:checked { background: #3d6ff2; border-color: #3d6ff2; }
QListWidget {
    background: transparent; border: none; outline: none;
}
QListWidget::item {
    background: #1a1e26; border: 1px solid #262b36; border-radius: 8px;
    padding: 9px 12px; margin-bottom: 6px; color: #d8dee9;
}
QListWidget::item:selected { background: #232b3d; border-color: #3d6ff2; }
QScrollArea { border: none; background: transparent; }
QScrollBar:vertical { background: transparent; width: 8px; }
QScrollBar::handle:vertical { background: #2e3542; border-radius: 4px; min-height: 30px; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; }
"""


def card(title: str = '') -> tuple[QFrame, QVBoxLayout]:
    """创建一个卡片容器，返回 (卡片, 内部布局)"""
    frame = QFrame()
    frame.setObjectName('card')
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(16, 14, 16, 14)
    lay.setSpacing(10)
    if title:
        lab = QLabel(title)
        lab.setObjectName('cardTitle')
        lay.addWidget(lab)
    return frame, lay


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


# --------------------------------------------------------------------------- #
# 登录窗口
# --------------------------------------------------------------------------- #
class LoginWindow(QWidget):
    login_done = Signal(bool, str)

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName('loginRoot')
        self.setWindowTitle(f'{APP_NAME} · 登录')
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
            self.window().close()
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
        outer.setContentsMargins(18, 18, 18, 18)
        outer.setSpacing(14)

        # ---- 左栏：我的订单 + 统计 ----
        left = QVBoxLayout()
        left.setSpacing(14)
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
        self.btn_prev = QPushButton('‹')
        self.btn_prev.setFixedWidth(34)
        self.btn_next = QPushButton('›')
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
            orders = as_list(read_json(jdp_data.ORDER_FILE))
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


class PlaceholderPage(QWidget):
    def __init__(self, name: str) -> None:
        super().__init__()
        lay = QVBoxLayout(self)
        lab = QLabel(f'{name}\n\n此页正在移植中（PySide6 版）')
        lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lab.setObjectName('hint')
        lay.addWidget(lab)


# --------------------------------------------------------------------------- #
# 主窗口
# --------------------------------------------------------------------------- #
class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(1280, 820)

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # 顶部导航
        nav_bar = QWidget()
        nav_bar.setFixedHeight(56)
        nav = QHBoxLayout(nav_bar)
        nav.setContentsMargins(18, 8, 18, 8)
        nav.setSpacing(4)

        self.stack = QStackedWidget()
        self.pages: list[QPushButton] = []
        for idx, (key, label) in enumerate(
                [('home', '首页'), ('orders', '订单管理'), ('private', '私单'), ('wuwa', '鸣潮')]):
            btn = QPushButton(label)
            btn.setObjectName('nav')
            btn.setCheckable(True)
            btn.setChecked(idx == 0)
            btn.clicked.connect(lambda _=False, i=idx: self.switch(i))
            nav.addWidget(btn)
            self.pages.append(btn)
        nav.addStretch(1)

        self.lbl_user = QLabel('未登录')
        self.lbl_user.setObjectName('hint')
        nav.addWidget(self.lbl_user)

        root.addWidget(nav_bar)
        root.addWidget(self.stack, 1)

        self.stack.addWidget(HomePage())
        self.stack.addWidget(PlaceholderPage('订单管理'))
        self.stack.addWidget(PlaceholderPage('私单'))
        self.stack.addWidget(PlaceholderPage('鸣潮'))

        HALL_POLLER.start()
        MY_ORDER_POLLER.start()
        self._refresh_user()

    def switch(self, idx: int) -> None:
        for i, b in enumerate(self.pages):
            b.setChecked(i == idx)
        self.stack.setCurrentIndex(idx)

    def _refresh_user(self) -> None:
        try:
            ov = jdp_data.overview()
            self.lbl_user.setText(f'{ov["name"]} · {ov["account"]}')
        except Exception:  # noqa: BLE001
            self.lbl_user.setText('未登录')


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
