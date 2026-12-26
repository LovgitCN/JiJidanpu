"""集鸡蛋铺接单助手 · 通知与系统层：界面提示包装、Windows 系统通知、内存裁剪、大厅提醒过滤。"""

from __future__ import annotations

import re
import sys
import threading

from jdp_common import ICON_FILE, IOG_FILE, NATIVE, SETTINGS, as_list, money, read_json, short
# --------------------------------------------------------------------------- #
# Windows 系统通知（toast）
# --------------------------------------------------------------------------- #
WIN_VISIBLE = True  # 页面是否可见（最小化/隐藏到托盘时为 False，由前端 JS 上报）

# 页面可见性上报 + 恢复显示时整页重载 + 缩放防护
# 说明 1：最小化会让 WebView2 丢弃 GPU 合成层，毛玻璃/阴影/卡片层恢复时不再重建，
# 表现为卡片贴边、阴影消失、布局错乱。任何 JS 级「强制重绘」都无法可靠重建合成层
# （实测无效），唯一彻底的修复是恢复显示时 location.reload() 整页重建。
# 说明 2：重载必须等窗口宽高都稳定（恢复动画结束）再触发，否则页面按旧视口
# 计算 100vh/响应式断点，尺寸随后才变，就会出现「重载后依然错乱」。
# 说明 3：Ctrl+滚轮 / 触摸捏合会改 WebView2 缩放级别，CSS 视口随之变窄/变宽，
# 响应式布局塌成单列，且缩放按网址持久保存（重载也无效）。前端拦截 ctrl+wheel
# 直接阻断缩放来源；配合窗口创建参数 zoomable=False 双保险。
_VIS_JS = """
window.addEventListener('wheel', function(e) {
  if (e.ctrlKey) e.preventDefault();
}, { passive: false });
document.addEventListener('gesturestart', function(e) { e.preventDefault(); });

document.addEventListener('visibilitychange', function() {
  var vis = document.visibilityState === 'visible';
  emitEvent('jdp_win_visible', vis);
  if (vis) {
    var lastW = window.innerWidth, lastH = window.innerHeight, stable = 0, tries = 0;
    var t = setInterval(function() {
      tries++;
      if (window.innerWidth === lastW && window.innerHeight === lastH) stable++; else stable = 0;
      lastW = window.innerWidth; lastH = window.innerHeight;
      if ((stable >= 3 && tries >= 5) || tries > 20) {
        clearInterval(t);
        location.reload();
      }
    }, 100);
  }
});
"""


def _on_win_visible(e) -> None:
    """前端上报页面可见状态：最小化/托盘隐藏期间 False，恢复显示 True"""
    global WIN_VISIBLE
    WIN_VISIBLE = bool(e.args)
    if not WIN_VISIBLE:
        # 最小化/隐藏时把不用的物理内存页归还系统，任务管理器占用立刻下降；
        # 恢复显示后会按需自动加载回来，不影响运行
        threading.Thread(target=trim_working_set, daemon=True).start()


def trim_working_set() -> None:
    """裁剪进程工作集（Windows）：把空闲物理内存页换出到待命列表。

    只影响任务管理器显示的占用，进程私有内存不变，需要时会自动换回。
    在启动稳定后与最小化时各调用一次。
    """
    if sys.platform != 'win32':
        return
    try:
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.windll.kernel32
        k32.SetProcessWorkingSetSize.argtypes = [
            wintypes.HANDLE, ctypes.c_size_t, ctypes.c_size_t]
        k32.SetProcessWorkingSetSize(
            k32.GetCurrentProcess(), ctypes.c_size_t(-1), ctypes.c_size_t(-1))
    except Exception:  # noqa: BLE001
        pass


def _fast_notify(*args, **kwargs):
    """ui.notify 包装：普通提示 2.5 秒自动消退，错误提示（negative）保持默认 5 秒。

    窗口最小化/隐藏到托盘期间页面看不见浮动提示，此时补发一条
    Windows 系统通知，恢复后也能知道错过了什么。

    nicegui 延迟导入：PySide6 版界面不装/不加载 NiceGUI，但同样要用本模块的
    系统通知与线程异常处理，所以模块顶层不能依赖 nicegui。
    """
    from nicegui import ui  # noqa: PLC0415 - 延迟导入，Qt 版不加载 NiceGUI

    if kwargs.get('type') != 'negative' and 'timeout' not in kwargs:
        kwargs['timeout'] = 2500
    ui.notify(*args, **kwargs)
    if NATIVE and not WIN_VISIBLE:
        notify_windows('集鸡蛋铺接单助手',
                       str(args[0]) if args else '提示')


