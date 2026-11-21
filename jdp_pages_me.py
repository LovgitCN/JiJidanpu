"""集鸡蛋铺接单助手 · 我的：个人信息、历史记录汇总（统计卡 + 收入记录 + 7 日收入走势）。

从首页迁入的内容：
* 顶部 5 张统计卡（累计接单 / 收入记录 / 待结算 / 抢单大厅 / 最近清算）；
* 收入记录表格（首页的「最近收入」卡片，这里给出更全的字段和分页）。
"""

from __future__ import annotations

from typing import Any

from nicegui import ui

from jdp_common import (
    CLIPBOARD_JS,
    ORDER_EMP_FILE,
    ROW_CLICK_JS,
    as_list,
    money,
    read_json,
    to_float,
)
from jdp_data import INCOME_SPEC, attach_income_settle, build_rows, income_series, overview
from jdp_widgets import card_head, empty_state, kv_row, make_table, stat_card

def render_me(ctx: dict[str, Any]) -> None:
    data = overview()

    # ---------- 顶部统计卡（原首页统计区域整体迁入） ----------
    with ui.element('div').classes('grid-4'):
        stat_card('receipt_long', f'{data["order_count"]:,}', '累计接单',
                  f'订单总额 {money(data["order_fee"])}')
        stat_card('payments', money(data['income_sum']), f'收入记录 {data["income_count"]} 笔',
                  f'最近入账 {data["last_income"]}', 'tone-green')
        stat_card('pending_actions', str(data['no_settle_count']), '待结算',
                  f'金额 {money(data["no_settle_amount"])}', 'tone-amber')
        stat_card('bolt', str(data['hall_count']), '抢单大厅',
                  f'待完成 {data["no_complete_count"]} 单', 'tone-violet')
        # 最近清算：在线清算汇总接口最近一条打款记录
        st = data.get('settle') or {}
        if st:
            stat_card('paid', f'¥{st["amount"]}', '最近清算',
                      f'实到 ¥{st["real"]} · {st.get("time") or ""}', 'tone-cyan')
        else:
            stat_card('paid', '—', '最近清算', '暂无清算记录', 'tone-cyan')

    with ui.element('div').classes('grid-main'):
        # ---------- 左：收入记录（原首页「最近收入」，字段更全 + 分页浏览） ----------
        with ui.element('div').classes('stack'):
            with ui.element('div').classes('card'):
                income_head = ui.element('div')
                with income_head:
                    card_head('收入记录', 'payments',
                              f'共 {data["income_count"]} 笔 · 合计 {money(data["income_sum"])}')
                income_box = ui.element('div')

                def _refresh_income() -> None:
                    items = as_list(read_json(ORDER_EMP_FILE))
                    items.sort(key=lambda x: (x.get('completeTime') or x.get('createTime') or ''),
                               reverse=True)
                    # 清算状态：直接读记录自身的 settingSta（Y=已清算 N=未清算）
                    attach_income_settle(items)
                    columns, rows = build_rows(items, INCOME_SPEC, full_fields={'dlProject'})
                    # 头部合计随数据刷新
                    total = sum(to_float(i.get('tempAmount')) for i in items)
                    income_head.clear()
                    with income_head:
                        card_head('收入记录', 'payments',
                                  f'共 {len(items)} 笔 · 合计 {money(total)}')
                    income_box.clear()
                    with income_box:
                        if rows:
                            make_table(columns, rows, rows_per_page=8,
                                       status_field='orderSta', tooltip_fields=['dlProject'],
                                       copy_fields=(('dlProject', 'dlProject'),
                                                    ('jionOrder', 'jionOrder')))
                        else:
                            empty_state('暂无收入数据')

                _refresh_income()
                # 收入数据由轮询器定时落盘，这里 8 秒同步一次显示
                ui.timer(8, _refresh_income)

        # ---------- 右：个人信息 + 近 7 日收入 ----------
        with ui.element('div').classes('stack'):
            with ui.element('div').classes('card'):
                card_head('个人信息', 'person', '来自集鸡蛋铺账号资料')
                with ui.element('div').classes('avatar-row'):
                    with ui.element('div').classes('avatar'):
                        ui.label((data['name'] or '蛋')[:1])
                    with ui.element('div'):
                        ui.label(data['name']).style('font-size:16px;font-weight:650')
                        ui.label(f'账号 {data["account"]}').classes('card-hint')
                ui.element('div').classes('divider')
                kv_row('手机号', data['phone'])
                kv_row('UID', data['uid'])
                kv_row('登录状态', '已登录' if data['logged_in'] else '未登录')

            with ui.element('div').classes('card'):
                trend_box = ui.element('div')
                with trend_box:
                    _render_trend()

                def _refresh_trend() -> None:
                    trend_box.clear()
                    with trend_box:
                        _render_trend()

                # 8 秒同步一次（与收入表格同节奏，数据同源）
                ui.timer(8, _refresh_trend)

    # 与首页一致的行点击 / 剪贴板助手（收入表格的单元格点击复制依赖它）
    ui.run_javascript(ROW_CLICK_JS)
    ui.run_javascript(CLIPBOARD_JS)

def _render_trend() -> None:
    """近 7 日收入：按完成日期聚合，横向条形展示金额占比。"""
    card_head('近 7 日收入', 'insights', '按收入记录的完成日期聚合')
    series = income_series(7)
    if not series:
        empty_state('暂无收入数据')
        return
    max_val = max((v for _d, v in series), default=0.0) or 1.0
    total = sum(v for _d, v in series)
    with ui.element('div').classes('trend-list'):
        for day, val in series:
            pct = int(round(val / max_val * 100))
            with ui.element('div').classes('trend-row'):
                ui.label(day).classes('trend-day')
                with ui.element('div').classes('trend-bar'):
                    ui.element('div').classes('trend-fill').style(f'width:{max(pct, 4)}%')
                ui.label(money(val)).classes('trend-val')
        with ui.element('div').classes('trend-row').style('margin-top:4px'):
            ui.label('合计').classes('trend-day')
            ui.element('div').classes('trend-bar')
            ui.label(money(total)).classes('trend-val').style('font-weight:600')
