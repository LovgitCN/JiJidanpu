"""账号配置：从 config.json 或环境变量读取登录账号（禁止硬编码）。"""

import json
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent  # 源码模式仓库根（config.json 数据文件所在）
CONFIG_FILE = Path(os.environ.get('JDP_DATA_DIR') or BASE_DIR) / 'config.json'


def get_account() -> dict:
    """返回登录表单 payload {'username': ..., 'password': ...}。

    优先 config.json（username / password 字段），其次环境变量
    JIDANPU_USERNAME / JIDANPU_PASSWORD；都缺失时抛 RuntimeError。
    """
    try:
        data = json.loads(CONFIG_FILE.read_text(encoding='utf-8'))
        user = str(data.get('username') or '').strip()
        pwd = str(data.get('password') or '').strip()
        if user and pwd:
            return {'username': user, 'password': pwd}
    except (OSError, ValueError):
        pass
    user = os.environ.get('JIDANPU_USERNAME') or ''
    pwd = os.environ.get('JIDANPU_PASSWORD') or ''
    if user and pwd:
        return {'username': user, 'password': pwd}
    raise RuntimeError('未找到账号配置（config.json / JIDANPU_USERNAME·JIDANPU_PASSWORD）')
