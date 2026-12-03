"""集集蛋铺 · 爬虫控制台（深色界面 + 自定义背景 + 现代化窗口边框）

运行：
    .\\.venv\\Scripts\\python.exe Jidanpu_UI.py

浏览器预览（不开原生窗口）：
    $env:JIDANPU_WEB='1'; .\\.venv\\Scripts\\python.exe Jidanpu_UI.py

说明：
    * 界面只读取 Jidanpu.py 生成的 *.json，导入本文件不会发起任何网络请求；
    * 「立即获取」按钮（订单管理页空数据时显示）会在后台运行 Jidanpu.py
      完成一次全量数据获取；数据文件由各轮询器自动刷新，通常无需手动操作；
    * 窗口边框写在 win_frame.py，样式可在「设置 → 窗口外观」切换，重启生效；
    * 原生模式不支持热重载，改完代码请重新启动。
    * 2.0 起代码按模块拆分（jdp_common / jdp_site / jdp_notify / jdp_pollers /
      jdp_order_images / jdp_appearance / jdp_styles / jdp_widgets / jdp_data /
      jdp_crawler / jdp_pages_* / jdp_tray / jdp_login），本文件仅保留入口装配：
      pywebview 补丁、全局样式注入、页面骨架 build、FastAPI 路由与启动逻辑。"""

from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path
from typing import Any

import requests
from nicegui import app, ui

import auth
import win_frame

import Jidanpu_new  # 仅用其 LOGIN_EXPIRED 标志（登录过期后台检测）

import jdp_login  # noqa: F401  仅 import：触发 @ui.page('/login') 路由注册
import jdp_wwswitch  # 鸣潮服务器切换（vendored ww-manager 封装）

from jdp_appearance import appearance_head, appearance_js, background_path, drag_support_js
from jdp_common import (
    APP_NAME,
    APP_VERSION,
    CRAWLER_SCRIPT,
    FAVICON,
    ICON_FILE,
    IMG_DIR,
    IMG_SCRIPT,
    NAV_ITEMS,
    NATIVE,
    SETTINGS,
    WINDOW_STATE,
    save_settings,
)
from jdp_crawler import CRAWLER
from jdp_data import overview
from jdp_game import GAME_EXE_NAME, BOOTSTRAP_EXE_NAME, find_game_exe, is_game_running, launch_game, save_game_exe
from jdp_notify import _VIS_JS, _fast_notify, _on_win_visible, trim_working_set
from jdp_wechat import WX_WATCHER
from jdp_order_images import _on_global_drop_images, _on_global_row_click, _save_dropped_images
from jdp_pages_home import render_home
from jdp_pages_me import render_me
from jdp_pages_orders import render_orders
from jdp_pages_private import render_private
from jdp_pages_settings import build_background_settings, build_order_alerts, build_visual_tweaks
from jdp_pages_wuwa import render_wuwa
from jdp_pollers import HALL_POLLER, MY_ORDER_POLLER
from jdp_site import _abs_img_url, fetch_remote_pic_entries
from jdp_styles import CSS
from jdp_tray import ensure_tray, window_control
# --------------------------------------------------------------------------- #
# pywebview 补丁
# 修复 webview.dom.element.Element.__generate_events 在 evaluate_js
# 返回 None 时直接 `for event in None:` 抛 "'NoneType' object is not iterable"
# 的 bug（pywebview 6.2.x + EdgeChromium）
# --------------------------------------------------------------------------- #
if NATIVE:
    try:
        import webview.dom.element as _el_mod  # noqa: WPS433
        _Element = _el_mod.Element

        def _patched_generate_events(self: Any) -> None:
            from webview.dom.event import DOMEvent  # noqa: WPS433

            try:
                events = self._window.evaluate_js(
                    f"""
                    {self._query_command};
                    Object
                        .getOwnPropertyNames(element)
                        .concat(
                            Object.getOwnPropertyNames(
                                Object.getPrototypeOf(
                                    Object.getPrototypeOf(element)
                                )
                            )
                        )
                        .filter(function(i){{
                            return !i.indexOf('on') && (element[i] == null || typeof element[i]=='function');
                        }})
                        .map(function(f) {{ return f.substr(2) }});
                """
                )
                if not events:
                    events = []
                for event in events:
                    setattr(self.events, event, DOMEvent(event, self))
            except Exception:  # noqa: BLE001
                # 评估失败（evaluate_js 返回 None / JS 抛错）都吞掉，
                # __generate_events 失败不影响核心 DOMEvent 绑定
                pass

        _Element._Element__generate_events = _patched_generate_events
    except Exception:  # noqa: BLE001
        pass  # webview 未安装就跳过

    # ----------------------------------------------------------------------- #
    # 禁用 WebView2 缩放（Ctrl+滚轮 / 触控板捏合）
    # pywebview 在 on_webview_ready 里硬编码 IsZoomControlEnabled = True，
    # JS 的 ctrl+wheel 拦截拦不住原生缩放；缩放后 CSS 视口变窄触发响应式
    # 断点，最小化恢复时布局塌成单列。这里包装初始化回调，初始化完成后
    # 立刻关闭缩放开关（运行时补丁，打包后同样生效）。
    # ----------------------------------------------------------------------- #
    try:
        from webview.platforms import edgechromium as _ec  # noqa: WPS433
        _orig_on_ready = _ec.EdgeChrome.on_webview_ready

        def _on_ready_disable_zoom(self: Any, sender: Any, args: Any) -> None:
            _orig_on_ready(self, sender, args)
            try:
                sender.CoreWebView2.Settings.IsZoomControlEnabled = False
            except Exception:  # noqa: BLE001
                pass

        _ec.EdgeChrome.on_webview_ready = _on_ready_disable_zoom
    except Exception:  # noqa: BLE001
        pass  # webview 未安装就跳过

