"""订单图片抓取脚本（与 UI 共享登录态）

用法:
    python get_img.py                 # 爬取抢单大厅所有订单的图片（读 iog.json）
    python get_img.py <orderId>       # 爬取指定订单的图片
    python get_img.py <orderId> <orderId2> ...   # 多个订单

图片保存位置: images/<orderId>/xx.jpg  （UI 的抢单大厅/我的订单会读取该目录展示）
"""
import os
import sys
import time
from pathlib import Path

import requests
from bs4 import BeautifulSoup

import auth  # 复用项目登录模块（cookie 与 UI 共享 jidanpu.json）

# --------路径配置---------
# 打包模式（--fetch-img 子进程经 runpy 执行）下以 exe 所在目录为根，
# 图片/数据文件才能与 UI 共享；源码模式本文件在 src\ 里，数据在仓库根
BASE_DIR = Path(os.environ.get('JDP_DATA_DIR') or (
    Path(sys.executable).resolve().parent if getattr(sys, 'frozen', False)
    else Path(__file__).resolve().parent.parent))
IOG_FILE = BASE_DIR / 'iog.json'                    # 抢单大厅数据（轮询器/爬虫写入）
IMG_DIR = BASE_DIR / 'images'                       # 图片保存根目录

PIC_MANGE_URL = 'http://chengwang.jidanpu.com/Order/PicMange'

session = requests.session()
session.headers.update({
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
})


def ensure_login() -> requests.Session | None:
    """获取已登录的 session；未登录或 cookie 过期时返回 None 并提示。

    登录状态与 UI 共享：先运行 Jidanpu_UI.py 在界面里登录一次即可。
    """
    s = auth.get_auth_session()
    if s is None:
        print('未登录或登录已过期，请先运行 Jidanpu_UI.py 在界面里登录一次')
        return None
    session.cookies.update(s.cookies.get_dict())
    print('登录状态有效')
    return session


def fetch_order_image_urls(order_id: str) -> list[str]:
    """请求订单的图片管理页，解析出所有图片 URL（不下载）

    注意：不要加 refer=Y&viewType=5 参数，那会返回不含 img 标签的空壳页。
    """
    url = f'{PIC_MANGE_URL}?orderId={order_id}'
    resp = session.get(url, timeout=10)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, 'lxml')
    container = soup.find('ul', class_='imgList')
    if not container:
        return []
    return [img.get('src') for img in container.find_all('img') if img.get('src')]


def download_order_images(order_id: str, save_name: str = '') -> tuple[int, int]:
    """下载一个订单的全部图片到 images/<save_name or orderId>/。

    save_name 用于让本地文件夹按界面展示单号命名（UI 传 orderIdView），
    网站接口始终使用真实 orderId。

    返回 (本次新下载张数, 该订单图片总数)。已存在的文件自动跳过（增量）。
    """
    urls = fetch_order_image_urls(order_id)
    if not urls:
        return 0, 0

    out_dir = IMG_DIR / (save_name or order_id)
    out_dir.mkdir(parents=True, exist_ok=True)

    page_url = f'{PIC_MANGE_URL}?orderId={order_id}'
    done = 0
    for i, img_url in enumerate(urls, 1):
        file_name = img_url.split('?')[0].split('/')[-1] or f'{order_id}_{i}.jpg'
        save_path = out_dir / file_name
        if save_path.exists() and save_path.stat().st_size > 0:
            done += 1  # 已下载过，跳过
            continue
        try:
            resp = session.get(img_url, headers={'Referer': page_url}, timeout=15)
            resp.raise_for_status()
            save_path.write_bytes(resp.content)
            done += 1
            print(f'  [{order_id}] 第 {i}/{len(urls)} 张已保存: {file_name}')
        except Exception as e:  # 单张失败不中断整个订单
            print(f'  [{order_id}] 第 {i} 张下载失败: {e}')
        time.sleep(0.3)  # 轻微限速，避免请求过快
    return done, len(urls)


def load_hall_order_ids() -> list[str]:
    """读取 iog.json（抢单大厅）里的订单号列表"""
    import json
    if not IOG_FILE.exists():
        return []
    data = json.loads(IOG_FILE.read_text(encoding='utf-8'))
    items = data if isinstance(data, list) else data.get('data') or []
    return [str(it.get('orderId')) for it in items if it.get('orderId')]


def crawl(order_ids: list[str]) -> None:
    total_new = 0
    has_img_orders = 0
    for entry in order_ids:
        # 支持 orderId:saveName 格式（UI 传展示单号作为保存目录名）
        oid, _, save_name = entry.partition(':')
        try:
            new, total = download_order_images(oid, save_name)
        except Exception as e:
            print(f'[{oid}] 获取失败: {e}')
            continue
        if total:
            has_img_orders += 1
            total_new += new
            print(f'[{oid}] 图片 {total} 张（本次新下载 {new} 张）')
        else:
            print(f'[{oid}] 无图片')
    print(f'\n完成: {len(order_ids)} 个订单，其中 {has_img_orders} 个有图片，共下载 {total_new} 张新图')


if __name__ == '__main__':
    s = ensure_login()
    if s is None:
        sys.exit(1)

    args = sys.argv[1:]
    if args:
        crawl(args)              # 命令行指定的订单号
    else:
        crawl(load_hall_order_ids())  # 默认：抢单大厅全部订单
