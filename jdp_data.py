"""集鸡蛋铺接单助手 · 数据层：本地 JSON 汇总统计与表格行列裁剪（含列规格常量）。"""

from __future__ import annotations

from typing import Any

from jdp_common import (
    AMOUNT_FILE,
    BILL_FILE,
    COOKIE_FILE,
    INFO_FILE,
    IOG_FILE,
    ORDER_EMP_FILE,
    ORDER_FILE,
    ORDER_STAT_FILE,
    ORDER_VIEW_MAP,
    as_list,
    money,
    read_json,
    short,
    to_float,
)
def overview() -> dict[str, Any]:
    amount = as_list(read_json(AMOUNT_FILE))
    totals = amount[0] if amount else {}
    income = as_list(read_json(ORDER_EMP_FILE))
    orders = as_list(read_json(ORDER_FILE))
    hall = as_list(read_json(IOG_FILE))
    info = as_list(read_json(INFO_FILE))
    account = info[0] if info else {}

    income_sum = sum(to_float(item.get('tempAmount')) for item in income)
    last_income = max((str(item.get('completeTime') or '') for item in income), default='')
    cookie_ok = COOKIE_FILE.exists() and COOKIE_FILE.stat().st_size > 2

    # 最近清算：在线清算汇总接口（EmpAjax/GetMyOnLineBillSummaryList）里
    # 距离当前时间最近的一条打款记录（fetch_bill_summary 已完成挑选，缓存只存一条）
    settle: dict[str, Any] = {}
    bills = as_list(read_json(BILL_FILE))
    if bills:
        bill = bills[0]
        settle = {
            'amount': f'{to_float(bill.get("payAmount")):,.2f}',
            'real': f'{to_float(bill.get("realAmount")):,.2f}',
            'time': str(bill.get('createTime') or ''),
        }

    return {
        'order_count': int(to_float(totals.get('orderCount'))) or len(orders),
        'order_fee': to_float(totals.get('orderFee')),
        'no_settle_count': int(to_float(totals.get('noSettCount'))),
        'no_settle_amount': to_float(totals.get('noSettAmount')),
        'no_complete_count': int(to_float(totals.get('noComplateCount'))),
        'income_count': len(income),
        'income_sum': income_sum,
        'my_orders': len(orders),
        'hall_count': len(hall),
        'last_income': last_income or '—',
        'settle': settle,
        'name': str(account.get('name') or '未登录'),
        'account': str(account.get('account') or '-'),
        'phone': str(account.get('phone') or '-'),
        'uid': str(account.get('jdpUid') or '-'),
        'logged_in': cookie_ok,
    }


def income_series(days: int = 7) -> list[tuple[str, float]]:
    """按完成日期聚合收入，取最近几天。"""
    buckets: dict[str, float] = {}
    for item in as_list(read_json(ORDER_EMP_FILE)):
        raw = str(item.get('completeTime') or item.get('createTime') or '')
        key = raw[:5]
        if len(key) == 5 and key[2] == '-':
            buckets[key] = buckets.get(key, 0.0) + to_float(item.get('tempAmount'))
    return sorted(buckets.items(), key=lambda kv: kv[0])[-days:]


# 首页「我的订单」金额分组：验收中 / 代肝中（含待上号、代练中等进行中状态）
_VERIFY_STA = {'待验收'}
_GRIND_STA = {'待上号', '代练中', '代肝中'}


def my_order_amounts() -> dict[str, Any]:
    """我的订单金额统计：总金额 + 验收中 + 代肝中。

    总金额优先用 GetMyOrderList 响应的 TotalRecFee（Jidanpu_new 同步订单时落盘
    my_order_stat.json），接口没给或文件缺失时退回 recFee 累加。
    """
    orders = as_list(read_json(ORDER_FILE))
    stat = read_json(ORDER_STAT_FILE)
    total = to_float(stat.get('TotalRecFee')) if isinstance(stat, dict) else 0.0
    if total <= 0:
        total = sum(to_float(o.get('recFee')) for o in orders)
    verify = [o for o in orders if str(o.get('orderSta') or '') in _VERIFY_STA]
    grind = [o for o in orders if str(o.get('orderSta') or '') in _GRIND_STA]
    return {
        'total': total,
        'verify': sum(to_float(o.get('recFee')) for o in verify),
        'verify_count': len(verify),
        'grind': sum(to_float(o.get('recFee')) for o in grind),
        'grind_count': len(grind),
    }