DRAG_JS = '<script>' + drag_support_js() + '</script>'

ui.add_head_html(f'<style>{CSS}</style>', shared=True)
ui.add_head_html(DRAG_JS, shared=True)

# --------------------------------------------------------------------------- #
# 应用内更新检查（打包版）：后台线程查 GitHub → ui.timer 链轮询取结果 →
# 小更新静默下载覆盖（气泡提示下次启动生效）；大版本弹窗引导下载安装包。
# 回调在后台线程，不能碰 NiceGUI 元素，一律经共享 dict + ui.timer 轮询取回。
# --------------------------------------------------------------------------- #
# 静默更新就绪标志：下载覆盖完成后置 True，build 时据此渲染右下角
# 「重启升级」悬浮按钮（进程生命周期内持续显示，直到真正重启生效）
UPDATE_READY: dict[str, bool] = {'ready': False}


def _restart_now() -> None:
    """悬浮按钮回调：立即重启应用使新版本生效（restart_app 内含清场链）"""
    ui.notify('正在重启应用…', type='info', timeout=3000)
    import jdp_updater  # noqa: PLC0415
    jdp_updater.restart_app()


def _render_update_ready() -> None:
    """右下角悬浮「重启升级」按钮：不打断当前操作，用户点一下即重启生效"""
    if globals().get('_UPDATE_READY_RENDERED'):
        return  # 本次页面构建里已渲染（静默完成和 build 可能都调）
    globals()['_UPDATE_READY_RENDERED'] = True
    with ui.element('div').style(
            'position:fixed; right:24px; bottom:26px; z-index:9000;'):
        ui.button('新版本已就绪·点击重启', icon='restart_alt', on_click=_restart_now) \
            .classes('btn-primary')


def _check_app_update(page: Any) -> None:
    import jdp_updater as _upd  # noqa: PLC0415

    result: dict[str, Any] = {'update': None, 'err': ''}

    def _work() -> None:
        try:
            update = _upd.has_update()
        except Exception as exc:  # noqa: BLE001
            result['err'] = str(exc)
            return
        result['update'] = update

    threading.Thread(target=_work, daemon=True).start()

    def _do_update(dlg: Any) -> None:
        dlg.close()
        # 进度弹窗：下载线程只写共享 dict，UI 用 ui.timer 轮询刷新
        # （codeload 是 chunked 响应没有总大小，只能显示已下载量）
        state: dict[str, Any] = {'mb': 0.0, 'phase': 'download', 'err': ''}

        with ui.dialog() as pdlg, ui.card().style('min-width:420px'):
            ui.label('正在更新').classes('card-title')
            state_lab = ui.label('准备下载…').classes('card-hint')
            bar = ui.linear_progress(value=0, show_value=False).props('indeterminate')

        def _tick() -> None:
            if state['err']:
                bar.style('display:none')
                state_lab.classes(replace='text-red').style('margin-top:4px')
                state_lab.set_text(f'更新失败：{state["err"]}')
                return
            if state['phase'] == 'download':
                state_lab.set_text(f'已下载 {state["mb"]:.1f} MB…')
            else:
                state_lab.set_text('正在覆盖业务代码…')
            ui.timer(0.4, _tick, once=True)

        pdlg.open()
        ui.timer(0.4, _tick, once=True)

        def _apply() -> None:
            import ctypes  # noqa: PLC0415
            try:
                _upd.apply_update(
                    lambda m: state.update(phase='apply'),
                    progress=lambda n: state.update(mb=n / 1048576))
            except Exception as exc:  # noqa: BLE001
                state['err'] = str(exc)
                ctypes.windll.user32.MessageBoxW(
                    0, f'更新失败：{exc}', '应用更新', 0x10)
                return
            _upd.restart_app()
            ctypes.windll.user32.MessageBoxW(
                0, '更新完成，点击确定重启应用。', '应用更新', 0x40)
            os._exit(0)

        threading.Thread(target=_apply, daemon=True).start()

    def _poll() -> None:
        if result['update'] is None and not result['err']:
            ui.timer(0.5, _poll, once=True)
            return
        update = result['update']
        if not update:
            return  # 无更新或检查失败：静默
        if update['type'] == 'major':
            # 大版本：exe 本体可能变化，引导用户下载完整安装包（变更说明见 Release 页）
            import webbrowser  # noqa: PLC0415
            with ui.dialog() as dlg, ui.card().style('min-width:420px'):
                ui.label(f'发现新版本 {update["tag"]}').classes('card-title')
                ui.label('该版本包含程序主体更新，请在 GitHub 下载最新安装包重新安装；'
                         '版本变动说明见 Release 页。') \
                    .style('white-space:pre-wrap; margin-top:4px')
                with ui.row().classes('w-full justify-end').style('margin-top:12px'):
                    ui.button('下次再说', on_click=dlg.close).classes('btn-ghost')
                    ui.button('打开下载页', on_click=lambda: (
                        webbrowser.open(update['url']), dlg.close())).classes('btn-primary')
            dlg.open()
            return
        # 小更新：静默增量——后台直接下载覆盖业务代码（运行中的进程代码
        # 已在内存不受影响），完成后气泡提示下次启动生效，不弹窗不打断
        result['phase'] = {'mb': 0.0, 'err': ''}

        def _apply() -> None:
            try:
                _upd.apply_update(
                    lambda m: None,
                    progress=lambda n: result['phase'].update(mb=n / 1048576))
            except Exception as exc:  # noqa: BLE001
                result['phase']['err'] = str(exc)
                return
            result['phase']['done'] = True

        threading.Thread(target=_apply, daemon=True).start()

        def _watch() -> None:
            ph = result['phase']
            if not ph.get('done') and not ph['err']:
                ui.timer(1.0, _watch, once=True)
                return
            if ph.get('done'):
                UPDATE_READY['ready'] = True
                _render_update_ready()
                ui.notify(f'新版本已就绪（已下载 {ph["mb"]:.1f} MB），点击右下角按钮立即重启生效',
                          type='positive', timeout=8000)
            else:
                ui.notify(f'自动更新失败：{ph["err"]}（下次启动再试）',
                          type='warning', timeout=8000)

        ui.timer(1.0, _watch, once=True)

    ui.timer(0.5, _poll, once=True)


