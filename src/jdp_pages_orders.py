"""集鸡蛋铺接单助手 · 订单管理页：左侧我的订单/抢单大厅精简列表 + 右侧图片框
+ 底部订单收入全字段表格。"""

from __future__ import annotations

import csv
import json
import os
import shutil
import threading
import time
from datetime import datetime
from typing import Any

from nicegui import ui

import jdp_order_images as _oim
from jdp_common import (
    CLIPBOARD_JS,
    EXPORT_DIR,
    IOG_FILE,
    IMG_DIR,
    ORDER_EMP_FILE,
    ORDER_FILE,
    ORDER_VIEW_MAP,
    ROW_CLICK_JS,
    as_list,
    money,
    read_json,
    short,
)
from jdp_data import (
    INCOME_SPEC,
    attach_income_settle,
    build_rows,
)
from jdp_notify import _fast_notify
from jdp_order_images import show_order_images
from jdp_pollers import HALL_POLLER, HallPoller, refresh_order_emp
from jdp_site import rec_order_internal
from jdp_widgets import card_head, empty_state, make_table, order_amount_chips

# 各数据源按哪个时间字段倒序展示（大厅保持接口原始顺序）
_TIME_FIELDS = {
    'income': ('completeTime', 'createTime'),
    'orders': ('recOrderTime',),
}


def _time_key(item: dict[str, Any], fields: tuple[str, ...]) -> datetime:
    """把记录的时间字段解析成可比较的 datetime，取最新的一个。

    接口时间形如「11-01 19:49」不带年份：先按当年解析，解析出未来日期
    则回退一年（跨年老单）。解析失败返回 datetime.min（沉底）。
    """
    now = datetime.now()
    best = datetime.min
    for field in fields:
        text = str(item.get(field) or '').strip()
        for fmt in ('%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M', '%m-%d %H:%M'):
            try:
                dt = datetime.strptime(text, fmt)
            except ValueError:
                continue
            if dt.year == 1900:
                dt = dt.replace(year=now.year)
                if dt > now:
                    dt = dt.replace(year=now.year - 1)
            if dt > best:
                best = dt
            break
    return best


