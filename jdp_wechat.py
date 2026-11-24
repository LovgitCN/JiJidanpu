"""微信群监听：独立聊天窗口截图 OCR → 新消息过滤 → Windows 系统通知。

背景：微信 4.x（Qt 界面）关闭了 UIA 可访问性接口，无法像 3.9 那样读控件树，
因此改用「截图 + 本地 OCR」方案：

* 用户把目标群聊右键「打开独立聊天窗口」（可被遮挡，但不能最小化）；
* 后台线程每隔几秒用 PrintWindow 截窗口客户区（被遮挡也能截到内容）；
* RapidOCR（纯离线，rapidocr-onnxruntime）识别文字行；
* 与已见过的行做差集得到新消息，按 关键字 / 最低价格 过滤后弹系统通知。

说明：
* OCR 引擎懒加载：第一次真正启用监听时才 import（onnxruntime 加载约 1~2 秒）；
* 过滤条件全为空 → 不提醒（与「大厅提醒」一致的保守策略，防止刷屏）；
* 所有操作只读窗口像素，不点击、不注入，封号风险极低。
"""

from __future__ import annotations

import ctypes
import json
import re
import threading
import time
from collections import OrderedDict
from ctypes import wintypes

from jdp_common import SETTINGS, WX_LOG_FILE
from jdp_notify import notify_windows

# 轮询间隔（秒）：截图本身只要十几毫秒；OCR 前先比对截图是否变化，
# 没变化直接跳过 OCR，因此短间隔的常态 CPU 开销也很低
INTERVAL = 1.2        # 常规轮询间隔（秒）：有变化时保持较快响应
SLOW_INTERVAL = 3.0   # 空闲轮询间隔（秒）：连续多轮画面无变化时自动降速省 CPU
IDLE_TICKS = 15       # 连续无变化达到该轮数后进入空闲慢速（约 18 秒）
# 已见消息行缓存上限：超过就整体重置（重置当轮不提醒，重新建立基线）
SEEN_LIMIT = 800

WATCH_STATE: dict[str, object] = {
    'status': '未启用',   # 未启用 / 监听中 / 未找到窗口 / 引擎加载中 / 出错
    'detail': '',
    'last_alert': '',
}

# 监听日志保留条数：最新在前，防止文件无限膨胀
LOG_LIMIT = 200
LOG_KEEP_DAYS = 7  # 监听日志保留天数：超期自动清理，防止文件无限膨胀


def _entry_age_days(entry: dict) -> float | None:
    """日志条目距今天数；时间缺失或解析失败返回 None（视为不过期保留）"""
    from datetime import datetime  # noqa: PLC0415
    ts = entry.get('ts')
    if isinstance(ts, (int, float)):
        return (time.time() - ts) / 86400.0
    raw = str(entry.get('time') or '')
    for fmt in ('%Y-%m-%d %H:%M:%S', '%m-%d %H:%M:%S'):
        try:
            parsed = datetime.strptime(raw, fmt)
        except ValueError:
            continue
        if parsed.timestamp() > time.time() + 60:
            # 旧格式无年份，按当前年解析出「未来」说明跨年了，回退一年
            parsed = parsed.replace(year=parsed.year - 1)
        return (time.time() - parsed.timestamp()) / 86400.0
    return None


def _read_log() -> list[dict]:
    """直接读取日志文件（不做任何清理，供 prune / load 共用，避免互相递归）"""
    from jdp_common import as_list, read_json  # noqa: PLC0415 - 局部导入避免环
    return as_list(read_json(WX_LOG_FILE))


def prune_watch_log() -> None:
    """清理过期监听日志：只保留最近 LOG_KEEP_DAYS 天（条数上限照旧生效）"""
    try:
        entries = _read_log()
        if not entries:
            return
        kept = [e for e in entries
                if (age := _entry_age_days(e)) is None or age <= LOG_KEEP_DAYS]
        if len(kept) == len(entries):
            return  # 没有过期条目，不动文件
        WX_LOG_FILE.write_text(
            json.dumps(kept[:LOG_LIMIT], ensure_ascii=False, indent=1),
            encoding='utf-8')
    except (OSError, ValueError):
        pass  # 清理失败不影响正常使用


def load_watch_log() -> list[dict]:
    """读取监听日志（首页卡片 / 「我的」页共用），顺带做一次过期清理"""
    prune_watch_log()
    return _read_log()


