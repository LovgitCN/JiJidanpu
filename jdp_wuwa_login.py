"""库街区登录弹窗（手机号 + 短信验证码 + 极验滑块），首页卡片与鸣潮页共用。

登录成功后调 on_success(token, name)（name 尽力获取角色名，可能为空）。
注意库街区为单端登录：本应用登录后，手机上的库街区 APP 需重新登录。
"""

from __future__ import annotations

import json
import threading
from typing import Any, Callable

from nicegui import ui

from jdp_notify import _fast_notify
from jdp_wuwa_api import WuwaError, fetch_widget, send_sms, sms_login

# 极验 v4 滑块（库街区场景 captchaId，来自开源 McKuro/Haiyu 项目）：
# 在弹窗容器里初始化 popup 滑块，通过后把 validate JSON 回传 Python 重发验证码
WUWA_GT4_JS = '''
(function() {
  var CAPTCHA_ID = '3f7e2d848ce0cb7e7d019d621e556ce2';
  if (window.__wuwaCap) { try { window.__wuwaCap.destroy(); } catch (e) {} window.__wuwaCap = null; }
  function init() {
    window.initGeetest4({
      captchaId: CAPTCHA_ID, product: 'popup', https: true, language: 'zho',
      onError: function(err) { emitEvent('wuwa_geetest_fail', JSON.stringify(err)); }
    }, function(captcha) {
      window.__wuwaCap = captcha;
      captcha.appendTo('#wuwa-captcha');
      captcha.onReady(function() {
        var shown = false;
        ['showCaptcha', 'showBox', 'boxShow', 'show'].forEach(function(m) {
          if (!shown && typeof captcha[m] === 'function') {
            try { captcha[m](); shown = true; } catch (e) {}
          }
        });
      }).onSuccess(function() {
        var r = captcha.getValidate();
        if (r) { r.captcha_id = CAPTCHA_ID; emitEvent('wuwa_geetest_done', JSON.stringify(r)); }
        try { captcha.destroy(); } catch (e) {}
        window.__wuwaCap = null;
      }).onError(function() { emitEvent('wuwa_geetest_fail', '验证出错，请重试'); });
    });
  }
  if (window.initGeetest4) { init(); return; }
  var s = document.createElement('script');
  s.src = 'https://static.geetest.com/v4/gt4.js';
  s.onload = init;
  s.onerror = function() { emitEvent('wuwa_geetest_fail', '极验脚本加载失败，请检查网络'); };
  document.head.appendChild(s);
})();
'''


def _fetch_role_name(token: str) -> str:
    """登录后尽力查角色名当账号昵称（失败返回空，不影响登录）。"""
    try:
        return str(fetch_widget(token).get('role') or '')
    except Exception:  # noqa: BLE001 - 只是取名，失败无所谓
        return ''