def render_orders(ctx: dict[str, Any]) -> None:
    keyword = {'text': ''}
    hall_kw = {'text': ''}  # 抢单大厅独立搜索（只过滤大厅，不影响订单/收入表）

    # 左侧两个精简列表的状态（快照 + 容器引用，随骨架构建填充）
    # page/per：列表分页状态（翻页保留页码，自动刷新时 clamp 到有效范围）
    _list_state: dict[str, dict[str, Any]] = {
        'orders': {'key': 'orders', 'snap': None, 'box': None, 'count': None,
                   'chips': None, 'page': 1, 'per': 6},
        'hall': {'key': 'hall', 'snap': None, 'box': None, 'count': None,
                 'chips': None, 'page': 1, 'per': 6},
        # 本地历史订单（order_emp.json）：结算状态 + 删除，不看图
        'hist': {'key': 'hist', 'snap': None, 'box': None, 'count': None,
                 'page': 1, 'per': 6},
    }
    # 底部收入表状态（数据快照 + 表格引用，用于分页状态保留与恢复）
    _income_state: dict[str, Any] = {'sig': None, 'table': None, 'pagination': None}

    # ---------- 大厅一键抢单 ----------
    def _grab_info(order_id: str) -> dict[str, Any]:
        for item in as_list(read_json(IOG_FILE)):
            if str(item.get('orderId') or '') == order_id:
                return item
        return {}

    def _run_grab(order_id: str) -> None:
        _fast_notify('正在抢单，请稍候…', type='info', position='top')
        result: dict[str, object] = {}

        def _work() -> None:
            ok, msg = rec_order_internal(order_id)
            result['ok'] = ok
            result['msg'] = msg

        threading.Thread(target=_work, daemon=True).start()

        def _check() -> None:
            if 'msg' not in result:
                return
            timer.cancel()
            ok = bool(result['ok'])
            _fast_notify(str(result['msg']), type='positive' if ok else 'negative',
                      position='top')
            if ok:
                # 抢到的订单会从大厅消失 → 立即强刷大厅缓存，列表随自动刷新更新
                threading.Thread(target=HALL_POLLER.force_poll, daemon=True).start()

        timer = ui.timer(0.8, _check)

    def _confirm_grab(order_id: str) -> None:
        """抢单是真实业务动作，二次确认防误触"""
        info = _grab_info(order_id)
        game = str(info.get('gameName') or '-')
        project = str(info.get('project') or '-')
        fee = money(info.get('recFee')) or '-'
        with ui.dialog() as dialog, ui.card().style('min-width:320px'):
            with ui.row().classes('w-full items-center gap-2'):
                ui.icon('local_fire_department').style('color:#ff8a65;font-size:22px')
                ui.label('确认抢单？').style('font-size:15px;font-weight:600')
            ui.label(f'{game} · {project}') \
                .style('font-size:13px;opacity:.9;margin-top:2px')
            ui.label(f'价格 {fee} · 单号 {short(order_id, 26)}') \
                .style('font-size:12px;opacity:.65;margin-top:2px')
            with ui.row().classes('w-full justify-end q-mt-md'):
                ui.button('取消', on_click=dialog.close).props('flat no-caps')
                ui.button('确认抢单', icon='bolt', on_click=lambda: (dialog.close(), _run_grab(order_id))) \
                    .props('unelevated no-caps color=amber-7 text-color=dark')
        dialog.open()

    # ---------- 数据加载 ----------
    def _filtered(path, fields: tuple[str, ...], kw: str | None = None) -> list[dict]:
        items = as_list(read_json(path))
        # 默认用全局搜索框（过滤订单/收入表）；大厅传 hall_kw 走独立搜索
        text = (kw if kw is not None else keyword['text']).strip().lower()
        if text:
            items = [item for item in items
                     if any(text in str(value).lower() for value in item.values())]
        if fields:
            # 按时间倒序展示：文件按首次抓取顺序存储，新记录会追加在尾部
            items.sort(key=lambda item: _time_key(item, fields), reverse=True)
        return items

    def _goto_page(key: str, page: int) -> None:
        """翻页：清快照强制重绘（数据没变也会按新页码重建列表）"""
        state = _list_state[key]
        state['page'] = page
        state['snap'] = None
        if key == 'hist':
            _refresh_hist()
        else:
            _refresh_list(key)

    def _render_pager(key: str, pages: int) -> None:
        """列表底部分页：上一页 / 页码按钮（页数多时折叠成省略号）/ 下一页"""
        state = _list_state[key]
        cur = state['page']

        # 页码序列：页数少时全展示；多时保留首页/末页与当前页前后各 1 页，
        # 其余折叠为省略号(0)
        if pages <= 7:
            nums: list[int] = list(range(1, pages + 1))
        else:
            nums = []
            for p in range(1, pages + 1):
                if p in (1, pages) or abs(p - cur) <= 1:
                    nums.append(p)
                elif nums and nums[-1] != 0:
                    nums.append(0)

        def _pbtn(content=None, page=None, active=False,
                  disabled=False, icon=None) -> None:
            """单个分页按钮：用 div 自行渲染，避免 Quasar 按钮样式的颜色干扰"""
            cls = 'pager-btn'
            if active:
                cls += ' pager-active'
            if disabled:
                cls += ' pager-disabled'
            node = ui.element('div').classes(cls).props('role=button')
            with node:
                if icon:
                    ui.icon(icon)
                else:
                    ui.label(str(content))
            if page is not None and not disabled:
                node.on('click', lambda _e, p=page: _goto_page(key, p))

        with ui.element('div').classes('pager w-full'):
            _pbtn(page=cur - 1, disabled=cur <= 1, icon='chevron_left')
            for n in nums:
                if n == 0:
                    ui.label('…').classes('pager-gap')
                else:
                    _pbtn(n, page=n, active=(n == cur))
            _pbtn(page=cur + 1, disabled=cur >= pages, icon='chevron_right')
            if cur <= 1:
                prev.props('disable')
            if cur >= pages:
                nxt.props('disable')

    def _refresh_list(key: str) -> None:
        """重建精简列表：标题完整展示（长内容换行），每页 per 条 + 底部分页"""
        state = _list_state[key]
        if key == 'orders':
            items = _filtered(ORDER_FILE, _TIME_FIELDS['orders'])
            rows = [{
                'oid': str(o.get('orderId') or ''),
                'view': str(o.get('orderIdView') or '') or str(o.get('orderId') or ''),
                'proj': str(o.get('project') or ''),
                'fee': money(o.get('recFee')),
            } for o in items]
        else:
            items = _filtered(IOG_FILE, (), kw=hall_kw['text'])
            rows = [{
                'oid': str(i.get('orderId') or ''),
                'view': str(i.get('orderIdView') or '') or str(i.get('jionOrder') or '') or str(i.get('orderId') or ''),
                'proj': str(i.get('project') or ''),
                'fee': money(i.get('recFee')),
            } for i in items]
        # 数据快照比对：内容没变不动 DOM（点击看图等交互不被定时刷新打断）
        snap = json.dumps(rows, ensure_ascii=False, default=str)
        if snap == state['snap']:
            return
        state['snap'] = snap
        per = state['per']
        pages = max(1, (len(rows) + per - 1) // per)
        state['page'] = min(max(1, state['page']), pages)
        page_rows = rows[(state['page'] - 1) * per: state['page'] * per]
        state['count'].text = f'共 {len(rows)} 条'
        if key == 'orders':
            state['chips'].clear()
            with state['chips']:
                order_amount_chips()
        state['box'].clear()
        with state['box']:
            if not rows:
                empty_state('暂无数据' if key == 'orders' else '大厅暂时没有数据', 'inbox')
                return
            for r in page_rows:
                proj = r['proj'] or '-'
                if key == 'orders':
                    with ui.element('div').classes('list-item clickable') \
                            .on('click', lambda _e, oid=r['oid']: show_order_images(oid)):
                        with ui.element('div').classes('list-main'):
                            ui.label(proj).classes('list-title')
                            with ui.row().classes('items-center gap-2').style('flex-wrap:nowrap'):
                                ui.label(short(r['view'], 20)).classes('list-sub')
                                ui.label(r['fee']).classes('list-tag')
                else:
                    with ui.element('div').classes('list-item'):
                        with ui.element('div').classes('list-main clickable') \
                                .on('click', lambda _e, oid=r['oid']: show_order_images(oid)):
                            ui.label(proj).classes('list-title')
                            with ui.row().classes('items-center gap-2').style('flex-wrap:nowrap'):
                                ui.label(short(r['view'], 18)).classes('list-sub')
                                ui.label(r['fee']).classes('list-tag')
                        ui.button('抢单', icon='bolt',
                                  on_click=lambda _e, oid=r['oid']: _confirm_grab(oid)) \
                            .props('dense no-caps').classes('btn-ghost btn-grab')
            if pages > 1:
                _render_pager(key, pages)

    def _refresh_income() -> None:
        """重建底部收入全字段表格（数据快照比对 + 分页状态保留）"""
        items = _filtered(ORDER_EMP_FILE, _TIME_FIELDS['income'])
        attach_income_settle(items)  # 收入记录自带 settingSta，直接转可读文案
        columns, rows = build_rows(items, INCOME_SPEC, full_fields={'dlProject'})
        _income_count.text = f'共 {len(rows)} 条记录'
        sig = json.dumps(rows, ensure_ascii=False, default=str)
        if sig == _income_state['sig']:
            return
        # 数据变了才重建：先记下旧表的分页状态（rowsPerPage / page / sortBy），
        # 重建后套回去，避免定时刷新把每页行数/页码定时重置回默认值
        old_table = _income_state.get('table')
        pagination = old_table.pagination if old_table is not None else None
        _income_box.clear()
        _income_state['sig'] = sig
        with _income_box:
            if rows:
                table = make_table(columns, rows, rows_per_page=10, status_field='orderSta',
                                   tooltip_fields=['dlProject'])
                if pagination:
                    table.pagination = pagination
                _income_state['table'] = table
            else:
                _income_state['table'] = None
                empty_state('暂无数据', 'table_rows')

    def _delete_hist(vid: str, proj: str) -> None:
        """删除一条本地历史订单（二次确认；删本地图片目录 + 本地收入记录）"""
        with ui.dialog() as dlg, ui.card().style('min-width:320px'):
            with ui.row().classes('w-full items-center gap-2'):
                ui.icon('delete_outline').style('color:var(--pill-danger);font-size:22px')
                ui.label('删除这条历史订单？').style('font-size:15px;font-weight:600')
            ui.label(proj or '-') \
                .style('font-size:13px;opacity:.9;margin-top:2px')
            ui.label('将删除本地订单图片目录和收入记录，不影响平台数据') \
                .style('font-size:12px;opacity:.6;margin-top:2px')
            with ui.row().classes('w-full justify-end q-mt-md'):
                ui.button('取消', on_click=dlg.close).props('flat no-caps')
                ui.button('确认删除', icon='delete', on_click=lambda: (
                    dlg.close(), _do_delete_hist(vid))) \
                    .props('unelevated no-caps color=negative')
        dlg.open()

    def _do_delete_hist(vid: str) -> None:
        # 映射回真实单号：删收入记录要用真实单号匹配
        real = ORDER_VIEW_MAP.get(vid, vid)
        # 1) 删本地图片目录（历史订单以本地目录为准）
        d = IMG_DIR / vid
        if d.exists():
            shutil.rmtree(d, ignore_errors=True)
        # 2) 删本地收入记录
        items = as_list(read_json(ORDER_EMP_FILE))
        kept = [i for i in items
                if str(i.get('orderId') or '') != real and str(i.get('orderIdView') or '') != vid]
        if len(kept) != len(items):
            tmp = ORDER_EMP_FILE.with_suffix('.json.tmp')  # 防止 UI 读到半个文件
            tmp.write_text(json.dumps(kept, ensure_ascii=False, indent=2),
                           encoding='utf-8')
            tmp.replace(ORDER_EMP_FILE)
        _fast_notify('已删除本地订单', type='positive')
        # 强制重建历史订单列表和收入表（快照清空绕过比对）
        _list_state['hist']['snap'] = None
        _income_state['sig'] = None
        _refresh_hist()
        _refresh_income()

    def _batch_delete_settled() -> None:
        """批量删除全部已清算的历史订单（本地图片目录 + 收入记录），二次确认"""
        emp_items = as_list(read_json(ORDER_EMP_FILE))
        settled_ids = {str(i.get('orderId') or '') for i in emp_items
                       if str(i.get('settingSta') or '').strip().upper() == 'Y'}
        settled_ids.discard('')
        if not settled_ids:
            _fast_notify('没有已清算的历史订单', type='info')
            return
        # 本地图片目录里属于已清算订单的（目录名=显示单号，映射回真实单号判断）
        view2real: dict[str, str] = {}
        for o in as_list(read_json(ORDER_FILE)) + emp_items:
            v, oid = str(o.get('orderIdView') or ''), str(o.get('orderId') or '')
            if v and oid:
                view2real.setdefault(v, oid)
        for v, oid in ORDER_VIEW_MAP.items():
            view2real.setdefault(v, oid)
        target_dirs: list[str] = []
        if IMG_DIR.exists():
            for d in IMG_DIR.iterdir():
                if d.is_dir() and view2real.get(d.name, d.name) in settled_ids:
                    target_dirs.append(d.name)
        n = len(target_dirs)
        with ui.dialog() as dlg, ui.card().style('min-width:320px'):
            with ui.row().classes('w-full items-center gap-2'):
                ui.icon('delete_sweep') \
                    .style('color:var(--pill-danger);font-size:22px')
                ui.label('批量清理已清算订单？') \
                    .style('font-size:15px;font-weight:600')
            ui.label(f'共 {len(settled_ids)} 条已清算记录'
                     + (f'、{n} 个本地图片目录' if n else '（无本地图片目录）')) \
                .style('font-size:13px;opacity:.9;margin-top:2px')
            ui.label('将删除对应的本地图片目录和收入记录，不影响平台数据') \
                .style('font-size:12px;opacity:.6;margin-top:2px')
            with ui.row().classes('w-full justify-end q-mt-md'):
                ui.button('取消', on_click=dlg.close).props('flat no-caps')
                ui.button('确认清理', icon='delete_sweep',
                          on_click=lambda: (dlg.close(),
                                            _do_batch_delete(target_dirs,
                                                             settled_ids))) \
                    .props('unelevated no-caps color=negative')
        dlg.open()

    def _do_batch_delete(dirs: list[str], ids: set[str]) -> None:
        for name in dirs:
            shutil.rmtree(IMG_DIR / name, ignore_errors=True)
        items = as_list(read_json(ORDER_EMP_FILE))
        kept = [i for i in items if str(i.get('orderId') or '') not in ids]
        if len(kept) != len(items):
            tmp = ORDER_EMP_FILE.with_suffix('.json.tmp')  # 防止 UI 读到半个文件
            tmp.write_text(json.dumps(kept, ensure_ascii=False, indent=2),
                           encoding='utf-8')
            tmp.replace(ORDER_EMP_FILE)
        _fast_notify(f'已清理 {len(dirs)} 个本地目录、'
                     f'{len(items) - len(kept)} 条收入记录', type='positive')
        _list_state['hist']['snap'] = None
        _income_state['sig'] = None
        _refresh_hist()
        _refresh_income()

    def _open_hist_dir(vid: str) -> None:
        """在资源管理器中打开该订单的本地图片目录"""
        d = IMG_DIR / vid
        if d.exists():
            os.startfile(str(d))  # noqa: S606 - Windows 打开文件夹
        else:
            _fast_notify('目录不存在（可能已删除）', type='warning')

    def _refresh_hist() -> None:
        """本地历史订单：以本地图片目录为准（目录名=显示单号，接过的单才有目录），
        再与本地记录校验结算状态（收入记录 settingSta），分页展示。"""
        state = _list_state['hist']
        if state['box'] is None:
            return  # 骨架还没建好（异常时序保护）
        # 1) 本地图片目录 = 接单历史（按目录修改时间倒序，最近接的在前）
        # 排除「私_」前缀目录——私单与平台订单无关，由用户在私单页自己管理
        try:
            dirs = sorted((d for d in IMG_DIR.iterdir()
                           if d.is_dir() and not d.name.startswith('私_')),
                          key=lambda d: d.stat().st_mtime, reverse=True) \
                if IMG_DIR.exists() else []
        except OSError:
            dirs = []
        # 2) 校验数据：收入记录（结算状态/项目/价格）+ 我的订单（项目/价格兜底）
        emp_map: dict[str, dict] = {}
        for i in as_list(read_json(ORDER_EMP_FILE)):
            oid = str(i.get('orderId') or '')
            if oid:
                emp_map.setdefault(oid, i)
        order_map = {str(o.get('orderId') or ''): o
                     for o in as_list(read_json(ORDER_FILE))}
        # 显示单号 → 真实单号：直接从本地记录构建（运行时 ORDER_VIEW_MAP 可能
        # 还没填充齐，进程刚启动时尤其如此），内存映射只作补充
        view2real: dict[str, str] = {}
        for o in list(order_map.values()) + list(emp_map.values()):
            v, oid = str(o.get('orderIdView') or ''), str(o.get('orderId') or '')
            if v and oid:
                view2real.setdefault(v, oid)
        for v, oid in ORDER_VIEW_MAP.items():
            view2real.setdefault(v, oid)
        rows = []
        for d in dirs:
            vid = d.name
            oid = view2real.get(vid, vid)
            emp = emp_map.get(oid) or {}
            order = order_map.get(oid) or {}
            sta = str(emp.get('settingSta') or '').strip().upper()
            settle = '已清算' if sta == 'Y' else '未清算' if sta == 'N' else '无记录'
            proj = (str(emp.get('dlProject') or '') or str(emp.get('project') or '')
                    or str(order.get('project') or ''))
            fee_raw = emp.get('recFee') or order.get('recFee')
            rows.append({
                'vid': vid,
                'proj': proj or '-',
                'view': vid,
                'fee': money(fee_raw) if fee_raw else '-',
                'settle': settle,
            })
        snap = json.dumps(rows, ensure_ascii=False, default=str)
        if snap == state['snap']:
            return
        state['snap'] = snap
        per = state['per']
        pages = max(1, (len(rows) + per - 1) // per)
        state['page'] = min(max(1, state['page']), pages)
        page_rows = rows[(state['page'] - 1) * per: state['page'] * per]
        state['count'].text = f'共 {len(rows)} 条'
        state['box'].clear()
        with state['box']:
            if not rows:
                empty_state('本地还没有订单图片目录', 'history')
                return
            for r in page_rows:
                pill = {'已清算': 'ok', '未清算': 'warn'}.get(r['settle'], 'info')
                # 整行按结算状态染色：已清算绿 / 未清算黄 / 无记录蓝，一眼分辨
                with ui.element('div').classes(f'list-item hist-{pill}'):
                    with ui.element('div').classes('list-main'):
                        ui.label(r['proj'] or '-').classes('list-title')
                        with ui.row().classes('items-center gap-2') \
                                .style('flex-wrap:nowrap'):
                            ui.label(short(r['view'], 20)).classes('list-sub hist-mono')
                            ui.label(r['settle']) \
                                .classes(f'status-pill {pill}') \
                                .style('font-size:11.5px;flex:none')
                            ui.label(r['fee']).classes('list-tag')
                    ui.button('打开', icon='folder_open',
                              on_click=lambda _e, v=r['vid']: _open_hist_dir(v)) \
                        .props('dense no-caps').classes('btn-ghost btn-grab')
                    ui.button('删除', icon='delete_outline',
                              on_click=lambda _e, v=r['vid'], p=r['proj']:
                              _delete_hist(v, p)) \
                        .props('dense no-caps').classes('btn-ghost btn-grab btn-del')
            if pages > 1:
                _render_pager('hist', pages)

    def refresh_all() -> None:
        _refresh_list('orders')
        _refresh_list('hall')
        _refresh_income()
        _refresh_hist()

    def on_search(event) -> None:
        keyword['text'] = event.value or ''
        refresh_all()

    def _update_income_now() -> None:
        """拉取最新订单收入（后台线程 + 轮询取回，NiceGUI 槽位不跨线程）"""
        result: dict[str, tuple[bool, str] | None] = {'v': None}

        def _work() -> None:
            result['v'] = refresh_order_emp()

        threading.Thread(target=_work, daemon=True).start()

        def _poll() -> None:
            if result['v'] is None:
                ui.timer(0.4, _poll, once=True)
                return
            ok, msg = result['v']
            _fast_notify(f'订单收入已更新（{msg}）' if ok else f'更新失败：{msg}',
                         type='positive' if ok else 'negative')
            if ok:
                _list_state['hist']['snap'] = None
                _income_state['sig'] = None
                _refresh_income()
                _refresh_hist()

        ui.timer(0.4, _poll, once=True)

    def _export_income() -> None:
        items = _filtered(ORDER_EMP_FILE, _TIME_FIELDS['income'])
        if not items:
            _fast_notify('没有可导出的数据', type='warning')
            return
        attach_income_settle(items)
        columns, rows = build_rows(items, INCOME_SPEC, full_fields={'dlProject'})
        columns = [c for c in columns if not str(c['name']).startswith('__')]
        EXPORT_DIR.mkdir(parents=True, exist_ok=True)
        target = EXPORT_DIR / f'订单收入_{time.strftime("%Y%m%d_%H%M%S")}.csv'
        try:
            with open(target, 'w', encoding='utf-8-sig', newline='') as f:
                writer = csv.DictWriter(f, fieldnames=[c['name'] for c in columns])
                writer.writeheader()
                for row in rows:
                    writer.writerow({c['name']: row.get(c['name'], '') for c in columns})
        except OSError as exc:
            _fast_notify(f'导出失败：{exc}', type='negative')
            return
        _fast_notify(f'已导出 {len(rows)} 条到 exports/{target.name}', type='positive')

    # ---------- 页面骨架 ----------
    # 顶层挂 .orders-page：本页专属的列表间距样式只作用于订单管理页，
    # 不影响首页大厅共用的 .list 基础类
    with ui.element('div').classes('stack orders-page'):
        # 上半区：两个列表并排铺满整行（窄窗口自动换单列），
        # 图片框架独占下一整行 —— 空闲时不再浪费右侧空白，看图时是全宽大图
        with ui.element('div').classes('grid-2'):
            # 我的订单
            with ui.element('div').classes('card'):
                with ui.element('div').classes('toolbar').style('margin-bottom:10px'):
                    card_head('我的订单', 'receipt_long')
                    count = ui.label('').classes('card-hint')
                chips = ui.element('div').style('margin-bottom:8px')
                box = ui.element('div').classes('w-full list')
                _list_state['orders'].update({'box': box, 'count': count, 'chips': chips})
            # 抢单大厅
            with ui.element('div').classes('card'):
                with ui.element('div').classes('toolbar').style('margin-bottom:10px'):
                    card_head('抢单大厅', 'local_fire_department')
                    ui.element('div').classes('spacer')
                    hall_search = ui.input(placeholder='搜索单号 / 项目') \
                        .props('dense outlined clearable').classes('w-44')
                    count = ui.label('').classes('card-hint')
                box = ui.element('div').classes('w-full list')
                _list_state['hall'].update({'box': box, 'count': count})
        # 图片框架（选中我的订单/大厅订单后在此展示）
        img_panel = ui.element('div').classes('w-full')
        # 下半区：订单收入全字段表格
        with ui.element('div').classes('card'):
            with ui.element('div').classes('toolbar').style('margin-bottom:12px'):
                card_head('订单收入', 'payments')
                # 全局搜索与刷新（搜索同时过滤两个列表和收入表）
                search = ui.input(placeholder='搜索订单号 / 游戏 / 状态') \
                    .props('dense outlined clearable').classes('w-64')
                ui.button('刷新', icon='refresh',
                          on_click=refresh_all).classes('btn-ghost')
                ui.button('更新收入', icon='cloud_download',
                          on_click=_update_income_now).classes('btn-ghost')
                ui.button('导出 CSV', icon='download',
                          on_click=_export_income).classes('btn-ghost')
            _income_count = ui.label('').classes('card-hint').style('margin-bottom:8px')
            _income_box = ui.element('div').classes('w-full')
        # 本地历史订单：项目/单号/价格 + 结算状态 + 删除（不看图，精简分页列表）
        with ui.element('div').classes('card'):
            with ui.element('div').classes('toolbar').style('margin-bottom:10px'):
                card_head('历史订单', 'history')
                hist_count = ui.label('').classes('card-hint')
                ui.element('div').classes('spacer')
                ui.button('清理已清算', icon='delete_sweep',
                          on_click=_batch_delete_settled) \
                    .props('dense no-caps').classes('btn-ghost btn-del')
            hist_box = ui.element('div').classes('w-full list')
            _list_state['hist'].update({'box': hist_box, 'count': hist_count})

    # 图片框架声明为当前活跃面板（我的订单/大厅行点击都会渲染到这里）
    _oim.ACTIVE_IMG_PANEL = img_panel

    search.on_value_change(on_search)

    def on_hall_search(event) -> None:
        hall_kw['text'] = event.value or ''
        _list_state['hall']['page'] = 1  # 搜索后回到第 1 页
        _list_state['hall']['snap'] = None
        _refresh_list('hall')

    hall_search.on_value_change(on_hall_search)

    refresh_all()
    show_order_images('')  # 图片框架初始提示

    # 订单管理页：每 INTERVAL 秒自动刷新（读文件，轻量）
    # 同时强制触发一次后台轮询，保证大厅数据新鲜
    def _auto_refresh() -> None:
        threading.Thread(target=HALL_POLLER.force_poll, daemon=True).start()
        refresh_all()
    ui.timer(HallPoller.INTERVAL, _auto_refresh)

    # 页面渲染完毕，DOM 已就绪 → 注入表格行点击事件委托 JS 与剪贴板助手（收入表用）
    ui.run_javascript(ROW_CLICK_JS)
    ui.run_javascript(CLIPBOARD_JS)
