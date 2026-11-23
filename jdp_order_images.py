"""集鸡蛋铺接单助手 · 订单图片面板：图片展示/上传/删除/拖拽落盘与订单状态修改 UI。"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from nicegui import ui

import auth
import Jidanpu_new

from jdp_common import (
    IMG_EXTS,
    IMG_SCRIPT,
    ORDER_FILE,
    ORDER_VIEW_MAP,
    as_list,
    img_dir_for,
    load_upload_history,
    money,
    prune_upload_log,
    read_json,
    short,
)
from jdp_notify import _fast_notify
from jdp_site import (
    SITE_BASE,
    _PIC_CACHE,
    _PIC_FETCH_OK,
    _abs_img_url,
    delete_order_pic,
    fetch_remote_pic_entries,
    upload_images_to_order,
)
from jdp_widgets import empty_state
# --------------------------------------------------------------------------- #
# 订单图片面板（公共模块：首页、订单管理页共用）
# --------------------------------------------------------------------------- #

# 当前活跃的图片面板容器（由每个页面设置）
ACTIVE_IMG_PANEL = None  # type: ui.element | None
ACTIVE_ORDER_DETAIL = None  # type: ui.element | None  # 首页「订单详情」容器

def order_image_files(order_id: str) -> list[Path]:
    """列出指定订单的所有本地图片文件"""
    if not order_id:
        return []
    img_dir = img_dir_for(order_id)
    if not img_dir.exists():
        return []
    return sorted(p for p in img_dir.glob('*') if p.suffix.lower() in IMG_EXTS)

def decode_qr_text(path: Path) -> str | None:
    """识别图片中的二维码，返回解码文本；无二维码或失败返回 None"""
    try:
        from pyzbar.pyzbar import decode as qr_decode
        from PIL import Image as PILImage
        results = qr_decode(PILImage.open(path))
        if results:
            return results[0].data.decode('utf-8', 'ignore')
    except Exception:  # noqa: BLE001
        pass
    return None


def copy_order_image(order_id: str, file_name: str) -> None:
    """把订单图片复制到系统剪贴板"""
    ui.run_javascript(f'__jdpCopyImage("/jdp_images/{img_dir_for(order_id).name}/{file_name}")')


def launch_wechat() -> None:
    """通过 weixin:// 协议把微信主窗口拉到前台（未安装微信时静默忽略）"""
    try:
        os.startfile('weixin://')  # type: ignore[attr-defined]
    except (AttributeError, OSError):
        pass


def open_qr_or_copy(order_id: str, file_name: str) -> None:
    """点击图片：一律弹大图预览；若图内含二维码 → 额外自动复制图片并唤起微信
    （方便手机扫一扫进群；微信不开放 PC 外部直接进群路径，此为最可靠组合）。
    """
    path = img_dir_for(order_id) / file_name
    has_qr = decode_qr_text(path) is not None
    if has_qr:
        copy_order_image(order_id, file_name)
        launch_wechat()
        _fast_notify('二维码图片已复制、微信已唤起，手机扫一扫即可进群',
                  type='positive', position='top')
    with ui.dialog() as dlg, ui.card().classes('items-center gap-2'):
        ui.label('微信「扫一扫」识别下图二维码即可进群' if has_qr else '图片预览') \
            .classes('card-title')
        ui.image(f'/jdp_images/{img_dir_for(order_id).name}/{file_name}') \
            .style('width:420px;max-width:80vw;border-radius:8px')
        with ui.row().classes('justify-end w-full'):
            ui.button('复制图片', icon='content_copy',
                      on_click=lambda: copy_order_image(order_id, file_name)) \
                .props('flat dense').classes('btn-ghost')
            ui.button('关闭', on_click=dlg.close) \
                .props('unelevated dense').classes('btn-primary')
    dlg.open()


def _delete_many(order_id: str, file_names: list[str]) -> tuple[int, int]:
    """循环调用 DelPic 逐张删除（网站无批量接口），返回 (成功数, 失败数)。

    网站上已不存在的图（无 picID）视为仅清理本地文件。
    """
    entries = fetch_remote_pic_entries(order_id, refresh=True)
    by_name = {e['file_name']: e['pic_id'] for e in entries if e['pic_id']}
    ok = fail = 0
    for i, name in enumerate(file_names):
        pic_id = by_name.get(name)
        if pic_id:
            ok_flag, _msg = delete_order_pic(pic_id)
            if ok_flag:
                ok += 1
                local = img_dir_for(order_id) / name
                if local.exists():
                    try:
                        local.unlink()
                    except OSError:
                        pass  # 远端已删成功，本地清理失败不算整体失败
            else:
                fail += 1
        else:
            local = img_dir_for(order_id) / name
            if local.exists():
                try:
                    local.unlink()
                    ok += 1
                except OSError:
                    fail += 1
                    continue
            else:
                ok += 1
        if i < len(file_names) - 1:
            time.sleep(0.25)  # 逐张删除，避免请求过快被限流
    # 同步清理上传记录，避免删除后仍被面板误判为「已上传」
    prune_upload_log(order_id, set(file_names))
    _PIC_CACHE.pop(order_id, None)
    return ok, fail