def _append_log(group: str, text: str) -> None:
    """命中订单卡片时追加监听日志：时间 + 群名 + 消息原文（最新在前）"""
    try:
        prune_watch_log()
        entries = _read_log()
        entries.insert(0, {
            'time': time.strftime('%m-%d %H:%M:%S'),
            'ts': time.time(),  # 精确时间戳，供定时清理判断过期
            'group': group,
            'text': str(text)[:300],
        })
        WX_LOG_FILE.write_text(
            json.dumps(entries[:LOG_LIMIT], ensure_ascii=False, indent=1),
            encoding='utf-8')
    except (OSError, ValueError):
        pass  # 日志写失败不影响提醒


# --------------------------------------------------------------------------- #
# 设置页用的小工具
# --------------------------------------------------------------------------- #
# 窗口顶部 UI 区（标题栏 + 群公告横幅）与底部 UI 区（输入框工具栏）占整窗高度
# 的比例：这些区域的 OCR 文字不是聊天消息（群公告、按钮、输入提示等），直接丢弃。
# 新消息只会出现在消息流（中下部），截掉顶部不影响捕捉订单。
TOP_UI_RATIO = 0.12
BOTTOM_UI_RATIO = 0.08

# 界面噪音行：整行只是时间戳 / 日期 / 「N条新消息」分隔条等
_NOISE_LINE_PAT = re.compile(
    r'^(?:\d{1,2}:\d{2}'
    r'|\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?'
    r'|\d+条新(?:消息|回复)'
    r'|以上[是为]新消息'
    r'|周[一二三四五六日]\d{0,2}:?\d{0,2}'
    r'|昨天\d{1,2}:\d{2}'
    r'|今天\d{1,2}:\d{2})$')


def _is_noise_line(text: str) -> bool:
    return bool(_NOISE_LINE_PAT.match(text))


def _clean_text(text: str) -> str:
    """把混进消息块里的界面残留（「N条新消息」/ 时间戳 / 星期标签等）剔掉，只留消息内容"""
    cleaned = re.sub(
        r'\d+条新(?:消息|回复)'      # 「90条新消息」分隔条
        r'|以上[是为]新消息'         # 「以上为新消息」灰色提示
        r'|周[一二三四五六日]\s*\d{0,2}:?\d{0,2}'  # 星期标签（可能带时间）
        r'|\d{1,2}:\d{2}'            # 纯时间戳
        r'|微信', '', text)
    return cleaned.strip(' ,，;；；/')


def parse_min_price() -> float | None:
    try:
        return float(str(SETTINGS.get('wx_min_price') or '').strip())
    except ValueError:
        return None


def split_keywords() -> list[str]:
    raw = str(SETTINGS.get('wx_keywords') or '').strip()
    return [k.lower() for k in re.split(r'[,，;；/\s]+', raw) if k.strip()]


def extract_prices(text: str) -> list[float]:
    """提取消息里的价格：80米 / 160元 / 50块 / ¥120 / ￥100 等"""
    out: list[float] = []
    for m in re.finditer(r'(\d+(?:\.\d+)?)\s*(?:米|元|块)|[¥￥]\s*(\d+(?:\.\d+)?)', text):
        val = m.group(1) or m.group(2)
        try:
            out.append(float(val))
        except ValueError:
            continue
    return out


def _loose_prices(text: str) -> list[float]:
    """宽松价格候选：消息里没写单位时的兜底。

    取所有 1~4 位纯数字（忽略 QQ 号/单号等 ≥5 位长数字串）。
    群里订单价格常写在句尾裸数字（如「…日常】100」），必须靠它兜住。
    """
    out: list[float] = []
    for m in re.finditer(r'(?<!\d)\d{1,4}(?:\.\d+)?(?!\d)', text):
        try:
            out.append(float(m.group(0)))
        except ValueError:
            continue
    return out


def passes_filter(text: str) -> bool:
    """与「大厅提醒」一致的过滤语义：
    关键字和价格都为空 → 不提醒；任一已设置 → 需满足所有已设置的条件。"""
    kws = split_keywords()
    min_price = parse_min_price()
    if not kws and min_price is None:
        return False
    if kws and not any(k in text.lower() for k in kws):
        return False
    if min_price is not None:
        prices = extract_prices(text)
        if not prices:
            # 没有带单位的价格 → 用宽松候选（裸数字）兜底
            prices = _loose_prices(text)
        if not prices or max(prices) < min_price:
            return False
    return True


