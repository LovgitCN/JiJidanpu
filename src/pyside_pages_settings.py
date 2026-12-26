"""集鸡蛋铺接单助手 · 设置页（PySide6）。

只暴露内核真正读取的那几项设置（DEFAULT_SETTINGS 白名单内）：
窗口置顶、大厅提醒（开关 + 游戏 / 关键字 / 最低价）、微信群监听条件。
"""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from jdp_common import (
    APP_VERSION,
    BASE_DIR,
    HALL_GAMES,
    SETTINGS,
    save_settings,
)
from pyside_ui import card, head, page_head, toast


def _parse_price(text: str) -> tuple[str, bool]:
    """校验最低价格：空或纯数字才算合法，返回 (规范化文本, 是否合法)"""
    raw = str(text or '').strip()
    if not raw:
        return '', True
    try:
        float(raw)
    except ValueError:
        return '', False
    return raw, True


class SettingsPage(QWidget):
    def __init__(self) -> None:
        super().__init__()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(14)

        btn_save = QPushButton('保存设置')
        btn_save.setObjectName('primary')
        btn_save.setMinimumHeight(32)
        btn_save.clicked.connect(self._save)
        page_head(outer, '设置', '保存后立即生效 · 配置写入 ui_settings.json',
                  action=btn_save)
        outer.addSpacing(2)

        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        split.setHandleWidth(12)
        split.addWidget(self._build_hall_card())
        split.addWidget(self._build_wx_card())
        split.setSizes([470, 470])
        outer.addWidget(split, 1)
        outer.addWidget(self._build_common_card())

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._refresh_wx_status)
        self.timer.start(2000)

    # ------------------------------------------------------------------ #
    # 大厅提醒
    # ------------------------------------------------------------------ #
    def _build_hall_card(self) -> QWidget:
        frame, lay = card()
        head(lay, '大厅提醒', '命中条件的新订单弹 Windows 通知')

        self.chk_hall = QCheckBox('启用大厅提醒')
        self.chk_hall.setChecked(bool(SETTINGS.get('hall_watch', True)))
        lay.addWidget(self.chk_hall)

        label = QLabel('提醒游戏（不勾选 = 不限游戏）')
        label.setObjectName('hint')
        lay.addWidget(label)
        grid_box = QWidget()
        grid_box.setStyleSheet('background: transparent;')
        grid = QGridLayout(grid_box)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(6)
        selected = [str(g) for g in (SETTINGS.get('hall_games') or [])]
        self.game_checks: list[tuple[str, QCheckBox]] = []
        for idx, name in enumerate(HALL_GAMES):
            chk = QCheckBox(name)
            chk.setChecked(name in selected)
            grid.addWidget(chk, idx // 2, idx % 2)
            self.game_checks.append((name, chk))
        lay.addWidget(grid_box)

        label = QLabel('项目内容关键字（可选，多个用逗号分隔）')
        label.setObjectName('hint')
        lay.addWidget(label)
        self.edit_kw = QLineEdit(str(SETTINGS.get('hall_keywords') or ''))
        self.edit_kw.setPlaceholderText('如：深潜、代肝')
        lay.addWidget(self.edit_kw)

        label = QLabel('最低价格 ¥（可选，只填数字）')
        label.setObjectName('hint')
        lay.addWidget(label)
        self.edit_price = QLineEdit(str(SETTINGS.get('hall_min_price') or ''))
        self.edit_price.setPlaceholderText('如：50')
        lay.addWidget(self.edit_price)

        tip = QLabel('三项条件都不填 = 不弹任何提醒；填了任意几项，新订单需同时满足'
                     '已设条件才会弹窗。')
        tip.setObjectName('hint')
        tip.setWordWrap(True)
        lay.addWidget(tip)
        lay.addStretch(1)
        return frame

    # ------------------------------------------------------------------ #
    # 微信群监听
    # ------------------------------------------------------------------ #
    def _build_wx_card(self) -> QWidget:
        frame, lay = card()
        head(lay, '微信群监听', '截图 OCR 独立聊天窗口')

        self.chk_wx = QCheckBox('启用微信群监听')
        self.chk_wx.setChecked(bool(SETTINGS.get('wx_watch', False)))
        lay.addWidget(self.chk_wx)

        row = QHBoxLayout()
        row.setSpacing(8)
        label = QLabel('监听状态')
        label.setObjectName('hint')
        self.lbl_wx_status = QLabel('—')
        self.lbl_wx_status.setWordWrap(True)
        row.addWidget(label)
        row.addWidget(self.lbl_wx_status, 1)
        lay.addLayout(row)

        label = QLabel('群名关键字（填群聊窗口标题里的一部分）')
        label.setObjectName('hint')
        lay.addWidget(label)
        self.edit_wx_group = QLineEdit(str(SETTINGS.get('wx_group') or ''))
        lay.addWidget(self.edit_wx_group)

        label = QLabel('消息关键字（可选，多个用逗号分隔）')
        label.setObjectName('hint')
        lay.addWidget(label)
        self.edit_wx_kw = QLineEdit(str(SETTINGS.get('wx_keywords') or ''))
        lay.addWidget(self.edit_wx_kw)

        label = QLabel('最低价格 ¥（可选，只填数字）')
        label.setObjectName('hint')
        lay.addWidget(label)
        self.edit_wx_price = QLineEdit(str(SETTINGS.get('wx_min_price') or ''))
        lay.addWidget(self.edit_wx_price)

        tip = QLabel('用法：微信里右键目标群 → 打开独立聊天窗口（被遮挡可以，最小化不行），'
                     '填好群名关键字后在这里打开开关即可。')
        tip.setObjectName('hint')
        tip.setWordWrap(True)
        lay.addWidget(tip)
        lay.addStretch(1)
        return frame

    def _refresh_wx_status(self) -> None:
        try:
            from jdp_wechat import WATCH_STATE  # noqa: PLC0415 - 按需导入
        except Exception:  # noqa: BLE001 - OCR 依赖缺失时不影响设置页
            self.lbl_wx_status.setText('监听模块不可用（缺少 OCR 依赖）')
            return
        text = f'{WATCH_STATE.get("status") or ""} {WATCH_STATE.get("detail") or ""}'.strip()
        self.lbl_wx_status.setText(text or '—')

    # ------------------------------------------------------------------ #
    # 通用
    # ------------------------------------------------------------------ #
    def _build_common_card(self) -> QWidget:
        frame, lay = card('通用')
        self.chk_top = QCheckBox('窗口置顶（始终显示在其他窗口之上）')
        self.chk_top.setChecked(bool(SETTINGS.get('always_on_top', False)))
        self.chk_top.toggled.connect(self._apply_top)
        lay.addWidget(self.chk_top)

        info = QLabel(f'版本 {APP_VERSION}  ·  数据目录 {BASE_DIR}')
        info.setObjectName('hint')
        info.setWordWrap(True)
        lay.addWidget(info)
        return frame

    def _apply_top(self, on: bool) -> None:
        win = self.window()
        if win is None:
            return
        visible = win.isVisible()
        win.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, bool(on))
        if visible:
            win.show()

    # ------------------------------------------------------------------ #
    # 保存
    # ------------------------------------------------------------------ #
    def _save(self) -> None:
        hall_price, hall_ok = _parse_price(self.edit_price.text())
        wx_price, wx_ok = _parse_price(self.edit_wx_price.text())
        if not hall_ok or not wx_ok:
            toast(self, '价格只能填数字，已忽略非法输入', ok=False)

        SETTINGS['always_on_top'] = self.chk_top.isChecked()
        SETTINGS['hall_watch'] = self.chk_hall.isChecked()
        SETTINGS['hall_games'] = [name for name, chk in self.game_checks if chk.isChecked()]
        SETTINGS['hall_keywords'] = self.edit_kw.text().strip()
        SETTINGS['hall_min_price'] = hall_price
        SETTINGS['wx_watch'] = self.chk_wx.isChecked()
        SETTINGS['wx_group'] = self.edit_wx_group.text().strip()
        SETTINGS['wx_keywords'] = self.edit_wx_kw.text().strip()
        SETTINGS['wx_min_price'] = wx_price
        save_settings()
        self.edit_price.setText(hall_price)
        self.edit_wx_price.setText(wx_price)
        if SETTINGS['wx_watch']:
            try:
                from jdp_wechat import WX_WATCHER  # noqa: PLC0415 - 按需启动监听
                WX_WATCHER.start()
            except Exception:  # noqa: BLE001 - 缺依赖时静默，状态栏会提示
                pass
        toast(self, '设置已保存')
