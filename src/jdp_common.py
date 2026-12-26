"""集鸡蛋铺接单助手 · 基础层：路径常量、JS 片段、设置读写、JSON/格式化工具（无 UI 依赖）。"""

from __future__ import annotations

import json
import os
import sys
import threading
from pathlib import Path
from typing import Any
# --------------------------------------------------------------------------- #
# 路径与常量
# --------------------------------------------------------------------------- #
# 数据目录：可用环境变量 JDP_DATA_DIR 覆盖（run.bat 用它让源码模式与打包版共用
# D:\JidanpuApp 里的一份数据，避免两边数据分叉）；默认打包取 exe 所在目录，
# 源码取仓库根（本文件在 src\ 里，上一级就是根）
BASE_DIR = Path(os.environ.get('JDP_DATA_DIR') or (
    Path(sys.executable).resolve().parent if getattr(sys, 'frozen', False)
    else Path(__file__).resolve().parent.parent))
# 业务代码目录：打包版外置在 exe 旁的 app\（引导器已设 JDP_APP_DIR），更新包
# 只覆盖这个目录、exe 本体不动；源码模式就是 src\ 目录
APP_DIR = Path(os.environ.get('JDP_APP_DIR') or (
    BASE_DIR / 'app' if getattr(sys, 'frozen', False)
    else Path(__file__).resolve().parent))
COOKIE_FILE = BASE_DIR / 'jidanpu.json'
ORDER_FILE = BASE_DIR / 'order.json'
IOG_FILE = BASE_DIR / 'iog.json'
ORDER_EMP_FILE = BASE_DIR / 'order_emp.json'
AMOUNT_FILE = BASE_DIR / 'amount.json'
INFO_FILE = BASE_DIR / 'my_info.json'
SALARY_FILE = BASE_DIR / 'salary.json'
BILL_FILE = BASE_DIR / 'bill_summary.json'  # 在线清算汇总（最近一条打款记录）
ORDER_STAT_FILE = BASE_DIR / 'my_order_stat.json'  # 我的订单汇总（接单总价 TotalRecFee，Jidanpu_new 写入）
CRAWLER_SCRIPT = APP_DIR / 'Jidanpu.py'
IMG_SCRIPT = APP_DIR / 'get_img.py'


_JOB_HANDLE = None  # 持有 Job 句柄防 GC 关闭（关闭即全杀，见 bind_kill_on_close_job）


def bind_kill_on_close_job() -> None:
    """把当前进程绑进「句柄关闭即全杀」的 Windows Job 对象。

    主进程无论以何种方式退出（正常 / 崩溃 / os._exit / 被强杀），内核都会
    自动 TerminateProcess 掉 Job 里全部子进程——NiceGUI 原生模式的窗口
    进程、cpu_bound fork 子进程随主进程一起死，不留卡死孤儿。已处于其他
    Job（IDE 调试器等）时绑定失败静默放弃。
    """
    global _JOB_HANDLE
    if sys.platform != 'win32':
        return
    try:
        import ctypes  # noqa: PLC0415

        class _IO_COUNTERS(ctypes.Structure):
            _fields_ = [(n, ctypes.c_ulonglong) for n in (
                'ReadOperationCount', 'WriteOperationCount', 'OtherOperationCount',
                'ReadTransferCount', 'WriteTransferCount', 'OtherTransferCount')]

        class _BASIC_LIMITS(ctypes.Structure):
            _fields_ = [
                ('PerProcessUserTimeLimit', ctypes.c_longlong),
                ('PerJobUserTimeLimit', ctypes.c_longlong),
                ('LimitFlags', ctypes.c_uint32),
                ('MinimumWorkingSetSize', ctypes.c_size_t),
                ('MaximumWorkingSetSize', ctypes.c_size_t),
                ('ActiveProcessLimit', ctypes.c_uint32),
                ('Affinity', ctypes.c_size_t),
                ('PriorityClass', ctypes.c_uint32),
                ('UILimits', ctypes.c_uint32)]

        class _EXT_LIMITS(ctypes.Structure):
            _fields_ = [
                ('BasicLimitInformation', _BASIC_LIMITS),
                ('IoInfo', _IO_COUNTERS),
                ('ProcessMemoryLimit', ctypes.c_size_t),
                ('JobMemoryLimit', ctypes.c_size_t),
                ('PeakProcessMemoryUsed', ctypes.c_size_t),
                ('PeakJobMemoryUsed', ctypes.c_size_t)]

        k32 = ctypes.WinDLL('kernel32', use_last_error=True)
        hjob = k32.CreateJobObjectW(None, None)
        info = _EXT_LIMITS()
        # 0x2000 = KILL_ON_JOB_CLOSE；0x800 = SILENT_BREAKAWAY_OK（允许更新
        # 重启的 cmd 进程显式脱离 Job，否则主进程退出会连带杀掉重启链）
        info.BasicLimitInformation.LimitFlags = 0x2000 | 0x800
        if not k32.SetInformationJobObject(hjob, 9,  # JobObjectExtendedLimitInformation
                                           ctypes.byref(info), ctypes.sizeof(info)):
            return
        if not k32.AssignProcessToJobObject(hjob, k32.GetCurrentProcess()):
            return
        _JOB_HANDLE = hjob
    except Exception:  # noqa: BLE001 - 绑定失败只影响退出清场，不影响功能
        pass
