"""认证模块 - 处理集单铺登录逻辑"""

import json
import os
import sys
import time
from pathlib import Path
from typing import Dict, Tuple, Optional, Any

import requests

BASE_DIR = Path(os.environ.get('JDP_DATA_DIR') or (
    Path(sys.executable).resolve().parent if getattr(sys, 'frozen', False)
    else Path(__file__).resolve().parent.parent))

# 配置文件路径
COOKIE_FILE = BASE_DIR / 'jidanpu.json'
CONFIG_FILE = BASE_DIR / 'config.json'

# API端点
LOGIN_URL = 'http://chengwang.jidanpu.com/Login/Login'
BASE_URL = 'http://chengwang.jidanpu.com'
USER_AGENT = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'

# 站点加了雷池 WAF：裸 POST（缺 Referer/Origin）会被 468 人机验证页拦截，
# 带上正常浏览器行为头可大幅降低拦截率（实测 2026-11）
WAF_HEADERS = {
    'Referer': BASE_URL + '/Login/Login',
    'Origin': BASE_URL,
    'X-Requested-With': 'XMLHttpRequest',
    'Accept': 'application/json, text/javascript, */*; q=0.01',
}

class AuthError(Exception):
    """认证错误"""
    pass

def load_cookies() -> Optional[Dict[str, str]]:
    """加载已保存的cookie"""
    if not COOKIE_FILE.exists() or COOKIE_FILE.stat().st_size == 0:
        return None
    
    try:
        with open(COOKIE_FILE, 'r', encoding='utf-8') as f:
            cookies = json.load(f)
        return cookies if isinstance(cookies, dict) else None
    except (json.JSONDecodeError, OSError):
        return None

def save_cookies(cookies: Dict[str, str]) -> bool:
    """保存cookie到文件"""
    try:
        COOKIE_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(COOKIE_FILE, 'w', encoding='utf-8') as f:
            json.dump(cookies, f, ensure_ascii=False, indent=2)
        return True
    except (OSError, TypeError):
        return False

def clear_cookies() -> bool:
    """清除cookie"""
    try:
        if COOKIE_FILE.exists():
            COOKIE_FILE.unlink()
        return True
    except OSError:
        return False

def check_cookie_valid(cookies: Optional[Dict[str, str]] = None) -> bool:
    """检查cookie是否有效"""
    session = requests.Session()
    session.headers.update({'User-Agent': USER_AGENT, **WAF_HEADERS})
    
    if cookies:
        requests.utils.add_dict_to_cookiejar(session.cookies, cookies)
    
    # 使用一个简单的API测试cookie是否有效
    test_url = 'http://chengwang.jidanpu.com/api/UserApi/GetUserInfo'
    params = {'_': int(time.time() * 1000)}
    
    try:
        # 同样应对 WAF 概率性 468 拦截（只重试，判定逻辑保持原样）
        response = None
        for attempt in range(5):
            response = session.get(test_url, params=params, timeout=10)
            if response.status_code != 468:
                break
            time.sleep(0.6 * (attempt + 1))

        if response.status_code == 200:
            data = response.json()
            # 检查响应是否包含用户信息
            if isinstance(data, dict) and data.get('code') == 200:
                return True
    except (requests.RequestException, json.JSONDecodeError):
        pass

    return False

def login(username: str, password: str, save_cookie: bool = True) -> Tuple[bool, str, Optional[Dict[str, str]]]:
    """使用用户名和密码登录
    
    Args:
        username: 用户名
        password: 密码
        save_cookie: 是否保存cookie到文件
        
    Returns:
        (成功标志, 消息, cookie字典)
    """
    
    if not username or not password:
        return False, '用户名和密码不能为空', None
    
    session = requests.Session()
    session.headers.update({'User-Agent': USER_AGENT, **WAF_HEADERS})

    payload = {
        'acc': username,
        'pwd': password,
        'isRemember': 1
    }
    
    try:
        # WAF 概率性拦截（468 人机验证页），重试即可放行
        response = None
        for attempt in range(5):
            response = session.post(LOGIN_URL, data=payload, timeout=10)
            if response.status_code != 468:
                break
            time.sleep(0.6 * (attempt + 1))

        if response.status_code != 200:
            return False, f'登录请求失败，状态码: {response.status_code}', None
        
        # 解析 JSON 响应（API 返回格式: {"code":0,"msg":"...","data":"..."}）
        try:
            body = response.json()
        except (json.JSONDecodeError, ValueError):
            return False, f'登录响应解析失败，响应内容: {response.text[:200]}', None

        # Login/Login 接口成功 code=1（失败 code=0）
        # GetUserInfo 接口成功 code=200（失败 code=0）
        code = body.get('code') if isinstance(body, dict) else None
        msg = body.get('msg', '') if isinstance(body, dict) else ''

        if code == 0:
            return False, msg or '登录失败，请检查用户名和密码', None
        if code not in (1, 200):
            return False, msg or f'登录失败（code={code}）', None
        
        # 获取 cookie
        cookies = session.cookies.get_dict()
        if not cookies:
            return False, '登录成功但未获取到有效 cookie', None

        # 保存 cookie（不论是否二次校验，先存下来让后续 API 尝试）
        if save_cookie:
            save_cookies(cookies)
        
        # 可选的二次校验：验证 cookie 能否访问用户信息
        if not check_cookie_valid(cookies):
            # cookie 可能需要过会儿才生效，不阻塞登录成功判定
            # 但给个提示
            return True, '登录成功（cookie 待验证）', cookies
        
        return True, '登录成功', cookies
        
    except requests.RequestException as e:
        return False, f'网络请求失败: {str(e)}', None
    except Exception as e:
        return False, f'登录过程出错: {str(e)}', None

def auto_login() -> Tuple[bool, str, Optional[Dict[str, str]]]:
    """自动登录：先尝试使用保存的cookie，如果无效则使用配置文件中的账号"""
    
    # 1. 尝试使用已保存的cookie
    cookies = load_cookies()
    if cookies and check_cookie_valid(cookies):
        return True, '使用已保存的cookie登录成功', cookies
    
    # 2. 尝试从配置文件获取账号
    username, password = load_credentials_from_config()
    if username and password:
        return login(username, password, save_cookie=True)
    
    return False, '请先登录', None

def load_credentials_from_config() -> Tuple[Optional[str], Optional[str]]:
    """从配置文件或环境变量加载凭证"""
    
    # 优先使用环境变量
    username = os.environ.get('JIDANPU_USERNAME')
    password = os.environ.get('JIDANPU_PASSWORD')
    
    if username and password:
        return username, password
    
    # 尝试从配置文件读取
    if CONFIG_FILE.exists():
        try:
            with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                config = json.load(f)
            
            if isinstance(config, dict) and 'account' in config:
                account = config['account']
                username = account.get('username', '')
                password = account.get('password', '')
                
                if username and password:
                    return username, password
        except (json.JSONDecodeError, OSError):
            pass
    
    return None, None

def is_logged_in() -> bool:
    """检查用户是否已登录"""
    cookies = load_cookies()
    return cookies is not None and check_cookie_valid(cookies)

def get_auth_session() -> Optional[requests.Session]:
    """获取已认证的session，如果未登录则返回None"""
    cookies = load_cookies()
    if not cookies or not check_cookie_valid(cookies):
        return None
    
    session = requests.Session()
    session.headers.update({'User-Agent': USER_AGENT})
    requests.utils.add_dict_to_cookiejar(session.cookies, cookies)
    return session
