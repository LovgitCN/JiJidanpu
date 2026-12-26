"""现代化 Windows 窗口边框（DWM）。

两种窗口样式（写在 ``ui_settings.json`` 的 ``window_style`` 里）：

* ``frameless``：去掉系统标题栏，由界面内自绘标题栏（拖拽 / 最小化 / 最大化 / 关闭），
  边框由 DWM 绘制成「深色 + 圆角 + 1px 细描边」，同时给窗口补上可缩放的边框样式，
  这样无边框窗口依然能用鼠标从四边/四角拖动改变大小。
* ``native``：保留系统标题栏，但把标题栏、边框、文字都改成深色 + 圆角，去掉老式白边。

``install()`` 会被当作 pywebview 的 ``start`` 回调，在**窗口子进程**里执行
（NiceGUI 原生模式会为窗口单独开一个进程，主进程拿不到 HWND）。
"""

from __future__ import annotations

import ctypes
import json
import os
import sys
import traceback
from ctypes import wintypes
from pathlib import Path

BASE_DIR = Path(os.environ.get('JDP_DATA_DIR') or (
    Path(sys.executable).resolve().parent if getattr(sys, 'frozen', False)
    else Path(__file__).resolve().parent.parent))
SETTINGS_FILE = BASE_DIR / 'ui_settings.json'
LOG_FILE = BASE_DIR / 'window_frame.log'

IS_WINDOWS = sys.platform == 'win32'

# ---- win32 常量 ----------------------------------------------------------- #
GWL_STYLE = -16
WS_THICKFRAME = 0x0004_0000
WS_MINIMIZEBOX = 0x0002_0000
WS_MAXIMIZEBOX = 0x0001_0000

SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020

SW_RESTORE = 9
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2

# ---- 去非客户区（顶部黑带根因） ------------------------------------------- #
# _enable_resize 给无边框窗口补 WS_THICKFRAME 后，Windows 会重新划出一圈非客户区
# （DWM 深色模式把它画成顶部一条明显黑带）。标准修法：子类化窗口过程，把
# WM_NCCALCSIZE(wParam=TRUE) 返回 0 → 整个窗口都是客户区，黑带消失；
# 再在 WM_NCHITTEST 手动返回边缘热区，保住四边/四角的拖拽缩放。
WM_NCCALCSIZE = 0x0083
WM_NCHITTEST = 0x0084
HTCLIENT = 1
HTLEFT, HTRIGHT, HTTOP = 10, 11, 12
HTTOPLEFT, HTTOPRIGHT = 13, 14
HTBOTTOM, HTBOTTOMLEFT, HTBOTTOMRIGHT = 15, 16, 17
SM_CXSIZEFRAME = 32      # 缩放边框宽度
SM_CXPADDEDBORDER = 92   # Win10+ 额外内边距

DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWA_BORDER_COLOR = 34
DWMWA_CAPTION_COLOR = 35
DWMWA_TEXT_COLOR = 36
DWMWA_SYSTEMBACKDROP_TYPE = 38

DWMWCP_DONOTROUND = 1
DWMWCP_ROUND = 2
DWMWCP_ROUNDSMALL = 3

DWMSBT_AUTO = 0
DWMSBT_NONE = 1
DWMSBT_MAINWINDOW = 2  # Mica

# 0xRRGGBB 用到的配色
COLOR_BORDER = '#1d2635'
COLOR_CAPTION = '#0d1016'
COLOR_TEXT = '#e7ecf5'


def _log(message: str) -> None:
    try:
        with open(LOG_FILE, 'a', encoding='utf-8') as f:
            f.write(f'{message}\n')
    except OSError:
        pass


def _read_settings() -> dict:
    try:
        with open(SETTINGS_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _colorref(hex_color: str) -> int:
    """``#RRGGBB`` -> Windows COLORREF（0x00BBGGRR）。"""
    value = hex_color.lstrip('#')
    if len(value) != 6:
        return 0
    r, g, b = int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)
    return (b << 16) | (g << 8) | r


def _hwnd_of(window) -> int:
    native = getattr(window, 'native', None)
    handle = getattr(native, 'Handle', None)
    if handle is None:
        return 0
    try:
        return int(handle.ToInt32())
    except Exception:  # noqa: BLE001 - pythonnet 对象差异较大
        try:
            return int(handle)
        except Exception:  # noqa: BLE001
            return 0