async def batch_delete_selected(order_id: str, selected: dict, btn: Any = None) -> None:
    """删除勾选的图片：后台逐张调用网站删除接口 → 清理本地 → 刷新面板"""
    names = [n for n, c in selected.items() if c.value]
    if not names:
        _fast_notify('请先勾选左上角要删除的图片', type='warning', position='top')
        return
    if btn is not None:
        btn.disable()  # 防连点：删除进行中按钮置灰
    _fast_notify(f'开始删除 {len(names)} 张图片…', type='info', position='top')
    try:
        ok_n, fail_n = await asyncio.to_thread(_delete_many, order_id, names)
    finally:
        if btn is not None:
            btn.enable()
    if fail_n:
        _fast_notify(f'删除完成：成功 {ok_n} 张，失败 {fail_n} 张',
                  type='warning', position='top')
    else:
        _fast_notify(f'已成功删除 {ok_n} 张图片', type='positive', position='top')
    show_order_images(order_id)


def upload_pending_async(btn: Any, order_id: str, files: list[Path]) -> None:
    """一键上传未上传页的全部本地图片（后台线程，按钮置灰防连点）"""
    if not files:
        return
    btn.disable()
    _fast_notify(f'开始上传 {len(files)} 张图片…', type='info', position='top')
    result: dict[str, object] = {}

    def _work() -> None:
        try:
            result['r'] = upload_images_to_order(
                order_id, [(f.name, f.read_bytes()) for f in files])
        except Exception as exc:  # noqa: BLE001
            result['r'] = (False, f'上传失败：{exc}')

    threading.Thread(target=_work, daemon=True).start()

    def _check() -> None:
        if 'r' not in result:
            return
        t.cancel()
        btn.enable()
        ok, msg = result['r']  # type: ignore[misc]
        _fast_notify(msg, type='positive' if ok else 'negative')
        if ok:
            show_order_images(order_id)

    t = ui.timer(0.8, _check)


# 本地图片文件名格式：
#   - app 上传的 OSS 键名「数字-数字-数字-数字」→ 必然已上传
#   - 32 位十六进制 → 网站上传器和微信原图共用此格式，需结合记录/网站名单判定
_APP_KEY_NAME = re.compile(r'^\d+-\d+-\d+-\d+$')
_HEX_NAME = re.compile(r'^[0-9a-f]{32}$')


def is_uploaded_name(file_name: str, hist_src: 'set[str] | frozenset[str]' = frozenset(),
                     server_names: 'set[str] | frozenset[str]' = frozenset(),
                     site_ok: bool = False) -> bool:
    """综合判定本地图片是否已上传。

    - 网站格式名（4131-数字-数字-数字）→ 已上传
    - 32 位十六进制（微信原图同款命名）→ 出现在上传记录或网站图名单里才算已上传
    - 其余（Snipaste / 微信图片_ 等）→ 未上传
    """
    stem = file_name.rsplit('.', 1)[0].lower()
    if _APP_KEY_NAME.match(stem):
        return True
    if _HEX_NAME.match(stem):
        return file_name in hist_src or (site_ok and file_name in server_names)
    return False


# 当前图片面板的文件夹监听状态：只保留最近一次，切单时自动替换
_IMG_WATCH: dict[str, Any] = {'order': None, 'sig': '', 'gen': 0, 'timer': None}


def _img_dir_sig(order_id: str) -> str:
    """图片文件夹签名（文件名 + 修改时间），用于检测拖入/删除等变化"""
    d = img_dir_for(order_id)
    if not d.exists():
        return ''
    try:
        return '|'.join(f'{f.name}:{f.stat().st_mtime_ns}'
                        for f in sorted(d.iterdir()))
    except OSError:
        return ''


def _watch_order_images(order_id: str) -> None:
    """监听当前订单图片文件夹：拖入新图片约 2 秒后自动刷新面板"""
    _IMG_WATCH['gen'] += 1
    _IMG_WATCH['order'] = order_id
    _IMG_WATCH['sig'] = _img_dir_sig(order_id)
    old = _IMG_WATCH.get('timer')
    if old is not None:
        try:
            old.active = False  # 停掉上一单的监听，避免叠加
        except Exception:
            pass

    def _poll() -> None:
        if _IMG_WATCH['gen'] != gen:
            return  # 已被新一轮监听接管
        cur = _img_dir_sig(str(_IMG_WATCH['order'] or ''))
        if cur != _IMG_WATCH['sig']:
            _IMG_WATCH['sig'] = cur
            show_order_images(str(_IMG_WATCH['order'] or ''))

    gen = _IMG_WATCH['gen']
    _IMG_WATCH['timer'] = ui.timer(2.0, _poll)


