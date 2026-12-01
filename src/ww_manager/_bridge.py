"""Progress 桥接：把 vendored ww_manager 的 rich 进度/日志事件转发给宿主 UI。

vendored 的 core.py 在两处会自建 rich Progress（下载、校验），在 pywebview 桌面
应用里没有可用的终端渲染，这里提供 BridgeProgress 实现 vendored 代码实际调用的
Progress 方法子集（add_task/update/advance/remove_task/上下文管理），把事件聚合
成 {phase, progress, speed} 后转发给模块级回调（同一时刻只有一次切换，单回调即可）。

聚合规则（对应 vendored 代码的任务命名习惯）：
- 存在 "Total Download" 任务（batch_download 的总任务）→ 阶段=下载，取其进度；
- 否则取描述以「校验」开头的任务（check_files）→ 阶段=校验，按字节合计；
- 都没有则退回全部活动任务的合计（兜底，理论上不触发）。
"""

from __future__ import annotations

import itertools
import logging
import re
import threading
import time
from collections import deque
from typing import Any, Callable, Optional

_RICH_MARKUP = re.compile(r"\[[^\]]*\]")

_callback: Optional[Callable[[dict], None]] = None
_emit_lock = threading.Lock()


def set_callback(fn: Optional[Callable[[dict], None]]) -> None:
    """设置/清除事件回调（切换开始时设置，结束后清除）。"""
    global _callback
    with _emit_lock:
        _callback = fn


def strip_markup(text: Any) -> str:
    """去掉 rich 行内标记（如 [cyan]...[/cyan]），只留可读文本。"""
    return _RICH_MARKUP.sub('', str(text or '')).strip()


def _emit(event: dict) -> None:
    fn = _callback
    if fn is not None:
        try:
            fn(event)
        except Exception:  # noqa: BLE001 - 回调异常不能打断下载线程
            pass


class BridgeProgress:
    """rich Progress 的最小桥接实现（跨线程安全）。"""

    def __init__(self) -> None:
        self._ids = itertools.count()
        self._tasks: dict[int, dict[str, Any]] = {}
        self._lock = threading.Lock()
        # 速度估算：记录 (时间, 主任务累计字节) 样本
        self._samples: deque[tuple[float, int]] = []
        self._bytes_seen = 0

    # --- rich Progress 协议子集 ---
    def __enter__(self) -> 'BridgeProgress':
        return self

    def __exit__(self, *exc: Any) -> bool:
        return False

    def add_task(self, description: str = '', total: Optional[float] = None, **fields: Any) -> int:
        task_id = next(self._ids)
        with self._lock:
            self._tasks[task_id] = {'desc': description or '', 'completed': 0, 'total': total}
        self._emit()
        return task_id

    def update(self,
               task_id: int,
               completed: Optional[float] = None,
               advance: Optional[float] = None,
               total: Optional[float] = None,
               description: Optional[str] = None,
               **fields: Any) -> None:
        with self._lock:
            task = self._tasks.get(task_id)
            if task is None:
                return
            if description is not None:
                task['desc'] = description
            if total is not None:
                task['total'] = total
            if completed is not None:
                delta = completed - task['completed']
                task['completed'] = completed
            elif advance:
                delta = advance
                task['completed'] += advance
            else:
                delta = 0
            if task['total']:
                task['completed'] = min(task['completed'], task['total'])
            if delta > 0:
                self._bytes_seen += delta
        self._emit()

    def advance(self, task_id: int, delta: float = 1) -> None:
        self.update(task_id, advance=delta)

    def remove_task(self, task_id: int) -> None:
        with self._lock:
            self._tasks.pop(task_id, None)
        self._emit()

    # --- 聚合与转发 ---
    def _primary(self) -> tuple[str, float, Optional[float]]:
        """返回 (阶段描述, 已完成字节, 总字节)。"""
        tasks = list(self._tasks.values())
        if not tasks:
            return '', 0.0, None
        total_task = next((t for t in tasks if t['desc'] == 'Total Download'), None)
        verify = [t for t in tasks if strip_markup(t['desc']).startswith(('校验', '复核'))]
        # 仅当还有在飞的文件下载任务时才算下载阶段；文件任务都结束后 Total Download
        # 可能还挂着，此时若只剩校验任务应显示校验进度
        others = [t for t in tasks if t is not total_task and t not in verify]
        if total_task is not None and others:
            return '下载游戏文件', total_task['completed'], total_task['total']
        if verify:
            done = sum(t['completed'] for t in verify)
            size = sum(t['total'] or 0 for t in verify)
            desc = max(verify, key=lambda t: t['total'] or 0)['desc']
            return strip_markup(desc).rstrip('.…'), done, (size or None)
        if total_task is not None:
            return '下载游戏文件', total_task['completed'], total_task['total']
        done = sum(t['completed'] for t in tasks)
        size = sum(t['total'] or 0 for t in tasks)
        return strip_markup(tasks[0]['desc']), done, (size or None)

    def _emit(self) -> None:
        with self._lock:
            phase, done, total = self._primary()
            now = time.monotonic()
            self._samples.append((now, self._bytes_seen))
            # 只留 2 秒内的样本，取首尾差估算速度
            while len(self._samples) > 2 and now - self._samples[0][0] > 2.0:
                self._samples.pop(0)
            speed = 0.0
            if len(self._samples) >= 2:
                dt = self._samples[-1][0] - self._samples[0][0]
                db = self._samples[-1][1] - self._samples[0][1]
                if dt > 0.2 and db > 0:
                    speed = db / dt
        ratio = (done / total) if total else 0.0
        _emit({
            'type': 'progress',
            'phase': phase,
            'progress': max(0.0, min(1.0, ratio)),
            'done': done,
            'total': total,
            'speed': speed,
        })


class BridgeLogHandler(logging.Handler):
    """把 WW_Manager 的日志记录转发成 {'type':'log'} 事件。"""

    def __init__(self) -> None:
        super().__init__(level=logging.INFO)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            line = record.getMessage()
        except Exception:  # noqa: BLE001
            return
        if line:
            _emit({'type': 'log', 'level': record.levelname, 'line': line})


def attach_log_handler() -> BridgeLogHandler:
    """把桥接日志处理器挂到 vendored 包共用的 WW_Manager logger。"""
    handler = BridgeLogHandler()
    logger = logging.getLogger('WW_Manager')
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)  # 根 logger 默认 WARNING，会拦掉 INFO 进度日志
    return handler


def detach_log_handler(handler: BridgeLogHandler) -> None:
    logger = logging.getLogger('WW_Manager')
    logger.removeHandler(handler)
    logger.setLevel(logging.NOTSET)