def open_login_dialog(on_success: Callable[[str, str], None] | None = None) -> None:
    """创建并打开库街区登录弹窗。on_success(token, name) 在登录成功时回调。"""
    state: dict[str, Any] = {
        'open': False,      # 弹窗是否打开（事件处理器据此防重复触发）
        'left': 0,          # 重发倒计时
        'mobile': '',
        'done': False,      # 已成功登录（防止重复回调）
    }

    with ui.dialog() as dlg, ui.card().style('min-width:400px'):
        ui.label('库街区登录').classes('card-title').style('margin-bottom:2px')
        ui.label('使用库洛账号（库街区 APP 同一账号）手机号登录，'
                 '登录后手机上的库街区 APP 需重新登录（单端登录）') \
            .classes('card-hint').style('margin-bottom:8px')
        phone_input = ui.input(label='手机号') \
            .classes('w-full').props('outlined dense maxlength=11')
        login_status = ui.label('').style('font-size:12px;min-height:16px')

        def _status(text: str, color: str = '') -> None:
            login_status.style(f'color:{color}' if color else 'opacity:.75').set_text(text)

        def _run_bg(label: str, fn, done) -> None:  # noqa: ANN001 - 通用后台执行
            """fn() 在后台线程跑，完成/失败都回 UI 线程调 done(result)。"""
            holder: dict[str, Any] = {}

            def _work() -> None:
                try:
                    holder['ok'] = fn()
                except WuwaError as exc:
                    holder['err'] = str(exc)
                except Exception as exc:  # noqa: BLE001
                    holder['err'] = f'未知错误：{exc}'

            threading.Thread(target=_work, daemon=True).start()

            def _check() -> None:
                if not holder:
                    ui.timer(0.5, _check, once=True)
                    return
                done(holder.get('ok'), str(holder.get('err') or ''))

            ui.timer(0.5, _check, once=True)
            _status(f'{label}…')

        def _after_sms(result: Any, err: str) -> None:
            if err:
                state['left'] = 0
                _status(f'验证码发送失败：{err}', 'var(--pill-danger)')
                return
            if result == 'need_geetest':
                _status('请完成滑块人机验证')
                ui.run_javascript(WUWA_GT4_JS)
                return
            state['left'] = 60
            _status('验证码已发送，请查收短信', 'var(--pill-ok)')

        def _get_code() -> None:
            if state['left'] > 0:
                return
            mobile = str(phone_input.value or '').strip()
            if not mobile.isdigit() or len(mobile) != 11:
                _status('请输入 11 位手机号', 'var(--pill-warn)')
                return
            state['mobile'] = mobile
            _run_bg('发送验证码', lambda: send_sms(mobile), _after_sms)

        code_input = ui.input(label='短信验证码') \
            .classes('w-full').props('outlined dense maxlength=6')

        def _do_login() -> None:
            code = str(code_input.value or '').strip()
            if not code.isdigit():
                _status('请输入短信验证码', 'var(--pill-warn)')
                return
            mobile = state.get('mobile') or str(phone_input.value or '').strip()

            def _done(token: Any, err: str) -> None:
                if err:
                    _status(f'登录失败：{err}', 'var(--pill-danger)')
                    return
                token = str(token)
                state['done'] = True
                dlg.close()
                _fast_notify('库街区登录成功', type='positive')
                if not on_success:
                    return
                on_success(token, '')  # 先立即回调（角色名未知）
                holder: dict[str, Any] = {}
                threading.Thread(
                    target=lambda: holder.update(name=_fetch_role_name(token)),
                    daemon=True).start()

                def _finish() -> None:
                    if not holder:
                        ui.timer(0.5, _finish, once=True)
                        return
                    name = str(holder.get('name') or '')
                    if name:  # 角色名到手后再回调一次补名字
                        on_success(token, name)

            _run_bg('登录中', lambda: sms_login(mobile, code), _done)

        def _on_geetest_done(event) -> None:
            """极验滑块通过 → JS 回传 validate JSON → 带极验数据重发验证码。"""
            if not state['open'] or not state['mobile'] or state['done']:
                return
            try:
                payload = event.args
                if isinstance(payload, (list, tuple)):
                    payload = payload[0]
                geetest_json = payload if isinstance(payload, str) else json.dumps(payload)
                json.loads(geetest_json)  # 先校验合法性
            except Exception:  # noqa: BLE001
                return
            _status('验证通过，正在发送验证码…', 'var(--pill-ok)')
            _run_bg('发送验证码',
                    lambda: send_sms(state['mobile'], geetest_json), _after_sms)

        ui.on('wuwa_geetest_done', _on_geetest_done)
        ui.on('wuwa_geetest_fail', lambda event: _status(
            '人机验证失败：' + str(event.args), 'var(--pill-danger)')
            if state['open'] else None)

        # 极验滑块容器（gt4 popup 会盖在弹窗上层）
        ui.element('div').props('id=wuwa-captcha').style('min-height:2px')

        with ui.row().classes('w-full items-center justify-between') \
                .style('margin-top:4px'):
            code_btn = ui.button('获取验证码', on_click=_get_code) \
                .props('flat no-caps')
            ui.button('登录', icon='login', on_click=_do_login) \
                .props('unelevated no-caps')

        def _tick() -> None:
            """重发倒计时：每秒减 1，归零后恢复按钮。"""
            left = state['left']
            if left <= 0:
                code_btn.enable().set_text('获取验证码')
                return
            state['left'] = left - 1
            code_btn.disable().set_text(f'重发({left}s)')

        ui.timer(1, _tick)

        dlg.on('show', lambda: state.update(open=True))
        dlg.on('hide', lambda: state.update(open=False))
    dlg.open()