def show_order_detail(order_id: str) -> None:
    """在首页「订单详情」卡片渲染当前选中订单的具体信息（大厅上方）。

    随图片面板联动：点击订单行、自动选中订单都会刷新这里。
    """
    global ACTIVE_ORDER_DETAIL
    box = ACTIVE_ORDER_DETAIL
    if box is None:
        return
    if box.is_deleted:
        # 容器已被清掉（切换页面后残留的旧引用）：置空防止再操作已删除元素
        ACTIVE_ORDER_DETAIL = None
        return
    box.clear()
    with box:
        if not order_id:
            empty_state('点击「我的订单」中的订单查看详情')
            return
        item = next((o for o in as_list(read_json(ORDER_FILE))
                     if str(o.get('orderId') or '') == order_id), None)
        if not item:
            empty_state('未找到订单数据')
            return
        view = str(item.get('orderIdView') or '')
        sta = str(item.get('orderSta') or '')
        sta_color = {'代练中': 'info', '待验收': 'deep-orange', '提交完成': 'deep-orange',
                     '问题单': 'negative'}.get(sta, 'grey')
        with ui.row().classes('w-full items-center justify-between q-mb-xs'):
            ui.label(short(view or order_id, 28)).classes('detail-oid')
            ui.badge(STA_DISPLAY.get(sta, sta) or '-', color=sta_color)
        rows = [
            ('游戏', ' / '.join(str(x) for x in [item.get('gameName'), item.get('gameArea'),
                                                 item.get('gameServer'), item.get('gameJob')] if x)),
            ('时长', item.get('orderHoursDescStr') or item.get('hours')),
            ('订单内容', item.get('project')),
            ('金额', money(item.get('recFee'))),
        ]
        with ui.element('div').classes('detail-rows'):
            for label, val in rows:
                if val in (None, '', '-'):
                    continue
                with ui.element('div').classes('detail-row'):
                    ui.label(label).classes('detail-label')
                    ui.label(str(val)).classes('detail-value')