# --------------------------------------------------------------------------- #
# 页面骨架
# --------------------------------------------------------------------------- #
RENDERERS = {
    'home': render_home,
    'orders': render_orders,
    'private': render_private,
    'wuwa': render_wuwa,
    'me': render_me,
}

def build(page_key: str) -> None:
    """渲染整个界面：自绘标题栏 + 当前页内容。"""
    if page_key not in RENDERERS:
        page_key = 'home'

    # 本次运行首次进界面时，后台静默刷新一次库街区缓存（有缓存则跳过）
    try:
        import jdp_wuwa_api as _wuwa  # noqa: PLC0415
        _wuwa.auto_refresh_once()
    except Exception:  # noqa: BLE001
        pass

    ui.add_head_html(appearance_head())
    # Quasar 深浅模式跟随主题设置（影响内置组件的下拉、开关等默认配色）
    ui.dark_mode(str(SETTINGS.get('theme') or 'dark') != 'light')
    # 全局行点击事件注册（每次 build 都调，ui.on 内部去重）
    ui.on('jdp_order_row_click', _on_global_row_click)
    # 未上传页拖拽图片事件注册
    ui.on('jdp_drop_images', _on_global_drop_images)
    # 页面可见性上报（最小化/托盘期间系统通知 + 恢复时强制重绘）
    # 每个 client 页面构建时注入一次（随初始 HTML 执行），重复构建不会叠加
    ui.add_body_html(f'<script>{_VIS_JS}</script>')
    ui.on('jdp_win_visible', _on_win_visible)

    # 登录过期监测：后台轮询发现业务接口返回「请先登录」时弹提示并跳回登录页。
    # 必须同时满足「接口确实返回请先登录」+「auth 复核仍未登录」才跳转，
    # 防止网络抖动 / WAF 468 造成误弹。
    def _watch_login_expired() -> None:
        if not Jidanpu_new.LOGIN_EXPIRED:
            return
        if auth.is_logged_in():
            Jidanpu_new.LOGIN_EXPIRED = False  # 已重新登录或误报 → 复位
            return
        Jidanpu_new.LOGIN_EXPIRED = False
        ui.notify('登录已过期，数据已停止更新，请重新登录', type='negative', timeout=6000)
        ui.navigate.to('/login')

    ui.timer(30, _watch_login_expired)

    # 应用内更新（打包版专用）：启动后立即后台检查 GitHub 新版本，有更新弹
    # 确认框。整个进程生命周期只检查一次（build 在切页时会重新执行）。
    if NATIVE and getattr(sys, 'frozen', False) and not globals().get('_UPDATE_CHECKED'):
        globals()['_UPDATE_CHECKED'] = True
        ui.timer(0.5, lambda: _check_app_update(build), once=True)

    # 静默更新已就绪：切页重建后仍要在右下角常驻重启按钮
    # （_UPDATE_READY_RENDERED 是防同页重复渲染的守卫，每次 build 重置）
    if NATIVE and getattr(sys, 'frozen', False) and UPDATE_READY['ready']:
        globals().pop('_UPDATE_READY_RENDERED', None)
        _render_update_ready()

    frameless = NATIVE and str(SETTINGS.get('window_style', 'frameless')) != 'native'
    data = overview()

    ctx: dict[str, Any] = {'page': page_key, 'log': None, 'status': None}
    nav_buttons: dict[str, Any] = {}
    holder: dict[str, Any] = {'content': None}

    def toggle_zen() -> None:
        """纯享模式：隐去界面内容专心看背景图，再点一次恢复（标题栏按钮）"""
        SETTINGS['zen_mode'] = not bool(SETTINGS.get('zen_mode'))
        save_settings()
        ui.run_javascript(
            "document.querySelector('.app-shell')?.classList.toggle('zen-mode', "
            f"{'true' if SETTINGS['zen_mode'] else 'false'});")
        ui.notify('纯享模式已开启，点标题栏右上角图片按钮恢复' if SETTINGS['zen_mode']
                  else '已退出纯享模式', type='info', timeout=2500)

    def _check_from_about(btn: Any, spin: Any, status: Any) -> None:
        """关于弹窗手动检测更新：状态常驻显示在弹窗内（不会一闪而过）。
        无更新 → 绿字；检查失败 → 红字带原因；小更新当场静默下载并实时显示
        进度；大版本打开 GitHub Release 下载页（exe 本体变了必须重装）。"""
        import jdp_updater as _upd  # noqa: PLC0415

        def _busy(on: bool) -> None:
            try:
                spin.set_visibility(on)
                if on:
                    btn.disable()
                else:
                    btn.enable()
            except Exception:  # noqa: BLE001
                pass  # 弹窗中途关闭等场景

        btn.disable()
        _busy(True)
        status.style('color:var(--text-2)')
        status.text = '正在检查更新，通常几秒内完成…'
        result: dict[str, Any] = {'update': None, 'err': ''}

        def _work() -> None:
            try:
                result['update'] = _upd.has_update()
            except Exception as exc:  # noqa: BLE001
                result['err'] = str(exc)

        threading.Thread(target=_work, daemon=True).start()
        state: dict[str, Any] = {}

        def _apply() -> None:
            try:
                _upd.apply_update(
                    lambda m: None,
                    progress=lambda n: state.update(mb=n / 1048576))
            except Exception as exc:  # noqa: BLE001
                state['err'] = str(exc)
                return
            state['done'] = True

        def _poll() -> None:
            if result['update'] is None and not result['err']:
                ui.timer(0.5, _poll, once=True)
                return
            _busy(False)
            upd = result['update']
            if not upd:
                if result['err']:
                    status.style('color:var(--pill-danger)')
                    status.text = f'检查失败：{result["err"]}（稍后再试）'
                else:
                    status.style('color:var(--pill-ok)')
                    status.text = '已是最新版本'
                return
            if upd['type'] == 'major':
                import webbrowser  # noqa: PLC0415
                webbrowser.open(upd['url'])
                status.style('color:var(--pill-warn)')
                status.text = (f'发现新版本 {upd["tag"]}：这是大版本更新，'
                               '已打开下载页，请下载安装包重新安装')
                return
            # 小版本：当场静默下载，进度实时写进状态栏
            status.text = f'发现新版本 {upd["tag"]}，正在下载…'
            threading.Thread(target=_apply, daemon=True).start()

            def _watch() -> None:
                if state.get('err'):
                    _busy(False)
                    status.style('color:var(--pill-danger)')
                    status.text = f'下载失败：{state["err"]}（稍后在关于里再试）'
                    return
                if not state.get('done'):
                    _busy(True)
                    status.text = (f'发现新版本 {upd["tag"]}，正在下载… '
                                   f'{state.get("mb", 0):.1f} MB')
                    ui.timer(1.0, _watch, once=True)
                    return
                _busy(False)
                UPDATE_READY['ready'] = True
                _render_update_ready()
                status.style('color:var(--pill-ok)')
                status.text = (f'新版本 {upd["tag"]} 已就绪'
                               f'（{state.get("mb", 0):.1f} MB），'
                               '点右下角按钮立即重启生效')

            ui.timer(1.0, _watch, once=True)

        ui.timer(0.5, _poll, once=True)

    def open_about() -> None:
        """关于弹窗：程序名 + 版本 + 检测更新（状态常驻显示在弹窗内）"""
        with ui.dialog() as about_dlg, ui.card().style('min-width:320px'):
            ui.label(APP_NAME).classes('card-title').style('margin-bottom:10px')
            from jdp_widgets import kv_row
            try:
                import jdp_updater as _upd  # noqa: PLC0415
                _ver = _upd.current_commit().get('version') or f'v{APP_VERSION}'
            except Exception:  # noqa: BLE001
                _ver = f'v{APP_VERSION}'
            kv_row('程序版本', _ver)
            with ui.row().classes('w-full items-center gap-2') \
                    .style('margin-top:8px;min-height:24px'):
                spin = ui.spinner('dots', size='sm')
                spin.set_visibility(False)
                status = ui.label('').style(
                    'font-size:12.5px;color:var(--text-2);'
                    'word-break:break-all;line-height:1.6')
            with ui.row().classes('w-full justify-end').style('margin-top:10px'):
                check_btn = ui.button(
                    '检测更新',
                    on_click=lambda: _check_from_about(check_btn, spin, status)
                ).classes('btn-primary')
                ui.button('关闭', on_click=about_dlg.close).classes('btn-ghost')
        about_dlg.open()

    def open_visual_tweaks() -> None:
        """视觉微调弹窗：任何页面都能从账号胶囊下拉打开，实时调外观"""
        with ui.dialog() as dlg, ui.card().style('min-width:360px'):
            ui.label('视觉微调').classes('card-title').style('margin-bottom:4px')
            ui.label('实时生效并自动保存').classes('card-hint').style('margin-bottom:6px')
            build_visual_tweaks()
            with ui.row().classes('w-full justify-end').style('margin-top:12px'):
                ui.button('关闭', on_click=dlg.close).classes('btn-ghost')
        dlg.open()

    def open_background() -> None:
        """背景图片弹窗：预览 / 上传 / 选择本地文件 / 移除"""
        with ui.dialog() as dlg, ui.card().style('min-width:420px'):
            ui.label('背景图片').classes('card-title').style('margin-bottom:4px')
            ui.label('jpg / png / webp / bmp，自动铺满窗口').classes('card-hint') \
                .style('margin-bottom:6px')
            build_background_settings()
            with ui.row().classes('w-full justify-end').style('margin-top:12px'):
                ui.button('关闭', on_click=dlg.close).classes('btn-ghost')
        dlg.open()

    def open_order_alerts() -> None:
        """订单提醒弹窗：迷你卡片切换「大厅提醒 / 微信群监听」过滤条件"""
        with ui.dialog() as dlg, ui.card().style('min-width:560px'):
            ui.label('订单提醒').classes('card-title').style('margin-bottom:4px')
            ui.label('启动开关在首页对应卡片右上角，这里配置过滤条件').classes('card-hint') \
                .style('margin-bottom:6px')
            build_order_alerts()
            with ui.row().classes('w-full justify-end').style('margin-top:12px'):
                ui.button('关闭', on_click=dlg.close).classes('btn-ghost')
        dlg.open()

    def _toggle_on_top() -> None:
        """窗口置顶开关（下拉菜单项，点击即切换）。

        走 win_frame.set_topmost（Win32 SetWindowPos，后台线程安全）；
        NiceGUI 的 window.set_always_on_top 会在后台线程改 WinForms 窗体属性，
        跨线程操作会把程序弄挂。
        """
        SETTINGS['always_on_top'] = not bool(SETTINGS.get('always_on_top'))
        save_settings()
        if NATIVE:
            try:
                hwnd = win_frame.main_hwnd()
                if hwnd:
                    win_frame.set_topmost(int(hwnd), SETTINGS['always_on_top'])
            except Exception:  # noqa: BLE001
                pass
        try:
            ontop_state.set_text('开' if SETTINGS['always_on_top'] else '关')
        except Exception:  # noqa: BLE001 - 菜单已销毁时静默
            pass
        _fast_notify('窗口置顶已' + ('开启' if SETTINGS['always_on_top'] else '关闭'), type='positive')

    def confirm_logout() -> None:
        """退出登录：确认弹窗（原设置页「账号」卡迁入下拉）"""
        from jdp_notify import _fast_notify
        with ui.dialog() as dlg, ui.card().style('min-width:300px'):
            ui.label('退出后将清除本地登录凭证，需要重新登录才能继续使用。')
            with ui.row().classes('w-full justify-end').style('margin-top:10px'):

                def _do_logout() -> None:
                    dlg.close()
                    auth.clear_cookies()
                    _fast_notify('已退出登录', type='positive')
                    ui.navigate.to('/login')

                ui.button('取消', on_click=dlg.close).classes('btn-ghost')
                ui.button('退出登录', icon='logout', on_click=_do_logout).props('color=negative')
        dlg.open()

    def switch(key: str) -> None:
        if key not in RENDERERS:
            return
        ctx['page'] = key
        ctx['log'] = None
        ctx['status'] = None
        for name, element in nav_buttons.items():
            element.classes(replace='nav-btn active' if name == key else 'nav-btn')
        content = holder['content']
        if content is None:
            return
        content.clear()
        with content:
            RENDERERS[key](ctx)

    ctx['switch'] = switch

    with ui.element('div').classes('app-shell' + (' zen-mode' if SETTINGS.get('zen_mode') else '')):
        header = ui.element('div').classes('app-titlebar' + (' pywebview-drag-region' if frameless else ''))

        with header:
            # ---------------------------------------------------------------
            # 左上角游戏盒（比导航项大一号）：
            #   左半 = 启动游戏（图标 + 文字），点击直接启动；
            #   右半 = 服务器切换纯图标，点击打开切换弹窗。
            # 图标/文字随状态流转：启动中(沙漏) → 游戏中(绿色对勾)
            # ---------------------------------------------------------------
            game_state: dict[str, Any] = {'launching': False, 'running': False,
                                          'result': None, 'dirty': False}

            async def _pick_game_exe() -> None:
                """原生文件选择器手动指定鸣潮引导程序（浏览器预览模式不可用）。"""
                window = app.native.main_window
                if window is None:
                    _fast_notify('浏览器预览模式不支持选择文件，请用打包版操作', type='info')
                    return
                try:
                    import webview
                    dialog_type = int(getattr(webview.FileDialog, 'OPEN', 10))
                except Exception:  # noqa: BLE001
                    dialog_type = 10
                try:
                    selected = await window.create_file_dialog(
                        dialog_type,
                        file_types=('游戏引导程序 (*.exe)', '所有文件 (*.*)'),
                    )
                except Exception as exc:  # noqa: BLE001
                    _fast_notify(f'打开文件选择器失败：{exc}', type='negative')
                    return
                if not selected:
                    return
                if save_game_exe(str(selected[0])):
                    game_state['dirty'] = True
                    _fast_notify('游戏路径已保存，可直接一键启动', type='positive')
                else:
                    _fast_notify(f'所选文件无效，请选择 {BOOTSTRAP_EXE_NAME}', type='warning')

            def _game_launch_worker() -> None:
                ok, msg = launch_game()
                if ok:
                    # 冷启动游戏进程出现可能要十几秒，轮询检测（最多 90 秒）
                    for _ in range(45):
                        time.sleep(2)
                        if is_game_running():
                            ok, msg = True, '鸣潮已启动'
                            break
                    else:
                        ok, msg = False, ('已发出启动指令，但 90 秒内未检测到游戏进程，'
                                          '游戏可能已在运行或启动失败')
                game_state['launching'] = False
                game_state['running'] = ok
                game_state['result'] = (ok, msg)
                game_state['dirty'] = True

            async def _launch_game_clicked() -> None:
                if game_state['launching']:
                    return
                if find_game_exe() is None:
                    await _pick_game_exe()
                    return
                game_state['launching'] = True
                game_state['result'] = None
                game_state['dirty'] = True
                _render_game_btn()
                threading.Thread(target=_game_launch_worker, daemon=True).start()

            with ui.element('div').classes('game-box no-drag'):
                # 左半：启动游戏（图标 + 文字，状态实时流转）
                game_launch = ui.element('div').classes('game-launch')
                game_launch.on('click', _launch_game_clicked)
                with game_launch:
                    game_icon = ui.icon('sports_esports').classes('game-icon')
                    game_label = ui.label('启动游戏')
                ui.element('div').classes('game-sep')
                # 右半：只保留一个图标的服务器切换入口
                with ui.element('div').classes('game-switch') as game_switch:
                    ui.icon('swap_horiz')
                    with ui.tooltip('切换服务器'):
                        pass
                game_switch.on('click', lambda: open_server_switch())

            def _render_game_btn() -> None:
                launching, running = game_state['launching'], game_state['running']
                game_icon.name = 'hourglass_top' if launching else \
                    ('check_circle' if running else 'sports_esports')
                game_icon.classes(replace='game-icon'
                                  + (' running' if running and not launching else ''))
                game_label.text = '启动中…' if launching else ('游戏中' if running else '启动游戏')

            def _game_tick() -> None:
                result = game_state['result']
                if result is not None:
                    game_state['result'] = None
                    _fast_notify(result[1], type='positive' if result[0] else 'warning')
                    if not result[0] and find_game_exe() is None:
                        # 路径失效/未配置 → 弹手动选择
                        ui.timer(0.1, _pick_game_exe, once=True)
                if not game_state['launching']:
                    running = is_game_running()
                    if running != game_state['running']:
                        game_state['running'] = running
                        game_state['dirty'] = True
                if game_state.pop('dirty', False):
                    _render_game_btn()

            game_state['running'] = is_game_running()
            _render_game_btn()
            ui.timer(2, _game_tick)

            # 中间导航：让它在 header 里真正水平居中（flex:1 + justify-content:center）
            nav = ui.element('div').classes('nav no-drag titlebar-nav-center')
            with nav:
                for key, label, icon in NAV_ITEMS:
                    button = ui.element('div').classes('nav-btn' + (' active' if key == page_key else ''))
                    with button:
                        ui.icon(icon)
                        ui.label(label)
                    button.on('click', lambda k=key: switch(k))
                    nav_buttons[key] = button

            # 右侧工具条：绝对定位到右边，不参与 flex 流，让 nav 不受其挤偏
            with ui.element('div').classes('titlebar-right-tools no-drag'):
                # 账号胶囊：点击弹下拉 —— 我的（个人信息）/ 纯享模式
                with ui.button().props('flat dense no-caps') \
                        .classes('chip-btn no-drag'):
                    with ui.element('div').classes('chip'):
                        ui.element('span').classes('dot' + ('' if data['logged_in'] else ' off'))
                        ui.label(('已登录 · ' if data['logged_in'] else '未登录 · ') + data['account'])
                    def _menu_zen() -> None:
                        toggle_zen()
                        try:
                            zen_state.set_text('开' if SETTINGS['zen_mode'] else '关')
                        except Exception:  # noqa: BLE001 - 菜单已销毁时静默
                            pass

                    with ui.menu().props('auto-close').classes('title-menu'):
                        # 当前用户（静态展示，不可点击）
                        with ui.element('div').classes('menu-header'):
                            ui.icon('person').classes('title-menu-icon')
                            ui.label(f'{data["name"]}（{data["account"]}）')
                        ui.separator()
                        with ui.menu_item(on_click=lambda: switch('me')):
                            ui.icon('person_outline').classes('title-menu-icon')
                            ui.label('我的 · 个人信息')
                        ui.separator()
                        with ui.menu_item(on_click=open_background):
                            ui.icon('image').classes('title-menu-icon')
                            ui.label('背景图片')
                        with ui.menu_item(on_click=open_visual_tweaks):
                            ui.icon('palette').classes('title-menu-icon')
                            ui.label('视觉微调')
                        with ui.menu_item(on_click=_menu_zen):
                            ui.icon('wallpaper').classes('title-menu-icon')
                            ui.label('纯享模式')
                            zen_state = ui.label('开' if SETTINGS.get('zen_mode') else '关') \
                                .classes('menu-state')
                        with ui.menu_item(on_click=_toggle_on_top):
                            ui.icon('vertical_align_top').classes('title-menu-icon')
                            ui.label('窗口置顶')
                            ontop_state = ui.label('开' if SETTINGS.get('always_on_top') else '关') \
                                .classes('menu-state')
                        with ui.menu_item(on_click=open_order_alerts):
                            ui.icon('notifications_active').classes('title-menu-icon')
                            ui.label('订单提醒')
                        with ui.menu_item(on_click=_pick_game_exe):
                            ui.icon('sports_esports').classes('title-menu-icon')
                            ui.label('游戏路径设置')
                        with ui.menu_item(on_click=lambda: open_server_switch()):
                            ui.icon('swap_horiz').classes('title-menu-icon')
                            ui.label('游戏服务器切换')
                        ui.separator()
                        with ui.menu_item(on_click=open_about):
                            ui.icon('help_outline').classes('title-menu-icon')
                            ui.label('关于')
                        with ui.menu_item(on_click=confirm_logout):
                            ui.icon('logout').classes('title-menu-icon')
                            ui.label('退出登录')

                if frameless:
                    with ui.element('div').classes('win-controls no-drag'):
                        ui.button(icon='remove', on_click=lambda: window_control('minimize')) \
                            .classes('win-btn').props('flat dense')
                        ui.button(icon='crop_square', on_click=lambda: window_control('toggle')) \
                            .classes('win-btn').props('flat dense')
                        ui.button(icon='close', on_click=lambda: window_control('close')) \
                            .classes('win-btn close').props('flat dense')

        if frameless:
            header.on('dblclick', lambda: window_control('toggle'))

        # ------------------------------------------------------------------- #
        # 鸣潮服务器切换弹窗：三服按钮 + 进度条 + 实时日志，失败时红显失败详情
        # 切换在 jdp_wwswitch 后台线程执行，这里 0.25s 轮询 STATE 刷新界面；
        # 弹窗关了切换照常进行，完成/失败时仍会弹系统通知。
        # ------------------------------------------------------------------- #
        with ui.dialog() as ww_dlg, ui.card().style('min-width:520px;max-width:680px'):
            ui.label('鸣潮服务器切换').classes('card-title').style('margin-bottom:2px')
            ui.label('切换 = 校验并替换两服差异文件并改写启动配置；'
                     '首次切到某服可能要下载大量文件，请耐心等待') \
                .classes('card-hint').style('margin-bottom:8px')
            ww_cur = ui.label('').classes('card-hint').style('margin-bottom:6px')
            with ui.row().classes('w-full').style('gap:8px'):
                ww_buttons: dict[str, Any] = {}
                for _key, _label in jdp_wwswitch.WW_SERVERS:
                    ww_buttons[_key] = ui.button(_label, on_click=lambda k=_key: _ww_start(k)) \
                        .props('outline no-caps').classes('ww-server-btn')
            ww_prog = ui.linear_progress(value=0).classes('ww-server-progress w-full')
            with ui.row().classes('w-full justify-between').style('font-size:12px'):
                ww_phase = ui.label('空闲')
                ww_speed = ui.label('')
            ww_log = ui.log(max_lines=300).classes('ww-switch-log w-full')
            with ui.row().classes('w-full justify-end').style('margin-top:6px'):
                ui.button('关闭', on_click=ww_dlg.close).classes('btn-ghost')

        ww_ui_state: dict[str, Any] = {'shown': 0}

        def _ww_start(target: str) -> None:
            if is_game_running():
                _fast_notify('游戏正在运行，请先退出游戏再切换服务器', type='warning')
                return
            ok, msg = jdp_wwswitch.start_switch(target)
            if ok:
                ww_ui_state['shown'] = 0
                ww_log.clear()
                _fast_notify(f'开始切换到{jdp_wwswitch.SERVER_LABELS[target]}…', type='info')
            else:
                _fast_notify(msg, type='warning')
            _ww_tick()

        def _ww_tick() -> None:
            snap = jdp_wwswitch.snapshot()
            running = snap['running']
            for _btn in ww_buttons.values():
                _btn.disable() if running else _btn.enable()
            ww_prog.value = snap['progress']
            phase = snap['phase'] or '空闲'
            ww_phase.text = phase
            if snap['error']:
                ww_phase.style('color:var(--pill-danger);font-weight:600')
            elif snap['finished']:
                ww_phase.style('color:var(--pill-ok);font-weight:600')
            else:
                ww_phase.style('color:var(--text-2)')
            speed = snap['speed']
            ww_speed.text = f'{speed / 1024 / 1024:.1f} MB/s' if running and speed else ''
            logs = snap['logs']
            shown = ww_ui_state['shown']
            if len(logs) > shown:
                for line in logs[shown:]:
                    try:
                        ww_log.push(line)
                    except Exception:  # noqa: BLE001 - 元素已销毁
                        return
                ww_ui_state['shown'] = len(logs)
            elif not logs and shown:
                ww_log.clear()
                ww_ui_state['shown'] = 0
            cur = jdp_wwswitch.current_server()
            cur_text = jdp_wwswitch.SERVER_LABELS.get(cur, '未知') if cur else '未知（请先设置游戏路径）'
            text = f'当前服务器：{cur_text}'
            if running:
                text += f'　→　目标：{jdp_wwswitch.SERVER_LABELS.get(snap["target"], snap["target"])}'
            ww_cur.text = text
            # 完成事件（弹窗关着也能收到通知）
            finished = snap['finished']
            if finished is not None:
                jdp_wwswitch.clear_finished()
                _fast_notify(
                    f'鸣潮已切换到{jdp_wwswitch.SERVER_LABELS.get(snap["target"], "")}'
                    if finished else '服务器切换失败，点「切换服务器」查看失败日志',
                    type='positive' if finished else 'negative', timeout=4000)

        def open_server_switch() -> None:
            ww_dlg.open()
            _ww_tick()

        _ww_tick()
        ui.timer(0.25, _ww_tick)

        with ui.element('div').classes('app-content'):
            content = ui.element('div').classes('container')
            holder['content'] = content
            with content:
                RENDERERS[page_key](ctx)

    def drain() -> None:
        log = ctx.get('log')
        if log is None:
            return
        for line in CRAWLER.drain():
            try:
                log.push(line)
            except Exception:  # noqa: BLE001
                ctx['log'] = None
                return
        status = ctx.get('status')
        if status is not None:
            status.text = '运行中…' if CRAWLER.running else ('已完成' if CRAWLER.finished_at else '未运行')

    ui.timer(0.5, drain)

    test_js = os.environ.get('JIDANPU_TEST_JS', '')
    if test_js:
        ui.timer(1.5, lambda: ui.run_javascript(test_js), once=True)

