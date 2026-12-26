import requests
import json
import os
from pathlib import Path
import schedule
import math
import time
import random
import sys
import config  # 账号配置（从 config.json 或环境变量读取，禁止硬编码）

# --------路径配置---------
BASE_DIR = Path(os.environ.get('JDP_DATA_DIR') or (
    Path(sys.executable).resolve().parent if getattr(sys, 'frozen', False)
    else Path(__file__).resolve().parent.parent)) #数据根目录（源码= 仓库根，打包= exe 所在目录，可用 JDP_DATA_DIR 覆盖）
COOKIE_FILE = BASE_DIR / "jidanpu.json" #登录cookie所在
SALARY_FILE = BASE_DIR / "salary.json" #工资信息
IOG_FILE = BASE_DIR / "iog.json" #大厅订单
AMOUNT_FILE = BASE_DIR / "amount.json" #订单总额
INFO_FILE = BASE_DIR / "my_info.json" #账户信息(支付宝/微信)
ORDER_FILE = BASE_DIR / "order.json" #指派订单信息
ORDERAMP_FILE = BASE_DIR / "order_emp.json" #订单收入
SAVE_FILE = BASE_DIR / "cache.json" #缓存文件

#统一校验请求函数
def post_judge_request(url, params):
    if params:
        result_res = session.post(url, params=params, timeout=10)
    else:
        result_res = session.post(url, timeout=10)

    if result_res.status_code == 200:
        print("响应成功")
        return result_res.json()
    else:
        print("Cookie 已过期或有其他错误,错误码:", result_res.status_code)


def get_judge_request(url, params, who):
    result_res = session.get(url, params=params, timeout=10)
    if result_res.status_code == 200:
        print(f"{who}查询成功")
        print(f"{who}列表:", result_res.json())
        return result_res.json()
    else:
        print(f"Cookie 已过期或有其他错误,{who}错误码:", result_res.status_code)

#删除json文件内容
def clear_json(file):
    with open(file, "w", encoding="utf-8") as f:
        json.dump({}, f)
    print("文件内容已清空")

#检查json文件
def check_json_file(file):
    if not os.path.exists(file):
        return True, "文件不存在"
    if os.path.getsize(file):
        return True, "文件大小为0字节"

    #解析json
    try:
        with open(file, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not data:
            return True, "JSON 内容为空字典或空列表"

        return False, "文件包含数据"
    except json.JSONDecodeError:
        clear_json(file)
        return True, "文件不是有效JSON格式"
    except Exception as e:
        clear_json(file)
        return True, f"未知错误:{e}"

#统一管理json
'''
    @json_file 要保存到的文件
    @data 响应数据
    @unique_key 唯一标识，用来去重
    @get_key 提取元组的关键键
    @is_cover 是否覆盖
'''
def w_json(json_file, data, unique_key, get_key, is_cover): #写入指定json文件

    path = Path(json_file) #转化成路径格式

    path.parent.mkdir(parents=True, exist_ok=True) #自动创建父文件夹

    print("data初始值:", data)
    #对新数据校验并处理
    if isinstance(data, dict):
        data = data.get(get_key, []) #获取大列表中的元组键

    print("修改后新数据信息data条数:", len(data))
    #预先保存原始数据(登录不适用)
    origin_data = []
    if json_file.exists() and json_file.stat().st_size > 0:
        try:
            with open(json_file, "r", encoding="utf-8") as f:
                origin_data = json.load(f)
            if not isinstance(origin_data, list):#确保是一个列表
                origin_data = [origin_data]
        except json.JSONDecodeError:
            pass

    #新数据转变成列表
    if not isinstance(data, list):
        data = [data]

    print("未修改o_data条数::", len(origin_data))
    #新数据读入原始数据，并去重
    if unique_key and is_cover == 1:
        data_dict = {}
        #处理旧数据
        for item in origin_data:
            if isinstance(item, dict) and unique_key in item:
                data_dict[item[unique_key]] = item
        print("旧数据信息条数:", len(data_dict))
        #再处理新数据
        for item in data:
            if isinstance(item, dict) and unique_key in item:
                data_dict[item[unique_key]] = item
        print("处理新数据后的信息条数", len(data_dict))
        #转换成列表
        merged_data = list(data_dict.values())
    elif not unique_key and is_cover == 1:
        #简单列表拼接
        merged_data = origin_data + data
    elif is_cover == 0:
        merged_data = data

    #写入所有数据
    with open(json_file, "w", encoding="utf-8") as f:
        json.dump(merged_data, f, ensure_ascii=False, indent=4)
    print(f"文件写入成功,共有{len(merged_data)}条数据")

def r_json(json_file): #读指定json文件
    with open(json_file, "r", encoding="utf-8") as f:
        result_json = json.load(f)
    return result_json

def week_tasks():
    # 结算列表 (每周查询)
    my_message_list_url = "http://chengwang.jidanpu.com/UserAjax/GetMyMessageList"
    my_message_list_params = {
        "page": 1,
        "limit": 1,
        "isRead": 'N',
        "_": 1792492896854
    }
    my_message_list_data = get_judge_request(my_message_list_url, my_message_list_params, "结算信息")
    w_json(SALARY_FILE, my_message_list_data, "msgId", 'data', 0)

#伪装请求头
headers = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}