def show_order_images(order_id: str) -> None:
    """在当前活跃面板里渲染图片 UI（面板容器由各页面设置 ACTIVE_IMG_PANEL）

    标题优先显示展示单号（orderIdView），业务操作用真实 order_id。
    """
    # 首页左侧「订单详情」随选中订单联动刷新
    show_order_detail(order_id)
    global ACTIVE_IMG_PANEL
    panel = ACTIVE_IMG_PANEL
    if panel is None:
        return
    if panel.is_deleted:
        # 容器已被清掉（切换页面后残留的旧引用）：置空防止再操作已删除元素
        ACTIVE_IMG_PANEL = None
        return
    view_id = next((v for v, o in ORDER_VIEW_MAP.items() if o == order_id), order_id)
    panel.clear()
    with panel:
        with ui.element('div').classes('card w-full'):
            # 勾选状态：file_name -> checkbox，供批量删除按钮读取（未上传/已上传各一份）
            selected: dict = {}
            batch_btn = None
            selected_up: dict = {}
            batch_btn_up = None

            def _sel_change_up() -> None:
                n = sum(1 for c in selected_up.values() if c.value)
                if batch_btn_up is not None:
                    batch_btn_up.set_text(f'批量删除({n})' if n else '批量删除')

            def _sel_change() -> None:
                n = sum(1 for c in selected.values() if c.value)
                if batch_btn is not None:
                    batch_btn.set_text(f'批量删除({n})' if n else '批量删除')

            # 当前订单状态（供状态下拉显示）
            cur_label = ''
            if order_id:
                cur_sta = ''
                for _o in as_list(read_json(ORDER_FILE)):
                    if str(_o.get('orderId') or '') == order_id:
                        cur_sta = str(_o.get('orderSta') or '')
                        break
                cur_label = STA_DISPLAY.get(cur_sta, cur_sta) or '待上号'

            with ui.row().classes('w-full items-center justify-between'):
                ui.label(f'订单图片 · {view_id or "未选择"}').classes('card-title')
                # 订单内容摘要：从 order.json 按单号取项目内容，悬停看全文
                if order_id:
                    try:
                        _it = next((o for o in as_list(read_json(ORDER_FILE))
                                    if str(o.get('orderId')) == order_id), None)
                    except Exception:
                        _it = None
                    _proj = str((_it or {}).get('project')
                                or (_it or {}).get('gameName') or '').strip()
                    if _proj:
                        ui.label(short(_proj, 24)).classes('muted text-xs') \
                            .tooltip(_proj)
                with ui.row().classes('items-center gap-1'):
                    if order_id:
                        def _confirm_submit(oid: str) -> None:
                            with ui.dialog() as dlg, ui.card():
                                ui.label('提交完成？').classes('card-title')
                                ui.label('订单将设为「待验收」（提交完成），请确认本单内容已全部完成。').classes('muted')
                                with ui.row().classes('w-full justify-end'):
                                    ui.button('取消', on_click=dlg.close) \
                                        .props('flat no-caps').classes('btn-ghost')
                                    ui.button('确认提交', on_click=lambda: (
                                        dlg.close(), set_order_status_async(oid, '提交完成'))) \
                                        .props('unelevated no-caps color=primary')
                            dlg.open()

                        def _ask_problem_reason(oid: str) -> None:
                            with ui.dialog() as dlg, ui.card():
                                ui.label('设为问题单').classes('card-title')
                                ui.label('网站要求问题单必须填写原因（50 字以内）。').classes('muted')
                                reason = ui.input('问题原因').classes('w-full')
                                with ui.row().classes('w-full justify-end'):
                                    ui.button('取消', on_click=dlg.close) \
                                        .props('flat no-caps').classes('btn-ghost')

                                    def _do_set() -> None:
                                        txt = (reason.value or '').strip()
                                        if not txt:
                                            _fast_notify('网站要求问题单必须填写原因', type='warning')
                                            return
                                        dlg.close()
                                        set_order_status_async(oid, '问题单', remark=txt)

                                    ui.button('确认', on_click=_do_set) \
                                        .props('unelevated no-caps color=deep-orange')
                            dlg.open()

                        def _on_sta_change(e, oid: str = order_id) -> None:
                            """下拉选择状态：先回滚显示，操作成功后面板整体重绘为新状态"""
                            val = e.value
                            sel.set_value(cur_label)
                            if val == cur_label:
                                return
                            if val == '提交完成':
                                _confirm_submit(oid)
                            elif val == '问题单':
                                _ask_problem_reason(oid)
                            else:
                                set_order_status_async(oid, val)

                        # 下拉选中值文字颜色跟随状态药丸配色（CSS 类见 .sta-select-*）
                        sta_cls = {'代练中': 'sta-select-info', '待验收': 'sta-select-hot',
                                   '提交完成': 'sta-select-hot', '问题单': 'sta-select-danger'}
                        sel = ui.select(['待上号', '代练中', '问题单', '提交完成'],
                                        value=cur_label, on_change=_on_sta_change) \
                            .props('dense outlined options-dense hide-bottom-space '
                                   'popup-content-class=sta-menu') \
                            .style('min-width:118px')
                        if cur_label in sta_cls:
                            sel.classes(sta_cls[cur_label])
                    ui.button('获取本单图片', icon='cloud_download',
                              on_click=lambda e, oid=order_id: fetch_images_async(oid, e.sender)) \
                        .props('flat dense no-caps').classes('btn-ghost')
                    ui.button('图片文件', icon='folder_open',
                              on_click=lambda oid=order_id: open_image_files_dialog(oid)) \
                        .props('flat dense no-caps').classes('btn-ghost')
            files = order_image_files(order_id)
            if not order_id:
                ui.label('点击表格中的任意订单行，查看该订单的图片').classes('muted')
            else:
                entries = fetch_remote_pic_entries(order_id)

                def _setup_drop() -> None:
                    """给「未上传」区挂 HTML5 拖拽：document 级监听，样式由 JS 注入。

                    目标元素用 .jdp-drop-target 类定位（不依赖元素 id），
                    只在「未上传」页可见时生效；拖入的图片经 base64 发回后端落盘。
                    """
                    ui.run_javascript(f'''
(function() {{
  window.__jdpDropOid = '{order_id}';
  if (window.__jdpDropReady) return;
  window.__jdpDropReady = true;
  if (!document.getElementById('jdpDropStyle')) {{
    const s = document.createElement('style');
    s.id = 'jdpDropStyle';
    s.textContent = '.jdp-drop-hover{{outline:2px dashed #5b8cff;outline-offset:-6px;'
      + 'background:rgba(91,140,255,.08)}}';
    document.head.appendChild(s);
  }}
  const target = function() {{
    if (!window.__jdpDropOid) return null;
    const els = document.querySelectorAll('.jdp-drop-target');
    for (const el of els) {{
      if (el && el.offsetParent !== null) return el;
    }}
    return null;
  }};
  const isImg = function(f) {{
    if (f.type && f.type.indexOf('image/') === 0) return true;
    return /\\.(png|jpe?g|gif|webp|bmp)$/i.test(f.name || '');
  }};
  document.addEventListener('dragenter', function(e) {{
    if (target()) e.preventDefault();
  }});
  document.addEventListener('dragover', function(e) {{
    const el = target();
    if (!el) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = 'copy';
    el.classList.add('jdp-drop-hover');
  }});
  document.addEventListener('dragleave', function(e) {{
    const el = target();
    if (el && (!e.relatedTarget || !el.contains(e.relatedTarget))) {{
      el.classList.remove('jdp-drop-hover');
    }}
  }});
  document.addEventListener('drop', async function(e) {{
    const el = target();
    if (!el) return;
    e.preventDefault();
    el.classList.remove('jdp-drop-hover');
    const fs = Array.from((e.dataTransfer && e.dataTransfer.files) || []).filter(isImg);
    if (!fs.length) return;
    const out = [];
    for (const f of fs) {{
      const data = await new Promise(function(res) {{
        const r = new FileReader();
        r.onload = function() {{ res(String(r.result).split(',')[1] || ''); }};
        r.onerror = function() {{ res(''); }};
        r.readAsDataURL(f);
      }});
      if (data) out.push({{ name: f.name, data: data }});
    }}
    if (!out.length) return;
    try {{
      const resp = await fetch('/jdp_drop_upload', {{
        method: 'POST',
        headers: {{ 'Content-Type': 'application/json' }},
        body: JSON.stringify({{ oid: window.__jdpDropOid, files: out }})
      }});
      const j = await resp.json();
      if (j.n > 0) {{
        emitEvent('jdp_drop_images', JSON.stringify({{ oid: window.__jdpDropOid, n: j.n }}));
      }} else {{
        emitEvent('jdp_drop_images', JSON.stringify({{ oid: window.__jdpDropOid, n: 0 }}));
      }}
    }} catch (err) {{
      emitEvent('jdp_drop_images', JSON.stringify({{ oid: window.__jdpDropOid, n: 0 }}));
    }}
  }});
}})();
''')

                if not files and not entries:
                    # 空面板也是拖拽目标：可直接把图片拖进来
                    with ui.element('div').classes('w-full jdp-drop-target') \
                            .style('min-height:80px'):
                        ui.label('该订单暂无图片，点右上角「获取本单图片」尝试下载，'
                                 '或直接把图片拖到此处').classes('muted')
                    _setup_drop()
                    # 空面板也保持监听：拖入新图片后自动刷新
                    _watch_order_images(order_id)
                else:
                    # 上传状态：网站格式名→已上传；hex 名（微信原图同款）查记录/网站名单；其余未上传
                    hist_src = {str(h.get('src_name'))
                                for h in load_upload_history().get(order_id) or []}
                    server_names = {e['file_name'] for e in entries}
                    site_ok = _PIC_FETCH_OK.get(order_id, False)
                    pend_files = [f for f in files
                                  if not is_uploaded_name(f.name, hist_src, server_names, site_ok)]
                    with ui.tabs().classes('w-full jdp-tabs') as panel_tabs:
                        tab_loc = ui.tab(f'未上传 ({len(pend_files)})')
                        tab_up = ui.tab(f'已上传 ({len(entries)})')
                    with ui.tab_panels(panel_tabs,
                                       value=tab_loc if pend_files else tab_up) \
                            .classes('w-full jdp-tab-panels'):
                        with ui.tab_panel(tab_loc).classes('q-pa-none jdp-drop-target'):
                            if not pend_files:
                                ui.label('没有待上传的图片，本地图已全部上传（可拖入新图片）') \
                                    .classes('muted')
                            else:
                                # 未上传页工具行：上传/全选/批量删除（随页签显示，无未传图时自动隐藏）
                                with ui.row().classes('w-full items-center justify-end gap-1'):
                                    ui.label('可把图片直接拖到本页').classes('muted text-xs')
                                    def _toggle_select_all() -> None:
                                        """全选/取消全选未上传图片（批量删除用）"""
                                        if not selected:
                                            return
                                        going_all = not all(c.value for c in selected.values())
                                        for c in selected.values():
                                            c.set_value(going_all)
                                        sel_all_btn.set_text('取消全选' if going_all else '全选')

                                    ui.button(f'上传图片({len(pend_files)})', icon='upload',
                                              on_click=lambda e, oid=order_id, ps=list(pend_files): upload_pending_async(e.sender, oid, ps)) \
                                        .props('flat dense no-caps').classes('btn-ghost')
                                    sel_all_btn = ui.button('全选', icon='select_all',
                                                            on_click=_toggle_select_all) \
                                        .props('flat dense no-caps').classes('btn-ghost')
                                    ui.button('批量删除', icon='delete_sweep',
                                              on_click=lambda e, oid=order_id: batch_delete_selected(oid, selected, e.sender)) \
                                        .props('flat dense no-caps').classes('btn-ghost')
                                with ui.element('div').classes('img-grid'):
                                    for f in pend_files:
                                        show_name = f.name if len(f.name) <= 22 else f.name[:20] + '…'
                                        tip = f'{f.name}（未上传，点击放大）'
                                        with ui.element('div').style('position:relative'):
                                            ui.image(f'/jdp_images/{img_dir_for(order_id).name}/{f.name}') \
                                                .classes('img-cell') \
                                                .tooltip(f'{tip}（点击放大/复制，左上勾选批量删除，右上删除）') \
                                                .on('click',
                                                    lambda e, fn=f.name, oid=order_id: open_qr_or_copy(oid, fn)) \
                                                .style('cursor:pointer')
                                            cb = ui.checkbox('', value=False, on_change=lambda: _sel_change()) \
                                                .props('dense dark') \
                                                .style('position:absolute;top:2px;left:2px;background:rgba(0,0,0,.55);border-radius:6px;padding:2px')
                                            selected[f.name] = cb
                                            ui.button(icon='delete',
                                                      on_click=lambda fn=f.name, oid=order_id: delete_order_image(oid, fn)) \
                                                .props('flat round size=sm color=white') \
                                                .style('position:absolute;top:2px;right:2px;background:rgba(0,0,0,.55)')
                                            ui.label(show_name).classes('img-name')
                        with ui.tab_panel(tab_up).classes('q-pa-none jdp-drop-target'):
                            if not entries:
                                ui.label('网站上没有该订单的图片').classes('muted')
                            else:
                                # 已上传页工具行：全选/批量删除（网站+本地一并删除）
                                with ui.row().classes('w-full items-center justify-end gap-1'):
                                    def _toggle_select_all_up() -> None:
                                        """全选/取消全选已上传图片（批量删除用）"""
                                        if not selected_up:
                                            return
                                        going_all = not all(c.value for c in selected_up.values())
                                        for c in selected_up.values():
                                            c.set_value(going_all)
                                        sel_all_up_btn.set_text('取消全选' if going_all else '全选')
                                        _sel_change_up()

                                    sel_all_up_btn = ui.button('全选', icon='select_all',
                                                               on_click=_toggle_select_all_up) \
                                        .props('flat dense no-caps').classes('btn-ghost')
                                    batch_btn_up = ui.button('批量删除', icon='delete_sweep',
                                                             on_click=lambda e, oid=order_id: batch_delete_selected(oid, selected_up, e.sender)) \
                                        .props('flat dense no-caps').classes('btn-ghost')
                                with ui.element('div').classes('img-grid'):
                                    for e in entries:
                                        url = _abs_img_url(e['url'])
                                        loc = next((f for f in files if f.name == e['file_name']), None)
                                        if loc:
                                            # 本地有同名副本优先用本地，加载更快且可扫码
                                            src = f'/jdp_images/{img_dir_for(order_id).name}/{loc.name}'
                                            act = (lambda e, fn=loc.name, oid=order_id:
                                                   open_qr_or_copy(oid, fn))
                                            tip = f"{e['file_name']}（已上传，点击放大/复制）"
                                        else:
                                            # 无本地副本：显示走同源代理（ORB 不拦），点击开原图
                                            src = f'/jdp_remote/{order_id}/{e["file_name"]}'
                                            act = (lambda _e, u=url:
                                                   ui.run_javascript(f"window.open('{u}', '_blank')"))
                                            tip = f"{e['file_name']}（网站图片，点击新窗口打开）"
                                        with ui.element('div').style('position:relative'):
                                            ui.image(src).classes('img-cell') \
                                                .tooltip(tip) \
                                                .on('click', act) \
                                                .style('cursor:pointer')
                                            cb_up = ui.checkbox('', value=False, on_change=lambda: _sel_change_up()) \
                                                .props('dense dark') \
                                                .style('position:absolute;top:2px;left:2px;background:rgba(0,0,0,.55);border-radius:6px;padding:2px')
                                            selected_up[e['file_name']] = cb_up
                                            # 悬停显示删除：网站+本地一并删除
                                            ui.button(icon='delete',
                                                      on_click=lambda oid=order_id, fn=e['file_name']: delete_order_image(oid, fn)) \
                                                .props('flat round size=sm color=white') \
                                                .style('position:absolute;top:2px;right:2px;background:rgba(0,0,0,.55)')
                    _setup_drop()
                # 监听该订单图片文件夹：拖入新图自动刷新未上传页
                _watch_order_images(order_id)