# --------------------------------------------------------------------------- #
# 路由
# --------------------------------------------------------------------------- #
from fastapi import Request  # noqa: E402  # /jdp_drop_upload 用

IMG_DIR.mkdir(parents=True, exist_ok=True)  # 订单图片目录（get_img.py 下载到这里）
app.add_static_files('/jdp_images', str(IMG_DIR))  # 图片面板通过 /jdp_images/<orderId>/<file> 访问
if ICON_FILE.exists():
    # 浏览器标签页 favicon
    app.add_static_files('/jdp_assets', str(ICON_FILE.parent))


@app.get('/_jdp/bg')

def _background_image():
    from fastapi.responses import FileResponse, Response

    path = background_path()
    if path is None:
        return Response(status_code=404)
    return FileResponse(path, headers={'Cache-Control': 'no-store'})


@app.get('/jdp_remote/{order_id}/{file_name}')
def _remote_image(order_id: str, file_name: str):
    """代理下载网站 OSS 图片：Chrome ORB 会拦截跨域缩略图（.png 链接实际返回
    image/jpeg，类型不匹配直接 net::ERR_BLOCKED_BY_ORB），改成同源地址显示。"""
    from fastapi.responses import Response

    entries = fetch_remote_pic_entries(order_id)
    e = next((x for x in entries if x['file_name'] == file_name), None)
    if not e:
        return Response(status_code=404)
    try:
        r = requests.get(_abs_img_url(e['url']), timeout=15)
        if r.status_code != 200:
            return Response(status_code=502)
        return Response(content=r.content,
                        media_type=r.headers.get('Content-Type', 'image/jpeg'),
                        headers={'Cache-Control': 'max-age=3600'})
    except OSError:
        return Response(status_code=502)


