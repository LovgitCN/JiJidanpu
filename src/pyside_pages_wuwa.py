"""集鸡蛋铺接单助手 · 鸣潮（库街区）页（PySide6）。

账号管理（切换 / 删除 / 添加）、每日签到、今日数据。接口与缓存全部复用
jdp_wuwa_api；添加账号走手机号 + 短信验证码，需要极验滑块时用系统浏览器
打开本地一页完成验证（Qt 不内嵌浏览器，省内存）。
"""

from __future__ import annotations

import json
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from jdp_common import SETTINGS
from jdp_wuwa_api import (
    WuwaError,
    auto_refresh_once,
    get_accounts,
    get_widget_cached,
    read_cache,
    read_signin_cache,
    refresh_widget,
    remove_account,
    save_account,
    send_sms,
    sign_in_auto,
    signin_state,
    sms_login,
    switch_account,
)
from pyside_ui import VList, card, ghost, head, pill, toast

CAPTCHA_ID = '3f7e2d848ce0cb7e7d019d621e556ce2'  # 极验 v4（库街区场景）

# 浏览器端人机验证页：过滑块后把 validate 结果 POST 回本地服务
_GEETEST_HTML = """<!doctype html>
<html><head><meta charset="utf-8"><title>库街区登录 · 人机验证</title>
<style>
body{background:#14161c;color:#d8dee9;font-family:"Microsoft YaHei UI",sans-serif;
display:flex;flex-direction:column;align-items:center;justify-content:center;
height:100vh;margin:0;gap:14px}
h2{font-size:17px;font-weight:600;margin:0}
p{color:#8b93a3;font-size:13px;margin:0}
</style></head>
<body>
<h2>库街区登录 · 人机验证</h2>
<p id="tip">正在加载滑块…</p>
<div id="cap"></div>
<script src="https://static.geetest.com/v4/gt4.js"></script>
<script>
initGeetest4({captchaId:'__ID__', product:'popup', https:true, language:'zho'},
function (captcha) {
  captcha.appendTo('#cap');
  captcha.onReady(function () {
    ['showCaptcha', 'showBox', 'show'].forEach(function (m) {
      if (typeof captcha[m] === 'function') { try { captcha[m](); } catch (e) {} }
    });
    document.getElementById('tip').textContent = '请完成滑块验证';
  }).onSuccess(function () {
    var r = captcha.getValidate();
    if (!r) return;
    r.captcha_id = '__ID__';
    document.getElementById('tip').textContent = '验证通过，正在回到应用…';
    fetch('/done', {method: 'POST', body: JSON.stringify(r)})
      .then(function () {
        document.getElementById('tip').textContent = '验证完成，可以关闭本页面';
      });
  }).onError(function () {
    document.getElementById('tip').textContent = '验证出错，请刷新页面重试';
  });
});
</script></body></html>
"""


class _CaptchaServer:
    """一次性本地服务：托管验证页并接收滑块结果"""

    def __init__(self) -> None:
        self.payloads: list[str] = []
        self._srv: HTTPServer | None = None

    def start(self) -> str:
        owner = self
        html = _GEETEST_HTML.replace('__ID__', CAPTCHA_ID).encode('utf-8')

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802 - HTTP 方法名
                self.send_response(200)
                self.send_header('Content-Type', 'text/html; charset=utf-8')
                self.send_header('Content-Length', str(len(html)))
                self.end_headers()
                self.wfile.write(html)

            def do_POST(self) -> None:  # noqa: N802 - HTTP 方法名
                length = int(self.headers.get('Content-Length') or 0)
                body = self.rfile.read(length).decode('utf-8', 'ignore')
                if body:
                    owner.payloads.append(body)
                self.send_response(200)
                self.send_header('Content-Length', '2')
                self.end_headers()
                self.wfile.write(b'ok')

            def log_message(self, *args) -> None:  # noqa: ANN002 - 静默默认日志
                pass

        self._srv = HTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=self._srv.serve_forever, daemon=True,
                         name='wuwa-captcha').start()
        return f'http://127.0.0.1:{self._srv.server_address[1]}/'

    def stop(self) -> None:
        if self._srv is not None:
            try:
                self._srv.shutdown()
            except Exception:  # noqa: BLE001 - 关闭失败无所谓
                pass
            self._srv = None


