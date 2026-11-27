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
from jdp_game import GAME_EXE_NAME, find_game_exe, is_game_running, launch_game, save_game_exe
from jdp_notify import _fast_notify, notify_existing_hall_matches
from jdp_order_images import fetch_images_async, order_image_files, show_order_images
from jdp_wechat import load_watch_log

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
    ui.label(str(item.get('orderId') or '')).classes('hall-tip-mono')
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

            # 游戏启动：一键启动鸣潮客户端（路径自动查找，找不到可手动选择）
            # 状态机：已就绪 → 启动中…（点击后）→ 运行中（检测到游戏进程）
            game_box = ui.element('div')
            game_state: dict[str, Any] = {'launching': False, 'running': False,
                                          'result': None, 'snap': None}

            async def _pick_game_exe() -> None:
                """原生文件选择器手动指定游戏主程序（浏览器预览模式不可用）。"""
                window = app.native.main_window
                if window is None:
                    _fast_notify('浏览器预览模式不支持选择文件，请用打包版操作', type='info')
                    return
                try:
                    import webview
                    dialog_type = int(getattr(webview.FileDialog, 'OPEN', 10))
                except Exception:  # noqa: BLE001
                    dialog_type = 10
                try:
                    selected = await window.create_file_dialog(
                        dialog_type,
                        file_types=('游戏主程序 (*.exe)', '所有文件 (*.*)'),
                    )
                except Exception as exc:  # noqa: BLE001
                    _fast_notify(f'打开文件选择器失败：{exc}', type='negative')
                    return
                if not selected:
                    return
                if save_game_exe(str(selected[0])):
                    game_state['running'] = is_game_running()
                    _refresh_game_tick()
                    _fast_notify('游戏路径已保存，可直接一键启动', type='positive')
                else:
                    _fast_notify(f'所选文件无效，请选择 {GAME_EXE_NAME}', type='warning')

            async def _launch_clicked() -> None:
                if game_state['launching']:
                    return
                game_state['launching'] = True
                game_state['result'] = None
                _refresh_game_tick()

                def _launch_worker() -> None:
                    ok, msg = launch_game()
                    if ok:
                        # 冷启动游戏进程出现可能要十几秒，轮询检测（最多 90 秒）
                        for _ in range(45):
                            time.sleep(2)
                            if is_game_running():
                                ok, msg = True, '鸣潮已启动'
                                break
                        else:
                            ok, msg = False, ('已发出启动指令，但 90 秒内未检测到游戏进程，'
                                              '游戏可能已在运行或启动失败')
                    game_state['launching'] = False
                    game_state['running'] = ok
                    game_state['result'] = (ok, msg)

                threading.Thread(target=_launch_worker, daemon=True).start()

            def _render_game_card() -> None:
                game_box.clear()
                with game_box:
                    exe = find_game_exe()
                    if exe is None:
                        empty_state(f'未找到鸣潮客户端，可手动选择 {GAME_EXE_NAME}',
                                    'sports_esports', '手动选择', _pick_game_exe)
                        return
                    status = '启动中…' if game_state['launching'] else \
                        ('运行中' if game_state['running'] else '已就绪')
                    with ui.element('div').classes('list-item'):
                        with ui.element('div').classes('list-main'):
                            ui.label(f'鸣潮 · {status}').classes('list-title')
                            ui.label(short(str(exe), 46)).classes('list-sub')
                        if game_state['launching']:
                            ui.button('启动中…', icon='hourglass_top') \
                                .props('unelevated dense no-caps disable').classes('btn-primary')
                        elif game_state['running']:
                            ui.button('运行中', icon='check_circle') \
                                .props('unelevated dense no-caps disable').classes('btn-primary')
                        else:
                            ui.button('一键启动', icon='play_arrow',
                                      on_click=_launch_clicked) \
                                .props('unelevated dense no-caps').classes('btn-primary')
                    ui.button('更换路径', icon='folder_open',
                              on_click=_pick_game_exe) \
                        .props('flat dense no-caps').classes('btn-ghost')

            def _refresh_game_tick() -> None:
                # 后台启动线程的完成结果 → 弹通知
                result = game_state['result']
                if result is not None:
                    game_state['result'] = None
                    _fast_notify(result[1], type='positive' if result[0] else 'warning')
                # 非启动状态下轮询游戏进程，运行状态变了才重绘（热更新策略）
                if not game_state['launching']:
                    running = is_game_running()
                    if running != game_state['running']:
                        game_state['running'] = running
                snap = (game_state['launching'], game_state['running'])
                if snap == game_state['snap']:
                    return
                game_state['snap'] = snap
                _render_game_card()

            with ui.element('div').classes('card'):
                card_head('游戏启动', 'sports_esports', '一键启动鸣潮客户端')
                _refresh_game_tick()
                ui.timer(2, _refresh_game_tick)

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
                                        ui.label(short(item.get('orderId'), 22)).classes('list-sub')
                                    ui.label(money(item.get('recFee'))).classes('list-tag')
                                    # 悬停显示完整信息（标题太长列表里只截了 20 字）
                                    with ui.tooltip().classes('hall-tip') \
                                            .props('anchor="top middle" self="bottom middle"'):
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
