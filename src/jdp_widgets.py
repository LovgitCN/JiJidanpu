"""集鸡蛋铺接单助手 · 通用小组件：卡片头、统计卡、键值行、空态提示、数据表格。"""

from __future__ import annotations

from typing import Any

from nicegui import ui

from jdp_common import money
from jdp_data import my_order_amounts


def order_amount_chips() -> None:
    """我的订单金额统计 chips：总金额（TotalRecFee）/ 验收 / 代肝中。

    在当前容器内渲染一行 .sum-chips（样式见 jdp_styles）。
    """
    amt = my_order_amounts()
    with ui.element('div').classes('sum-chips'):
        ui.html(f'<span class="sum-chip">总金额<b>{money(amt["total"])}</b></span>'
                f'<span class="sum-chip">验收<b>{money(amt["verify"])}</b>'
                f'<i>{amt["verify_count"]}单</i></span>'
                f'<span class="sum-chip">代肝中<b>{money(amt["grind"])}</b>'
                f'<i>{amt["grind_count"]}单</i></span>')


def card_head(title: str, icon: str, hint: str = '') -> None:
    with ui.element('div').classes('card-head'):
        ui.icon(icon).classes('card-icon')
        with ui.element('div'):
            ui.label(title).classes('card-title')
            if hint:
                ui.label(hint).classes('card-hint')
        ui.element('div').classes('spacer')


def stat_card(icon: str, value: str, label: str, hint: str = '', tone: str = '') -> None:
    with ui.element('div').classes(f'card stat-card {tone}'.strip()):
        with ui.element('div').classes('stat-icon'):
            ui.icon(icon)
        with ui.element('div').classes('stat-body'):
            ui.label(value).classes('stat-value')
            ui.label(label).classes('stat-label')
            if hint:
                ui.label(hint).classes('stat-hint')


def kv_row(key: str, value: str) -> None:
    with ui.element('div').classes('kv'):
        ui.label(key).classes('kv-key')
        ui.label(value).classes('kv-val')


def empty_state(text: str, icon: str = 'inbox', action: str = '',
                on_action: Any = None) -> None:
    with ui.element('div').classes('empty'):
        ui.icon(icon).style('font-size:26px;opacity:.5;display:block;margin-bottom:6px')
        ui.label(text)
        if action and on_action is not None:
            ui.button(action, on_click=on_action).classes('btn-ghost').style('margin-top:14px')


def make_table(columns: list[dict], rows: list[dict], rows_per_page: int = 8,
               status_field: str = '', tooltip_fields: list[str] | None = None,
               copy_fields: list[str] | None = ('orderId', 'jionOrder', 'project', 'dlProject'),
               row_click: bool = True, grab_field: str = '') -> ui.table:
    table = ui.table(columns=columns, rows=rows, row_key='id',
                     pagination={'rowsPerPage': rows_per_page}).classes('w-full')
    table.props('flat dense separator=horizontal')
    if not row_click:
        # 禁用行点击（如首页「最近收入」）：委托 JS 跳过带此标记的表格
        table.classes(add='jdp-no-row-click')
    if status_field and any(column['name'] == status_field for column in columns):
        table.add_slot(f'body-cell-{status_field}', f'''
            <q-td :props="props">
              <span class="status-pill"
                    :class="{{'ok': props.value === '已完成',
                              'warn': props.value === '待接单' || props.value === '待审核',
                              'info': props.value === '进行中' || props.value === '已接单' || props.value === '代练中',
                              'hot': props.value === '待验收',
                              'danger': props.value === '问题单'}}">
                {{{{ props.value }}}}
              </span>
            </q-td>
        ''')
    # 指定列悬停气泡：单元格内容截断显示，鼠标停留时用 tooltip 展示全文。
    # delay=400：悬停稳定后才显示，避免 tooltip 出现在单元格边缘时
    # 「遮挡鼠标→消失→重现」的连续闪烁
    for field in tooltip_fields or []:
        if any(column['name'] == field for column in columns):
            table.add_slot(f'body-cell-{field}', '''
                <q-td :props="props">
                  <span class="cell-ellipsis">{{ props.value }}</span>
                  <q-tooltip max-width="380px" delay="400" class="jdp-tooltip">{{ props.value }}</q-tooltip>
                </q-td>
            ''')
    # 指定列点击复制：点击单元格把完整文本复制到剪贴板（阻止行点击事件）
    # copy_fields 元素为 str（复制自身）或 (field, source_field)（点击 field 列复制 source_field 的值）
    for spec_ in copy_fields or []:
        field, source = spec_ if isinstance(spec_, tuple) else (spec_, spec_)
        if any(column['name'] == field for column in columns):
            value_expr = f"props.row['{source}']" if source != field else 'props.value'
            title = '点击复制订单号' if source != field else '点击复制完整内容'
            table.add_slot(f'body-cell-{field}', f'''
                <q-td :props="props">
                  <span class="cell-ellipsis" style="cursor:pointer"
                        title="{title}"
                        @click.stop="__jdpCopy({value_expr})">
                    {{{{ props.value }}}}
                  </span>
                  <q-tooltip max-width="380px" delay="400" class="jdp-tooltip">
                    {{{{ props.value }}}}（{title}）
                  </q-tooltip>
                </q-td>
            ''')
    # 动作列：渲染「抢单」按钮（点击冒泡被 @click.stop 拦下，不触发行点击）
    if grab_field and any(column['name'] == grab_field for column in columns):
        table.add_slot(f'body-cell-{grab_field}', '''
            <q-td :props="props">
              <q-btn dense unelevated no-caps label="抢单" color="amber-7"
                     text-color="dark" class="grab-btn"
                     @click.stop="__jdpGrab(props.row.__grab)" />
            </q-td>
        ''')
    return table