class WuwaLoginDialog(QDialog):
    """库街区手机号验证码登录（极验滑块走系统浏览器）"""

    sms_result = Signal(str, str)    # (state: sent|need_geetest, err)
    login_result = Signal(str, str)  # (token, err)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle('库街区登录')
        self.setFixedSize(420, 260)
        self.mobile = ''
        self.left = 0
        self.tokens = ''
        self._captcha = _CaptchaServer()

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)
        title = QLabel('库街区登录')
        title.setObjectName('cardTitle')
        lay.addWidget(title)
        tip = QLabel('使用库洛账号（库街区 APP 同一账号）手机号登录；'
                     '登录后手机上的库街区 APP 需重新登录（单端登录）。')
        tip.setObjectName('hint')
        tip.setWordWrap(True)
        lay.addWidget(tip)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.edit_phone = QLineEdit()
        self.edit_phone.setPlaceholderText('手机号')
        self.edit_phone.setMaxLength(11)
        self.btn_code = QPushButton('获取验证码')
        self.btn_code.setFixedWidth(110)
        self.btn_code.clicked.connect(self._get_code)
        row.addWidget(self.edit_phone, 1)
        row.addWidget(self.btn_code)
        lay.addLayout(row)

        self.edit_code = QLineEdit()
        self.edit_code.setPlaceholderText('短信验证码')
        self.edit_code.setMaxLength(6)
        self.edit_code.returnPressed.connect(self._login)
        lay.addWidget(self.edit_code)

        self.lbl_status = QLabel('')
        self.lbl_status.setObjectName('hint')
        self.lbl_status.setWordWrap(True)
        lay.addWidget(self.lbl_status)

        btns = QHBoxLayout()
        btns.addStretch(1)
        btn_cancel = ghost('取消')
        btn_cancel.clicked.connect(self.reject)
        self.btn_login = QPushButton('登录')
        self.btn_login.setObjectName('primary')
        self.btn_login.clicked.connect(self._login)
        btns.addWidget(btn_cancel)
        btns.addWidget(self.btn_login)
        lay.addLayout(btns)

        self.sms_result.connect(self._on_sms_result)
        self.login_result.connect(self._on_login_result)

        self.tick = QTimer(self)
        self.tick.timeout.connect(self._on_tick)
        self.poll = QTimer(self)
        self.poll.timeout.connect(self._check_captcha)
        self.poll.start(500)

    # ---- 验证码 ----
    def _get_code(self) -> None:
        if self.left > 0:
            return
        mobile = self.edit_phone.text().strip()
        if not mobile.isdigit() or len(mobile) != 11:
            self.lbl_status.setText('请输入 11 位手机号')
            return
        self.mobile = mobile
        self.lbl_status.setText('发送验证码…')
        self.btn_code.setEnabled(False)
        threading.Thread(target=self._sms_worker, args=(mobile, ''), daemon=True).start()

    def _sms_worker(self, mobile: str, geetest: str) -> None:
        try:
            state = send_sms(mobile, geetest)
        except WuwaError as exc:
            self.sms_result.emit('error', str(exc))
            return
        except Exception as exc:  # noqa: BLE001
            self.sms_result.emit('error', f'未知错误：{exc}')
            return
        self.sms_result.emit(state, '')

    def _on_sms_result(self, state: str, err: str) -> None:
        if state == 'error':
            self.btn_code.setEnabled(True)
            self.lbl_status.setText(f'验证码发送失败：{err}')
            return
        if state == 'need_geetest':
            self.lbl_status.setText('需要在浏览器里完成滑块验证…')
            self._open_captcha()
            return
        self.left = 60
        self.btn_code.setText('重发(60s)')
        self.tick.start(1000)
        self.lbl_status.setText('验证码已发送，请查收短信')

    def _open_captcha(self) -> None:
        url = self._captcha.start()
        webbrowser.open(url)

    def _check_captcha(self) -> None:
        if not self._captcha.payloads:
            return
        payload = self._captcha.payloads.pop(0)
        try:
            json.loads(payload)  # 先校验合法性
        except ValueError:
            return
        self._captcha.stop()
        self.lbl_status.setText('验证通过，正在发送验证码…')
        threading.Thread(target=self._sms_worker,
                         args=(self.mobile, payload), daemon=True).start()

    def _on_tick(self) -> None:
        self.left -= 1
        if self.left <= 0:
            self.tick.stop()
            self.btn_code.setText('获取验证码')
            self.btn_code.setEnabled(True)
            return
        self.btn_code.setText(f'重发({self.left}s)')

    # ---- 登录 ----
    def _login(self) -> None:
        code = self.edit_code.text().strip()
        if not code.isdigit():
            self.lbl_status.setText('请输入短信验证码')
            return
        mobile = self.mobile or self.edit_phone.text().strip()
        self.btn_login.setEnabled(False)
        self.lbl_status.setText('登录中…')

        def worker() -> None:
            try:
                token = sms_login(mobile, code)
            except WuwaError as exc:
                self.login_result.emit('', str(exc))
                return
            except Exception as exc:  # noqa: BLE001
                self.login_result.emit('', f'未知错误：{exc}')
                return
            self.login_result.emit(str(token), '')

        threading.Thread(target=worker, daemon=True).start()

    def _on_login_result(self, token: str, err: str) -> None:
        if err:
            self.btn_login.setEnabled(True)
            self.lbl_status.setText(f'登录失败：{err}')
            return
        self._captcha.stop()
        self.tokens = token
        self.accept()

    def closeEvent(self, event) -> None:  # noqa: ANN001 - Qt 事件
        self._captcha.stop()
        super().closeEvent(event)