IMG_DIR = BASE_DIR / 'images'                      # 订单图片根目录（get_img.py 写入）
UPLOAD_LOG_FILE = BASE_DIR / 'upload_history.json'  # 本地上传记录：orderId → [{file_key, src_name, time}]
WX_LOG_FILE = BASE_DIR / 'wx_watch_log.json'  # 微信监听日志：命中订单卡片的时间+群名+原文
SETTINGS_FILE = BASE_DIR / 'ui_settings.json'
EXPORT_DIR = BASE_DIR / 'exports'
BG_DIR = BASE_DIR / 'assets' / 'backgrounds'

# 订单号映射：orderIdView（接口展示单号）→ orderId（真实单号，业务接口用）
# 由 build_rows 在渲染表格数据时自动填充
ORDER_VIEW_MAP: dict[str, str] = {}


def img_dir_for(order_id: str) -> Path:
    """订单本地图片目录：文件夹用界面显示的订单号（orderIdView）命名。

    旧版本按真实单号命名的历史目录会在首次访问时自动改名迁移；
    单号映射不存在时退回真实单号目录。
    """
    if not order_id:
        return IMG_DIR / order_id
    view_id = next((v for v, o in ORDER_VIEW_MAP.items() if o == order_id), order_id)
    d = IMG_DIR / view_id
    if view_id != order_id:
        old = IMG_DIR / order_id
        if old.exists() and old != d:
            try:
                if not d.exists():
                    old.rename(d)  # 旧目录整体迁移
                else:
                    # 新旧目录并存：把旧目录里没有的文件挪过来，空了就删掉
                    for p in list(old.iterdir()):
                        if not (d / p.name).exists():
                            p.rename(d / p.name)
                    if not any(old.iterdir()):
                        old.rmdir()
            except OSError:
                return old  # 迁移失败退回旧目录，保证图片仍可见
    return d


def resource_path(rel: str) -> Path:
    """内嵌资源路径：打包后随 PyInstaller 解包到 _MEIPASS，源码模式在项目根目录。"""
    if getattr(sys, 'frozen', False):
        return Path(getattr(sys, '_MEIPASS', BASE_DIR)) / rel
    return BASE_DIR / rel


ICON_FILE = resource_path('assets/icon.ico')
# NiceGUI 对本地文件路径会自动注册 /favicon.ico 路由（见 nicegui/favicon.py）
FAVICON: Any = str(ICON_FILE) if ICON_FILE.exists() else '🐔'

APP_NAME = '集鸡蛋铺'
APP_VERSION = '2.0'

# ---- 前端 JS 片段 / 图片扩展名 ----
# DOM 事件委托：给所有 q-table 行绑定点击事件
# 遍历整行 td 找第一个 15+ 位纯数字（即订单号），传给 Python
ROW_CLICK_JS = '''
(function() {
    function bindRowClick() {
        const tables = document.querySelectorAll('.q-table__container');
        tables.forEach(function(container) {
            if (container.dataset.rowClickBound === '1') return;
            container.dataset.rowClickBound = '1';
            if (container.classList.contains('jdp-no-row-click')) return;
            container.addEventListener('click', function(e) {
                const tr = e.target.closest('tr');
                if (!tr) return;
                const tds = tr.querySelectorAll('td');
                for (let td of tds) {
                    const text = td.textContent.trim();
                    if (/^\\d{15,}$/.test(text)) {
                        emitEvent('jdp_order_row_click', text);
                        return;
                    }
                }
            });
        });
    }
    new MutationObserver(function() { bindRowClick(); })
        .observe(document.body, { childList: true, subtree: true });
    bindRowClick();
})();
'''