@app.post('/jdp_drop_upload')
async def _drop_upload(request: Request):
    """接收「未上传」页拖入的图片（JSON: oid + files[name,data base64]）。

    图片本体不走 websocket（Socket.IO 默认 1MB 上限，2MB 图片必超），
    改走 HTTP POST，落盘后由前端 emitEvent 轻量通知刷新。
    """
    from fastapi.responses import JSONResponse

    try:
        payload = await request.json() or {}
    except Exception:
        return JSONResponse({'n': 0}, status_code=400)
    n = _save_dropped_images(str(payload.get('oid') or ''),
                             payload.get('files') or [])
    return JSONResponse({'n': n})

@ui.page('/')
def page_home() -> None:
    # 登录检查
    if not auth.is_logged_in():
        ui.navigate.to('/login')
        return

    build('home')


@ui.page('/orders')
def page_orders() -> None:
    # 登录检查
    if not auth.is_logged_in():
        ui.navigate.to('/login')
        return

    build('orders')


@ui.page('/private')
def page_private() -> None:
    # 登录检查
    if not auth.is_logged_in():
        ui.navigate.to('/login')
        return

    build('private')


@ui.page('/me')
def page_me() -> None:
    # 登录检查
    if not auth.is_logged_in():
        ui.navigate.to('/login')
        return

    build('me')