def _dwm_set(hwnd: int, attribute: int, value: int) -> bool:
    try:
        dwmapi = ctypes.windll.dwmapi
        data = ctypes.c_int(value)
        result = dwmapi.DwmSetWindowAttribute(
            wintypes.HWND(hwnd), wintypes.DWORD(attribute),
            ctypes.byref(data), ctypes.sizeof(data),
        )
        return result == 0
    except Exception:  # noqa: BLE001
        _log(f'dwm attr {attribute} failed: {traceback.format_exc()}')
        return False


def _get_style(hwnd: int) -> int:
    user32 = ctypes.windll.user32
    getter = getattr(user32, 'GetWindowLongPtrW', None) or user32.GetWindowLongW
    getter.argtypes = [wintypes.HWND, ctypes.c_int]
    getter.restype = ctypes.c_ssize_t
    return int(getter(wintypes.HWND(hwnd), GWL_STYLE))


def _set_style(hwnd: int, style: int) -> None:
    user32 = ctypes.windll.user32
    setter = getattr(user32, 'SetWindowLongPtrW', None) or user32.SetWindowLongW
    setter.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    setter.restype = ctypes.c_ssize_t
    setter(wintypes.HWND(hwnd), GWL_STYLE, style)
    user32.SetWindowPos(
        wintypes.HWND(hwnd), None, 0, 0, 0, 0,
        SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_FRAMECHANGED,
    )


def _enable_resize(hwnd: int) -> None:
    """给无边框窗口补上「可缩放边框」，让四边四角可以拖拽改变大小。"""
    try:
        style = _get_style(hwnd)
        wanted = style | WS_THICKFRAME | WS_MINIMIZEBOX | WS_MAXIMIZEBOX
        if wanted != style:
            _set_style(hwnd, wanted)
    except Exception:  # noqa: BLE001
        _log(f'enable_resize failed: {traceback.format_exc()}')


# ---- 非客户区移除（顶部黑带修复） ----------------------------------------- #
SUBCLASSPROC = ctypes.WINFUNCTYPE(
    ctypes.c_ssize_t,   # 返回 LRESULT
    wintypes.HWND, ctypes.c_uint,   # hwnd, msg
    ctypes.c_size_t, ctypes.c_ssize_t,  # wParam, lParam
    ctypes.c_size_t, ctypes.c_ssize_t)  # uIdSubclass, dwRefData

