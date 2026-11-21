"""集鸡蛋铺接单助手 · 网站接口层：一键抢单、订单图片上传/拉取/删除（纯网络请求，无 UI）。"""

from __future__ import annotations

import json
import random
import re
import time
from pathlib import Path

import auth

from jdp_common import append_upload_log, img_dir_for
def _abs_img_url(url: str) -> str:
    """把 PicMange 页解析出的图片地址补全为可显示的绝对 URL"""
    u = str(url or '').strip()
    if u.startswith('http'):
        return u
    if u.startswith('//'):
        return 'https:' + u
    if u.startswith('/'):
        return SITE_BASE + u
    return SITE_BASE + '/' + u

# 大厅一键抢单（POST /orderAjax/RecOrderByInternal）
# 实测协议（2026-11-01，假单号验证）：
#   - 无需 __RequestVerificationToken（服务端未强制校验，缺 token 也能到业务逻辑）
#   - sourceId 传 '0'（大厅数据来源字段全为 0/空，网站行节点 data-source-id 同为空，
#     网站 JS 兜底逻辑也是 0）
#   - 响应 {code, msg, captchaVerifyResult, bizResult}，code>0 或 bizResult=true 为成功
def rec_order_internal(order_id: str) -> tuple[bool, str]:
    """大厅一键抢单：返回 (是否成功, 提示消息)。"""
    session = auth.get_auth_session()
    if session is None:
        return False, '未登录或登录已过期'
    try:
        resp = session.post(f'{SITE_BASE}/orderAjax/RecOrderByInternal',
                            data={'orderId': order_id, 'sourceId': '0'},
                            timeout=60)
        text = (resp.text or '').strip()
        ok = False
        try:
            payload = json.loads(text)
            if isinstance(payload, dict):
                ok = int(payload.get('code', 0)) > 0 or payload.get('bizResult') is True
                text = str(payload.get('msg') or text)
            else:
                ok = resp.ok
        except (ValueError, TypeError):
            ok = resp.ok
        return ok, text or ('抢单成功' if ok else '抢单失败')
    except Exception as exc:  # noqa: BLE001
        return False, f'抢单请求失败：{exc}'


# 网站订单图片上传（OSS 直传）相关地址
SITE_BASE = 'http://chengwang.jidanpu.com'
OSS_HOST_DEFAULT = 'https://systemordertemp1day.oss-cn-hangzhou.aliyuncs.com'
UPLOAD_EXTS = {'.jpg', '.jpeg', '.png'}

def upload_images_to_order(order_id: str, files: list[tuple[str, bytes]],
                           remark: str = '') -> tuple[bool, str]:
    """把本地图片批量上传到平台订单。

    协议（与网站 /Order/UploadPic 页一致）：
      1. GET  /Order/UploadPic?orderId=            → 取隐藏字段 sid/gameAccId/taskId
      2. GET  /CommonPermissionAjax/GetAliOssPolicy → OSS 直传签名（policy/signature/accessid）
      3. POST {host}（每张一次）                     → key={sid}-{orderId}-{随机5位}-{毫秒}.{扩展名}
      4. POST /OrderAjax/UploadOrderPic             → imgListStr=逗号拼接的 OSS URL

    files: [(文件名, 文件内容)]；返回 (是否成功, 结果消息)。
    """
    session = auth.get_auth_session()
    if session is None:
        return False, '未登录或登录已过期'
    if not files:
        return False, '没有可上传的图片'

    try:
        # 1. 上传页隐藏字段（sid 是用户标识，用于拼 OSS 文件 key）
        page = session.get(f'{SITE_BASE}/Order/UploadPic', params={'orderId': order_id}, timeout=10)
        page.raise_for_status()

        def _hidden(name: str, default: str = '0') -> str:
            m = re.search(rf'id="{name}"[^>]*value="([^"]*)"', page.text)
            return m.group(1) if m else default

        sid = _hidden('sid', '')
        game_acc_id = _hidden('gameAccId')
        task_id = _hidden('taskId')

        # 2. OSS 直传签名
        pr = session.get(f'{SITE_BASE}/CommonPermissionAjax/GetAliOssPolicy',
                         params={'bk': 1, 'exsec': 240}, timeout=10)
        pr.raise_for_status()
        pdata = (pr.json() or {}).get('data') or {}
        if not pdata.get('policy') or not pdata.get('signature'):
            return False, '获取上传签名失败，请稍后重试'
        host = str(pdata.get('host') or OSS_HOST_DEFAULT).rstrip('/')

        # 3. 逐张直传 OSS
        oss_urls: list[str] = []
        failed: list[str] = []
        uploaded: list[tuple[str, str, bytes]] = []  # (源文件名, OSS filekey, 文件内容)
        for file_name, content in files:
            ext = Path(file_name).suffix.lstrip('.').lower() or 'jpg'
            stamp = int(time.time() * 1000)
            rand_part = f'{random.random():.17f}'.replace('0.', '')[:5]
            file_key = f'{sid}-{order_id}-{rand_part}-{stamp}.{ext}'
            form = {
                'key': file_key,
                'policy': pdata['policy'],
                'OSSAccessKeyId': pdata['accessid'],
                'signature': pdata['signature'],
                'success_action_status': '200',
            }
            r = session.post(host, data=form,
                             files={'file': (file_key, content)}, timeout=60)
            if r.status_code == 200:
                oss_urls.append(f'{host}/{file_key}')
                uploaded.append((file_name, file_key, content))
            else:
                failed.append(file_name)
        if not oss_urls:
            return False, '全部图片上传 OSS 失败'

        # 4. 绑定到订单
        ur = session.post(f'{SITE_BASE}/OrderAjax/UploadOrderPic', data={
            'orderId': order_id,
            'remark': remark,
            'imgListStr': ','.join(oss_urls),
            'gameAccId': game_acc_id,
            'taskId': task_id,
            'imgType': 0,
        }, timeout=30)
        ur.raise_for_status()
        resp = ur.json()
        item = resp[0] if isinstance(resp, list) and resp else (resp if isinstance(resp, dict) else {})
        ok = int(item.get('code') or 0) > 0
        msg = str(item.get('msg') or '保存完成')
        if ok:
            # 保存成功 → 本地落一份 + 写上传记录（源文件名 ↔ OSS 显示名 ↔ 时间）
            try:
                out_dir = img_dir_for(order_id)
                out_dir.mkdir(parents=True, exist_ok=True)
                stamp = time.strftime('%Y-%m-%d %H:%M:%S')
                log_entries = []
                for src_name, file_key, content in uploaded:
                    (out_dir / file_key).write_bytes(content)
                    log_entries.append({'file_key': file_key, 'src_name': src_name,
                                        'time': stamp})
                append_upload_log(order_id, log_entries)
                # 上传成功后删除原始命名的本地文件（内容已存为网站格式名副本），
                # 否则原文件会一直留在「未上传」页，容易被再次上传造成重复
                for src_name, file_key, _c in uploaded:
                    if src_name == file_key:
                        continue
                    try:
                        orig = out_dir / src_name
                        if orig.exists():
                            orig.unlink()
                    except OSError:
                        pass
                _PIC_CACHE.pop(order_id, None)  # 上传后清缓存，分类页立即看到新图
            except OSError:
                pass  # 落盘失败不影响上传结果，之后可用"获取本单图片"补
        if failed:
            msg += f'；{len(failed)} 张上传 OSS 失败'
        return ok, msg
    except Exception as exc:  # noqa: BLE001
        return False, f'上传失败：{exc}'

