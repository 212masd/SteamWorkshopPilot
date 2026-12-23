# -*- coding: utf-8 -*-
"""网络层：HTTP 请求 + 本地代理自动探测。

设计原则：
1. 只用 Python 标准库，避免用户装依赖。
2. steamcommunity.com 在国内常被阻断，必须能走本地代理；
   api.steampowered.com 一般可直连，优先直连（更快）。
3. 显式清空系统代理设置，避免被 IE/系统代理配置干扰。
"""
from __future__ import annotations

import json
import socket
import time
import urllib.error
import urllib.parse
import urllib.request

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

# 常见本地代理端口（Clash / v2rayN / 加速器 / 通用）
PROXY_CANDIDATES = [
    "127.0.0.1:7897",
    "127.0.0.1:7890",
    "127.0.0.1:10809",
    "127.0.0.1:10808",
    "127.0.0.1:1080",
    "127.0.0.1:8889",
    "127.0.0.1:33210",
    "127.0.0.1:4780",
]


def port_open(host: str, port: int, timeout: float = 0.6) -> bool:
    """快速判断本地端口是否可连。"""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(timeout)
            return s.connect_ex((host, port)) == 0
    except OSError:
        return False


def detect_proxy() -> str | None:
    """探测可用的本地 HTTP 代理，返回 'http://127.0.0.1:端口' 或 None。"""
    for hp in PROXY_CANDIDATES:
        host, port = hp.split(":")
        if port_open(host, int(port)):
            return f"http://{hp}"
    return None


def _opener(proxy: str | None) -> urllib.request.OpenerDirector:
    if proxy:
        handler = urllib.request.ProxyHandler({"http": proxy, "https": proxy})
    else:
        # 传空 dict 表示“不使用任何代理”，屏蔽系统代理设置
        handler = urllib.request.ProxyHandler({})
    return urllib.request.build_opener(handler)


def http_get(url: str, proxy: str | None = None, timeout: int = 40,
             retries: int = 3, retry_wait: float = 2.0) -> str:
    """GET 一个网页，返回文本。失败自动重试。"""
    last_err: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": UA,
                "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                "Accept-Encoding": "identity",
            })
            with _opener(proxy).open(req, timeout=timeout) as resp:
                raw = resp.read()
            try:
                return raw.decode("utf-8")
            except UnicodeDecodeError:
                return raw.decode("utf-8", errors="replace")
        except Exception as exc:  # noqa: BLE001 - 网络异常统一重试
            last_err = exc
            if attempt < retries:
                time.sleep(retry_wait * attempt)
    raise RuntimeError(f"GET 失败 {url} -> {last_err}")


def http_post_form(url: str, form: dict, proxy: str | None = None,
                   timeout: int = 40, retries: int = 3) -> dict:
    """POST 表单并解析 JSON 返回。"""
    body = urllib.parse.urlencode(form).encode("utf-8")
    last_err: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, data=body, method="POST", headers={
                "User-Agent": UA,
                "Content-Type": "application/x-www-form-urlencoded",
            })
            with _opener(proxy).open(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8", errors="replace"))
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            if attempt < retries:
                time.sleep(1.5 * attempt)
    raise RuntimeError(f"POST 失败 {url} -> {last_err}")


def first_reachable(url: str, proxies: list[str | None], timeout: int = 12
                    ) -> str | None:
    """在多个代理策略中挑一个能通当前 URL 的，返回代理值（None=直连）。"""
    for px in proxies:
        try:
            http_get(url, proxy=px, timeout=timeout, retries=1)
            return px
        except Exception:  # noqa: BLE001
            continue
    return None