def _open_img_folder(order_id: str) -> None:
    """用资源管理器打开该订单的本地图片文件夹（不存在则自动创建）"""
    d = img_dir_for(order_id)
    d.mkdir(parents=True, exist_ok=True)
    os.startfile(str(d))  # type: ignore[attr-defined]

def open_image_files_dialog(order_id: str) -> None:
    """弹出「图片文件」对话框：分「已上传（网站）/ 未上传（仅本地）」两区显示。

    已上传：解析网站 PicMange 页，直接显示网站上的图片；
    未上传：本地图片中既不在网站列表、也不在本地上传记录里的文件，
    可逐张上传；弹窗内另可一键打开本地图片文件夹。
    """
    if not order_id:
        _fast_notify('请先点击订单行选择订单', type='warning')
        return
    view_id = next((v for v, o in ORDER_VIEW_MAP.items() if o == order_id), order_id)
    local_files = order_image_files(order_id)
    entries = fetch_remote_pic_entries(order_id)
    # 未上传：hex 名（微信原图同款）查记录/网站名单，其余非网站格式名都算未上传
    hist_src = {str(h.get('src_name'))
                for h in load_upload_history().get(order_id) or []}
    server_names = {e['file_name'] for e in entries}
    site_ok = _PIC_FETCH_OK.get(order_id, False)
    pending = [f for f in local_files
               if not is_uploaded_name(f.name, hist_src, server_names, site_ok)]

    with ui.dialog() as dlg, ui.card().classes('w-[720px] max-w-[92vw]'):
        with ui.row().classes('w-full items-center justify-between'):
            ui.label(f'订单图片文件 · {view_id}').classes('card-title')
            ui.button('打开文件夹', icon='folder_open',
                      on_click=lambda oid=order_id: _open_img_folder(oid)) \
                .props('flat dense no-caps').classes('btn-ghost')

        # 分类页：未上传 / 已上传（网站）
        with ui.tabs().classes('w-full jdp-tabs') as tabs_el:
            tab_local = ui.tab(f'未上传 ({len(pending)})')
            tab_remote = ui.tab(f'已上传 ({len(entries)})')
        with ui.tab_panels(tabs_el, value=tab_local).classes('w-full jdp-tab-panels'):
            with ui.tab_panel(tab_local).classes('q-pa-none'):
                if pending:
                    with ui.row().classes('w-full items-center justify-end q-pb-xs'):
                        def _upload_all(e: Any) -> None:
                            """全部上传：后台线程执行，按钮置灰防连点"""
                            btn = e.sender
                            btn.disable()
                            result: dict[str, object] = {}

                            def _work() -> None:
                                try:
                                    result['r'] = upload_images_to_order(
                                        order_id, [(f.name, f.read_bytes()) for f in pending])
                                except Exception as exc:  # noqa: BLE001
                                    result['r'] = (False, f'上传失败：{exc}')

                            threading.Thread(target=_work, daemon=True).start()

                            def _check() -> None:
                                if 'r' not in result:
                                    return
                                t.cancel()
                                btn.enable()
                                ok, msg = result['r']  # type: ignore[misc]
                                _fast_notify(msg, type='positive' if ok else 'negative')
                                if ok:
                                    dlg.close()
                                    show_order_images(order_id)
                                    open_image_files_dialog(order_id)

                            t = ui.timer(0.8, _check)

                        ui.button(f'全部上传({len(pending)})', icon='backup',
                                  on_click=_upload_all) \
                            .props('unelevated dense no-caps color=primary')

                    def _upload_one(e: Any, path: Path) -> None:
                        """单张上传：后台线程执行，按钮置灰防连点"""
                        btn = e.sender
                        btn.disable()
                        result: dict[str, object] = {}

                        def _work() -> None:
                            try:
                                result['r'] = upload_images_to_order(
                                    order_id, [(path.name, path.read_bytes())])
                            except Exception as exc:  # noqa: BLE001
                                result['r'] = (False, f'上传失败：{exc}')

                        threading.Thread(target=_work, daemon=True).start()

                        def _check() -> None:
                            if 'r' not in result:
                                return
                            t.cancel()
                            btn.enable()
                            ok, msg = result['r']  # type: ignore[misc]
                            _fast_notify(msg, type='positive' if ok else 'negative')
                            if ok:
                                dlg.close()
                                show_order_images(order_id)
                                open_image_files_dialog(order_id)

                        t = ui.timer(0.8, _check)

                    with ui.element('div').classes('img-grid w-full'):
                        for f in pending:
                            with ui.element('div').style('position:relative'):
                                ui.image(f'/jdp_images/{img_dir_for(order_id).name}/{f.name}') \
                                    .classes('img-cell') \
                                    .tooltip(f'{f.name}（未上传，点击放大）') \
                                    .on('click',
                                        lambda fn=f.name, oid=order_id: open_qr_or_copy(oid, fn)) \
                                    .style('cursor:pointer')
                                ui.button('上传', icon='upload',
                                          on_click=lambda e, p=f: _upload_one(e, p)) \
                                    .props('unelevated dense no-caps color=primary') \
                                    .style('position:absolute;bottom:4px;right:4px')
                else:
                    ui.label('本地图片均已上传（或本地暂无图片）').classes('muted')
            with ui.tab_panel(tab_remote).classes('q-pa-none'):
                if entries:
                    with ui.element('div').classes('img-grid w-full'):
                        for e in entries:
                            url = _abs_img_url(e['url'])
                            # 显示走同源代理（ORB 不拦），点击新窗口打开 OSS 原图
                            src = f'/jdp_remote/{order_id}/{e["file_name"]}'
                            ui.image(src).classes('img-cell') \
                                .tooltip(f"{e['file_name']}（网站图片，点击新窗口打开）") \
                                .on('click', lambda _e, u=url: ui.run_javascript(
                                    f"window.open('{u}', '_blank')")) \
                                .style('cursor:pointer')
                else:
                    ui.label('网站上没有该订单的图片').classes('muted')

        with ui.row().classes('w-full justify-end'):
            ui.button('关闭', on_click=dlg.close) \
                .props('unelevated dense').classes('btn-primary')
    dlg.open()