def notify_windows(title: str, message: str, launch: str = '') -> None:
    """Windows 系统通知（带提示音）。失败静默，不影响主流程。

    launch：点击通知正文触发的 URI，空串则点击无动作。
    """
    if sys.platform != 'win32':
        return
    try:
        from winotify import Notification, audio  # noqa: PLC0415 - 按需导入
        toast = Notification(
            app_id='集鸡蛋铺接单助手',
            title=short(title, 60),
            msg=short(message, 180),
            icon=str(ICON_FILE) if ICON_FILE.exists() else '',
            launch=launch or '',
        )
        try:
            toast.set_audio(audio.Default, loop=False)  # 系统默认通知提示音
        except Exception:  # noqa: BLE001
            pass  # 音效设置失败不影响通知本身
        toast.show()
    except Exception:
        pass


def _hall_keyword_filter(orders: list[dict]) -> list[dict]:
    """按设置页「大厅提醒」组合条件过滤新订单。

    三个条件（游戏多选 / 项目关键字 / 最低价格）全部为空 → 不弹任何提醒；
    设置了任意条件 → 订单需满足所有已设置的条件才提醒（游戏为包含匹配，关键字匹配订单内容，
    价格要求 recFee ≥ 最低价格）。
    """
    games = [str(g) for g in (SETTINGS.get('hall_games') or []) if str(g).strip()]
    raw_kw = str(SETTINGS.get('hall_keywords') or '').strip()
    kws = [k.lower() for k in re.split(r'[,，;；/\s]+', raw_kw) if k.strip()]
    price_raw = str(SETTINGS.get('hall_min_price') or '').strip()
    try:
        min_price = float(price_raw) if price_raw else None
    except ValueError:
        min_price = None
    if not games and not kws and min_price is None:
        return []
    matched = []
    for x in orders:
        name = str(x.get('gameName') or '')
        project = str(x.get('project') or '')
        if games and not any(
            g.lower() in name.lower() or name.lower() in g.lower() for g in games
        ):
            continue
        if kws and not any(k in project.lower() for k in kws):
            continue
        if min_price is not None:
            try:
                if float(str(x.get('recFee') or '').strip()) < min_price:
                    continue
            except (TypeError, ValueError):
                continue
        matched.append(x)
    return matched


def _notify_new_hall_orders(orders: list[dict], title: str = '大厅新订单') -> None:
    """大厅新订单通知：1 条显示详情，多条汇总（避免连环弹窗）。

    命中关键字过滤后的订单才弹窗，留空或全部被过滤则保持安静。
    通知仅作提醒，不携带任何点击动作，抢单请在界面里手动操作。
    """
    if not SETTINGS.get('hall_watch', True):
        return  # 首页抢单大厅卡片上的「提醒」开关已关闭
    orders = _hall_keyword_filter(orders)
    if not orders:
        return

    def _desc(item: dict) -> str:
        name = str(item.get('gameName') or '').strip()
        project = str(item.get('project') or '').strip()
        fee = money(item.get('recFee'))
        text = project or name or '新订单'
        if name and project:
            text = f'{name} · {text}'
        return f'{text}（¥{fee}）' if fee not in ('', '0.00') else text

    if len(orders) == 1:
        notify_windows(f'{title}（命中提醒条件）', _desc(orders[0]))
    else:
        notify_windows(f'{title} × {len(orders)}', f'{_desc(orders[0])} 等')


def notify_existing_hall_matches() -> None:
    """按当前提醒条件检查大厅现有订单，命中则弹提醒。

    供两处调用：启动后首轮轮询建立基线时、设置页保存提醒条件后。
    """
    if not SETTINGS.get('hall_watch', True):
        return  # 首页抢单大厅卡片上的「提醒」开关已关闭
    try:
        matched = _hall_keyword_filter(as_list(read_json(IOG_FILE)))
    except Exception:  # noqa: BLE001
        return
    if matched:
        _notify_new_hall_orders(matched, title='大厅已有匹配订单')