# --------------------------------------------------------------------------- #
# Win32：按标题关键字找微信窗口 + PrintWindow 截图
# --------------------------------------------------------------------------- #
def _find_weixin_window(title_kw: str) -> tuple[int, str, int]:
    """在 Weixin.exe 进程的顶层窗口里找标题含关键字的聊天窗口。

    返回 (hwnd, 窗口标题, 匹配总数)。标题恰好等于关键字的窗口优先——
    关键字较短时会同时匹配微信主窗口和多个聊天窗口，选错窗口就会
    把别的会话内容 OCR 进来（用户看到「识别到其他消息窗口的信息」）。
    """
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    found: list[tuple[int, str]] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def _cb(hwnd, _lp):
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0 or not user32.IsWindowVisible(hwnd):
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        if title_kw not in buf.value:
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        pbuf = ctypes.create_unicode_buffer(260)
        h = kernel32.OpenProcess(0x1000, False, pid.value)
        if h:
            size = ctypes.c_ulong(260)
            kernel32.QueryFullProcessImageNameW(h, 0, pbuf, ctypes.byref(size))
            kernel32.CloseHandle(h)
        if 'weixin' in pbuf.value.lower() or 'wechat' in pbuf.value.lower():
            found.append((hwnd, buf.value))
        return True

    user32.EnumWindows(_cb, 0)
    if not found:
        return 0, '', 0
    exact = next((item for item in found if item[1] == title_kw), None)
    chosen = exact or found[0]
    return chosen[0], chosen[1], len(found)


def _crop_message_area(img):
    """只保留消息流区域：裁掉顶部标题+公告横幅、底部输入框；左侧不裁。

    选错窗口（如微信主窗口）的问题由「精确匹配窗口标题」解决；
    左侧不再裁剪——独立聊天窗口的消息气泡从约 12% 宽度处就开始，
    裁左会把短消息（如「第二赛拉奖励拿薄 15」）拦腰切碎，OCR 残文
    匹配不上关键字/价格导致漏单。
    窗口太小就不裁，交给行级过滤兜底。
    """
    w, h = img.size
    y0 = int(h * 0.14)
    y1 = int(h * 0.90)
    if w < 220 or y1 - y0 < 120:
        return img
    return img.crop((0, y0, w, y1))


def _capture_window(hwnd: int):
    """PrintWindow 截窗口客户区，返回 PIL Image（被遮挡仍有效，最小化无效）"""
    from PIL import Image  # noqa: PLC0415 - 懒加载

    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32

    rect = wintypes.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(rect))
    w, h = rect.right, rect.bottom
    if w <= 0 or h <= 0:
        return None

    hdc = user32.GetDC(hwnd)
    mem = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    gdi32.SelectObject(mem, bmp)
    try:
        # 1=PW_CLIENTONLY 2=PW_RENDERFULLCONTENT（GPU 渲染的 Qt 窗口必须带）
        if not user32.PrintWindow(hwnd, mem, 3):
            return None

        class _BMI(ctypes.Structure):
            _fields_ = [('biSize', wintypes.DWORD), ('biWidth', ctypes.c_long),
                        ('biHeight', ctypes.c_long), ('biPlanes', wintypes.WORD),
                        ('biBitCount', wintypes.WORD), ('biCompression', wintypes.DWORD),
                        ('biSizeImage', wintypes.DWORD), ('biXPelsPerMeter', ctypes.c_long),
                        ('biYPelsPerMeter', ctypes.c_long), ('biClrUsed', wintypes.DWORD),
                        ('biClrImportant', wintypes.DWORD)]

        bmi = _BMI(ctypes.sizeof(_BMI), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
        buf = ctypes.create_string_buffer(w * h * 4)
        if not gdi32.GetDIBits(mem, bmp, 0, h, buf, ctypes.byref(bmi), 0):
            return None
        img = Image.frombuffer('RGBA', (w, h), buf.raw, 'raw', 'BGRA', 0, 1)
        return img.convert('RGB')
    finally:
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mem)
        user32.ReleaseDC(hwnd, hdc)


# --------------------------------------------------------------------------- #
# OCR
# --------------------------------------------------------------------------- #
_OCR: dict[str, object] = {'engine': None}