#模拟浏览器登录
session = requests.session()
session.headers.update({
"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
})
login_url = "http://chengwang.jidanpu.com/Login/Login"

#首次登录登录
#登录装载  有一项登录设备检查，deviceInfo 暂时不写
entity_json = check_json_file(COOKIE_FILE) #检查文件是否空值，若空，需要重新登录
if entity_json[0]:
    try:
        payload = config.get_account()  # 从 config.json 或环境变量读取账号，禁止硬编码
    except RuntimeError as e:
        print(f'无法登录：{e}')
        print('请创建 config.json 或设置 JIDANPU_USERNAME/JIDANPU_PASSWORD 环境变量，')
        print('或先在 UI 中登录一次让 jidanpu.json 生成 cookie。')
        raise SystemExit(1)
    #发送请求
    f_login_r = session.post(login_url, data=payload)

    #检查是否登录成功
    if f_login_r.status_code == 200:
        print("登录成功")

        # 保存cookie到json
        cookie_dict = session.cookies.get_dict()
        with open(COOKIE_FILE, "w", encoding="utf-8") as f:
            json.dump(cookie_dict, f, ensure_ascii=False, indent=4)

        print("cookie保存成功")
    else:
        print("登陆失败,状态码:", f_login_r.status_code)

    #登录cookie提取
    with open(COOKIE_FILE, "r", encoding="utf-8") as f:
        saved_cookies = json.load(f)
else:
    login_r = session.post(login_url)
    #尝试请求
    if "请登录" in login_r.text or login_r.status_code == 401:
        print("Cookie 已过期，请重新登录")
    else:
        print("请求查询成功")
        print(login_r.text[:500])

#                   ------分割线-------

#内部抢单列表  GetInternalOrderGrabbingList
GetInternalOrderGrabbingList_url = "http://chengwang.jidanpu.com/OrderAjax/GetInternalOrderGrabbingList"
GetInternalOrderGrabbingListParams = {
    "gameName": "鸣潮",
    "page": 1,
    "limit": 20
}
GetInternalOrderGrabbingList_data = get_judge_request(GetInternalOrderGrabbingList_url, GetInternalOrderGrabbingListParams, "内部抢单大厅")
w_json(IOG_FILE, GetInternalOrderGrabbingList_data, "orderId", 'data', 0)

#GetHomePageMyRecOrderTotalData 订单数量和总接单价格
GetHomePageMyRecOrderTotalData_url = "http://chengwang.jidanpu.com/UserAjax/GetHomePageMyRecOrderTotalData"
GetHomePageMyRecOrderTotalData_data = post_judge_request(GetHomePageMyRecOrderTotalData_url, {})
print("GPMROTD响应数据:", GetHomePageMyRecOrderTotalData_data)
w_json(AMOUNT_FILE, GetHomePageMyRecOrderTotalData_data, {}, 'msg', 0)


#GetUserInfo 个人信息
GetUserInfo_url = "http://chengwang.jidanpu.com/api/UserApi/GetUserInfo"
GetUserInfo_params = {
    "_": '1792563458573'
}
GetUserInfo_data = get_judge_request(GetUserInfo_url, GetUserInfo_params, "GetUserInfo")
w_json(INFO_FILE, GetUserInfo_data, 'id', 'data', 0)


# GetMyOrderList 我的当前订单
GetMyOrderList_url = "http://chengwang.jidanpu.com/OrderAjax/GetMyOrderList"
GetMyOrderList_params = {
    "gameName": "鸣潮",
    "sDate": "2026-04-21",
    "eDate":"2026-10-21",
    "page": 1,
    "limit": 20
}
GetMyOrderList_data = get_judge_request(GetMyOrderList_url, GetMyOrderList_params, "我的订单信息:")
w_json(ORDER_FILE, GetMyOrderList_data, 'orderId', 'data', 1)

# 我的订单收入，多页查询
GetMyEmp_url = "http://chengwang.jidanpu.com/EmpAjax/GetMyEmp"
GetMyEmp_params = {
    "gameName": "鸣潮",
    "sDate": "2026-04-21",
    "eDate":"2026-10-21",
    "page": 1,
    "limit": 20
}
GetMyEmp_data = get_judge_request(GetMyEmp_url, GetMyEmp_params, "订单收入")
print("正在请求第一页:")
w_json(ORDERAMP_FILE, GetMyEmp_data, 'empId', 'data', 1)
count = GetMyEmp_data.get('count', 0)
if count == 0:
    print("未读取到收入列表")
else:
    limit = GetMyEmp_params.get("limit", 20)
    pages = math.ceil(count / limit)
    print(f"共有{pages}页，开始循环")
    for p in range(1, pages + 1):
        print(f"获取第{p}页")

        GetMyEmp_params["page"] = p

        GetMyEmp_data = get_judge_request(GetMyEmp_url, GetMyEmp_params, f"第{p}页订单收入")
        w_json(ORDERAMP_FILE, GetMyEmp_data, 'empId', 'data', 1)

        time.sleep(random.uniform(1.0, 2.0))

print("订单收入获取完毕")

#TODO 抓取上传图片