def attach_settle_status(items: list[dict]) -> None:
    """给订单行补清算状态（就地修改）：用收入记录（GetMyEmp）里的
    settingSta 按 orderId 关联——Y=已清算、N=未清算。
    只对已完成订单展示（进行中的订单谈不上清算，显示 —）。
    """
    settle = {str(i.get('orderId') or ''): str(i.get('settingSta') or '').strip().upper()
              for i in as_list(read_json(ORDER_EMP_FILE))
              if str(i.get('orderSta') or '') == '已完成'}
    for item in items:
        sta = settle.get(str(item.get('orderId') or ''))
        item['settleSta'] = '已清算' if sta == 'Y' else '未清算' if sta == 'N' else '—'


def attach_income_settle(items: list[dict]) -> None:
    """订单收入标签用：记录本身就是 GetMyEmp 数据，直接读自身 settingSta
    转成可读文案（Y=已清算、N=未清算）。
    """
    for item in items:
        sta = str(item.get('settingSta') or '').strip().upper()
        item['settleSta'] = '已清算' if sta == 'Y' else '未清算' if sta == 'N' else '—'


def build_rows(items: list[dict], spec: list[tuple[str, str]],
               full_fields: set[str] | None = None) -> tuple[list[dict], list[dict]]:
    """把接口数据裁剪成表格需要的列。

    full_fields 中的字段保留全文不截断（配合 make_table 的 tooltip_fields 做悬停气泡）。
    """
    # __ 开头的是动作伪列：不依赖数据字段，始终渲染
    fields = [field for field, _ in spec
              if field.startswith('__') or any(field in item for item in items)]
    columns = [
        {'name': field, 'label': label, 'field': field, 'align': 'left', 'sortable': True}
        for field, label in spec if field in fields
    ]
    full_fields = full_fields or set()
    rows: list[dict] = []
    for index, item in enumerate(items):
        row: dict[str, Any] = {'id': f'{item.get("orderId") or item.get("empId") or index}-{index}'}
        for field in fields:
            if field == '__grab':
                row[field] = str(item.get('orderId') or '')  # 按钮携带真实单号
                continue
            value = item.get(field)
            if field in {'tempAmount', 'bonusAmount', 'orderFee', 'price', 'totalAmount', 'recFee'}:
                row[field] = money(value)
            elif field in {'orderId', 'jionOrder'}:
                # 接口返回 orderIdView 时展示该单号（更短更友好），业务接口仍用真实 orderId
                view = str(item.get('orderIdView') or '')
                oid = str(item.get('orderId') or '')
                if view and oid:
                    ORDER_VIEW_MAP[view] = oid
                    value = view
                row[field] = short(value, 26)
            elif field in full_fields:
                row[field] = str(value if value not in (None, '') else '-')
            else:
                row[field] = short(value, 16)
        rows.append(row)
    return columns, rows


ORDER_SPEC = [
    ('orderId', '订单号'),
    ('project', '订单内容'),
    ('orderSta', '状态'),
    ('settleSta', '清算'),
    ('recOrderTime', '接单时间'),
    ('recFee', '金额'),
]

# 首页「我的订单」精简列：用订单内容（project）替代游戏/项目，内容悬停气泡看全文
# 列语义与原网站对齐：接单时间=recOrderTime、金额=recFee、清算=settingSta（GetMyEmp 关联）
HOME_ORDER_SPEC = [
    ('orderId', '订单号'),
    ('project', '订单内容'),
    ('orderSta', '状态'),
    ('settleSta', '清算'),
    ('recOrderTime', '接单时间'),
    ('recFee', '金额'),
]

INCOME_SPEC = [
    ('jionOrder', '订单号'),   # 收入记录用 jionOrder（接单号），与我的订单的 orderId 区分
    ('dlProject', '订单内容'),
    ('bonusAmount', '奖励'),
    ('orderSta', '状态'),
    ('settleSta', '清算'),
    ('completeTime', '完成时间'),
]

HALL_SPEC = [
    ('jionOrder', '订单号'),   # 大厅展示 jionOrder（接单号），与订单收入的单号保持一致
    ('gameName', '游戏'),
    ('project', '项目'),
    ('recFee', '价格'),
    ('hours', '时长'),
    ('__grab', '操作'),   # 伪列：渲染「抢单」按钮（值携带真实 orderId）
]