def _ocr_lines(img) -> list[tuple[str, float, float]]:
    """识别图片文字，按屏幕顺序返回 (归一化文本行, 行顶部y, 行底部y)"""
    import numpy as np  # noqa: PLC0415 - 懒加载

    if _OCR['engine'] is None:
        from rapidocr_onnxruntime import RapidOCR  # noqa: PLC0415
        from rapidocr_onnxruntime import utils as _rutils  # noqa: PLC0415
        # onnxruntime 默认用满所有 CPU 核心（det/cls/rec 三个会话各自开全核线程池），
        # 每次 OCR 都会把占用瞬间顶满。这里在会话创建前包一层，把推理线程
        # 限制到 2 个（互操作 1 个）——识别结果完全一致，只是稍慢一点点。
        _real_session = _rutils.InferenceSession
        _real_opts = _rutils.SessionOptions

        def _limited_session(model_path, sess_options=None, **kw):
            if sess_options is None:
                sess_options = _real_opts()
            sess_options.intra_op_num_threads = 2
            sess_options.inter_op_num_threads = 1
            return _real_session(model_path, sess_options=sess_options, **kw)

        _rutils.InferenceSession = _limited_session
        _OCR['engine'] = RapidOCR()
    result, _elapse = _OCR['engine'](np.array(img))  # type: ignore[operator]
    if not result:
        return []

    def _sort_key(item):
        box = item[0]
        return (min(p[1] for p in box), min(p[0] for p in box))

    out: list[tuple[str, float, float]] = []
    for item in sorted(result, key=_sort_key):
        text = str(item[1]).strip()
        if not text:
            continue
        text = re.sub(r'\s+', '', text)  # OCR 常插空格，归一化便于比对
        box = item[0]
        top = min(p[1] for p in box)
        bottom = max(p[1] for p in box)
        out.append((text, top, bottom))
    return out


def _group_blocks(fresh: list[tuple[str, float, float]]) -> list[str]:
    """把新出现的 OCR 行按纵向间距分组（间距大 = 不同消息），返回每块合并文本。

    同一条消息换行后行距很小；不同消息之间隔着头像/时间戳，间距明显更大。
    分块过滤避免「一条命中消息把同轮的无关消息连坐带进提醒」。
    """
    GAP = 32.0  # 行底部到下一行顶部超过该值视为新消息块
    blocks: list[list[str]] = []
    cur: list[str] = []
    prev_bottom = 0.0
    for ln, top, bottom in sorted(fresh, key=lambda x: x[1]):
        if cur and top - prev_bottom > GAP:
            blocks.append(cur)
            cur = []
        cur.append(ln)
        prev_bottom = bottom
    if cur:
        blocks.append(cur)
    return [' '.join(b) for b in blocks]


