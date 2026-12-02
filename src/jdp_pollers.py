"""集鸡蛋铺接单助手 · 后台轮询器：抢单大厅 / 我的订单定时拉取（daemon 线程，写本地 JSON）。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time

import requests

import auth
import Jidanpu_new

from jdp_common import (
    IOG_FILE,
    IMG_SCRIPT,
    ORDER_EMP_FILE,
    ORDER_FILE,
    as_list,
    read_json,
)
from jdp_notify import _notify_new_hall_orders, notify_existing_hall_matches
# --------------------------------------------------------------------------- #
# 抢单大厅后台轮询器
# --------------------------------------------------------------------------- #
class HallPoller:
    """抢单大厅后台轮询器（全局单例，daemon 线程）。

    每 INTERVAL 秒调一次 GetInternalOrderGrabbingList，结果写入 IOG_FILE。
    UI 层通过 ui.timer 读文件刷新表格，两者解耦。
    """

    INTERVAL = 15  # 秒，可按需调为 10
    GAME_NAME = '鸣潮'

    def __init__(self) -> None:
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._last_success = 0.0  # 最后一次成功时间戳
        self._last_count = 0      # 最后一次抓到的订单数

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def last_success(self) -> float:
        return self._last_success

    @property
    def last_count(self) -> int:
        return self._last_count

    def start(self) -> None:
        if self.running:
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._loop, daemon=True, name='hall-poller'
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def force_poll(self) -> bool:
        """立即执行一次获取（供 UI 手动触发）。"""
        return self._poll_once()

    def _loop(self) -> None:
        # 启动先抓一次，避免启动后空等 15 秒
        try:
            if auth.is_logged_in():
                self._poll_once()
        except Exception:
            pass
        while not self._stop.is_set():
            self._stop.wait(self.INTERVAL)
            if self._stop.is_set():
                break
            try:
                if auth.is_logged_in():
                    self._poll_once()
            except Exception:
                # 轮询失败静默吞掉，不要炸线程
                pass

    def _poll_once(self) -> bool:
        """单次获取抢单大厅，写 IOG_FILE。成功返回 True。"""
        cookies = auth.load_cookies()
        if not cookies:
            return False
        session = requests.Session()
        session.headers.update({'User-Agent': auth.USER_AGENT})
        requests.utils.add_dict_to_cookiejar(session.cookies, cookies)
        try:
            url = 'http://chengwang.jidanpu.com/OrderAjax/GetInternalOrderGrabbingList'
            r = session.get(
                url,
                params={'gameName': self.GAME_NAME, 'page': 1, 'limit': 50},
                timeout=12,
            )
            if r.status_code != 200:
                return False
            data = r.json()
            if not isinstance(data, dict):
                return False
            items = data.get('data') or []
            if not isinstance(items, list):
                items = []
            # 新订单检测：与上次轮询的本地缓存对比 orderId，新增的弹系统通知。
            # 启动后首轮（_last_success == 0）只建立基线不弹通知，避免把已有订单全当新订单
            prev_ids = {str(x.get('orderId') or '') for x in as_list(read_json(IOG_FILE))}
            fresh = [
                x for x in items
                if str(x.get('orderId') or '') and str(x.get('orderId') or '') not in prev_ids
            ]
            if self._last_success and fresh:
                _notify_new_hall_orders(fresh)
            elif not self._last_success:
                # 首轮建立基线：大厅「已存在」且命中提醒条件的订单也弹一次提醒
                # （与新订单共用过滤与点击抢单逻辑，标题区分「已有匹配订单」）
                notify_existing_hall_matches()
            # 与 Jidanpu_new.w_json 覆盖模式对齐：只写订单列表本身，
            # UI 的 as_list(read_json(IOG_FILE)) 期望的就是纯列表
            IOG_FILE.parent.mkdir(parents=True, exist_ok=True)
            tmp = IOG_FILE.with_suffix('.json.tmp')  # 先写临时文件再替换，避免 UI 读到半个文件
            tmp.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding='utf-8')
            tmp.replace(IOG_FILE)
            self._last_count = len(items)
            self._last_success = time.time()
            return True
        except Exception:
            return False


HALL_POLLER = HallPoller()


class MyOrderPoller:
    """我的订单后台轮询器（全局单例，daemon 线程）。

    每 INTERVAL 秒调 GetMyOrderList 刷新 ORDER_FILE（w_json 按 orderId 去重合并）；
    发现新订单时自动用子进程执行 get_img.py 下载订单图片。UI 层的定时器重读
    文件即可热更新表格，双方解耦。
    """

    INTERVAL = 30  # 秒

    def __init__(self) -> None:
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._known_ids: set[str] = set()
        self._last_success = 0.0  # 最后一次成功时间戳
        self._last_count = 0      # 最后一次抓到的订单数
        self._new_count = 0       # 本次会话累计发现的新订单数

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def last_success(self) -> float:
        return self._last_success

    @property
    def new_count(self) -> int:
        return self._new_count

    def start(self) -> None:
        if self.running:
            return
        self._stop.clear()
        # 启动基线：文件里已有的订单不算新订单，不回溯抓图（避免启动时大量请求）
        self._known_ids = {
            str(it.get('orderId'))
            for it in as_list(read_json(ORDER_FILE)) if it.get('orderId')
        }
        self._thread = threading.Thread(
            target=self._loop, daemon=True, name='order-poller'
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def force_poll(self) -> bool:
        """立即执行一次获取（供 UI 手动触发）。"""
        return self._poll_once()

    def _loop(self) -> None:
        # 启动先抓一次，避免启动后空等 30 秒；顺带全量刷新一次订单收入
        # （登录即更新：验收过的订单启动后几秒内自动出现在收入列表）
        try:
            if auth.is_logged_in():
                self._poll_once()
                refresh_order_emp()
        except Exception:
            pass
        rounds = 0
        while not self._stop.is_set():
            self._stop.wait(self.INTERVAL)
            if self._stop.is_set():
                break
            rounds += 1
            try:
                if auth.is_logged_in():
                    self._poll_once()
                    # 每 10 轮（约 5 分钟）自动拉最新一页收入，保持实时；
                    # 全量分页只在启动时跑，轮询里只做轻量增量
                    if rounds % 10 == 0:
                        refresh_order_emp(first_page_only=True)
            except Exception:
                # 轮询失败静默吞掉，不要炸线程
                pass

    def _new_session(self) -> requests.Session:
        session = requests.Session()
        session.headers.update({'User-Agent': auth.USER_AGENT})
        cookies = auth.load_cookies()
        if cookies:
            requests.utils.add_dict_to_cookiejar(session.cookies, cookies)
        return session

    def _download_images(self, order_id: str) -> bool:
        """子进程执行 get_img.py 下载指定订单图片（源码/打包模式统一走子进程）。"""
        frozen = getattr(sys, 'frozen', False)
        cmd = [sys.executable, '--fetch-img', order_id] if frozen \
            else [sys.executable, str(IMG_SCRIPT), order_id]
        flags = 0x08000000 if os.name == 'nt' else 0  # 隐藏子进程窗口
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True,
                                  encoding='utf-8', errors='replace',
                                  creationflags=flags, timeout=180)
            return proc.returncode == 0
        except Exception:
            return False

    def _poll_once(self) -> bool:
        """单次获取我的订单；发现新订单时自动下载图片。"""
        orders = Jidanpu_new.fetch_my_orders(self._new_session())
        if not isinstance(orders, list):
            return False
        self._last_count = len(orders)
        self._last_success = time.time()
        new_ids = [str(o.get('orderId')) for o in orders
                   if o.get('orderId') and str(o.get('orderId')) not in self._known_ids]
        self._known_ids.update(new_ids)
        for oid in new_ids:
            self._new_count += 1
            # 串行下载，单单失败不影响后续；get_img 内部已做增量跳过
            self._download_images(oid)
        return True


MY_ORDER_POLLER = MyOrderPoller()


def refresh_order_emp(first_page_only: bool = False) -> tuple[bool, str]:
    """刷新「订单收入」列表（GetMyEmp 分页，按 empId 去重合并写入）。

    取代已删除的「立即获取」全量爬虫入口：只拉收入数据（几秒），
    不跑大厅/订单/图片的全量爬虫（分钟级）。合并写入保留旧记录，
    与爬虫 w_json(file, resp, 'empId', 'data', 1) 的行为一致。

    first_page_only：轮询用轻量模式，只拉最新一页（20 条）——新验收的
    订单都在最新分页，足够保持实时；全量分页留给启动/手动刷新。
    """
    cookies = auth.load_cookies()
    if not cookies:
        return False, '未登录，请先登录'
    session = requests.Session()
    session.headers.update({'User-Agent': auth.USER_AGENT})
    requests.utils.add_dict_to_cookiejar(session.cookies, cookies)
    url = 'http://chengwang.jidanpu.com/EmpAjax/GetMyEmp'
    end = time.strftime('%Y-%m-%d')
    start = time.strftime('%Y-%m-%d', time.localtime(time.time() - 180 * 86400))
    merged: dict[str, dict] = {}
    for item in as_list(read_json(ORDER_EMP_FILE)):
        emp = str(item.get('empId') or '')
        if emp:
            merged[emp] = item
    page, count = 1, None
    while True:
        try:
            r = session.get(
                url,
                params={'gameName': '鸣潮', 'sDate': start, 'eDate': end,
                        'page': page, 'limit': 20},
                timeout=12,
            )
        except requests.RequestException as exc:
            return False, f'网络请求失败：{exc}'
        if r.status_code != 200:
            return False, f'接口返回 {r.status_code}'
        data = r.json() if isinstance(r.json(), dict) else {}
        if '请先登录' in str(data.get('msg') or ''):
            Jidanpu_new.LOGIN_EXPIRED = True
            return False, '登录已过期，请重新登录'
        items = data.get('data') or []
        if not isinstance(items, list):
            items = []
        for item in items:
            emp = str(item.get('empId') or '')
            if emp:
                merged[emp] = item
        if count is None:
            try:
                count = int(data.get('count') or 0)
            except (TypeError, ValueError):
                count = 0
        if page * 20 >= count or not items or first_page_only:
            break
        page += 1
        time.sleep(0.6)
    ORDER_EMP_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = ORDER_EMP_FILE.with_suffix('.json.tmp')  # 防止 UI 读到半个文件
    tmp.write_text(json.dumps(list(merged.values()), ensure_ascii=False, indent=2),
                   encoding='utf-8')
    tmp.replace(ORDER_EMP_FILE)
    return True, f'共 {len(merged)} 条'
