"""集鸡蛋铺接单助手 · 首页：我的订单、订单详情、抢单大厅、微信监听日志。

统计卡与最近收入已迁至「我的」页；首页聚焦接单操作：
左栏 = 我的订单 + 订单图片；右栏 = 订单详情 + 抢单大厅 + 微信监听日志。
"""

from __future__ import annotations

import threading
import time
from typing import Any

from nicegui import app, ui

import Jidanpu_new

import jdp_order_images as _oim
from jdp_common import (
    CLIPBOARD_JS,
    IOG_FILE,
    ORDER_FILE,
    ROW_CLICK_JS,
    SETTINGS,
    as_list,
    money,
    read_json,
    save_settings,
    short,
)
from jdp_data import HOME_ORDER_SPEC, attach_settle_status, build_rows, my_order_amounts
from jdp_notify import _fast_notify, notify_existing_hall_matches
from jdp_order_images import fetch_images_async, order_image_files, show_order_images
from jdp_wechat import load_watch_log
from jdp_wuwa_api import (
    WuwaError,
    get_accounts,
    get_widget_cached,
    read_signin_cache,
    refresh_widget,
    sign_in_auto,
    signin_state,
    switch_account,
)
from jdp_wuwa_login import open_login_dialog


def _tip_hall(item: dict) -> None:
    """大厅订单悬停提示：内容全文 + 游戏/时长 + 价格 + 单号（层次分行）"""
    hours = item.get('hours')
    proj = str(item.get('project') or item.get('gameName') or '未知内容')
    game = item.get('gameName')
    ui.label(proj).classes('hall-tip-title')
    if game and game != proj:
        ui.label(f'游戏：{game}').classes('hall-tip-line')
    if hours not in (None, '', '0', 0):
        ui.label(f'时长：{hours} 小时').classes('hall-tip-line')
    ui.label(money(item.get('recFee'))).classes('hall-tip-price')
    # 与列表一致：展示 orderIdView（短单号），逐级退回 jionOrder → orderId
    ui.label(str(item.get('orderIdView') or item.get('jionOrder') or item.get('orderId') or '')).classes('hall-tip-mono')
def _tip_log(entry: dict) -> None:
    """监听日志悬停提示：完整消息原文 + 命中时间"""
    ui.label(f'命中时间：{entry.get("time") or "-"}').classes('hall-tip-line')
    ui.label(f'来源群：{entry.get("group") or "-"}').classes('hall-tip-line')
    ui.label(str(entry.get('text') or '')).classes('hall-tip-title')