def fetch_images_async(order_id: str, btn: Any = None) -> None:
    """后台子进程运行 get_img.py 下载该订单图片，完成后刷新面板"""
    if not order_id:
        return
    if btn is not None:
        btn.disable()  # 防连点：获取进行中按钮置灰
    _fast_notify('开始获取订单图片…', type='info', position='top')
    result: dict[str, object] = {}

    def _work() -> None:
        frozen = getattr(sys, 'frozen', False)
        # 子进程保存目录用展示单号命名（orderId:保存名），网站接口仍用真实单号
        view_id = next((v for v, o in ORDER_VIEW_MAP.items() if o == order_id), '')
        arg = f'{order_id}:{view_id}' if view_id else order_id
        cmd = [sys.executable, '--fetch-img', arg] if frozen \
            else [sys.executable, str(IMG_SCRIPT), arg]
        flags = 0x08000000 if os.name == 'nt' else 0
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True,
                                  encoding='utf-8', errors='replace',
                                  creationflags=flags, timeout=180)
            result['ok'] = proc.returncode == 0
            result['msg'] = '图片获取完成' if proc.returncode == 0 \
                else f'获取失败（exit {proc.returncode}）'
        except Exception as exc:  # noqa: BLE001
            result['ok'] = False
            result['msg'] = f'获取失败：{exc}'

    threading.Thread(target=_work, daemon=True).start()

    def _check() -> None:
        if 'msg' not in result:
            return
        timer.cancel()
        if btn is not None:
            btn.enable()
        _fast_notify(str(result['msg']), type='positive' if result['ok'] else 'negative')
        show_order_images(order_id)

    timer = ui.timer(0.8, _check)