# comctl32 句柄 + 64 位参数签名：不设 argtypes 时 ctypes 把参数按 32 位有符号数
# 处理，lparam/wparam 一大就 OverflowError —— 回调每条消息都炸，消息处理全乱套
_COMCTL32 = ctypes.WinDLL('comctl32', use_last_error=True) if IS_WINDOWS else None
if _COMCTL32:
    _COMCTL32.DefSubclassProc.argtypes = [
        wintypes.HWND, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
    _COMCTL32.DefSubclassProc.restype = ctypes.c_ssize_t
    _COMCTL32.SetWindowSubclass.argtypes = [
        wintypes.HWND, SUBCLASSPROC, ctypes.c_uint, ctypes.c_size_t]
    _COMCTL32.SetWindowSubclass.restype = wintypes.BOOL

_nc_proc_ref = None   # 保持回调引用，被子类化后回调若被 GC 会直接崩进程
_nc_installed: dict[int, bool] = {}  # hwnd → 已安装（reapply 重复调用只装一次）


def _frame_pad() -> int:
    """缩放热区宽度：SM_CXSIZEFRAME + SM_CXPADDEDBORDER。"""
    user32 = ctypes.windll.user32
    return user32.GetSystemMetrics(SM_CXSIZEFRAME) + user32.GetSystemMetrics(SM_CXPADDEDBORDER)


def _frame_hit_test(hwnd: int, lparam: int) -> int | None:
    """WM_NCHITTEST：窗口边缘热区内返回对应缩放值；不在边缘返回 None（走默认）。"""
    try:
        if ctypes.windll.user32.IsZoomed(hwnd):
            return None  # 最大化时无需边缘缩放
        x = ctypes.c_short(lparam & 0xFFFF).value
        y = ctypes.c_short((lparam >> 16) & 0xFFFF).value
        rect = wintypes.RECT()
        if not ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return None
        pad = _frame_pad()
        left = x - rect.left < pad
        right = rect.right - x < pad
        top = y - rect.top < pad
        bottom = rect.bottom - y < pad
        if top and left:
            return HTTOPLEFT
        if top and right:
            return HTTOPRIGHT
        if bottom and left:
            return HTBOTTOMLEFT
        if bottom and right:
            return HTBOTTOMRIGHT
        if left:
            return HTLEFT
        if right:
            return HTRIGHT
        if top:
            return HTTOP
        if bottom:
            return HTBOTTOM
        return None
    except Exception:  # noqa: BLE001
        return None


def _nc_subclass_proc(hwnd, msg, wparam, lparam, _uid, _ref):  # noqa: ANN001 - ctypes 回调
    if msg == WM_NCCALCSIZE and wparam:
        try:
            if ctypes.windll.user32.IsZoomed(hwnd):
                # 最大化时窗口矩形会按隐藏的缩放边框向屏幕外溢出 pad 像素，
                # 把内容区往里收同样宽度，避免四边内容被裁掉一圈
                pad = _frame_pad()
                rect = ctypes.cast(lparam, ctypes.POINTER(wintypes.RECT)).contents
                rect.left += pad
                rect.top += pad
                rect.right -= pad
                rect.bottom -= pad
        except Exception:  # noqa: BLE001
            pass
        return 0  # 整个窗口 = 客户区，WS_THICKFRAME 的黑带不再出现
    if msg == WM_NCHITTEST:
        hit = _frame_hit_test(hwnd, lparam)
        if hit is not None:
            return hit
    return _COMCTL32.DefSubclassProc(hwnd, msg, wparam, lparam)


def _kill_nonclient_area(hwnd: int, form=None) -> None:
    """子类化窗口过程，去掉 WS_THICKFRAME 带回的非客户区（顶部黑带）。

    SetWindowSubclass 只能在**窗口所属线程**调用；pywebview 的 start 回调和
    事件处理器都不在 GUI 线程上，直接调会返回 FALSE。所以优先把安装动作经
    WinForms 的 Form.BeginInvoke 派发到窗口线程执行（form 可用时）。
    """
    global _nc_proc_ref
    if not IS_WINDOWS or _nc_installed.get(hwnd):
        return

    def _do() -> None:
        global _nc_proc_ref
        if _nc_installed.get(hwnd):
            return
        try:
            user32 = ctypes.WinDLL('user32', use_last_error=True)
            _nc_proc_ref = SUBCLASSPROC(_nc_subclass_proc)
            if _COMCTL32.SetWindowSubclass(wintypes.HWND(hwnd), _nc_proc_ref, 1, 0):
                _nc_installed[hwnd] = True
                # 立即按新 NC 区域重排（不加 SWP_FRAMECHANGED 黑带要等窗口变化才消失）
                user32.SetWindowPos(
                    wintypes.HWND(hwnd), None, 0, 0, 0, 0,
                    SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED)
                # 客户区经 SWP_FRAMECHANGED 变大后，WinForms 的 Dock 布局不一定跟着
                # 重算 → WebView2 停在旧尺寸，右/下露出黑边。强制重排并轻推一次
                # ClientSize，保证 Dock=Fill 重新铺满整个客户区。
                try:
                    import System.Windows.Forms as WinForms  # noqa: PLC0415
                    form.PerformLayout()
                    size = form.ClientSize
                    form.ClientSize = WinForms.Size(size.Width + 1, size.Height)
                    form.ClientSize = size
                except Exception:  # noqa: BLE001
                    _log(f'relayout failed: {traceback.format_exc()}')
                _log('nonclient area removed (top black band fix)')
            else:
                _log(f'SetWindowSubclass failed: tid={ctypes.windll.kernel32.GetCurrentThreadId()} '
                     f'err={ctypes.get_last_error()}')
        except Exception:  # noqa: BLE001
            _log(f'kill_nonclient_area failed: {traceback.format_exc()}')

    if form is not None:
        try:
            import System  # noqa: PLC0415
            form.BeginInvoke(System.Action(_do))
            return
        except Exception:  # noqa: BLE001 - 句柄未建好/已销毁时退回直接调用
            _log(f'BeginInvoke failed, try direct: {traceback.format_exc()}')
    _do()


def _apply(hwnd: int, frameless: bool, form=None) -> None:
    if not hwnd:
        return
    # 深色模式：标题栏、菜单、边框都跟随深色
    _dwm_set(hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, 1)
    # Win11 圆角（无边框窗口也给一点圆角，看起来更现代）
    _dwm_set(hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, DWMWCP_ROUND)
    # 1px 描边：深色底 + 近黑背景时用来勾出窗口轮廓
    _dwm_set(hwnd, DWMWA_BORDER_COLOR, _colorref(COLOR_BORDER))
    if frameless:
        # 无边框时也让 DWM 画一圈柔和阴影；同时补上缩放边框
        _dwm_set(hwnd, DWMWA_SYSTEMBACKDROP_TYPE, DWMSBT_NONE)
        _enable_resize(hwnd)
        _kill_nonclient_area(hwnd, form=form)  # 去掉 thickframe 带回的非客户区（顶部黑带）
        # 边框透明：DWMWA_COLOR_NONE (0xFFFFFFFE) 完全去掉 1px 描边，
        # 圆角和阴影仍由 DWM 绘制。c_int(-2) 与 DWORD 0xFFFFFFFE 位模式相同。
        _dwm_set(hwnd, DWMWA_BORDER_COLOR, -2)
    else:
        _dwm_set(hwnd, DWMWA_CAPTION_COLOR, _colorref(COLOR_CAPTION))
        _dwm_set(hwnd, DWMWA_TEXT_COLOR, _colorref(COLOR_TEXT))
        _dwm_set(hwnd, DWMWA_SYSTEMBACKDROP_TYPE, DWMSBT_MAINWINDOW)


def _patch_window(window, frameless: bool) -> None:
    hwnd = _hwnd_of(window)
    if hwnd:
        # window.native 是 winforms 平台的 BrowserView（Form 子类），
        # BeginInvoke 需要它把安装动作派发到窗口线程
        _apply(hwnd, frameless, form=getattr(window, 'native', None))


def _bring_to_front(hwnd: int) -> None:
    """启动时把窗口弹到所有窗口最前并聚焦。

    Windows 前台锁会阻止新进程自动聚焦，窗口可能开在别的窗口后面；
    先短暂置顶再取消置顶绕过视觉层级限制，再用 AttachThreadInput
    借用前台线程的权限落焦点（双击启动本身就有前台权限，此处是保底）。
    """
    try:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        if user32.IsIconic(hwnd):
            user32.ShowWindow(wintypes.HWND(hwnd), SW_RESTORE)
        user32.SetWindowPos(wintypes.HWND(hwnd), HWND_TOPMOST, 0, 0, 0, 0,
                            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
        user32.SetWindowPos(wintypes.HWND(hwnd), HWND_NOTOPMOST, 0, 0, 0, 0,
                            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
        cur_tid = kernel32.GetCurrentThreadId()
        fg_tid = user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), None)
        attached = bool(fg_tid) and fg_tid != cur_tid
        if attached:
            user32.AttachThreadInput(cur_tid, fg_tid, True)
        user32.SetForegroundWindow(wintypes.HWND(hwnd))
        if attached:
            user32.AttachThreadInput(cur_tid, fg_tid, False)
    except Exception:  # noqa: BLE001
        _log(f'bring_to_front failed: {traceback.format_exc()}')


def main_hwnd() -> int:
    """主窗口句柄：按 exe 名枚举顶层可见、无 owner 的窗口（跨进程可靠）。

    不用 FindWindowW 按标题找——窗口在独立子进程，实际标题（「集鸡蛋铺」）
    与设置里的 APP_NAME（「集鸡蛋铺接单助手」）不一致，按标题匹配会落空。
    找不到返回 0。
    """
    target = Path(sys.executable).name.lower()  # JidanpuApp.exe / python.exe
    found: list[int] = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    def _cb(hwnd: int, _lparam: int) -> bool:
        if not ctypes.windll.user32.IsWindowVisible(hwnd) \
                or ctypes.windll.user32.GetWindow(hwnd, 4):  # GW_OWNER
            return True
        wpid = wintypes.DWORD()
        ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(wpid))
        if not wpid.value:
            return True
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, wpid.value)
        if not h:
            return True
        buf = ctypes.create_unicode_buffer(260)
        size = wintypes.DWORD(260)
        ok = ctypes.windll.kernel32.QueryFullProcessImageNameW(
            h, 0, buf, ctypes.byref(size))
        ctypes.windll.kernel32.CloseHandle(h)
        if ok and buf.value.lower().endswith('\\' + target):
            found.append(hwnd)
        return True

    try:
        ctypes.windll.user32.EnumWindows(_cb, 0)
    except Exception:  # noqa: BLE001
        _log(f'main_hwnd failed: {traceback.format_exc()}')
    return found[0] if found else 0


