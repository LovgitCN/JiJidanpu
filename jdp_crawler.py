"""集鸡蛋铺接单助手 · 爬虫进程：后台运行 Jidanpu.py 并把输出喂给界面日志。"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time

from jdp_common import BASE_DIR, CRAWLER_SCRIPT
class CrawlerRunner:
    """后台运行 Jidanpu.py，把输出喂给界面日志。"""

    def __init__(self) -> None:
        self.proc: subprocess.Popen[str] | None = None
        self.lines: list[str] = []
        self.cursor = 0
        self.started_at = 0.0
        self.finished_at = 0.0
        self._lock = threading.Lock()

    @property
    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def start(self) -> tuple[bool, str]:
        if self.running:
            return False, '爬虫已在运行中'
        frozen = getattr(sys, 'frozen', False)
        if not frozen and not CRAWLER_SCRIPT.exists():
            return False, f'找不到 {CRAWLER_SCRIPT.name}'
        with self._lock:
            self.lines = []
            self.cursor = 0
        flags = 0x08000000 if os.name == 'nt' else 0  # CREATE_NO_WINDOW
        # 打包模式下爬虫由本 exe 的 --crawl 分支在子进程内执行；源码模式直接跑 Jidanpu.py
        cmd = [sys.executable, '--crawl'] if frozen else [sys.executable, '-u', str(CRAWLER_SCRIPT)]
        try:
            self.proc = subprocess.Popen(
                cmd,
                cwd=str(BASE_DIR),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding='utf-8',
                errors='replace',
                bufsize=1,
                creationflags=flags,
            )
        except OSError as exc:
            return False, f'启动失败：{exc}'
        self.started_at = time.time()
        self.finished_at = 0.0
        threading.Thread(target=self._reader, daemon=True).start()
        return True, '已启动爬虫'

    def _reader(self) -> None:
        proc = self.proc
        if proc is None or proc.stdout is None:
            return
        for line in proc.stdout:
            with self._lock:
                self.lines.append(line.rstrip())
                if len(self.lines) > 4000:
                    del self.lines[:1000]
                    self.cursor = max(0, self.cursor - 1000)
        proc.wait()
        self.finished_at = time.time()
        with self._lock:
            self.lines.append(f'[进程结束] 退出码 {proc.returncode}')

    def stop(self) -> None:
        if self.running and self.proc is not None:
            self.proc.terminate()

    def drain(self) -> list[str]:
        with self._lock:
            new = self.lines[self.cursor:]
            self.cursor = len(self.lines)
        return new


CRAWLER = CrawlerRunner()
