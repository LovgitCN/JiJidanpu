"""集鸡蛋铺接单助手 · 私单页：本地私有订单管理（建文件夹 + 存图）。

与平台订单无关的私活单：每单在 images/私_<名称>/ 下建一个文件夹，
图片仅存本地（支持按钮添加 / 拖拽 / 点击预览 / 复制 / 删除），不与网站交互。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import time
from typing import Any
from urllib.parse import quote

from nicegui import ui

from jdp_common import CLIPBOARD_JS, IMG_DIR, img_dir_for
from jdp_notify import _fast_notify
from jdp_order_images import _open_img_folder, order_image_files
from jdp_widgets import card_head, empty_state

PRIV_PREFIX = '私_'  # 私单文件夹统一前缀（与平台订单的纯数字目录区分开）

# 拖拽高亮样式（一次性注入）
_PRIV_DROP_STYLE = '''
if (!document.getElementById('jdpPrivDropStyle')) {
  const s = document.createElement('style');
  s.id = 'jdpPrivDropStyle';
  s.textContent = '.jdp-priv-drop-hover{outline:2px dashed #5b8cff;outline-offset:-6px;'
    + 'background:rgba(91,140,255,.08)}';
  document.head.appendChild(s);
}
'''

# 拖拽落盘监听（document 级，只注册一次；目标用 .jdp-priv-drop-target 类定位）。
# 与平台「未上传」面板同一套路：进入详情才设置 oid，返回列表置空，避免误投。
_PRIV_DROP_LISTENER_JS = '''
(function () {
  if (window.__jdpPrivDropReady) return;
  window.__jdpPrivDropReady = true;
  const target = function () {
    if (!window.__jdpPrivDropOid) return null;
    const el = document.querySelector('.jdp-priv-drop-target');
    return (el && el.offsetParent !== null) ? el : null;
  };
  const isImg = function (f) {
    if (f.type && f.type.indexOf('image/') === 0) return true;
    return /\\.(png|jpe?g|gif|webp|bmp)$/i.test(f.name || '');
  };
  document.addEventListener('dragenter', function (e) {
    if (target()) e.preventDefault();
  });
  document.addEventListener('dragover', function (e) {
    const el = target();
    if (!el) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = 'copy';
    el.classList.add('jdp-priv-drop-hover');
  });
  document.addEventListener('dragleave', function (e) {
    const el = target();
    if (el && (!e.relatedTarget || !el.contains(e.relatedTarget))) {
      el.classList.remove('jdp-priv-drop-hover');
    }
  });
  document.addEventListener('drop', async function (e) {
    const el = target();
    if (!el) return;
    e.preventDefault();
    el.classList.remove('jdp-priv-drop-hover');
    const fs = Array.from((e.dataTransfer && e.dataTransfer.files) || []).filter(isImg);
    if (!fs.length) return;
    const out = [];
    for (const f of fs) {
      const data = await new Promise(function (res) {
        const r = new FileReader();
        r.onload = function () { res(String(r.result).split(',')[1] || ''); };
        r.onerror = function () { res(''); };
        r.readAsDataURL(f);
      });
      if (data) out.push({ name: f.name, data: data });
    }
    if (!out.length) return;
    try {
      const resp = await fetch('/jdp_drop_upload', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ oid: window.__jdpPrivDropOid, files: out })
      });
      const j = await resp.json();
      emitEvent('jdp_private_drop', JSON.stringify({ oid: window.__jdpPrivDropOid, n: j.n || 0 }));
    } catch (err) {
      emitEvent('jdp_private_drop', JSON.stringify({ oid: window.__jdpPrivDropOid, n: 0 }));
    }
  });
})();
'''


def _sanitize_name(name: str) -> str:
    """私单名称清洗：去掉非法文件名字符与首尾空白"""
    return re.sub(r'[\\/:*?"<>|]', '_', str(name or '')).strip()


def _note_path(fid: str):
    """私单备注文件：存在私单文件夹内，跟随文件夹一起删除"""
    return img_dir_for(fid) / 'note.json'


def _load_note(fid: str) -> str:
    try:
        data = json.loads(_note_path(fid).read_text(encoding='utf-8'))
        return str(data.get('note') or '')
    except (OSError, ValueError):
        return ''


def _save_note(fid: str, note: str) -> None:
    try:
        _note_path(fid).write_text(
            json.dumps({'note': str(note or '')}, ensure_ascii=False),
            encoding='utf-8')
    except OSError:
        _fast_notify('备注保存失败', type='negative')


def private_orders() -> list[dict]:
    """扫描 images/私_* 文件夹，返回 [{id, name, count, latest}]（按最新图片时间倒序）"""
    items: list[dict] = []
    if not IMG_DIR.exists():
        return items
    for d in IMG_DIR.iterdir():
        if not (d.is_dir() and d.name.startswith(PRIV_PREFIX)):
            continue
        files = order_image_files(d.name)
        try:
            latest = max((f.stat().st_mtime for f in files),
                         default=d.stat().st_mtime)
        except OSError:
            latest = 0.0
        items.append({
            'id': d.name,
            'name': d.name[len(PRIV_PREFIX):],
            'count': len(files),
            'latest': latest,
            'note': _load_note(d.name),
        })
    items.sort(key=lambda x: -x['latest'])
    return items


def render_private(ctx: dict) -> None:
    """私单管理页"""
    # 页面级脚本：剪贴板助手（复制图片用）
    ui.add_body_html(f'<script>{CLIPBOARD_JS}</script>')

    state: dict[str, Any] = {'sel': None, 'q': ''}  # sel=当前打开的私单文件夹 id
    body = ui.element('div').classes('w-full')
    # 页面构建期的 client 引用：重渲染后 slot 上下文会失效，后续 JS 一律走它
    client = ui.context.client

    def _setup_drop(oid: str) -> None:
        """进入详情时激活拖拽：设置目标 oid + 注入高亮样式 + 注册 document 级监听。

        与平台「未上传」面板同一套实现：目标元素用 .jdp-priv-drop-target 类定位
        （要求可见），拖入图片 base64 POST /jdp_drop_upload 落盘后发事件刷新。
        注意：必须用构建时捕获的 client 调 run_javascript——事件处理器里
        body.clear() 重建内容后，默认 slot 上下文已失效，会抛 RuntimeError。
        """
        client.run_javascript(f'window.__jdpPrivDropOid = {json.dumps(oid)};')
        client.run_javascript(_PRIV_DROP_STYLE)
        client.run_javascript(_PRIV_DROP_LISTENER_JS)

    # ------------------------------------------------------------------ #
    # 列表视图
    # ------------------------------------------------------------------ #
    def _render_list() -> None:
        with ui.element('div').classes('card w-full'):
            card_head('私单管理', 'folder_special', '本地私有订单：每单一个文件夹，图片仅存本地')

            # 新建 + 搜索工具条
            with ui.row().classes('w-full items-center gap-2 q-mb-sm flex-wrap'):
                name_input = ui.input('私单名称，如：直播打 3.7 图') \
                    .classes('w-72').props('dense outlined dark')
                search_input = ui.input('搜索', value=state['q']) \
                    .classes('w-52').props('dense outlined dark')

                def _create() -> None:
                    name = _sanitize_name(name_input.value)
                    if not name:
                        _fast_notify('请先填写私单名称', type='warning')
                        return
                    d = IMG_DIR / (PRIV_PREFIX + name)
                    if d.exists():
                        _fast_notify('已存在同名私单，已直接打开', type='warning')
                        name_input.value = ''
                        state['sel'] = d.name
                        _rerender()
                        return
                    try:
                        d.mkdir(parents=True, exist_ok=True)
                    except OSError as exc:
                        _fast_notify(f'创建失败：{exc}', type='negative')
                        return
                    _fast_notify(f'私单「{name}」已创建', type='positive')
                    name_input.value = ''
                    state['sel'] = d.name
                    _rerender()

                def _on_search(e: Any) -> None:
                    state['q'] = str(e.value or '')
                    _refresh_grid()

                ui.button('新建私单', icon='create_new_folder', on_click=_create) \
                    .props('unelevated dense no-caps color=primary')
                search_input.on('update:model-value', _on_search)

            grid = ui.element('div').classes('pv-grid')

            def _refresh_grid() -> None:
                items = private_orders()
                q = state['q'].strip().lower()
                if q:
                    items = [it for it in items if q in it['name'].lower()]
                grid.clear()
                with grid:
                    if not items:
                        empty_state('还没有私单，先建一个吧' if not state['q']
                                    else '没有匹配的私单', 'folder_off')
                        return
                    for it in items:
                        _render_private_card(it)

            _refresh_grid()

    def _render_private_card(it: dict) -> None:
        """列表卡片：封面缩略图 + 名称 + 数量/时间 + 操作按钮"""
        fid, files = it['id'], order_image_files(it['id'])
        cover = quote(f'{fid}/{files[0].name}', safe='') if files else ''
        latest = time.strftime('%m-%d %H:%M', time.localtime(it['latest']))
        with ui.element('div').classes('pv-card'):
            if cover:
                ui.image(f'/jdp_images/{cover}').classes('pv-cover w-full') \
                    .on('click', lambda fid=fid: _open(fid))
            else:
                with ui.element('div').classes('pv-cover pv-cover-empty w-full') \
                        .on('click', lambda fid=fid: _open(fid)):
                    ui.icon('image', size='34px').classes('opacity-40')
            with ui.element('div').classes('pv-info'):
                ui.label(it['name']).classes('pv-name')
                ui.label(f"{it['count']} 张 · {latest}").classes('pv-meta')
                if it.get('note'):
                    ui.label(it['note']).classes('pv-note') \
                        .tooltip(it['note'])
            with ui.row().classes('pv-actions w-full'):
                ui.button(icon='visibility', on_click=lambda fid=fid: _open(fid)) \
                    .props('flat dense round size=13px').tooltip('查看图片')
                ui.button(icon='folder_open',
                          on_click=lambda fid=fid: _open_img_folder(fid)) \
                    .props('flat dense round size=13px').tooltip('打开文件夹')
                ui.button(icon='delete', color='negative',
                          on_click=lambda fid=fid, nm=it['name']: _confirm_delete(fid, nm)) \
                    .props('flat dense round size=13px').tooltip('删除私单')

    def _open(fid: str) -> None:
        state['sel'] = fid
        _rerender()

    def _confirm_delete(fid: str, name: str) -> None:
        with ui.dialog() as dlg, ui.card().classes('w-80'):
            ui.label(f'删除私单「{name}」？').classes('card-title')
            ui.label('文件夹及其全部图片将被永久删除，不可恢复。').classes('card-hint')
            with ui.row().classes('w-full justify-end q-mt-sm'):

                def _do() -> None:
                    dlg.close()
                    shutil.rmtree(img_dir_for(fid), ignore_errors=True)
                    _fast_notify(f'私单「{name}」已删除', type='positive')
                    state['sel'] = None
                    _rerender()

                ui.button('取消', on_click=dlg.close) \
                    .props('flat dense no-caps').classes('btn-ghost')
                ui.button('删除', icon='delete', on_click=_do) \
                    .props('unelevated dense no-caps color=negative')
        dlg.open()

    # ------------------------------------------------------------------ #
    # 详情视图（单张私单的图片库）
    # ------------------------------------------------------------------ #
    def _render_detail() -> None:
        fid = state['sel']
        files = order_image_files(fid)
        name = fid[len(PRIV_PREFIX):]
        with ui.element('div').classes('card w-full jdp-priv-drop-target'):
            # 顶栏：返回 + 标题 + 操作
            with ui.row().classes('w-full items-center justify-between q-mb-sm flex-wrap'):
                with ui.row().classes('items-center gap-2'):
                    ui.button(icon='arrow_back', on_click=_back) \
                        .props('flat dense round').tooltip('返回列表')
                    ui.label(name).classes('card-title')
                    ui.label(f'{len(files)} 张图片 · 可直接拖入图片').classes('card-hint')
                with ui.row().classes('items-center gap-2'):
                    # 隐藏上传控件：「添加图片」按钮触发系统文件选择器
                    uploader = ui.upload(multiple=True, auto_upload=True,
                                         on_upload=_on_upload) \
                        .props('accept=image/* multiple flat dense') \
                        .classes('hidden')
                    ui.button('添加图片', icon='add_photo_alternate',
                              on_click=lambda: uploader.run_method('pickFiles')) \
                        .props('unelevated dense no-caps color=primary')
                    ui.button('打开文件夹', icon='folder_open',
                              on_click=lambda: _open_img_folder(fid)) \
                        .props('flat dense no-caps').classes('btn-ghost')
                    ui.button(icon='delete', color='negative',
                              on_click=lambda: _confirm_delete(fid, name)) \
                        .props('flat dense round').tooltip('删除私单')

            # 备注：服务端防抖自动保存——停止输入 1 秒后才落盘+提示；
            # 失焦立即保存（防止退出页面前丢改动）。数据存在私单文件夹内。
            note_state: dict[str, Any] = {
                'saved': _load_note(fid), 'pending': None, 'timer': None}

            def _flush_note() -> None:
                note_state['timer'] = None
                val = note_state['pending']
                if val is None or val == note_state['saved']:
                    return
                _save_note(fid, val)
                note_state['saved'] = val
                note_state['pending'] = None
                _fast_notify('备注已保存', type='positive')

            def _on_note_change(e: Any) -> None:
                note_state['pending'] = str(e.value or '')
                if note_state['timer'] is not None:
                    note_state['timer'].cancel()
                note_state['timer'] = ui.timer(1.0, _flush_note, once=True)

            def _on_note_blur() -> None:
                if note_state['timer'] is not None:
                    note_state['timer'].cancel()
                    note_state['timer'] = None
                _flush_note()

            note_ta = ui.textarea(
                value=note_state['saved'],
                placeholder='备注：客户要求、进度、价格等…') \
                .classes('w-full pv-note-editor') \
                .props('dense outlined dark autogrow rows=2 :debounce="500"')
            note_ta.on_value_change(_on_note_change)
            note_ta.on('blur', _on_note_blur)

            if not files:
                empty_state('还没有图片：点「添加图片」或直接把图片拖进来',
                            'image_not_supported')
                return
            with ui.element('div').classes('pv-thumb-grid'):
                for f in files:
                    url = f'/jdp_images/{quote(f"{fid}/{f.name}", safe="")}'
                    with ui.element('div').classes('pv-thumb'):
                        ui.image(url).classes('w-full h-full') \
                            .on('click', lambda u=url, fn=f.name: _preview(u, fn))
                        ui.button(icon='close',
                                  on_click=lambda fn=f.name: _del_one(fn)) \
                            .props('flat dense round size=11px') \
                            .classes('pv-thumb-del').tooltip('删除')

    def _back() -> None:
        state['sel'] = None
        _rerender()

    def _on_upload(e: Any) -> None:
        """添加图片（文件选择器）：落盘到私单文件夹，重名自动加序号"""
        fid = state['sel']
        if not fid:
            return
        d = img_dir_for(fid)
        d.mkdir(parents=True, exist_ok=True)
        stem, ext = os.path.splitext(os.path.basename(str(e.name or 'image.png')))
        target = d / f'{stem}{ext}'
        i = 1
        while target.exists():
            target = d / f'{stem}_{i}{ext}'
            i += 1
        try:
            e.content.seek(0)
            target.write_bytes(e.content.read())
            _fast_notify(f'已添加 {target.name}', type='positive')
        except OSError as exc:
            _fast_notify(f'保存失败：{exc}', type='negative')
        _rerender()

    def _del_one(file_name: str) -> None:
        fid = state['sel']
        if not fid:
            return
        try:
            (img_dir_for(fid) / file_name).unlink()
            _fast_notify(f'已删除 {file_name}', type='positive')
        except OSError as exc:
            _fast_notify(f'删除失败：{exc}', type='negative')
        _rerender()

    def _preview(url: str, file_name: str) -> None:
        """点击缩略图：大图预览（可复制图片）"""
        with ui.dialog() as dlg, ui.card().classes('pv-preview-card'):
            with ui.row().classes('w-full items-center justify-between q-pb-sm'):
                ui.label(file_name).classes('card-title')
                with ui.row():
                    ui.button('复制图片', icon='content_copy',
                              on_click=lambda: ui.run_javascript(
                                  f'__jdpCopyImage("{url}")')) \
                        .props('flat dense no-caps').classes('btn-ghost')
                    ui.button(icon='close', on_click=dlg.close) \
                        .props('flat dense round')
            ui.image(url).classes('pv-preview-img')
        dlg.open()

    # 拖拽落盘事件：刷新当前详情
    def _on_private_drop(e: Any) -> None:
        try:
            payload = json.loads(e.args) if isinstance(e.args, str) else (e.args or {})
        except (ValueError, TypeError):
            return
        n = int(payload.get('n') or 0)
        if str(payload.get('oid') or '') == state['sel']:
            if n:
                _fast_notify(f'已接收 {n} 张拖入图片', type='positive', position='top')
            else:
                _fast_notify('拖入的图片接收失败', type='negative', position='top')
            _rerender()

    ui.on('jdp_private_drop', _on_private_drop)

    # ------------------------------------------------------------------ #
    # 渲染入口：详情视图激活拖拽，列表视图关闭拖拽
    # ------------------------------------------------------------------ #
    def _rerender() -> None:
        body.clear()
        with body:
            if state['sel']:
                _render_detail()
            else:
                _render_list()
        if state['sel']:
            _setup_drop(state['sel'])
        else:
            client.run_javascript('window.__jdpPrivDropOid = null;')

    _rerender()