# --------------------------------------------------------------------------- #
# 启动
# --------------------------------------------------------------------------- #
def start() -> None:
    # 启动抢单大厅后台轮询器（native / web 模式都跑；内部会判断登录状态，无 cookie 时自动跳过）
    HALL_POLLER.start()
    # 启动我的订单轮询器：定时刷新订单数据，新订单自动下载图片
    MY_ORDER_POLLER.start()
    # 微信群监听（守护线程常驻，是否工作由设置里 wx_watch 开关实时决定）
    WX_WATCHER.start()
    # 启动稳定后裁剪一次工作集（降低任务管理器显示的内存占用）
    threading.Timer(8.0, trim_working_set).start()

    if NATIVE:
        # 启动即创建托盘图标（之前只在「关闭进托盘」时才创建），窗口正常弹出
        threading.Timer(2.0, ensure_tray).start()
        app.native.window_args.update({
            'easy_drag': False,
            'shadow': True,
            'resizable': True,
            'min_size': (1040, 660),
            'background_color': '#080a0f',
        })
        app.native.start_args['func'] = win_frame.install

        # 应用已保存的「窗口置顶」设置：等窗口创建后用 Win32 SetWindowPos 应用
        def _apply_saved_topmost() -> None:
            try:
                hwnd = win_frame.main_hwnd()
                if hwnd:
                    win_frame.set_topmost(int(hwnd), bool(SETTINGS.get('always_on_top')))
            except Exception:  # noqa: BLE001
                pass

        threading.Timer(3.0, _apply_saved_topmost).start()

        def on_maximized(*_args) -> None:
            WINDOW_STATE['maximized'] = True

        def on_restored(*_args) -> None:
            WINDOW_STATE['maximized'] = False

        app.native.on('maximized', on_maximized)
        app.native.on('restored', on_restored)

        try:
            ui.run(
                native=True,
                frameless=str(SETTINGS.get('window_style', 'frameless')) != 'native',
                window_size=(1280, 820),
                title=f'{APP_NAME}',
                dark=True,
                language='zh-CN',
                reload=False,
                show=False,
                favicon=FAVICON,
            )
        except Exception:
            # 正常退出时 uvicorn 向已关闭的 WebSocket 发 CloseConnection 会抛
            # wsproto LocalProtocolError（竞态噪音，进程仍是退出码 0），静默之；
            # 启动期异常（如端口占用）不属于退出过程，照常抛出
            import jdp_common  # noqa: PLC0415
            if not jdp_common.SHUTTING_DOWN:
                raise
    else:
        try:
            ui.run(
                native=False,
                host='127.0.0.1',
                port=8099,
                title=f'{APP_NAME}',
                dark=True,
                language='zh-CN',
                reload=False,
                show=False,
                favicon=FAVICON,
            )
        except Exception:
            import jdp_common  # noqa: PLC0415
            if not jdp_common.SHUTTING_DOWN:
                raise