_PIC_CACHE: dict[str, tuple[float, list[dict]]] = {}  # order_id → (时间, entries)
_PIC_TTL = 60.0  # 缓存 60 秒，避免面板轮询重绘时频繁请求网站
_PIC_FETCH_OK: dict[str, bool] = {}  # order_id → 最近一次网站图列表是否拉取成功


def fetch_remote_pic_entries(order_id: str, refresh: bool = False) -> list[dict]:
    """解析网站 PicMange 页，返回每张图的 picID/URL/文件名（用于删除定位）。

    结果缓存 60 秒；上传/删除后用 refresh=True 或清缓存强制重新拉取。
    """
    if not order_id:
        return []
    if not refresh:
        hit = _PIC_CACHE.get(order_id)
        if hit and time.time() - hit[0] < _PIC_TTL:
            return hit[1]
    session = auth.get_auth_session()
    if session is None:
        _PIC_FETCH_OK[order_id] = False
        return []
    try:
        r = session.get(f'{SITE_BASE}/Order/PicMange', params={'orderId': order_id}, timeout=10)
        r.raise_for_status()
        out: list[dict] = []
        for li in re.findall(r'<li>(.*?)</li>', r.text, re.S):
            im = re.search(r'<img[^>]+src="([^"]+)"', li)
            if not im:
                continue
            dm = re.search(r'data-id="(\d+)"[^>]*class="[^"]*del', li) \
                or re.search(r'class="[^"]*del[^"]*"[^>]*data-id="(\d+)"', li)
            src = im.group(1)
            out.append({
                'pic_id': dm.group(1) if dm else '',
                'url': src,
                'file_name': src.split('?')[0].rstrip('/').split('/')[-1],
            })
        _PIC_CACHE[order_id] = (time.time(), out)
        _PIC_FETCH_OK[order_id] = True
        return out
    except Exception:
        _PIC_FETCH_OK[order_id] = False
        return []


def delete_order_pic(pic_id: str) -> tuple[bool, str]:
    """调用网站 DelPic 接口删除一张订单图片（picID 从 PicMange 页解析）"""
    session = auth.get_auth_session()
    if session is None:
        return False, '未登录或登录已过期'
    try:
        r = session.post(f'{SITE_BASE}/OrderAjax/DelPic',
                         data={'picID': pic_id}, timeout=15)
        r.raise_for_status()
        resp = r.json()
        item = resp[0] if isinstance(resp, list) and resp else (resp if isinstance(resp, dict) else {})
        return int(item.get('code') or 0) > 0, str(item.get('msg') or '删除完成')
    except Exception as exc:  # noqa: BLE001
        return False, f'删除失败：{exc}'