# 订单状态修改（POST /OrderAjax/SetOrderSta）
# 抓包确认：sta 参数直接传中文，网站「提交完成」实际发送的值是「待验收」
ORDER_STA_MAP = {
    '待上号': '待上号',
    '代练中': '代练中',
    '问题单': '问题单',
    '提交完成': '待验收',
}
STA_DISPLAY = {'待验收': '提交完成'}  # 订单列表里可能出现的状态值 -> 按钮文案


def set_order_status_async(order_id: str, sta_label: str, remark: str = '') -> None:
    """把订单状态改为 sta_label（按钮文案），成功后重拉我的订单刷新表格。

    协议按网站「更改订单状态」弹窗（setordersta.js）还原：
    sta=状态中文值；changeSoureType 固定 10；问题单服务端强制要求 remark。
    """
    if not order_id:
        return
    sta_value = ORDER_STA_MAP.get(sta_label, sta_label)
    _fast_notify(f'正在设为「{sta_label}」…', type='info', position='top')
    result: dict[str, object] = {}

    def _work() -> None:
        try:
            session = auth.get_auth_session()
            resp = session.post(f'{SITE_BASE}/OrderAjax/SetOrderSta',
                                data={'orderId': order_id, 'sta': sta_value,
                                      'changeSoureType': '10', 'remark': remark,
                                      'isSyncTaoBao': 'N'},
                                timeout=15)
            text = (resp.text or '').strip()
            ok = False
            try:
                payload = json.loads(text)
                if isinstance(payload, list) and payload:
                    payload = payload[0]
                if isinstance(payload, dict):
                    ok = int(payload.get('code', 0)) > 0
                    text = str(payload.get('msg') or text)
                else:
                    ok = resp.ok
            except (ValueError, TypeError):
                ok = resp.ok
            result['ok'] = ok
            result['msg'] = text or ('状态已更新' if ok else '状态更新失败')
        except Exception as exc:  # noqa: BLE001
            result['ok'] = False
            result['msg'] = f'状态更新失败：{exc}'

    threading.Thread(target=_work, daemon=True).start()

    def _check() -> None:
        if 'msg' not in result:
            return
        timer.cancel()
        if result['ok']:
            _fast_notify(f'已设为「{sta_label}」', type='positive')
            try:
                Jidanpu_new.fetch_my_orders(auth.get_auth_session())
            except Exception:  # noqa: BLE001
                pass
        else:
            _fast_notify(str(result['msg']), type='negative')
        show_order_images(order_id)

    timer = ui.timer(0.8, _check)

