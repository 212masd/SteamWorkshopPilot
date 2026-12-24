# -*- coding: utf-8 -*-
"""拉取指定 appid 下「我的订阅」全部条目。

用法：py -3 fetch_my_subs.py --appid 2608270
输出：output/_mysubs_<appid>_p<N>.html（原始页） + 控制台打印条目数
"""
import argparse
import io
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))
COOKIE_FILE = os.path.join(ROOT, "cookie.txt")
OUT = os.path.join(ROOT, "output")
STEAMID = "76561199012969764"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
PROXY = "http://127.0.0.1:7897"


def load_cookies():
    raw = io.open(COOKIE_FILE, encoding="utf-8").read().strip()
    cookies = {}
    if raw.startswith("{"):
        d = json.loads(raw)
        for k, v in d.items():
            if isinstance(v, str):
                cookies[k] = v
    else:
        # 同时兼容「; 分隔」和「换行分隔」两种写法
        for part in re.split(r"[;\r\n]+", raw):
            part = part.strip()
            if "=" in part:
                k, v = part.split("=", 1)
                cookies[k.strip()] = v.strip()
    return cookies


def get(url, cookies, tries=3):
    cookie_hdr = "; ".join(f"{k}={v}" for k, v in cookies.items())
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": UA,
                "Cookie": cookie_hdr,
                "Accept-Language": "en-US,en;q=0.9,zh-CN;q=0.8",
                "Accept-Encoding": "identity",
                "Referer": "https://steamcommunity.com/",
            })
            op = urllib.request.build_opener(
                urllib.request.ProxyHandler({"http": PROXY, "https": PROXY}))
            with op.open(req, timeout=45) as resp:
                return resp.read().decode("utf-8", errors="replace")
        except Exception as e:
            last = e
            print(f"  重试 {i+1}/{tries}: {e}")
            time.sleep(2 * (i + 1))
    raise RuntimeError(f"GET 失败 {url} -> {last}")


ITEM_RE = re.compile(r'class="workshopItem[^"]*"', re.I)
ID_RE = re.compile(r'sharedfiles/filedetails/\?id=(\d+)')
TITLE_RE = re.compile(r'class="workshopItemTitle[^"]*"[^>]*>(.*?)<', re.I | re.S)


def parse_items(html):
    """从 myworkshopfiles 页面里抽 (id, title)。"""
    items = []
    # 按 workshopItem 容器切块
    parts = re.split(r'<div class="workshopItem\b', html)
    for p in parts[1:]:
        m = ID_RE.search(p)
        if not m:
            continue
        pid = m.group(1)
        t = TITLE_RE.search(p)
        title = re.sub(r"<[^>]+>", "", t.group(1)).strip() if t else ""
        items.append((pid, title))
    if not items:
        # 兜底：直接扫所有 filedetails id
        for m in ID_RE.finditer(html):
            items.append((m.group(1), ""))
    # 去重保序
    seen, out = set(), []
    for pid, title in items:
        if pid not in seen:
            seen.add(pid)
            out.append((pid, title))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--appid", default="2608270")
    ap.add_argument("--maxpage", type=int, default=8)
    args = ap.parse_args()

    os.makedirs(OUT, exist_ok=True)
    cookies = load_cookies()
    print(f"cookie keys: {list(cookies.keys())}")

    all_items = []
    for page in range(1, args.maxpage + 1):
        url = (f"https://steamcommunity.com/profiles/{STEAMID}/myworkshopfiles/"
               f"?appid={args.appid}&browsefilter=mysubscriptions"
               f"&numperpage=30&p={page}")
        print(f"\n[第 {page} 页] {url}")
        html = get(url, cookies)
        path = os.path.join(OUT, f"_mysubs_{args.appid}_p{page}.html")
        io.open(path, "w", encoding="utf-8").write(html)
        print(f"  长度 {len(html):,}  已存 {os.path.basename(path)}")
        items = parse_items(html)
        print(f"  解析到 {len(items)} 条")
        if not items:
            print("  本页无条目，结束翻页")
            break
        all_items.extend(items)
        # 是否还有下一页
        if len(items) < 30:
            print("  不足 30 条，已是最后一页")
            break
        time.sleep(1.2)

    # 去重
    seen, uniq = set(), []
    for pid, title in all_items:
        if pid not in seen:
            seen.add(pid)
            uniq.append({"id": pid, "title": title})
    print(f"\n===== 合计去重后 {len(uniq)} 条 =====")
    for i, it in enumerate(uniq, 1):
        print(f"{i:>3}. [{it['id']}] {it['title']}")
    outj = os.path.join(OUT, f"_mysubs_{args.appid}.json")
    json.dump({"appid": args.appid, "count": len(uniq), "items": uniq},
              io.open(outj, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"已写 {outj}")


if __name__ == "__main__":
    main()