def _acquire_single_instance() -> bool:
    """单实例保护已移除（应用内更新重启时窗口子进程会被误判成第二个实例）。"""
    return True


if __name__ == '__main__':
    # PyInstaller 打包后必须最先调用：NiceGUI 的 cpu_bound 进程池会以 spawn 方式
    # 拉起 "exe --multiprocessing-fork" 子进程，不拦截的话子进程会再次执行整个
    # 应用（第二个服务+窗口），导致双击不弹界面。freeze_support 识别该参数后会
    # 走进程池 worker 引导并退出，不会返回。
    import multiprocessing
    multiprocessing.freeze_support()

    # 主进程绑进「退出即全杀子进程」的 Job（打包版在 bootstrap 里已绑，
    # 这里覆盖源码模式；重复绑定时 AssignProcessToJobObject 失败被忽略）
    from jdp_common import bind_kill_on_close_job
    bind_kill_on_close_job()

    if '--crawl' in sys.argv:
        # 爬虫子进程：执行业务代码目录里的 Jidanpu.py（打包版 = exe 旁 app\）
        import runpy
        runpy.run_path(str(CRAWLER_SCRIPT), run_name='__main__')
    elif '--fetch-img' in sys.argv:
        # 图片获取子进程：执行业务代码目录里的 get_img.py（透传订单号参数）
        import runpy
        args = [a for a in sys.argv[1:] if a != '--fetch-img']
        sys.argv = [str(IMG_SCRIPT)] + args
        runpy.run_path(str(IMG_SCRIPT), run_name='__main__')
    else:
        start()