def set_topmost(hwnd: int, on: bool) -> None:
    """持久窗口置顶开关。

    直接走 Win32 SetWindowPos：系统内部按目标窗口所在线程同步消息，后台线程
    调用安全。不要用 pywebview 的 on_top/set_always_on_top——它们在调用线程
    直接改 WinForms 窗体属性，跨线程访问会把整个程序弄挂。
    """
    try:
        ctypes.windll.user32.SetWindowPos(
            wintypes.HWND(hwnd), HWND_TOPMOST if on else HWND_NOTOPMOST,
            0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
    except Exception:  # noqa: BLE001
        _log(f'set_topmost failed: {traceback.format_exc()}')


def install() -> None:
    """pywebview ``start`` 回调：窗口每次显示 / 最大化 / 还原后重新应用样式。"""
    if not IS_WINDOWS:
        return

    # 静默 WinForms GUI 线程的未处理异常：托盘退出时 pywebview 的 on_close
    # 可能因 destroy/shutdown 双路径重复执行 `del BrowserView.instances['master']`
    # 抛出 KeyError('master')，WinForms 默认会弹「未经处理的异常」系统对话框。
    # 订阅 ThreadException 后改走空处理器，不再弹窗（此时进程本就在退出流程中）。
    try:
        import System.Windows.Forms as WinForms  # noqa: PLC0415

        def _quiet_thread_exception(_sender, _e) -> None:
            pass

        WinForms.Application.ThreadException += _quiet_thread_exception
    except Exception:  # noqa: BLE001
        pass

    # 从源头消除关闭异常：托盘退出 / 自绘标题栏关闭 / 系统关闭（Alt+F4、WM_CLOSE）
    # 撞在一起时，pywebview 的 on_close 会执行两次，第二次
    # `del BrowserView.instances[self.uid]` 抛 KeyError('master')，
    # .NET 消息循环随即弹出「Microsoft .NET Framework」异常对话框（进程正要退出，
    # 对话框内容来不及绘制就一闪而过）。把实例字典换成容忍重复删除的子类后，
    # 异常根本不会发生，对话框自然消失（ThreadException 静默在该时序下不可靠）。
    try:
        from webview.platforms import winforms as _wf  # noqa: PLC0415

        class _InstanceDict(dict):
            def __delitem__(self, key):
                try:
                    super().__delitem__(key)
                except KeyError:
                    pass

        if not isinstance(_wf.BrowserView.instances, _InstanceDict):
            _wf.BrowserView.instances = _InstanceDict(_wf.BrowserView.instances)
    except Exception:  # noqa: BLE001
        _log(f'instances dict patch failed: {traceback.format_exc()}')

    try:
        import webview  # noqa: PLC0415 - 只有窗口子进程才需要
    except Exception:  # noqa: BLE001
        _log(f'import webview failed: {traceback.format_exc()}')
        return

    settings = _read_settings()
    frameless = str(settings.get('window_style', 'frameless')) != 'native'
    _log(f'install frameless={frameless}')

    popped = {'done': False}

    def pop_once(*_args) -> None:
        """只在首次显示时把窗口弹到前台，后续显示（最小化还原等）不抢焦点。"""
        if popped['done']:
            return
        popped['done'] = True
        for window in list(getattr(webview, 'windows', [])):
            hwnd = _hwnd_of(window)
            if hwnd:
                _bring_to_front(hwnd)

    def reapply(*_args) -> None:
        for window in list(getattr(webview, 'windows', [])):
            try:
                _patch_window(window, frameless)
            except Exception:  # noqa: BLE001
                _log(f'patch failed: {traceback.format_exc()}')

    for window in list(getattr(webview, 'windows', [])):
        for event_name in ('shown', 'loaded', 'maximized', 'restored'):
            event = getattr(window.events, event_name, None)
            if event is not None:
                event += reapply
        # 窗口首次显示时弹到最前
        shown_event = getattr(window.events, 'shown', None)
        if shown_event is not None:
            shown_event += pop_once
    pop_once()  # 兜底：若订阅前窗口已显示，立即补一次