from jdp_pollers import HALL_POLLER, HallPoller
from jdp_widgets import card_head, empty_state, make_table, order_amount_chips
def render_home(ctx: dict[str, Any]) -> None:
    data_files = [ORDER_FILE]
    need_fetch = False
    for f in data_files:
        if not f.exists():
            need_fetch = True
            break
        # 检查文件是否超过1小时未更新
        if time.time() - f.stat().st_mtime > 3600:
            need_fetch = True
            break
    if need_fetch:
        # 后台启动获取
        def fetch_background():
            try:
                Jidanpu_new.fetch_all_data()
            except Exception as e:
                print(f'自动获取失败: {e}')
        threading.Thread(target=fetch_background, daemon=True).start()
    switch = ctx['switch']

    with ui.element('div').classes('grid-main'):
        _oim.ACTIVE_ORDER_DETAIL = None  # 重建时先置空，避免点击落进旧页面的元素
        # 左：我的订单 + 图片面板
        with ui.element('div').classes('stack'):
            with ui.element('div').classes('card'):
                card_head('我的订单', 'receipt_long')
                amounts_box = ui.element('div')
                orders_box = ui.element('div')

                # 热更新状态：记录上次渲染的金额 chips / 表格行快照与表格元素
                order_state: dict[str, Any] = {'chips': None, 'rows': None, 'table': None}

                def _refresh_orders_card(run_auto: bool = True) -> None:
                    items = as_list(read_json(ORDER_FILE))
                    items.sort(key=lambda x: (x.get('createTime') or ''), reverse=True)
                    my_orders = items[:8]
                    # 清算状态：按 orderId 关联收入记录的 settingSta（已清算/未清算）
                    attach_settle_status(my_orders)
                    columns, rows = build_rows(my_orders, HOME_ORDER_SPEC,
                                               full_fields={'project'})
                    # 顶部金额统计：数据没变就不动 DOM（避免定时重绘闪动）
                    chips_snap = str(my_order_amounts())
                    if chips_snap != order_state['chips']:
                        order_state['chips'] = chips_snap
                        amounts_box.clear()
                        with amounts_box:
                            order_amount_chips()
                    # 表格：数据没变直接跳过；变了只替换行数据，
                    # 表格元素与列槽位（状态胶囊/悬停气泡/点击复制）原样保留
                    rows_snap = str(rows)
                    table = order_state['table']
                    if rows_snap == order_state['rows'] and table is not None:
                        if run_auto:
                            _auto_first_order(items)
                        return
                    order_state['rows'] = rows_snap
                    if table is not None and rows:
                        table.rows = rows
                        table.update()
                    else:
                        # 首次构建，或空数据 ↔ 有数据的边界切换 → 整体重建
                        orders_box.clear()
                        with orders_box:
                            if rows:
                                order_state['table'] = make_table(
                                    columns, rows, rows_per_page=0,
                                    status_field='orderSta', tooltip_fields=['project'])
                            else:
                                order_state['table'] = None
                                empty_state('暂无订单数据')
                    # 首次同步渲染时图片面板还未挂载，自动选单只交给定时器回调
                    if run_auto:
                        _auto_first_order(items)

                def _auto_first_order(items: list[dict[str, Any]]) -> None:
                    """首次读到订单数据后自动选中第一个订单：
                    已有图片直接显示，没图片则后台自动获取（完成后自动刷新面板）。
                    只执行一次，不干扰用户后续手动选单。"""
                    if auto_first['done']:
                        return
                    if not items:
                        return
                    auto_first['done'] = True
                    oid = str(items[0].get('orderId') or '')
                    if not oid:
                        return
                    show_order_images(oid)
                    if not order_image_files(oid):
                        fetch_images_async(oid)

                auto_first: dict[str, bool] = {'done': False}
                _refresh_orders_card(run_auto=False)
                # 定时重读本地数据：获取线程落盘后无需手动刷新首页即可看到订单
                # 5 秒一次（读本地 json 开销极小），配合登录后立即获取，数据几秒内自动出现
                ui.timer(5, _refresh_orders_card)

            # 图片面板（本页活跃面板）
            home_img_panel = ui.element('div').classes('w-full')
            _oim.ACTIVE_IMG_PANEL = home_img_panel
            show_order_images('')

        # 右：订单详情（上）+ 抢单大厅（中）+ 微信监听日志（下）
        with ui.element('div').classes('stack'):
            with ui.element('div').classes('card'):
                card_head('订单详情', 'info')
                detail_box = ui.element('div')
                _oim.ACTIVE_ORDER_DETAIL = detail_box
                with detail_box:
                    empty_state('点击「我的订单」中的订单查看详情')

            with ui.element('div').classes('card'):
                # 头部：定时器只重建标题（hall_title），「提醒」开关是常驻元素不随刷新重建
                def _toggle_hall_watch(event) -> None:
                    SETTINGS['hall_watch'] = bool(event.value)
                    save_settings()
                    if event.value:
                        # 打开后立即按当前条件检查一遍大厅现存订单
                        threading.Thread(target=notify_existing_hall_matches, daemon=True).start()
                    _fast_notify('大厅提醒已开启，新订单命中条件会弹系统通知' if event.value
                                 else '大厅提醒已关闭（大厅列表照常刷新，只停提醒）', type='info')

                hall_head = ui.element('div').classes('card-head')
                with hall_head:
                    hall_title = ui.element('div')
                    with hall_title:
                        card_head(
                            '抢单大厅', 'local_fire_department',
                            f'{HALL_POLLER.last_count or len(as_list(read_json(IOG_FILE)))} 条可用订单',
                        )
                    ui.element('div').classes('spacer')
                    ui.switch('提醒', value=bool(SETTINGS.get('hall_watch', True)),
                              on_change=_toggle_hall_watch).props('dense').classes('head-switch')
                hall_box = ui.element('div').classes('list')

                def goto_hall() -> None:
                    """点击订单项 → 跳到订单管理页并激活「抢单大厅」标签"""
                    ctx['tab'] = 'hall'
                    ctx['switch']('orders')

                hall_state: dict[str, Any] = {'snap': None}

                def _refresh_hall_card() -> None:
                    # 同时强制触发一次轮询，避免长时间不访问大厅数据陈旧
                    threading.Thread(target=HALL_POLLER.force_poll, daemon=True).start()
                    all_hall = as_list(read_json(IOG_FILE))
                    hall = all_hall[:4]
                    count = len(all_hall)
                    # 热更新：内容快照没变就不动 DOM（悬停气泡等交互不被定时刷新打断）
                    snap = str(count) + '|' + str([
                        (i.get('orderId'), i.get('project') or i.get('gameName'),
                         i.get('recFee')) for i in hall])
                    if snap == hall_state['snap']:
                        return
                    hall_state['snap'] = snap
                    hall_box.clear()
                    with hall_box:
                        if not hall:
                            empty_state('大厅暂时没有数据', 'inbox')
                        else:
                            for item in hall:
                                with ui.element('div').classes('list-item clickable') \
                                        .on('click', goto_hall):
                                    with ui.element('div').classes('list-main'):
                                        # 显示订单内容（project），无内容时退回游戏名
                                        ui.label(short(item.get('project') or item.get('gameName') or '未知内容', 20)).classes('list-title')
                                        # 与我的订单/订单收入表格一致：展示 orderIdView（短单号）
                                        ui.label(short(item.get('orderIdView') or item.get('jionOrder') or item.get('orderId'), 22)).classes('list-sub')
                                    ui.label(money(item.get('recFee'))).classes('list-tag')
                                    # 悬停显示完整信息（标题太长列表里只截了 20 字）；
                                    # delay 防边缘遮挡导致的连续闪烁
                                    with ui.tooltip().classes('hall-tip') \
                                            .props('anchor="top middle" self="bottom middle" '
                                                   'delay="400"'):
                                        _tip_hall(item)
                    # 只更新标题（「提醒」开关是常驻元素，不在重建范围内）
                    hall_title.clear()
                    with hall_title:
                        card_head(
                            '抢单大厅', 'local_fire_department',
                            f'{count} 条可用订单',
                        )

                _refresh_hall_card()
                ui.timer(HallPoller.INTERVAL, _refresh_hall_card)

            # 鸣潮今日：库街区账号数据（体力/活跃度/结晶单质），登录与多账号在「鸣潮」页
            with ui.element('div').classes('card'):
                wuwa_head = ui.element('div').classes('card-head')
                with wuwa_head:
                    wuwa_title = ui.element('div')
                    with wuwa_title:
                        card_head('鸣潮今日', 'sports_esports', '未登录')
                    ui.element('div').classes('spacer')
                    # 刷新按钮带 30s 冷却（防连点）：冷却期点击弹剩余秒数提示
                    wuwa_refresh = {'until': 0.0}
                    wuwa_refresh_btn = ui.button(
                        icon='refresh', on_click=lambda: _refresh_wuwa()) \
                        .props('flat dense no-caps size=sm').classes('btn-ghost')
                    # tooltip 只创建一次，冷却期改文本（重复 .tooltip() 会叠加气泡）
                    wuwa_refresh_tip = wuwa_refresh_btn.tooltip('刷新（更新缓存文件）')
                    # 切换账号：下拉列出所有库街区账号，点选即切换（读缓存刷新卡片）
                    with ui.button(icon='swap_horiz',
                                   on_click=lambda: None) \
                            .props('flat dense no-caps size=sm').classes('btn-ghost'):
                        with ui.menu():
                            _accs = get_accounts()
                            if _accs:
                                for _acc in _accs:
                                    ui.menu_item(_acc['name'] or '账号', on_click=(
                                        lambda t=_acc['token']: _switch_wuwa(t)))
                            else:
                                ui.menu_item('暂无账号（去鸣潮页添加）', on_click=lambda: None)
                    ui.button(icon='task_alt', on_click=lambda: _sign_current()) \
                        .props('flat dense no-caps size=sm').classes('btn-ghost') \
                        .tooltip('签到当前账号')

                    def _refresh_wuwa() -> None:
                        left = wuwa_refresh['until'] - time.time()
                        if left > 0:
                            _fast_notify(f'刷新太快啦，{int(left) + 1} 秒后再试',
                                         type='warning')
                            return
                        wuwa_refresh['until'] = time.time() + 30
                        _fetch_wuwa(force=True)

                    def _switch_wuwa(token: str) -> None:
                        switch_account(token)
                        wuwa_state['data'], wuwa_state['err'] = None, ''
                        wuwa_state['snap'] = None
                        _fetch_wuwa()  # 读新账号的缓存立即显示

                    def _sign_current() -> None:
                        token = str(SETTINGS.get('wuwa_token') or '')
                        if not token:
                            _fast_notify('还没有库街区账号，先去鸣潮页添加',
                                         type='warning')
                            return
                        cached = read_signin_cache(token)
                        if cached and cached.get('signed'):
                            rewards = list(cached.get('rewards') or [])
                            extra = ' ' + '、'.join(rewards[:3]) if rewards else ''
                            _fast_notify(f'今日已签到{extra}', type='info')
                            return
                        _fast_notify('签到中…', type='info')
                        result: dict[str, Any] = {}

                        def _work() -> None:
                            try:
                                result['res'] = sign_in_auto(token)
                            except WuwaError as exc:
                                result['err'] = str(exc)
                            except Exception as exc:  # noqa: BLE001
                                result['err'] = f'未知错误：{exc}'

                        threading.Thread(target=_work, daemon=True).start()

                        def _apply() -> None:
                            if not result:
                                # 签到链路要发两三个请求，常超 0.8s → 继续轮询
                                ui.timer(0.8, _apply, once=True)
                                return  # 还在请求中，下一轮再看
                            if 'err' in result:
                                _fast_notify(f'签到失败：{result["err"]}',
                                             type='negative')
                                return
                            res = result['res']
                            extra = ' ' + '、'.join(res['rewards'][:3]) \
                                if res['rewards'] else ''
                            _fast_notify(f'{res["msg"]}{extra}', type='positive')

                        ui.timer(0.8, _apply, once=True)

                    def _cd_tick() -> None:
                        left = wuwa_refresh['until'] - time.time()
                        if left > 0:
                            wuwa_refresh_btn.disable()
                            wuwa_refresh_tip.text = f'冷却中（{int(left) + 1}s）'
                        else:
                            wuwa_refresh_btn.enable()
                            wuwa_refresh_tip.text = '刷新（更新缓存文件）'
                ui.timer(1, _cd_tick)
                wuwa_box = ui.element('div').classes('list')

                wuwa_state: dict[str, Any] = {
                    'snap': None, 'data': None, 'err': '', 'auto_until': 0.0}

                def _fmt_full(ts: int, cur: int = 0, total: int = 0) -> str:
                    """回满时间戳 → 「x小时y分后更新」；已满/时间戳无效返回相应文案。"""
                    if not ts:
                        return ''
                    if total and cur >= total:
                        return '已回满'
                    left = ts - int(time.time())
                    if left <= 0:
                        return ''
                    h, m = left // 3600, (left % 3600) // 60
                    return f'{h}小时{m:02d}分后更新' if h else f'{m}分钟后更新'

                def _render_wuwa() -> None:
                    data = wuwa_state['data']
                    err = wuwa_state['err']
                    snap = repr((data, err))
                    if snap == wuwa_state['snap']:
                        return
                    wuwa_state['snap'] = snap
                    wuwa_box.clear()
                    with wuwa_box:
                        token = str(SETTINGS.get('wuwa_token') or '')
                        if not token and not data:
                            empty_state('右上角设置按钮登录库街区账号', 'vpn_key')
                        elif err and not data:
                            empty_state(err, 'error')
                        elif data:
                            energy = data['energy']
                            rows = [
                                ('local_fire_department', '结晶波片（体力）',
                                 f'{energy["cur"]} / {energy["total"]}',
                                 _fmt_full(energy['refresh'], energy['cur'], energy['total'])),
                                ('battery_charging_full', '结晶单质',
                                 f'{data["store"]["cur"]} / {data["store"]["total"]}', ''),
                                ('task_alt', '每日活跃度',
                                 f'{data["liveness"]["cur"]} / {data["liveness"]["total"]}',
                                 '已满' if data['liveness']['cur'] >= data['liveness']['total']
                                 and data['liveness']['total'] else ''),
                            ]
                            for icon, name, value, tail in rows:
                                with ui.element('div').classes('list-item'):
                                    ui.icon(icon).style('font-size:18px;opacity:.75')
                                    with ui.element('div').classes('list-main'):
                                        ui.label(name).classes('list-title')
                                        if tail:
                                            ui.label(tail).classes('list-sub')
                                    ui.label(value).classes('list-tag')
                            if err:  # 上次刷新失败但仍展示旧数据
                                ui.label(f'刷新失败：{err}').classes('list-sub') \
                                    .style('color:var(--pill-danger);padding:4px 8px')
                    # 标题：角色名 / 签到状态
                    wuwa_title.clear()
                    with wuwa_title:
                        if data:
                            # 签到状态：缓存优先 + 今日服务器态兜底（查看不发请求）
                            signed = signin_state(str(SETTINGS.get('wuwa_token') or ''))
                            card_head('鸣潮今日', 'sports_esports',
                                      f'{data["role"]} · '
                                      + ('已签到' if signed else '今日未签到'))
                        elif err:
                            card_head('鸣潮今日', 'sports_esports', err[:18])
                        else:
                            card_head('鸣潮今日', 'sports_esports', '未登录')

                def _fetch_wuwa(force: bool = False, silent: bool = False) -> None:
                    """缓存优先查询：读缓存文件显示，点刷新按钮才发请求更新缓存。"""
                    token = str(SETTINGS.get('wuwa_token') or '')
                    if not token:
                        wuwa_state['data'], wuwa_state['err'] = None, ''
                        _render_wuwa()
                        return
                    result: dict[str, Any] = {}

                    def _work() -> None:
                        try:
                            result['data'] = refresh_widget(token) if force \
                                else get_widget_cached(token)
                        except WuwaError as exc:
                            result['err'] = str(exc)
                        except Exception as exc:  # noqa: BLE001 - 兜底不让线程崩
                            result['err'] = f'未知错误：{exc}'

                    threading.Thread(target=_work, daemon=True).start()

                    def _apply() -> None:
                        if 'data' not in result and 'err' not in result:
                            # 还在请求中 → 继续轮询等它完成（实时接口常超 0.8s，
                            # 一次性 timer 会直接放弃，数据要切页才更新）
                            ui.timer(0.5, _apply, once=True)
                            return
                        wuwa_state['data'] = result.get('data')
                        wuwa_state['err'] = str(result.get('err') or '')
                        _render_wuwa()
                        if force and not silent:  # 手动刷新给出结果反馈
                            if wuwa_state['err']:
                                _fast_notify(f'刷新失败：{wuwa_state["err"]}',
                                             type='negative')
                            else:
                                _fast_notify('刷新完成', type='positive')

                    ui.timer(0.8, _apply, once=True)

                _fetch_wuwa()

                def _redraw() -> None:
                    """倒计时随时间推进；缓存超过 5 分钟自动静默刷新（体力会恢复）。"""
                    if wuwa_state['data']:
                        wuwa_state['snap'] = None
                        _render_wuwa()
                        cached_at = wuwa_state['data'].get('cached_at') or 0
                        if time.time() - cached_at > 300 \
                                and wuwa_state['auto_until'] < time.time():
                            wuwa_state['auto_until'] = time.time() + 300  # 防重入
                            _fetch_wuwa(force=True, silent=True)

                ui.timer(60, _redraw)

            # 登录弹窗（卡片右上角齿轮打开）：手机号 + 验证码登录库街区
            def open_wuwa_login() -> None:
                open_login_dialog(on_success=_on_login_success)

            def _on_login_success(token: str, name: str) -> None:
                """登录成功：保存为账号并刷新首页卡片（会被调用两次补角色名，均幂等）。"""
                save_account(token, name)
                switch_account(token)
                wuwa_state['data'], wuwa_state['err'], wuwa_state['snap'] = None, '', None
                _fetch_wuwa()

            # 微信监听日志：后台命中订单卡片时记录的时间 + 群名 + 消息原文；
            # 卡片右上角的「监听」开关就是监听启动按钮（设置页只留过滤条件配置）
            with ui.element('div').classes('card'):
                def _toggle_wx_watch(event) -> None:
                    SETTINGS['wx_watch'] = bool(event.value)
                    save_settings()
                    _fast_notify('微信监听已开启，后台每 1 秒截图比对一次' if event.value
                                 else '微信监听已关闭', type='info')

                log_head = ui.element('div').classes('card-head')
                with log_head:
                    log_title = ui.element('div')
                    with log_title:
                        card_head('微信监听日志', 'forum', '命中订单卡片自动记录')
                    ui.element('div').classes('spacer')
                    ui.switch('监听', value=bool(SETTINGS.get('wx_watch')),
                              on_change=_toggle_wx_watch).props('dense').classes('head-switch')
                log_box = ui.element('div').classes('list')

                log_state: dict[str, Any] = {'snap': None}

                def _refresh_log_card() -> None:
                    entries = load_watch_log()[:6]  # 读取时顺带清理过期日志
                    # 热更新：内容快照没变就不动 DOM
                    snap = str(entries)
                    if snap == log_state['snap']:
                        return
                    log_state['snap'] = snap
                    log_box.clear()
                    with log_box:
                        if not entries:
                            empty_state('暂无监听记录', 'forum')
                        else:
                            for entry in entries:
                                with ui.element('div').classes('list-item'):
                                    with ui.element('div').classes('list-main'):
                                        ui.label(short(entry.get('text'), 26)).classes('list-title')
                                        ui.label(f'{entry.get("time")} · {entry.get("group")}') \
                                            .classes('list-sub')
                                    ui.label('已提醒').classes('list-tag')
                                    # 悬停看完整原文（列表里只截了 26 字）
                                    with ui.tooltip().classes('hall-tip') \
                                            .props('anchor="top middle" self="bottom middle"'):
                                        _tip_log(entry)
                    log_title.clear()
                    with log_title:
                        card_head('微信监听日志', 'forum',
                                  f'最近 {len(entries)} 条')

                _refresh_log_card()
                ui.timer(3, _refresh_log_card)

    # 页面渲染完毕，DOM 已就绪 → 注入表格行点击事件委托 JS 与剪贴板助手
    ui.run_javascript(ROW_CLICK_JS)
    ui.run_javascript(CLIPBOARD_JS)