def delete_order_image(order_id: str, file_name: str) -> None:
    """删除一张订单图片：网站远程删除 + 本地文件删除 + 刷新面板。

    网站上找不到该图（可能只存在于本地）时仅删除本地文件。
    """
    with ui.dialog() as dlg, ui.card():
        ui.label(f'确定删除图片 {file_name} 吗？').classes('card-title')
        ui.label('将从网站上删除该图片（不可恢复），本地文件一并清理。').classes('muted')

        def _do_delete() -> None:
            dlg.close()
            entries = fetch_remote_pic_entries(order_id, refresh=True)
            target = next((e for e in entries if e['file_name'] == file_name), None)
            local = img_dir_for(order_id) / file_name
            if target is None or not target['pic_id']:
                if local.exists():
                    local.unlink()
                prune_upload_log(order_id, {file_name})
                _fast_notify('网站上未找到该图，已删除本地文件', type='warning')
                show_order_images(order_id)
                return
            ok, msg = delete_order_pic(target['pic_id'])
            if ok:
                if local.exists():
                    local.unlink()
                prune_upload_log(order_id, {file_name})
            _fast_notify(msg, type='positive' if ok else 'negative')
            show_order_images(order_id)

        with ui.row().classes('w-full justify-end'):
            ui.button('取消', on_click=dlg.close).props('flat').classes('btn-ghost')

            def _del_click(e: Any) -> None:
                e.sender.disable()  # 防连点：删除确认后按钮置灰
                _do_delete()

            ui.button('删除', icon='delete', color='negative', on_click=_del_click)

    dlg.open()


def _on_global_row_click(e) -> None:
    """全局表格行点击事件处理：从 emitEvent 取订单号字符串

    表格展示的是 orderIdView（展示单号），业务操作需要真实 orderId，
    通过 ORDER_VIEW_MAP 映射回去（映射在 build_rows 渲染数据时填充）。
    """
    view_id = str(e.args or '').strip()
    if view_id:
        show_order_images(ORDER_VIEW_MAP.get(view_id, view_id))


def _save_dropped_images(oid: str, files: list) -> int:
    """把拖入的图片（name+base64 data）解码落盘到订单图片文件夹，返回成功数。

    重名自动加 _1/_2 序号，不会覆盖已有图片。
    """
    if not oid or not files:
        return 0
    d = img_dir_for(oid)
    d.mkdir(parents=True, exist_ok=True)
    n = 0
    for f in files:
        name = os.path.basename(str(f.get('name') or 'image.png')) or 'image.png'
        data = str(f.get('data') or '')
        if not data:
            continue
        stem, ext = os.path.splitext(name)
        target = d / name
        i = 1
        while target.exists():
            target = d / f'{stem}_{i}{ext}'
            i += 1
        try:
            target.write_bytes(base64.b64decode(data))
            n += 1
        except Exception:
            pass
    return n


def _on_global_drop_images(e) -> None:
    """全局拖拽完成事件（轻量通知，图片本体走 HTTP POST /jdp_drop_upload）：
    收到后提示并刷新面板。"""
    try:
        payload = json.loads(e.args) if isinstance(e.args, str) else (e.args or {})
    except (ValueError, TypeError):
        return
    oid = str(payload.get('oid') or '')
    n = int(payload.get('n') or 0)
    if not oid:
        return
    if n:
        _fast_notify(f'已接收 {n} 张拖入图片', type='positive', position='top')
        show_order_images(oid)
    else:
        _fast_notify('拖入的图片接收失败', type='negative', position='top')