# --------------------------------------------------------------------------- #
# 监听线程
# --------------------------------------------------------------------------- #
class WeChatWatcher:
    """守护线程：轮询设置开关 → 截图 OCR → 差集出新消息 → 过滤 → 系统通知"""

    def __init__(self) -> None:
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._seen: OrderedDict[str, None] = OrderedDict()  # 持久已见行：关窗/重开窗口不丢失
        self._last_shot: tuple[int, bytes] | None = None  # (hwnd, 截图字节) 用于跳过无变化帧
        self._idle = 0  # 连续无变化轮数：达到 IDLE_TICKS 后轮询降速省 CPU

    def start(self) -> None:
        if threading.current_thread() is self._thread:
            return
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(
                target=self._run, daemon=True, name='wx-watch')
            self._thread.start()

    def _remember(self, lines: list[str]) -> None:
        for ln in lines:
            self._seen[ln] = None
        while len(self._seen) > SEEN_LIMIT:
            self._seen.popitem(last=False)

    def _run(self) -> None:
        while True:
            time.sleep(SLOW_INTERVAL if self._idle >= IDLE_TICKS else INTERVAL)
            try:
                self._tick()
            except Exception as exc:  # noqa: BLE001 - 后台线程绝不崩
                WATCH_STATE['status'] = '出错'
                WATCH_STATE['detail'] = str(exc)[:120]

    def _tick(self) -> None:
        if not SETTINGS.get('wx_watch'):
            WATCH_STATE['status'] = '未启用'
            return
        group = str(SETTINGS.get('wx_group') or '').strip()
        if not group:
            WATCH_STATE['status'] = '未配置'
            WATCH_STATE['detail'] = '填写群名关键字（需打开该群的独立聊天窗口）'
            return

        hwnd, wintitle, matches = _find_weixin_window(group)
        if not hwnd:
            # 窗口不在时只更新状态；已见缓存保留，重开窗口后继续对比，
            # 不重建基线（否则重开期间到达的新消息会被当成旧消息吞掉）
            WATCH_STATE['status'] = '未找到窗口'
            WATCH_STATE['detail'] = f'没有标题含「{group}」的微信窗口（请打开独立聊天窗口且不最小化）'
            return
        # 关键字同时匹配到多个窗口时在状态里提示，方便用户发现选错窗口的情况
        multi = f'（匹配{matches}个窗口，已选「{wintitle}」）' if matches > 1 else ''

        if _OCR['engine'] is None:
            WATCH_STATE['status'] = '引擎加载中'
            WATCH_STATE['detail'] = '首次启用需加载 OCR 模型（约 1~2 秒）'

        img = _capture_window(hwnd)
        if img is None:
            WATCH_STATE['status'] = '截图失败'
            WATCH_STATE['detail'] = '窗口可能被最小化，请恢复显示'
            return
        # 只 OCR 中间的消息流区域（裁掉左侧会话列表/标题/公告/输入框）
        img = _crop_message_area(img)

        # 截图与上一帧完全一致 → 窗口无任何变化，跳过 OCR（省 CPU）
        shot_bytes = img.tobytes()
        with self._lock:
            unchanged = self._last_shot == (hwnd, shot_bytes)
            self._last_shot = (hwnd, shot_bytes)
        if unchanged:
            self._idle += 1  # 空闲轮数累计，达到阈值后轮询自动降速
            WATCH_STATE['status'] = '监听中'
            WATCH_STATE['detail'] = '画面无变化（跳过 OCR）' + multi
            return
        self._idle = 0  # 画面有变化 → 恢复常规快节奏

        lines = _ocr_lines(img)
        # 剔除窗口顶部（标题栏+群公告横幅）与底部（输入框工具栏）的 UI 文字，
        # 以及纯时间戳 / 「N条新消息」之类的噪音行——它们不是聊天消息
        img_h = img.height
        y_top = img_h * TOP_UI_RATIO
        y_bottom = img_h * (1.0 - BOTTOM_UI_RATIO)
        lines = [(ln, t, b) for (ln, t, b) in lines
                 if y_top <= t and b <= y_bottom and not _is_noise_line(ln)]
        with self._lock:
            if not self._seen:
                # 仅首次启动（缓存为空）建立基线，当前可见内容不提醒
                self._remember([ln for ln, _t, _b in lines])
                WATCH_STATE['status'] = '监听中'
                WATCH_STATE['detail'] = f'基线 {len(lines)} 行'
                return

            fresh = [(ln, t, b) for (ln, t, b) in lines if ln not in self._seen]
            self._remember([ln for ln, _t, _b in lines])
            if len(self._seen) >= SEEN_LIMIT:
                # 缓存重置后用当前行重建，避免下轮把可见旧消息当新消息
                self._seen.clear()
                self._remember([ln for ln, _t, _b in lines])

        WATCH_STATE['status'] = '监听中'
        WATCH_STATE['detail'] = f'最近扫描 {len(lines)} 行{multi}'
        if not fresh:
            return

        # 新行按纵向间距分成消息块，逐块过滤：只有自身命中关键字+价格的块才提醒，
        # 避免同轮扫到的无关消息被命中块连坐带出
        blocks = _group_blocks(fresh)
        matched = [b for b in blocks if passes_filter(b)]
        if not matched:
            # 兜底：长消息被拆块后「关键字在上半段、价格在下半段」会双双落空，
            # 此时把本轮全部新行合并再判一次（宁可多提醒不漏单）
            union = _clean_text(' '.join(ln for ln, _t, _b in fresh))
            if passes_filter(union):
                matched = [union]
        for text in matched:
            text = _clean_text(text)  # 清掉块内残留的时间戳 / 条数提示
            if not text:
                continue
            msg = f'微信【{group}】{text[:200]}'
            WATCH_STATE['last_alert'] = msg
            _append_log(group, text)
            notify_windows('微信群新订单提醒', msg)


WX_WATCHER = WeChatWatcher()
