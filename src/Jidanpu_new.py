#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
集单铺数据抓取模块
重构版本：支持模块导入和自动抓取
"""

import requests
import json
import os
import sys
import traceback
from pathlib import Path
import math
import time
import random
from datetime import datetime, timedelta

# ---------- 路径配置 ----------
BASE_DIR = Path(os.environ.get('JDP_DATA_DIR') or (
    Path(sys.executable).resolve().parent if getattr(sys, 'frozen', False)
    else Path(__file__).resolve().parent.parent))
COOKIE_FILE = BASE_DIR / 'jidanpu.json'
SALARY_FILE = BASE_DIR / 'salary.json'
IOG_FILE = BASE_DIR / 'iog.json'
AMOUNT_FILE = BASE_DIR / 'amount.json'
INFO_FILE = BASE_DIR / 'my_info.json'
ORDER_FILE = BASE_DIR / 'order.json'
ORDERAMP_FILE = BASE_DIR / 'order_emp.json'
BILL_FILE = BASE_DIR / 'bill_summary.json'  # 在线清算汇总（只存最近一条打款记录）
ORDER_STAT_FILE = BASE_DIR / 'my_order_stat.json'  # 我的订单汇总（接单总价 TotalRecFee）
SAVE_FILE = BASE_DIR / 'cache.json'

# 登录过期标志：任一业务接口返回「请先登录」时置位，
# UI 层（Jidanpu_UI）轮询此标志弹提示并跳回登录页
LOGIN_EXPIRED = False

# ---------- 工具函数 ----------
def to_float(value):
    """安全转 float，失败返回 0"""
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def w_json(json_file, data, unique_key='', get_key='data', is_cover=0):
    """写入JSON文件，支持去重和合并"""
    path = Path(json_file)
    path.parent.mkdir(parents=True, exist_ok=True)
    
    # 提取数据
    if isinstance(data, dict) and get_key in data:
        data = data[get_key]  # 提取data字段
    
    if not isinstance(data, list):
        data = [data] if data is not None else []
    
    # 读取现有数据
    origin_data = []
    if path.exists() and path.stat().st_size > 0:
        try:
            with open(path, 'r', encoding='utf-8') as f:
                origin_data = json.load(f)
            if not isinstance(origin_data, list):
                origin_data = [origin_data]
        except (json.JSONDecodeError, OSError):
            pass
    
    # 根据模式合并数据
    if unique_key and is_cover == 1:
        # 使用unique_key去重合并
        data_dict = {}
        for item in origin_data:
            if isinstance(item, dict) and unique_key in item:
                data_dict[item[unique_key]] = item
        for item in data:
            if isinstance(item, dict) and unique_key in item:
                data_dict[item[unique_key]] = item
        merged_data = list(data_dict.values())
    elif not unique_key and is_cover == 1:
        # 简单追加
        merged_data = origin_data + data
    else:
        # 覆盖模式
        merged_data = data
    
    # 写入文件
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(merged_data, f, ensure_ascii=False, indent=2)
    
    return len(merged_data)

def r_json(json_file):
    """读取JSON文件"""
    try:
        with open(json_file, 'r', encoding='utf-8') as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return None

def check_cookie_valid():
    """检查cookie是否有效"""
    cookies = r_json(COOKIE_FILE)
    if not cookies:
        return False
    
    session = requests.Session()
    session.headers.update({
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
    })
    session.cookies.update(cookies)
    
    # 测试API
    test_url = 'http://chengwang.jidanpu.com/api/UserApi/GetUserInfo'
    try:
        response = session.get(test_url, params={'_': int(time.time() * 1000)}, timeout=10)
        if response.status_code == 200:
            data = response.json()
            return isinstance(data, dict) and data.get('code') == 200
    except Exception:
        pass
    return False

# ---------- 请求函数 ----------
def _is_login_expired(data) -> bool:
    """识别「请先登录」类响应：cookie 失效时业务接口仍返回 HTTP 200，
    body 形如 {'code': '0', 'msg': "'请先登录'", 'success': False}。
    这类响应绝不能当数据写入缓存文件（会污染本地 json）。"""
    if not isinstance(data, dict):
        return False
    msg = str(data.get('msg') or '')
    return ('请先登录' in msg) or (data.get('success') is False
                                  and str(data.get('code')) not in ('200', 200))


def get_request(session, url, params, desc='请求'):
    """发送GET请求"""
    global LOGIN_EXPIRED
    try:
        response = session.get(url, params=params, timeout=15)
        if response.status_code == 200:
            data = response.json()
            if _is_login_expired(data):
                LOGIN_EXPIRED = True
                print(f'{desc}失败: 登录已失效（请先登录），跳过写入')
                return None
            LOGIN_EXPIRED = False
            print(f'{desc}成功')
            return data
        else:
            print(f'{desc}失败: {response.status_code}')
    except Exception as e:
        print(f'{desc}出错: {e}')
    return None

def post_request(session, url, data=None, desc='请求'):
    """发送POST请求"""
    global LOGIN_EXPIRED
    try:
        response = session.post(url, data=data, timeout=15)
        if response.status_code == 200:
            result = response.json()
            if _is_login_expired(result):
                LOGIN_EXPIRED = True
                print(f'{desc}失败: 登录已失效（请先登录）')
                return None
            LOGIN_EXPIRED = False
            print(f'{desc}成功')
            return result
        else:
            print(f'{desc}失败: {response.status_code}')
    except Exception as e:
        print(f'{desc}出错: {e}')
    return None

# ---------- 数据抓取函数 ----------
def fetch_internal_orders(session):
    """抓取订单大厅数据"""
    url = 'http://chengwang.jidanpu.com/OrderAjax/GetInternalOrderGrabbingList'
    params = {
        'gameName': '鸣潮',
        'page': 1,
        'limit': 50
    }
    data = get_request(session, url, params, '订单大厅')
    if data:
        count = w_json(IOG_FILE, data, 'orderId', 'data', 1)
        print(f'订单大厅数据已保存: {count}条')
        return data.get('data', [])
    return []

def fetch_order_summary(session):
    """抓取订单统计"""
    url = 'http://chengwang.jidanpu.com/UserAjax/GetHomePageMyRecOrderTotalData'
    data = post_request(session, url, {}, '订单统计')
    if data:
        w_json(AMOUNT_FILE, data, '', 'msg', 0)
        return data
    return None

def fetch_user_info(session):
    """抓取用户信息"""
    url = 'http://chengwang.jidanpu.com/api/UserApi/GetUserInfo'
    params = {'_': int(time.time() * 1000)}
    data = get_request(session, url, params, '用户信息')
    if data:
        w_json(INFO_FILE, data, 'id', 'data', 0)
        return data.get('data', {})
    return {}

def fetch_my_orders(session, days=90):
    """抓取我的订单"""
    end_date = datetime.now().strftime('%Y-%m-%d')
    start_date = (datetime.now() - timedelta(days=days)).strftime('%Y-%m-%d')
    
    url = 'http://chengwang.jidanpu.com/OrderAjax/GetMyOrderList'
    params = {
        'gameName': '鸣潮',
        'sDate': start_date,
        'eDate': end_date,
        'page': 1,
        'limit': 100
    }
    
    data = get_request(session, url, params, '我的订单')
    # 防护：响应必须是合法结构（含 count 字段）才允许写缓存，
    # 避免登录失效等异常空响应清空本地缓存
    if isinstance(data, dict) and 'count' in data and isinstance(data.get('data'), list):
        orders = data.get('data', [])
        # 有分页时抓取所有页面，全部成功后一次性覆盖写入，
        # 保证本地缓存与网站「我的订单」列表精确一致（网站移除的订单本地同步移除）
        total = int(data.get('count') or 0)
        full = True
        if total > len(orders):
            pages = math.ceil(total / 100)
            for page in range(2, pages + 1):
                params['page'] = page
                page_data = get_request(session, url, params, f'我的订单第{page}页')
                if page_data:
                    orders.extend(page_data.get('data', []))
                else:
                    full = False
                time.sleep(0.5)
        if full:
            w_json(ORDER_FILE, orders, '', 'data', 0)  # 覆盖模式：与网站列表精确同步
            # 保存接单总价（GetMyOrderList 响应根部的 TotalRecFee），
            # 接口缺失时退回用 recFee 累加，供首页「我的订单」金额统计使用
            total_fee = to_float(data.get('TotalRecFee') or data.get('totalRecFee'))
            if total_fee <= 0:
                total_fee = sum(to_float(o.get('recFee')) for o in orders)
            try:
                ORDER_STAT_FILE.write_text(json.dumps({
                    'TotalRecFee': total_fee,
                    'count': len(orders),
                    'time': datetime.now().strftime('%Y-%m-%d %H:%M'),
                }, ensure_ascii=False), encoding='utf-8')
            except OSError:
                pass
        else:
            w_json(ORDER_FILE, data, 'orderId', 'data', 1)  # 分页失败时退回合并写入，避免丢数据
        print(f'我的订单已保存: {len(orders)}条')
        return orders
    return []

def fetch_my_income(session, days=90):
    """抓取收入数据"""
    end_date = datetime.now().strftime('%Y-%m-%d')
    start_date = (datetime.now() - timedelta(days=days)).strftime('%Y-%m-%d')
    
    url = 'http://chengwang.jidanpu.com/EmpAjax/GetMyEmp'
    params = {
        'gameName': '鸣潮',
        'sDate': start_date,
        'eDate': end_date,
        'page': 1,
        'limit': 100
    }
    
    data = get_request(session, url, params, '收入数据')
    if not data:
        return []
    
    income = data.get('data', [])
    count = w_json(ORDERAMP_FILE, data, 'empId', 'data', 1)
    print(f'收入数据已保存: {count}条')
    
    # 如果有分页，抓取所有页面
    total = data.get('count', 0)
    if total > len(income):
        pages = math.ceil(total / 100)
        for page in range(2, pages + 1):
            params['page'] = page
            page_data = get_request(session, url, params, f'收入数据第{page}页')
            if page_data:
                income.extend(page_data.get('data', []))
                w_json(ORDERAMP_FILE, page_data, 'empId', 'data', 1)
            time.sleep(0.5)
    
    print(f'收入数据抓取完成: {len(income)}条')
    return income

def fetch_salary_messages(session):
    """抓取结算消息"""
    url = 'http://chengwang.jidanpu.com/UserAjax/GetMyMessageList'
    params = {
        'page': 1,
        'limit': 10,
        'isRead': 'N',
        '_': int(time.time() * 1000)
    }
    data = get_request(session, url, params, '结算消息')
    if data:
        w_json(SALARY_FILE, data, 'msgId', 'data', 0)
        return data.get('data', [])
    return []

def fetch_bill_summary(session):
    """抓取在线清算汇总列表，只保留距离当前时间最近的一条打款记录"""
    url = 'http://chengwang.jidanpu.com/EmpAjax/GetMyOnLineBillSummaryList'
    now = datetime.now()
    params = {
        'stime': (now - timedelta(days=183)).strftime('%Y-%m-%d') + ' 00:00:00',
        'etime': now.strftime('%Y-%m-%d') + ' 23:59:59',
    }
    data = get_request(session, url, params, '清算汇总')
    # 防护：响应必须是合法结构（含非空 data 列表）才写缓存，
    # 避免登录失效等异常空响应清空本地缓存
    if isinstance(data, dict) and isinstance(data.get('data'), list) and data.get('data'):
        rows = data['data']

        def _sort_key(row):
            # createTime 形如 "10-27 15:14"（不带年份，跨年时按未来日期回退一年推断）
            text = str(row.get('createTime') or '')
            try:
                dt = datetime.strptime(f'{now.year} {text}', '%Y-%m-%d %H:%M')
                if dt > now:
                    dt = dt.replace(year=now.year - 1)
                return dt
            except ValueError:
                return datetime.min

        latest = max(rows, key=_sort_key)  # 接口本身倒序，这里再按时间取最近一条兜底
        w_json(BILL_FILE, [latest], '', 'data', 0)  # 覆盖写：缓存只保留一条
        print(f'清算汇总已保存: 最近一条 {latest.get("createTime")} 实到 {latest.get("realAmount")}')
        return [latest]
    return []

# ---------- 主函数 ----------
def fetch_all_data():
    """抓取所有数据

    注意：不要在入口用 check_cookie_valid 一票否决——站点存在两套鉴权，
    /api/UserApi 判定登录失效时，/EmpAjax /UserAjax 等业务接口仍可能正常
    返回数据（实测如此）。硬闸门会导致收入/清算/结算消息全部停止更新。
    改为每步独立 try/except：哪个接口失败就跳过哪个，互不拖累。
    """
    print('开始抓取集单铺数据...')

    try:
        # 初始化会话
        session = requests.Session()
        session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
        })

        # 加载cookie
        cookies = r_json(COOKIE_FILE)
        if cookies:
            session.cookies.update(cookies)

        # 顺序抓取数据（每步独立容错，失败不影响后续步骤）
        steps = [
            ('用户信息', lambda: fetch_user_info(session)),
            ('订单统计', lambda: fetch_order_summary(session)),
            ('订单大厅', lambda: fetch_internal_orders(session)),
            ('我的订单', lambda: fetch_my_orders(session)),
            ('收入数据', lambda: fetch_my_income(session)),
            ('结算消息', lambda: fetch_salary_messages(session)),
            ('清算汇总', lambda: fetch_bill_summary(session)),
        ]
        for i, (name, fn) in enumerate(steps, 1):
            try:
                result = fn()
                if name == '订单大厅':
                    print(f'{i}. 订单大厅: {len(result)}条')
                elif name == '我的订单':
                    print(f'{i}. 我的订单: {len(result)}条')
                elif name == '收入数据':
                    print(f'{i}. 收入数据: {len(result)}条')
                elif name == '结算消息':
                    print(f'{i}. 结算消息: {len(result)}条')
                elif name == '清算汇总':
                    print(f'{i}. 清算汇总: {len(result)}条')
                else:
                    print(f'{i}. {name}已更新')
            except Exception as e:
                print(f'{i}. {name}抓取失败: {e}')
                traceback.print_exc()

        print('数据抓取完成！')
        return True

    except Exception as e:
        print(f'抓取数据时出错: {e}')
        traceback.print_exc()
        return False

def main():
    """命令行入口"""
    if fetch_all_data():
        print('执行成功')
        return 0
    else:
        print('执行失败')
        return 1

if __name__ == '__main__':
    sys.exit(main())
