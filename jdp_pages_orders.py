"""集鸡蛋铺接单助手 · 订单管理页：三标签数据表、搜索/导出 CSV、大厅一键抢单。"""

from __future__ import annotations

import csv
import json
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from nicegui import ui

import jdp_order_images as _oim
from jdp_common import (
    CLIPBOARD_JS,
    EXPORT_DIR,
    GRAB_JS,
    IOG_FILE,
    ORDER_EMP_FILE,
    ORDER_FILE,
    ROW_CLICK_JS,
    as_list,
    money,
    read_json,
    short,
)
from jdp_data import (
    HALL_SPEC,
    INCOME_SPEC,
    ORDER_SPEC,
    attach_income_settle,
    attach_settle_status,
    build_rows,
)
from jdp_notify import _fast_notify
from jdp_order_images import show_order_images
from jdp_pollers import HALL_POLLER, HallPoller
from jdp_site import rec_order_internal
from jdp_widgets import card_head, empty_state, make_table, order_amount_chips
TABS = [
    ('orders', '我的订单', ORDER_FILE, ORDER_SPEC),
    ('income', '订单收入', ORDER_EMP_FILE, INCOME_SPEC),
    ('hall', '抢单大厅', IOG_FILE, HALL_SPEC),
]

# 各标签按哪个时间字段倒序展示（大厅无时间列，保持接口原始顺序）
_TAB_TIME_FIELDS = {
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
    current = ctx.setdefault('tab', 'orders')
    keyword = {'text': ''}
    seg_buttons: dict[str, Any] = {}

    with ui.element('div').classes('card'):
        card_head('订单数据', 'receipt_long')

        with ui.element('div').classes('toolbar').style('margin-bottom:14px'):
            with ui.element('div').classes('segmented'):
                for key, label, _, _ in TABS:
                    button = ui.element('div').classes('seg-btn' + (' active' if key == current else ''))
                    with button:
                        ui.label(label)
                    seg_buttons[key] = button
            ui.element('div').classes('spacer')
            search = ui.input(placeholder='搜索订单号 / 游戏 / 状态') \
                .props('dense outlined clearable').classes('w-64')
            ui.button('刷新', icon='refresh',
                      on_click=lambda: refresh()).classes('btn-ghost')
            ui.button('导出 CSV', icon='download',
                      on_click=lambda: export()).classes('btn-ghost')

        amounts_box = ui.element('div')  # 我的订单标签下的金额统计 chips
        count_label = ui.label('').classes('card-hint').style('margin-bottom:10px')
        table_box = ui.element('div').classes('w-full')
        img_panel = ui.element('div').classes('w-full')  # 选中订单的图片预览区
        # 表格状态：数据快照 sig + 当前表格引用（用于分页状态保留与恢复）
        _table_state: dict[str, Any] = {'sig': None, 'table': None, 'pagination': None}
        # 声明本页的图片面板为当前活跃面板（全局共用）
        _oim.ACTIVE_IMG_PANEL = img_panel

        def current_spec() -> tuple[Path, list[tuple[str, str]], str]:
            for key, label, path, spec in TABS:
                if key == current:
                    return path, spec, label
            return ORDER_FILE, ORDER_SPEC, '我的订单'

        def filtered_items() -> list[dict]:
            path, _, _ = current_spec()
            items = as_list(read_json(path))
            text = keyword['text'].strip().lower()
            if text:
                items = [item for item in items
                         if any(text in str(value).lower() for value in item.values())]
            # 按时间倒序展示：文件按首次抓取顺序存储，新记录会追加在尾部，
            # 不排序的话最新完成的单会沉底
            fields = _TAB_TIME_FIELDS.get(current, ())
            items.sort(key=lambda item: _time_key(item, fields), reverse=True)
            return items

        def refresh() -> None:
            _, spec, _ = current_spec()
            items = filtered_items()
            # 我的订单标签：顶部金额统计 chips + 清算状态列（settingSta 关联）
            amounts_box.clear()
            if current == 'orders':
                with amounts_box:
                    order_amount_chips()
                attach_settle_status(items)
            elif current == 'income':
                # 收入记录自带 settingSta，直接转可读文案
                attach_income_settle(items)
            # 内容列（订单内容/项目）保全文并挂悬停气泡，与首页一致
            content_fields = [f for f in ('project', 'dlProject') if any(x == f for x, _ in spec)]
            columns, rows = build_rows(items, spec, full_fields=set(content_fields) or None)
            count_label.text = f'共 {len(rows)} 条记录'
            # 数据快照比对：内容没变就不重建表格，保留用户改过的每页行数/页码/列排序
            #（定时刷新每次整表重建会把分页状态定时重置回默认值）
            sig = json.dumps(rows, ensure_ascii=False, default=str)
            if sig == _table_state['sig']:
                return
            # 数据变了才重建：先记下旧表的分页状态（Quasar 的 pagination 含
            # rowsPerPage / page / sortBy），重建后套回去
            old_table = _table_state.get('table')
            _table_state['pagination'] = old_table.pagination \
                if old_table is not None else None
            table_box.clear()
            _table_state['sig'] = sig
            with table_box:
                if rows:
                    table = make_table(columns, rows, rows_per_page=10, status_field='orderSta',
                                       tooltip_fields=content_fields or None,
                                       grab_field='__grab' if current == 'hall' else '')
                    if _table_state['pagination']:
                        table.pagination = _table_state['pagination']
                    _table_state['table'] = table
                else:
                    _table_state['table'] = None
                    empty_state('暂无数据', 'table_rows')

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
                    # 抢到的订单会从大厅消失 → 立即强刷大厅缓存，表格随自动刷新更新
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
                ui.label(f'价格 ¥{fee} · 单号 {short(order_id, 26)}') \
                    .style('font-size:12px;opacity:.65;margin-top:2px')
                with ui.row().classes('w-full justify-end q-mt-md'):
                    ui.button('取消', on_click=dialog.close).props('flat no-caps')
                    ui.button('确认抢单', icon='bolt', on_click=lambda: (dialog.close(), _run_grab(order_id))) \
                        .props('unelevated no-caps color=amber-7 text-color=dark')
            dialog.open()

        def on_grab_order(e) -> None:
            order_id = str(e.args or '').strip()
            if order_id:
                _confirm_grab(order_id)

        def select_tab(key: str) -> None:
            nonlocal current
            current = key
            ctx['tab'] = key
            for name, element in seg_buttons.items():
                element.classes(replace='seg-btn active' if name == key else 'seg-btn')
            refresh()

        def on_search(event) -> None:
            keyword['text'] = event.value or ''
            refresh()

        def export() -> None:
            _, spec, label = current_spec()
            items = filtered_items()
            if not items:
                _fast_notify('没有可导出的数据', type='warning')
                return
            if current == 'orders':
                attach_settle_status(items)  # 导出包含清算状态列
            elif current == 'income':
                attach_income_settle(items)
            # 导出时内容列保留全文；动作伪列（__ 开头）不导出
            content_fields = {f for f in ('project', 'dlProject') if any(x == f for x, _ in spec)}
            columns, rows = build_rows(items, spec, full_fields=content_fields or None)
            columns = [c for c in columns if not str(c['name']).startswith('__')]
            EXPORT_DIR.mkdir(parents=True, exist_ok=True)
            target = EXPORT_DIR / f'{label}_{time.strftime("%Y%m%d_%H%M%S")}.csv'
            try:
                with open(target, 'w', encoding='utf-8-sig', newline='') as f:
                    writer = csv.DictWriter(f, fieldnames=[column['name'] for column in columns])
                    writer.writeheader()
                    for row in rows:
                        writer.writerow({column['name']: row.get(column['name'], '') for column in columns})
            except OSError as exc:
                _fast_notify(f'导出失败：{exc}', type='negative')
                return
            _fast_notify(f'已导出 {len(rows)} 条到 exports/{target.name}', type='positive')

        for key, element in seg_buttons.items():
            element.on('click', lambda k=key: select_tab(k))
        search.on_value_change(on_search)

        # 大厅一键抢单：按钮点击事件与全局 JS 注入（仅订单管理页需要）
        ui.on('jdp_grab_order', on_grab_order)
        ui.run_javascript(GRAB_JS)

        refresh()
        show_order_images('')  # 图片面板初始提示

        # 订单管理页：每 INTERVAL 秒自动刷新当前 tab 数据（读文件，轻量）
        # 同时强制触发一次后台轮询，保证大厅数据新鲜
        def _auto_refresh() -> None:
            threading.Thread(target=HALL_POLLER.force_poll, daemon=True).start()
            refresh()
        ui.timer(HallPoller.INTERVAL, _auto_refresh)

    # 页面渲染完毕，DOM 已就绪 → 注入表格行点击事件委托 JS 与剪贴板助手
    ui.run_javascript(ROW_CLICK_JS)
    ui.run_javascript(CLIPBOARD_JS)
