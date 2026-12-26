"""集鸡蛋铺接单助手 · 登录页：/login 路由、登录表单与登录后数据拉取。"""

from __future__ import annotations

import asyncio
import base64
import threading

from nicegui import ui

import auth
import Jidanpu_new

from jdp_appearance import appearance_head
from jdp_common import NATIVE, SETTINGS, save_settings
from jdp_notify import _fast_notify
from jdp_pollers import MY_ORDER_POLLER
from jdp_tray import window_control


def _decode_saved_pwd(raw: str) -> str:
    """解码保存的密码（base64 混淆，仅避免明文直读，不是安全加密）"""
    if not raw:
        return ''
    try:
        return base64.b64decode(raw.encode('utf-8')).decode('utf-8')
    except (ValueError, UnicodeDecodeError):
        return ''


def _persist_credentials(user: str, pwd: str, enabled: bool) -> None:
    """记住账号密码：勾选时写入设置，取消勾选时清空"""
    if enabled:
        SETTINGS['login_username'] = user
        SETTINGS['login_password'] = base64.b64encode(pwd.encode('utf-8')).decode('ascii')
    else:
        SETTINGS['login_username'] = ''
        SETTINGS['login_password'] = ''
    save_settings()


@ui.page('/login')
def page_login() -> None:
    """登录页面"""
    build_login()

def render_login() -> None:
    """渲染登录界面"""
    # 检查是否已登录
    if auth.is_logged_in():
        ui.navigate.to('/')  # 如果已登录，重定向到首页
        return

    ui.add_head_html(appearance_head())
    # Quasar 深浅模式跟随主题设置
    ui.dark_mode(str(SETTINGS.get('theme') or 'dark') != 'light')

    frameless = NATIVE and str(SETTINGS.get('window_style', 'frameless')) != 'native'

    with ui.element('div').classes('app-shell'):
        # ---------- 登录页自绘标题栏 ----------
        header_classes = 'login-titlebar' + (' pywebview-drag-region' if frameless else '')
        with ui.element('div').classes(header_classes):
            ui.label('').classes('login-titlebar-spacer')  # 左侧占位保持右对齐

            with ui.element('div').classes('win-controls no-drag'):
                ui.button(icon='remove', on_click=lambda: window_control('minimize')) \
                    .classes('win-btn').props('flat dense')
                ui.button(icon='close', on_click=lambda: window_control('close')) \
                    .classes('win-btn close').props('flat dense')

        # ---------- 登录卡片 ----------
        with ui.element('div').classes('login-container'):
            with ui.element('div').classes('login-card'):
                # 登录表单
                # 只留浮动标签（自带 CSS 动画），不再叠加 placeholder 文字
                saved_user = str(SETTINGS.get('login_username') or '')
                saved_pwd = _decode_saved_pwd(str(SETTINGS.get('login_password') or ''))
                username = ui.input('用户名', value=saved_user).classes('login-input')
                password = ui.input('密码', value=saved_pwd, password=True,
                                    password_toggle_button=True).classes('login-input')

                remember = ui.checkbox('记住账号密码', value=bool(saved_user)).classes('remember-check')

                login_status = ui.label('').classes('login-status')
                login_button = ui.button('登录', icon='login').classes('login-button')

                ui.separator().classes('login-separator')

                with ui.element('div').classes('login-footer'):
                    ui.label('注意: 如果已登录，请重新启动应用。').classes('login-hint')
        
        # 登录按钮点击事件
        async def on_login() -> None:
            login_status.text = '正在登录...'
            login_button.disable()

            try:
                # auth.login 内部是同步的 requests，放到线程里避免阻塞 UI
                success, message, cookies = await asyncio.to_thread(
                    auth.login,
                    username.value or '',
                    password.value or '',
                    save_cookie=bool(remember.value),
                )

                if success:
                    login_status.text = '登录成功！正在跳转...'
                    _persist_credentials(username.value or '',
                                         password.value or '',
                                         bool(remember.value))

                    # 登录成功立即在后台拉全量数据（订单/收入/大厅），
                    # 跳转首页后无需手动刷新，数据落盘后由首页定时器自动显示
                    def _post_login_fetch() -> None:
                        try:
                            Jidanpu_new.fetch_all_data()
                        except Exception:
                            pass
                        try:
                            MY_ORDER_POLLER.force_poll()
                        except Exception:
                            pass

                    threading.Thread(target=_post_login_fetch, daemon=True).start()
                    _fast_notify(message or '登录成功', type='positive')
                    await asyncio.sleep(0.6)
                    ui.navigate.to('/')
                else:
                    login_status.text = f'登录失败：{message}'
                    login_button.enable()
                    _fast_notify(message or '登录失败', type='negative')
            except Exception as exc:  # noqa: BLE001
                login_status.text = f'登录异常：{exc}'
                login_button.enable()
                _fast_notify(f'登录异常：{exc}', type='negative')

        login_button.on('click', on_login)

        # 回车键触发登录：NiceGUI ui.input 不直接暴露 keydown 事件，
        # 用 JavaScript 在客户端监听 Enter 键后发回一个 update 事件。
        # 简单做法：用 ui.input 的 on('update:model-value') 不够，
        # 这里改用 ui.add_head_html 注入一个全局 keydown 监听。
        ui.add_head_html("""
        <script>
          document.addEventListener('keydown', (e) => {
            if (e.key === 'Enter') {
              const card = document.querySelector('.login-card');
              if (card && card.contains(e.target)) {
                const btn = card.querySelector('.login-button');
                if (btn && !btn.disabled) { btn.click(); }
              }
            }
          });
        </script>
        """, shared=False)

def build_login() -> None:
    """构建登录页面"""
    render_login()