# 大厅一键抢单：按钮点击把真实单号发给 Python（确认后调 /orderAjax/RecOrderByInternal）
GRAB_JS = '''
window.__jdpGrab = function (orderId) {
    emitEvent('jdp_grab_order', String(orderId || ''));
};
'''

# 剪贴板助手：复制文本（含降级方案）与复制图片（canvas → PNG → clipboard）
CLIPBOARD_JS = '''
window.__jdpNotify = function (message, type) {
    var opts = { message: message, type: type || 'info', timeout: 1400, position: 'bottom-right' };
    try {
        if (window.Quasar && Quasar.Notify && Quasar.Notify.create) { Quasar.Notify.create(opts); return; }
    } catch (e) {}
    try {
        if (window.$q && $q.notify) { $q.notify(opts); return; }
    } catch (e) {}
    try {
        var el = document.createElement('div');
        el.textContent = message;
        el.style.cssText = 'position:fixed;bottom:18px;right:18px;' +
            'padding:8px 18px;border-radius:8px;background:' +
            (type === 'negative' ? '#c0392b' : type === 'warning' ? '#b9770e' : '#2e7d32') +
            ';color:#fff;font-size:13px;z-index:99999;box-shadow:0 4px 12px rgba(0,0,0,.4)';
        document.body.appendChild(el);
        setTimeout(function () { el.remove(); }, 1400);
    } catch (e) {}
};
window.__jdpCopy = function (text) {
    var done = function () { __jdpNotify('已复制到剪贴板', 'positive'); };
    var fail = function () { __jdpNotify('复制失败，请手动复制', 'negative'); };
    var fallback = function () {
        var ta = document.createElement('textarea');
        ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
        document.body.appendChild(ta); ta.select();
        try { document.execCommand('copy') ? done() : fail(); } catch (e) { fail(); }
        document.body.removeChild(ta);
    };
    try {
        if (navigator.clipboard && window.isSecureContext) {
            navigator.clipboard.writeText(text).then(done).catch(fallback);
        } else { fallback(); }
    } catch (e) { fallback(); }
};
window.__jdpCopyImage = function (src) {
    var msg = function (m, t) { __jdpNotify(m, t); };
    var img = new Image();
    img.crossOrigin = 'anonymous';
    img.onload = function () {
        try {
            var c = document.createElement('canvas');
            c.width = img.naturalWidth; c.height = img.naturalHeight;
            c.getContext('2d').drawImage(img, 0, 0);
            c.toBlob(function (blob) {
                if (!blob) { msg('图片复制失败', 'negative'); return; }
                navigator.clipboard.write([new ClipboardItem({ 'image/png': blob })])
                    .then(function () { msg('图片已复制到剪贴板', 'positive'); })
                    .catch(function () { msg('当前环境不支持复制图片', 'warning'); });
            }, 'image/png');
        } catch (e) { msg('当前环境不支持复制图片', 'warning'); }
    };
    img.onerror = function () { msg('图片加载失败', 'negative'); };
    img.src = src;
};
/* 全局单例悬停气泡：表格滚动容器 overflow 会裁掉单元格内渲染的气泡，
   这里挂 body 顶层 fixed 定位，事件驱动显隐（单例 DOM 不随表格刷新重建，
   不闪不裁剪）。show 用触发元素矩形定位，底部放不下时自动翻到上方。 */
window.__jdpTipShow = function (evt, text) {
    var t = evt.currentTarget || evt.target;
    text = text || t.getAttribute('data-full') || '';
    var el = document.getElementById('jdp-global-tip');
    if (!el) {
        el = document.createElement('div');
        el.id = 'jdp-global-tip';
        el.style.cssText = 'position:fixed;z-index:9999;display:none;' +
            'max-width:380px;white-space:pre-wrap;word-break:break-all;' +
            'background:rgba(24,27,35,.97);color:#e8eaf0;' +
            'border:1px solid rgba(255,255,255,.14);border-radius:8px;' +
            'padding:8px 10px;font-size:12.5px;line-height:1.5;text-align:left;' +
            'box-shadow:0 8px 24px rgba(0,0,0,.45);pointer-events:none;';
        document.body.appendChild(el);
    }
    el.textContent = text || '';
    if (!text) { el.style.display = 'none'; return; }
    var r = t.getBoundingClientRect();
    var left = r.left, top = r.bottom + 4;
    el.style.visibility = 'hidden';
    el.style.display = 'block';
    var w = el.offsetWidth, h = el.offsetHeight;
    if (left + w > window.innerWidth - 8) left = window.innerWidth - 8 - w;
    if (left < 8) left = 8;
    if (top + h > window.innerHeight - 8) top = r.top - h - 4;
    el.style.left = left + 'px';
    el.style.top = top + 'px';
    el.style.visibility = 'visible';
};
window.__jdpTipHide = function () {
    var el = document.getElementById('jdp-global-tip');
    if (el) el.style.display = 'none';
};
/* 事件委托：任何带 data-full 属性的元素悬停即显示气泡，移开即隐藏 ——
   元素无需自己绑定事件（NiceGUI 的 JS 字符串 handler 在部分元素上不触发） */
(function () {
    document.addEventListener('mouseover', function (e) {
        var t = e.target && e.target.closest ? e.target.closest('[data-full]') : null;
        if (t) { __jdpTipShow({ currentTarget: t }, ''); }
        else { __jdpTipHide(); }
    }, true);
})();
'''

