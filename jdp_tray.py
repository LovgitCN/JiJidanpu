"""集鸡蛋铺接单助手 · 窗口控制与系统托盘：最小化/最大化/关闭进托盘/退出。"""

from __future__ import annotations

import os
import sys
import threading
from typing import Any

from nicegui import app

from jdp_common import APP_NAME, ICON_FILE, NATIVE, WINDOW_STATE
from jdp_notify import _fast_notify


def _hard_exit(delay: float = 1.2) -> None:
    """延迟强杀进程：app.shutdown 后个别线程/子进程可能拖住进程不退，
    os._exit 兜底杜绝后台残留（给窗口子进程留出先退出的时间）。"""
    def _do() -> None:
        try:
            app.shutdown()
        except Exception:
            pass
        os._exit(0)
    _mark_shutting_down()
    threading.Timer(delay, _do).start()


def _mark_shutting_down() -> None:
    """置位退出标志：此后所有后台线程的异常都静默（见 jdp_common 的线程异常钩子）"""
    import jdp_common  # noqa: PLC0415 - 避免顶层循环导入
    jdp_common.SHUTTING_DOWN = True


def window_control(action: str) -> None:
    window = app.native.main_window
    if window is None:
        _fast_notify('当前模式下不可用', type='info')
        return
    if action == 'minimize':
        window.minimize()
    elif action == 'toggle':
        if WINDOW_STATE['maximized']:
            window.restore()
        else:
            window.maximize()
    elif action == 'close':
        # 关闭按钮 = 最小化到托盘；退出程序请用托盘图标右键菜单
        if ensure_tray():
            window.hide()
        else:
            # 托盘不可用时兜底直接退出（destroy 只关窗口，进程可能残留，补强杀）
            _mark_shutting_down()
            window.destroy()
            _hard_exit(1.0)


# ----------------------------- 托盘图标 ----------------------------- #
_TRAY: dict[str, Any] = {'icon': None}


def _focus_main_window() -> None:
    """把主窗口弹到所有窗口最前并聚焦（托盘恢复时用）。

    复用 win_frame 的置顶闪现 + AttachThreadInput 方案；
    主进程拿不到 HWND，用窗口标题 FindWindow 查找。
    """
    if sys.platform != 'win32':
        return
    try:
        import ctypes  # noqa: PLC0415 - 仅 Windows 需要
        import win_frame  # noqa: PLC0415
        hwnd = ctypes.windll.user32.FindWindowW(None, APP_NAME)
        if hwnd:
            win_frame._bring_to_front(int(hwnd))
    except Exception:
        pass


def _tray_restore(*_args) -> None:
    """托盘「显示主窗口」/ 双击图标：恢复窗口并弹到最前。"""
    try:
        window = app.native.main_window
        if window is not None:
            window.show()
    except Exception:
        pass
    # show() 经代理队列异步生效，稍等窗口真正显示后再置顶聚焦
    threading.Timer(0.25, _focus_main_window).start()


def _tray_exit(*_args) -> None:
    """托盘「退出程序」：关窗并结束应用（强杀兜底确保进程不残留）。"""
    _mark_shutting_down()
    icon = _TRAY['icon']
    _TRAY['icon'] = None
    if icon is not None:
        try:
            icon.stop()
        except Exception:
            pass
    try:
        window = app.native.main_window
        if window is not None:
            window.destroy()
    except Exception:
        pass
    try:
        app.shutdown()
    except Exception:
        pass
    _hard_exit(1.2)


def _patch_pystray_win32() -> None:
    """兼容打包环境：PyInstaller 无控制台模式下 pystray 创建托盘窗口时，
    ChangeWindowMessageFilterEx 会返回 ERROR_ACCESS_DENIED（WinError 5），
    pystray 直接抛 PermissionError 导致托盘整体不可用。
    该调用只用于在 Explorer 重启后重新收到 WM_TASKBARCREATED 恢复图标，
    失败不影响图标显示与右键菜单，这里降级为空操作。
    """
    try:
        import pystray._win32 as _pystray_win32  # noqa: PLC0415
        _pystray_win32.win32.ChangeWindowMessageFilterEx = lambda *args: True
    except Exception:
        pass


def ensure_tray() -> bool:
    """启动托盘图标（只启一次）。返回是否可用。"""
    if not NATIVE or sys.platform != 'win32':
        return False
    if _TRAY['icon'] is not None:
        return True
    try:
        import pystray  # noqa: PLC0415 - 按需导入
        from PIL import Image  # noqa: PLC0415
        _patch_pystray_win32()
        image = (Image.open(ICON_FILE) if ICON_FILE.exists()
                 else Image.new('RGB', (64, 64), (91, 140, 255)))
        icon = pystray.Icon(
            'JidanpuApp', image, '集鸡蛋铺接单助手',
            menu=pystray.Menu(
                pystray.MenuItem('显示主窗口', _tray_restore, default=True),
                pystray.MenuItem('退出程序', _tray_exit),
            ),
        )

        def _run_tray() -> None:
            try:
                # setup 回调：图标注册成功后设为可见（pystray 在独立 setup 线程调用）
                icon.run(lambda ic: setattr(ic, 'visible', True))
            except Exception:
                # 托盘失败：清空记录，关闭按钮走兜底退出，避免进程残留后台
                _TRAY['icon'] = None

        _TRAY['icon'] = icon  # 先记录再跑线程，避免线程内失败时被覆盖
        threading.Thread(target=_run_tray, daemon=True, name='tray-icon').start()
        return True
    except Exception:
        return False