class WuwaPage(QWidget):
    """鸣潮页：账号管理 / 每日签到 / 今日数据"""

    data_done = Signal(object, str)      # (widget 数据, 错误)
    sign_done = Signal(str, object, str)  # (token, 签到结果, 错误)
    login_token = Signal(str, str)        # (token, 角色名)

    def __init__(self) -> None:
        super().__init__()
        self.data: dict[str, Any] | None = None
        self._err = ''
        self.data_done.connect(self._on_data)
        self.sign_done.connect(self._on_sign_done)
        self.login_token.connect(self._on_login_token)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 14, 16, 14)
        outer.setSpacing(12)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.lbl_cur = QLabel('当前账号：—')
        self.lbl_cur.setObjectName('hint')
        bar.addWidget(self.lbl_cur)
        bar.addStretch(1)
        btn_refresh = ghost('刷新今日数据')
        btn_refresh.clicked.connect(self._refresh_data)
        bar.addWidget(btn_refresh)
        outer.addLayout(bar)

        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        split.setHandleWidth(12)

        # 账号管理
        c1, l1 = card()
        self.acc_hint = head(l1, '账号管理', '0 个账号')
        acc_bar = QHBoxLayout()
        btn_add = ghost('添加账号')
        btn_add.clicked.connect(self._add_account)
        acc_bar.addStretch(1)
        acc_bar.addWidget(btn_add)
        l1.addLayout(acc_bar)
        self.acc_list = VList()
        l1.addWidget(self.acc_list, 1)
        split.addWidget(c1)

        # 每日签到
        c2, l2 = card()
        self.sign_hint = head(l2, '每日签到', '暂无账号')
        sign_bar = QHBoxLayout()
        btn_sign_all = ghost('一键全部签到')
        btn_sign_all.clicked.connect(self._sign_all)
        sign_bar.addStretch(1)
        sign_bar.addWidget(btn_sign_all)
        l2.addLayout(sign_bar)
        self.sign_list = VList()
        l2.addWidget(self.sign_list, 1)
        split.addWidget(c2)
        split.setSizes([460, 460])
        outer.addWidget(split, 3)

        # 今日数据
        c3, l3 = card()
        self.data_hint = head(l3, '今日数据', '缓存优先，点「刷新今日数据」请求最新')
        self.data_box = QWidget()
        self.data_box.setStyleSheet('background: transparent;')
        self.data_lay = QVBoxLayout(self.data_box)
        self.data_lay.setContentsMargins(0, 0, 0, 0)
        self.data_lay.setSpacing(8)
        l3.addWidget(self.data_box, 1)
        outer.addWidget(c3, 4)

        self._refresh_accounts()
        self._refresh_sign_rows()
        auto_refresh_once()
        self._load_data()

    # ------------------------------------------------------------------ #
    # 账号
    # ------------------------------------------------------------------ #
    def _refresh_accounts(self) -> None:
        accs = get_accounts()
        active = str(SETTINGS.get('wuwa_token') or '')
        self.acc_hint.setText(f'{len(accs)} 个账号')
        self.lbl_cur.setText(f'当前账号：{self._acc_name(accs, active)}')
        rows = [{'token': a['token'], 'name': a['name'], 'active': a['token'] == active,
                 'code': str(((read_cache(a['token']) or {}).get('data') or {})
                             .get('role_id') or '')} for a in accs]
        sig = json.dumps(rows, ensure_ascii=False)
        self.acc_list.render(sig, rows, self._build_acc_item,
                             empty='还没有库街区账号，点「添加账号」手机号登录')

    @staticmethod
    def _acc_name(accs: list[dict[str, str]], token: str) -> str:
        for idx, acc in enumerate(accs):
            if acc['token'] == token:
                return acc['name'] or f'账号{idx + 1}'
        return '—'

    def _build_acc_item(self, r: dict) -> QWidget:
        frame = _row_frame()
        lay = frame.layout()
        icon = QLabel('●' if r['active'] else '○')
        icon.setStyleSheet('color:#3d6ff2;' if r['active'] else 'color:#5a6270;')
        lay.addWidget(icon)

        body = QVBoxLayout()
        body.setSpacing(2)
        name = QLabel(r['name'] or '未命名账号')
        name.setObjectName('itemTitle')
        body.addWidget(name)
        if r['code']:
            code = QLabel(f'特征码 {r["code"]}')
            code.setObjectName('mono')
            body.addWidget(code)
        lay.addLayout(body, 1)

        if r['active']:
            lay.addWidget(pill('当前', 'ok'))
        else:
            btn_switch = ghost('切换')
            btn_switch.clicked.connect(lambda _=False, t=r['token']: self._switch(t))
            lay.addWidget(btn_switch)
        if r['code']:
            btn_copy = ghost('复制特征码')
            btn_copy.clicked.connect(lambda _=False, c=r['code']: self._copy(c))
            lay.addWidget(btn_copy)
        btn_del = ghost('删除')
        btn_del.setObjectName('danger')
        btn_del.clicked.connect(lambda _=False, t=r['token']: self._delete(t))
        lay.addWidget(btn_del)
        return frame

    def _copy(self, text: str) -> None:
        QApplication.clipboard().setText(text)
        toast(self, '特征码已复制')

    def _switch(self, token: str) -> None:
        switch_account(token)
        self._err = ''
        self.data = None
        self._refresh_accounts()
        self._refresh_sign_rows()
        self._load_data()
        toast(self, '已切换当前账号')

    def _delete(self, token: str) -> None:
        remove_account(token)
        self.data = None
        self._refresh_accounts()
        self._refresh_sign_rows()
        self._load_data()
        toast(self, '账号已删除')

    def _add_account(self) -> None:
        dlg = WuwaLoginDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        token = getattr(dlg, 'tokens', '')
        if not token:
            return
        save_account(token, '')
        switch_account(token)
        self.data = None
        self._refresh_accounts()
        self._refresh_sign_rows()
        self._load_data()
        toast(self, '库街区登录成功')
        # 后台补角色名当账号昵称
        threading.Thread(target=self._fetch_name_worker, args=(token,),
                         daemon=True).start()

    def _fetch_name_worker(self, token: str) -> None:
        try:
            data = refresh_widget(token)
            name = str(data.get('role') or '')
        except Exception:  # noqa: BLE001 - 取名失败无所谓
            name = ''
        self.login_token.emit(token, name)

    def _on_login_token(self, token: str, name: str) -> None:
        if name:
            save_account(token, name)
        self._refresh_accounts()

    # ------------------------------------------------------------------ #
    # 签到
    # ------------------------------------------------------------------ #
    def _refresh_sign_rows(self) -> None:
        accs = get_accounts()
        rows = []
        for idx, acc in enumerate(accs):
            signed = signin_state(acc['token'])
            rewards: list[str] = []
            if signed:
                rewards = list((read_signin_cache(acc['token']) or {}).get('rewards') or [])
            rows.append({'token': acc['token'], 'name': acc['name'] or f'账号{idx + 1}',
                         'signed': signed, 'rewards': rewards})
        signed_count = sum(1 for r in rows if r['signed'])
        self.sign_hint.setText(f'{signed_count}/{len(rows)} 已签到' if rows else '暂无账号')
        sig = json.dumps(rows, ensure_ascii=False)
        self.sign_list.render(sig, rows, self._build_sign_item,
                              empty='添加账号后可一键签到')

    def _build_sign_item(self, r: dict) -> QWidget:
        frame = _row_frame()
        lay = frame.layout()
        icon = QLabel('✔' if r['signed'] else '○')
        icon.setStyleSheet('color:#6ee7a8;' if r['signed'] else 'color:#5a6270;')
        lay.addWidget(icon)

        body = QVBoxLayout()
        body.setSpacing(2)
        name = QLabel(r['name'])
        name.setObjectName('itemTitle')
        body.addWidget(name)
        text = '已签到' + (' · ' + '、'.join(r['rewards'][:3]) if r['rewards'] else '') \
            if r['signed'] else '未签到'
        sub = QLabel(text)
        sub.setObjectName('hint')
        body.addWidget(sub)
        lay.addLayout(body, 1)

        btn = ghost('签到')
        btn.setEnabled(not r['signed'])
        btn.clicked.connect(lambda _=False, t=r['token']: self._sign_one(t))
        lay.addWidget(btn)
        return frame

    def _sign_all(self) -> None:
        tokens = [a['token'] for a in get_accounts()]
        if not tokens:
            toast(self, '还没有账号', ok=False)
            return
        for token in tokens:
            if not signin_state(token):
                self._sign_one(token, quiet=True)
        toast(self, '已开始签到…')

    def _sign_one(self, token: str, quiet: bool = False) -> None:
        if not quiet:
            toast(self, '签到中…')

        def worker() -> None:
            try:
                result = sign_in_auto(token)
            except WuwaError as exc:
                self.sign_done.emit(token, None, str(exc))
                return
            except Exception as exc:  # noqa: BLE001
                self.sign_done.emit(token, None, f'未知错误：{exc}')
                return
            self.sign_done.emit(token, result, '')

        threading.Thread(target=worker, daemon=True).start()

    def _on_sign_done(self, token: str, result: object, err: str) -> None:
        if err:
            toast(self, f'签到失败：{err}', ok=False)
        else:
            data = result if isinstance(result, dict) else {}
            msg = str(data.get('msg') or '签到成功')
            rewards = list(data.get('rewards') or [])
            toast(self, msg + ('：' + '、'.join(rewards[:3]) if rewards else ''))
        self._refresh_sign_rows()

    # ------------------------------------------------------------------ #
    # 今日数据
    # ------------------------------------------------------------------ #
    def _current_token(self) -> str:
        return str(SETTINGS.get('wuwa_token') or '')

    def _load_data(self) -> None:
        token = self._current_token()
        if not token:
            self._on_data(None, '')
            return

        def worker() -> None:
            try:
                data = get_widget_cached(token)
            except WuwaError as exc:
                self.data_done.emit(None, str(exc))
                return
            except Exception as exc:  # noqa: BLE001
                self.data_done.emit(None, f'未知错误：{exc}')
                return
            self.data_done.emit(data, '')

        threading.Thread(target=worker, daemon=True).start()

    def _refresh_data(self) -> None:
        token = self._current_token()
        if not token:
            toast(self, '请先添加库街区账号', ok=False)
            return
        toast(self, '正在刷新今日数据…')

        def worker() -> None:
            try:
                data = refresh_widget(token)
            except WuwaError as exc:
                self.data_done.emit(None, str(exc))
                return
            except Exception as exc:  # noqa: BLE001
                self.data_done.emit(None, f'未知错误：{exc}')
                return
            self.data_done.emit(data, '')

        threading.Thread(target=worker, daemon=True).start()

    def _on_data(self, data: object, err: str) -> None:
        self.data = data if isinstance(data, dict) else None
        self._err = err
        self._render_data()

    def _render_data(self) -> None:
        while self.data_lay.count():
            holder = self.data_lay.takeAt(0)
            w = holder.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

        if self._err:
            lab = QLabel(self._err)
            lab.setObjectName('hint')
            lab.setWordWrap(True)
            self.data_lay.addWidget(lab)
            return
        if not self.data:
            lab = QLabel('还没有账号数据：先添加库街区账号，或点「刷新今日数据」')
            lab.setObjectName('hint')
            self.data_lay.addWidget(lab)
            return

        data = self.data
        role = str(data.get('role') or '-')
        server = str(data.get('server') or '')
        head_row = QHBoxLayout()
        role_lab = QLabel(role)
        role_lab.setObjectName('cardTitle')
        head_row.addWidget(role_lab)
        if server:
            srv = QLabel(server)
            srv.setObjectName('hint')
            head_row.addWidget(srv)
        head_row.addStretch(1)
        head_row.addWidget(pill('今日已签到' if data.get('sign_in') else '今日未签到',
                                'ok' if data.get('sign_in') else 'warn'))
        if data.get('cached_at'):
            stamp = time.strftime('%m-%d %H:%M',
                                  time.localtime(int(data['cached_at'])))
            hint = QLabel(f'数据时间 {stamp}')
            hint.setObjectName('hint')
            head_row.addWidget(hint)
        holder = QWidget()
        holder.setStyleSheet('background: transparent;')
        holder.setLayout(head_row)
        self.data_lay.addWidget(holder)

        bars = data.get('bars') or []
        if not bars:
            lab = QLabel('接口没有返回数据条（可能尚未在库街区绑定角色）')
            lab.setObjectName('hint')
            self.data_lay.addWidget(lab)
            return
        for bar in bars:
            self.data_lay.addWidget(self._build_bar(bar))
        self.data_lay.addStretch(1)

    @staticmethod
    def _build_bar(bar: dict) -> QWidget:
        box = QWidget()
        box.setStyleSheet('background: transparent;')
        lay = QHBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        name = QLabel(str(bar.get('name') or '-'))
        name.setFixedWidth(150)
        name.setObjectName('itemTitle')
        lay.addWidget(name)

        cur, total = int(bar.get('cur') or 0), int(bar.get('total') or 0)
        prog = QProgressBar()
        prog.setRange(0, max(1, total))
        prog.setValue(min(cur, total) if total else 0)
        prog.setTextVisible(False)
        prog.setFixedHeight(8)
        lay.addWidget(prog, 1)

        val = QLabel(f'{cur}/{total}' if total else str(cur))
        val.setObjectName('mono')
        val.setFixedWidth(90)
        val.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(val)
        return box


def _row_frame() -> QFrame:
    """账号/签到列表里的单行容器（与订单列表同款卡片外观）"""
    frame = QFrame()
    frame.setObjectName('listItem')
    lay = QHBoxLayout(frame)
    lay.setContentsMargins(10, 8, 10, 8)
    lay.setSpacing(8)
    return frame