# 图片文件扩展名
IMG_EXTS = {'.png', '.jpg', '.jpeg', '.webp', '.gif'}

# ---- 通用数据工具 ----
def read_json(path: Path) -> Any:
    try:
        if not path.exists() or path.stat().st_size == 0:
            return None
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def as_list(value: Any) -> list[dict]:
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    if isinstance(value, dict):
        return [value]
    return []


def to_float(value: Any) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def money(value: Any) -> str:
    return f'¥{to_float(value):,.2f}'


def short(value: Any, limit: int = 22) -> str:
    text = str(value if value not in (None, '') else '-')
    return text if len(text) <= limit else f'{text[:limit]}…'

def load_upload_history() -> dict[str, list[dict]]:
    """读取本地上传记录：orderId → [{file_key, src_name, time}]"""
    data = read_json(UPLOAD_LOG_FILE)
    return data if isinstance(data, dict) else {}


def append_upload_log(order_id: str, entries: list[dict]) -> None:
    """追加上传记录（每单最多留 200 条，避免文件无限膨胀）"""
    if not order_id or not entries:
        return
    try:
        hist = load_upload_history()
        rows = list(hist.get(order_id) or [])
        rows.extend(entries)
        hist[order_id] = rows[-200:]
        UPLOAD_LOG_FILE.write_text(
            json.dumps(hist, ensure_ascii=False, indent=1), encoding='utf-8')
    except (OSError, ValueError):
        pass  # 记录失败不影响上传结果


def prune_upload_log(order_id: str, remove_keys: set[str]) -> None:
    """删除图片后同步清理上传记录，否则残留条目会让面板误判「已上传」"""
    if not order_id or not remove_keys:
        return
    try:
        hist = load_upload_history()
        rows = [h for h in (hist.get(order_id) or [])
                if h.get('file_key') not in remove_keys]
        hist[order_id] = rows
        UPLOAD_LOG_FILE.write_text(
            json.dumps(hist, ensure_ascii=False, indent=1), encoding='utf-8')
    except (OSError, ValueError):
        pass

# ---- 界面默认值 / 登录状态 / 导航 ----
# 登录状态
LOGIN_REQUIRED = True  # 是否要求登录
LOGIN_CHECKED = False  # 是否已检查登录状态
USER_INFO = {}  # 用户信息

NAV_ITEMS = [
    ('home', '首页', 'space_dashboard'),
    ('orders', '订单管理', 'receipt_long'),
    ('private', '私单', 'folder_special'),
    ('wuwa', '鸣潮', 'sports_esports'),
    # 「我的」页与全部设置都从标题栏账号胶囊下拉进入，不再占导航栏
]

ACCENTS = [
    ('#5b8cff', '冰蓝'),
    ('#7c5cff', '星紫'),
    ('#22d3ee', '青碧'),
    ('#34d399', '翡翠'),
    ('#f5a524', '琥珀'),
    ('#f472b6', '樱粉'),
]

