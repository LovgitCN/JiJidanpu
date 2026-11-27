"""集鸡蛋铺接单助手 · 鸣潮服务器切换：封装 ww_manager 的 checkout 供 UI 调用。

原理：鸣潮引导程序按游戏目录 launcherDownloadConfig.json 里的 appId 决定连哪个服。
ww_manager.WGameManager.checkout(target) 会对比源服/目标服的官方文件清单，把差异
文件恢复/下载/隔离，并改写 appId —— 效果等同 ww-cli 的命令行切换，这里把它嵌进
后台线程 + Progress 桥接，供界面轮询进度与日志。

状态模型（STATE 供 UI 定时轮询，事件回调统一写入，读侧直接拿快照）：
- running / target：当前是否在切换、目标服
- phase / progress / speed：桥接聚合出的阶段、0~1 进度、字节速度
- logs：WW_Manager 日志行（含失败详情），最多保留 400 条
- finished：True 成功 / False 失败；UI 消费后调 clear_finished() 复位
"""

from __future__ import annotations

import json
import threading
import traceback
from pathlib import Path
from typing import Any, Optional

from jdp_common import SETTINGS

from ww_manager._bridge import attach_log_handler, detach_log_handler, set_callback
from ww_manager.config import APPID_TO_SERVER
from ww_manager.core import WGameManager, WWError
from ww_manager.download import cancel_downloads

SERVER_LABELS = {'cn': '国服', 'bilibili': 'B服', 'global': '国际服'}
WW_SERVERS = tuple(SERVER_LABELS.items())  # (key, 显示名)

_MAX_LOGS = 400

STATE: dict[str, Any] = {
    'running': False,
    'target': None,
    'phase': '',
    'progress': 0.0,
    'speed': 0.0,
    'logs': [],
    'error': None,
    'finished': None,
}
_STATE_LOCK = threading.RLock()  # 可重入：finally 里持锁时还要调 _push_log


def game_folder() -> Optional[Path]:
    """游戏目录 = 已设置的引导程序（Wuthering Waves.exe）所在目录。"""
    exe = str(SETTINGS.get('game_exe') or '')
    if exe.lower().endswith('.exe'):
        path = Path(exe)
        if path.exists():
            return path.parent
    return None


def current_server() -> Optional[str]:
    """读 launcherDownloadConfig.json 的 appId 推断当前服（读不到返回 None）。"""
    folder = game_folder()
    if folder is None:
        return None
    try:
        data = json.loads((folder / 'launcherDownloadConfig.json').read_text(encoding='utf-8'))
        return APPID_TO_SERVER.get(data.get('appId'))
    except (OSError, ValueError):
        return None


def snapshot() -> dict[str, Any]:
    """UI 轮询用快照（浅拷贝 + 日志行列表拷贝）。"""
    with _STATE_LOCK:
        snap = {k: v for k, v in STATE.items()}
        snap['logs'] = list(STATE['logs'])
        return snap


def clear_finished() -> None:
    """UI 消费完 finished 事件后复位（失败日志保留在 logs 里供翻看）。"""
    with _STATE_LOCK:
        STATE['finished'] = None


def _push_log(line: str) -> None:
    with _STATE_LOCK:
        STATE['logs'].append(line)
        del STATE['logs'][:-_MAX_LOGS]


def _on_event(event: dict) -> None:
    """BridgeProgress/BridgeLogHandler 的事件回调（下载线程并发调用，串行写 STATE）。"""
    if event.get('type') == 'log':
        _push_log(str(event.get('line') or ''))
        return
    if event.get('type') == 'progress':
        with _STATE_LOCK:
            STATE['phase'] = str(event.get('phase') or '')
            STATE['progress'] = float(event.get('progress') or 0.0)
            STATE['speed'] = float(event.get('speed') or 0.0)


def cancel_switch() -> None:
    """请求中止进行中的下载（已下载的分块保留续传状态）。"""
    cancel_downloads()


def start_switch(target: str, force_sync: bool = False) -> tuple[bool, str]:
    """启动切换线程。返回 (是否成功启动, 提示消息)。"""
    if target not in SERVER_LABELS:
        return False, f'未知服务器: {target}'
    with _STATE_LOCK:
        if STATE['running']:
            return False, '已有切换任务在进行中，请等待完成'
        folder = game_folder()
        if folder is None:
            return False, ('未找到鸣潮游戏目录，请先在「启动游戏」里选择/自动定位 '
                           'Wuthering Waves.exe')
        now = current_server()
        if now == target and not force_sync:
            return False, f'当前已是{SERVER_LABELS[target]}，无需切换'
        STATE.update(running=True, target=target, phase='准备中…', progress=0.0,
                     speed=0.0, error=None, finished=None)
    threading.Thread(target=_switch_worker, args=(folder, target, force_sync),
                     daemon=True, name='ww-switch').start()
    return True, ''


def _switch_worker(folder: Path, target: str, force_sync: bool) -> None:
    handler = attach_log_handler()
    set_callback(_on_event)
    ok = False
    error: Optional[str] = None
    try:
        _push_log(f'===== 开始切换到{SERVER_LABELS[target]} =====')
        # 初始 server_type 只是兜底（checkout 内部会重新探测当前服）
        manager = WGameManager(folder, target)
        manager.checkout(target, force_sync=force_sync)
        ok = True
        _push_log(f'===== 切换完成，当前服：{SERVER_LABELS[target]} =====')
    except WWError as exc:
        error = f'[{type(exc).__name__}] {exc}'
    except KeyboardInterrupt:
        error = '已手动取消切换（已下载的分块保留，下次续传）'
    except Exception as exc:  # noqa: BLE001 - 失败必须给日志，不能静默
        error = f'[{type(exc).__name__}] {exc}\n{traceback.format_exc(limit=4)}'
    finally:
        set_callback(None)
        detach_log_handler(handler)
        with _STATE_LOCK:
            STATE['running'] = False
            STATE['finished'] = ok
            if error:
                STATE['error'] = error
                STATE['phase'] = '切换失败'
                _push_log(f'[失败] {error}')
            else:
                STATE['phase'] = '切换完成'
                STATE['progress'] = 1.0
