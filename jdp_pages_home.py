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
from jdp_wuwa_api import WuwaError, fetch_widget, send_sms, sms_login

# 极验 v4 滑块（库街区场景 captchaId，来自开源 McKuro/Haiyu 项目）：
# 在弹窗容器里初始化 popup 滑块，通过后把 validate JSON 回传 Python 重发验证码
WUWA_GT4_JS = '''
(function() {
  var CAPTCHA_ID = '3f7e2d848ce0cb7e7d019d621e556ce2';
  if (window.__wuwaCap) { try { window.__wuwaCap.destroy(); } catch (e) {} window.__wuwaCap = null; }
  function init() {
    window.initGeetest4({
      captchaId: CAPTCHA_ID, product: 'popup', https: true, language: 'zho',
      onError: function(err) { emitEvent('wuwa_geetest_fail', JSON.stringify(err)); }
    }, function(captcha) {
      window.__wuwaCap = captcha;
      captcha.appendTo('#wuwa-captcha');
      captcha.onReady(function() {
        var shown = false;
        ['showCaptcha', 'showBox', 'boxShow', 'show'].forEach(function(m) {
          if (!shown && typeof captcha[m] === 'function') {
            try { captcha[m](); shown = true; } catch (e) {}
          }
        });
      }).onSuccess(function() {
        var r = captcha.getValidate();
        if (r) { r.captcha_id = CAPTCHA_ID; emitEvent('wuwa_geetest_done', JSON.stringify(r)); }
        try { captcha.destroy(); } catch (e) {}
        window.__wuwaCap = null;
      }).onError(function() { emitEvent('wuwa_geetest_fail', '验证出错，请重试'); });
    });
  }
  if (window.initGeetest4) { init(); return; }
  var s = document.createElement('script');
  s.src = 'https://static.geetest.com/v4/gt4.js';
  s.onload = init;
  s.onerror = function() { emitEvent('wuwa_geetest_fail', '极验脚本加载失败，请检查网络'); };
  document.head.appendChild(s);
})();
'''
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

            # 鸣潮今日：库街区 token 查询体力/活跃度/结晶单质（抓包粘贴 token 即用）
            with ui.element('div').classes('card'):
                wuwa_head = ui.element('div').classes('card-head')
                with wuwa_head:
                    wuwa_title = ui.element('div')
                    with wuwa_title:
                        card_head('鸣潮今日', 'sports_esports', '未配置')
                    ui.element('div').classes('spacer')
                    ui.button(icon='settings', on_click=lambda: wuwa_dlg.open()) \
                        .props('flat dense no-caps size=sm').classes('btn-ghost')
                wuwa_box = ui.element('div').classes('list')

                wuwa_state: dict[str, Any] = {'snap': None, 'data': None, 'err': ''}

                def _fmt_full(ts: int) -> str:
                    """回满时间戳 → 「x小时y分后满」；已满/无期限返回空。"""
                    if not ts:
                        return ''
                    left = ts - int(time.time())
                    if left <= 0:
                        return '已回满'
                    h, m = left // 3600, (left % 3600) // 60
                    return f'{h}小时{m:02d}分后满' if h else f'{m}分钟后满'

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
                                 _fmt_full(energy['refresh'])),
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
                    # 标题：角色名 / 签到状态 / 错误摘要
                    wuwa_title.clear()
                    with wuwa_title:
                        if data:
                            card_head('鸣潮今日', 'sports_esports',
                                      f'{data["role"]} · '
                                      + ('已签到' if data['sign_in'] else '今日未签到'))
                        elif err:
                            card_head('鸣潮今日', 'sports_esports', err[:18])
                        else:
                            card_head('鸣潮今日', 'sports_esports', '未配置')

                def _fetch_wuwa() -> None:
                    token = str(SETTINGS.get('wuwa_token') or '')
                    if not token:
                        wuwa_state['data'], wuwa_state['err'] = None, ''
                        _render_wuwa()
                        return
                    result: dict[str, Any] = {}

                    def _work() -> None:
                        try:
                            result['data'] = fetch_widget(token)
                        except WuwaError as exc:
                            result['err'] = str(exc)
                        except Exception as exc:  # noqa: BLE001 - 兜底不让线程崩
                            result['err'] = f'未知错误：{exc}'

                    threading.Thread(target=_work, daemon=True).start()

                    def _apply() -> None:
                        if 'data' not in result and 'err' not in result:
                            return  # 还在请求中，下一轮再看
                        wuwa_state['data'] = result.get('data')
                        wuwa_state['err'] = str(result.get('err') or '')
                        _render_wuwa()

                    ui.timer(0.8, _apply, once=True)

                _fetch_wuwa()
                ui.timer(60, _fetch_wuwa)  # 每分钟刷新（含倒计时推进）

            # 登录弹窗（卡片右上角齿轮打开）：手机号 + 验证码登录库街区
            wuwa_login: dict[str, Any] = {
                'open': False,      # 弹窗是否打开（事件处理器据此防重复触发）
                'left': 0,          # 重发倒计时
                'mobile': '',
            }

            with ui.dialog() as wuwa_dlg, ui.card().style('min-width:400px'):
                ui.label('库街区登录').classes('card-title').style('margin-bottom:2px')
                ui.label('使用库洛账号（库街区 APP 同一账号）手机号登录，'
                         '登录后手机上的库街区 APP 需重新登录（单端登录）') \
                    .classes('card-hint').style('margin-bottom:8px')
                phone_input = ui.input(placeholder='手机号', label='手机号') \
                    .classes('w-full').props('outlined dense maxlength=11')
                login_status = ui.label('').style('font-size:12px;min-height:16px')

                def _status(text: str, color: str = '') -> None:
                    login_status.style(f'color:{color}' if color else 'opacity:.75') \
                        .set_text(text)

                def _run_bg(label: str, fn, done) -> None:  # noqa: ANN001 - 通用后台执行
                    """fn() 在后台线程跑，完成/失败都回 UI 线程调 done(result)。"""
                    holder: dict[str, Any] = {}

                    def _work() -> None:
                        try:
                            holder['ok'] = fn()
                        except WuwaError as exc:
                            holder['err'] = str(exc)
                        except Exception as exc:  # noqa: BLE001
                            holder['err'] = f'未知错误：{exc}'

                    threading.Thread(target=_work, daemon=True).start()

                    def _check() -> None:
                        if not holder:
                            ui.timer(0.5, _check, once=True)
                            return
                        done(holder.get('ok'), str(holder.get('err') or ''))

                    ui.timer(0.5, _check, once=True)
                    _status(f'{label}…')

                def _after_sms(result: Any, err: str) -> None:
                    if err:
                        wuwa_login['left'] = 0
                        _status(f'验证码发送失败：{err}', 'var(--pill-danger)')
                        return
                    if result == 'need_geetest':
                        # 服务器要求极验：在弹窗内嵌 gt4 滑块，通过后回调发码
                        _status('请完成滑块人机验证')
                        ui.run_javascript(WUWA_GT4_JS)
                        return
                    wuwa_login['left'] = 60
                    _status('验证码已发送，请查收短信', 'var(--pill-ok)')

                def _get_code() -> None:
                    if wuwa_login['left'] > 0:
                        return
                    mobile = str(phone_input.value or '').strip()
                    if not mobile.isdigit() or len(mobile) != 11:
                        _status('请输入 11 位手机号', 'var(--pill-warn)')
                        return
                    wuwa_login['mobile'] = mobile
                    _run_bg('发送验证码', lambda: send_sms(mobile), _after_sms)

                code_input = ui.input(placeholder='短信验证码', label='短信验证码') \
                    .classes('w-full').props('outlined dense maxlength=6')
                wuwa_login['code'] = code_input

                def _do_login() -> None:
                    code = str(code_input.value or '').strip()
                    if not code.isdigit():
                        _status('请输入短信验证码', 'var(--pill-warn)')
                        return
                    mobile = wuwa_login.get('mobile') or str(phone_input.value or '').strip()

                    def _done(token: Any, err: str) -> None:
                        if err:
                            _status(f'登录失败：{err}', 'var(--pill-danger)')
                            return
                        SETTINGS['wuwa_token'] = str(token)
                        save_settings()
                        wuwa_state['data'], wuwa_state['err'], wuwa_state['snap'] = None, '', None
                        wuwa_dlg.close()
                        _fetch_wuwa()
                        _fast_notify('库街区登录成功，体力数据已同步', type='positive')

                    _run_bg('登录中', lambda: sms_login(mobile, code), _done)

                def _on_geetest_done(event) -> None:
                    """极验滑块通过 → JS 回传 validate JSON → 带极验数据重发验证码。"""
                    if not wuwa_login['open'] or not wuwa_login['mobile']:
                        return
                    try:
                        import json as _json  # noqa: PLC0415
                        payload = event.args
                        if isinstance(payload, (list, tuple)):
                            payload = payload[0]
                        geetest_json = payload if isinstance(payload, str) else _json.dumps(payload)
                        _json.loads(geetest_json)  # 先校验合法性
                    except Exception:  # noqa: BLE001
                        return
                    _status('验证通过，正在发送验证码…', 'var(--pill-ok)')
                    _run_bg('发送验证码',
                            lambda: send_sms(wuwa_login['mobile'], geetest_json),
                            _after_sms)

                ui.on('wuwa_geetest_done', _on_geetest_done)
                ui.on('wuwa_geetest_fail', lambda event: _status(
                    '人机验证失败：' + str(event.args), 'var(--pill-danger)')
                    if wuwa_login['open'] else None)

                # 极验滑块容器（gt4 popup 会盖在弹窗上层）
                ui.element('div').props('id=wuwa-captcha').style('min-height:2px')

                with ui.row().classes('w-full items-center justify-between') \
                        .style('margin-top:4px'):
                    code_btn = ui.button('获取验证码', on_click=_get_code) \
                        .props('flat no-caps')
                    ui.button('登录', icon='login', on_click=_do_login) \
                        .props('unelevated no-caps')

                def _tick() -> None:
                    """重发倒计时：每秒减 1，归零后恢复按钮。"""
                    left = wuwa_login['left']
                    if left <= 0:
                        code_btn.enable().set_text('获取验证码')
                        return
                    wuwa_login['left'] = left - 1
                    code_btn.disable().set_text(f'重发({left}s)')

                ui.timer(1, _tick)

                def _on_open() -> None:
                    wuwa_login['open'] = True

                wuwa_dlg.on('show', _on_open)
                wuwa_dlg.on('hide', lambda: wuwa_login.update(open=False))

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