DEFAULT_SETTINGS: dict[str, Any] = {
    'window_style': 'frameless',   # frameless | native
    'theme': 'dark',               # dark | light
    'gitee_repo': '',              # Gitee 镜像仓库（如 lcyy456/jijidanpu），更新优先走 Gitee
    'bg_image': '',
    'bg_dim': 0.38,
    'bg_blur': 0,
    'panel_alpha': 0.35,
    'accent': '#5b8cff',
    'always_on_top': False,
    'zen_mode': False,             # 纯享模式：隐去界面内容，专心看背景图
    'hall_watch': True,            # 大厅提醒启动开关（按钮在首页抢单大厅卡片）
    'hall_games': [],              # 大厅提醒-游戏多选（空 = 不限游戏）
    'hall_keywords': '',           # 大厅提醒-项目内容关键字（空 = 不限关键字）
    'hall_min_price': '',          # 大厅提醒-最低价格（空 = 不限价格）
    # 微信群监听（独立聊天窗口截图 OCR）
    'wx_watch': False,             # 启动开关（按钮在首页微信监听日志卡片，线程常驻实时读此项）
    'wx_group': '',                # 独立聊天窗口标题关键字（群名）
    'wx_keywords': '',             # 消息关键字（任一命中，空 = 不限）
    'wx_min_price': '',            # 最低价格（消息里 80米/¥160 等，空 = 不限）
    'game_exe': '',                # 鸣潮引导程序路径（导航栏游戏启动按钮，自动查找后缓存）
    # 库街区（鸣潮）token：登录后首页「鸣潮今日」卡片显示体力/活跃度等
    'wuwa_token': '',
    'wuwa_devcode': '',            # 库街区请求设备标识（首次使用自动生成）
    'wuwa_accounts': [],           # 多账号：[{name, token}]，wuwa_token 为当前选中账号
    # 登录页「记住账号密码」：下次打开自动填充（密码 base64 混淆存储，仅防明文直读）
    'login_username': '',
    'login_password': '',
}

# 大厅提醒-游戏下拉选项（与网站 gameName 做包含匹配）
HALL_GAMES = ['鸣潮', '三角洲', '终末地', '崩坏:星穹铁道', '原神']

WEB_PREVIEW = os.environ.get('JIDANPU_WEB') == '1'
NATIVE = not WEB_PREVIEW

WINDOW_STATE = {'maximized': False}

# --------------------------------------------------------------------------- #
# 退出期线程异常静默
# --------------------------------------------------------------------------- #
# 托盘退出 → app.shutdown → os._exit 之间约 1.2 秒，后台线程（uvicorn/socketio、
# pywebview、OCR 监听、轮询器等）可能恰好撞上模块拆卸，抛出一次性的
# "Exception in thread ..." 堆栈。进程本来就以退出码 0 结束，属于无害竞态噪音；
# 这里在退出期间静默线程异常，运行期异常照常打印，不掩盖真实 bug。
SHUTTING_DOWN = False


def _thread_excepthook(args) -> None:  # noqa: ANN001 - threading.ExceptHookArgs
    if SHUTTING_DOWN:
        return  # 退出过程中的线程异常一律静默
    sys.__threading_excepthook__(args)


threading.excepthook = _thread_excepthook

# --------------------------------------------------------------------------- #
# 设置
# --------------------------------------------------------------------------- #
def load_settings() -> dict[str, Any]:
    data = dict(DEFAULT_SETTINGS)
    try:
        with open(SETTINGS_FILE, 'r', encoding='utf-8') as f:
            stored = json.load(f)
        if isinstance(stored, dict):
            data.update({k: v for k, v in stored.items() if k in DEFAULT_SETTINGS})
    except (OSError, ValueError):
        pass
    # 旧默认值迁移：用户没改过的背景压暗/卡片不透明度跟随新默认值（背景更明显、卡片更通透）
    if data.get('bg_dim') == 0.62:
        data['bg_dim'] = DEFAULT_SETTINGS['bg_dim']
    if data.get('panel_alpha') in (0.72, 0.85):
        data['panel_alpha'] = DEFAULT_SETTINGS['panel_alpha']
    if data.get('theme') not in ('dark', 'light'):
        data['theme'] = 'dark'
    data['hall_keywords'] = str(data.get('hall_keywords') or '').strip()
    games = data.get('hall_games')
    data['hall_games'] = [str(g).strip() for g in games if str(g).strip()] \
        if isinstance(games, list) else []
    data['hall_min_price'] = str(data.get('hall_min_price') or '').strip()
    return data


def save_settings() -> None:
    try:
        SETTINGS_FILE.write_text(json.dumps(SETTINGS, ensure_ascii=False, indent=2), encoding='utf-8')
    except OSError as exc:
        print(f'保存设置失败: {exc}')


SETTINGS = load_settings()
