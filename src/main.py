# -*- coding: utf-8 -*-
"""SteamWorkshopPilot 入口。

流程：
  1. 探测本地代理（steamcommunity 在国内必须走代理）
  2. 按热度抓工坊列表前 N 页
  3. 批量拉详情（每 100 个一批）
  4. 分类 + 打分 + 分桶去冲突
  5. 输出 JSON 快照 / 精选清单 / 落选清单 / Markdown 报告

用法：
  py -3 src/main.py --appid 3117820 --pages 12 --target 70
  py -3 src/main.py --appid 3117820 --proxy http://127.0.0.1:7897
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

# 让 src 目录内的模块可以互相 import
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from analyze import build_candidates, pick          # noqa: E402
from fetch import fetch_details, fetch_list, strip_html  # noqa: E402
from net import detect_proxy, http_get              # noqa: E402
from report import write_all                        # noqa: E402

# 已知游戏名映射（避免命令行传中文）
KNOWN_GAMES = {
    3117820: "苏丹的游戏",
    394360: "钢铁雄心4",
    236850: "欧陆风云4",
    529340: "维多利亚3",
    1158310: "十字军之王3",
    281990: "群星",
}


def log(msg: str) -> None:
    print(msg, flush=True)


def resolve_proxy(user_proxy: str, appid: int) -> str | None:
    """确定访问 steamcommunity 用的代理。"""
    probe = f"https://steamcommunity.com/workshop/browse/?appid={appid}&p=1"
    candidates: list[str | None] = []
    if user_proxy:
        candidates.append(user_proxy)
    auto = detect_proxy()
    if auto and auto not in candidates:
        candidates.append(auto)
    candidates.append(None)  # 最后试直连

    for px in candidates:
        try:
            http_get(probe, proxy=px, timeout=20, retries=1)
            log(f"[代理] 使用 {px or '直连'}")
            return px
        except Exception:  # noqa: BLE001
            continue
    log("[代理] 所有方式都不通，请确认代理软件已开启（如 Clash 的 7897/7890 端口）")
    return user_proxy or auto


def main() -> int:
    ap = argparse.ArgumentParser(description="Steam 创意工坊批量采集 + 冲突分析")
    ap.add_argument("--appid", type=int, required=True, help="游戏 AppID")
    ap.add_argument("--name", default="", help="游戏名（留空自动识别）")
    ap.add_argument("--pages", type=int, default=12, help="抓取列表前几页（每页 30 条）")
    ap.add_argument("--target", type=int, default=70, help="最终选出多少个")
    ap.add_argument("--proxy", default="", help="手动指定代理，如 http://127.0.0.1:7897")
    ap.add_argument("--out", default="", help="输出目录，默认 output")
    ap.add_argument("--no-cache", action="store_true", help="忽略本地缓存，强制重新抓取")
    args = ap.parse_args()

    here = os.path.dirname(os.path.abspath(__file__))
    out_dir = args.out or os.path.join(os.path.dirname(here), "output")
    game_name = args.name or KNOWN_GAMES.get(args.appid) or f"app{args.appid}"

    t0 = time.time()
    log(f"== SteamWorkshopPilot ==")
    log(f"游戏：{game_name}（appid={args.appid}）")
    log(f"目标：抓 {args.pages} 页列表，选出 {args.target} 个")
    log("")

    log("[1/4] 解析网络通路")
    proxy = resolve_proxy(args.proxy, args.appid)

    log("")
    cache_path = os.path.join(out_dir, f"_cache_{args.appid}.json")
    items: list[dict] = []
    details: dict = {}
    total_count = 0

    if os.path.exists(cache_path) and not args.no_cache:
        try:
            with open(cache_path, "r", encoding="utf-8") as f:
                cache = json.load(f)
            items = cache.get("items", [])
            details = cache.get("details", {})
            total_count = cache.get("total_count", 0)
            log(f"[缓存] 命中 {cache_path}（{len(items)} 条列表 / {len(details)} 条详情）")
        except Exception as exc:  # noqa: BLE001
            log(f"[缓存] 读取失败，重新抓取：{exc}")

    if not items:
        log("[2/4] 抓取工坊列表")
        items, total_count = fetch_list(args.appid, args.pages, proxy, log=log)
        log(f"  工坊共 {total_count} 个条目，本次拿到 {len(items)} 个候选 id")
    if not items:
        log("没有拿到任何条目，请检查代理或 appid。")
        return 2

    if not details:
        log("")
        log("[3/4] 批量拉取详情")
        ids = [it["id"] for it in items]
        detail_proxy = None
        if proxy:
            # 先用单个样本试探直连：通就用直连（快），不通立刻走代理，避免长时间重试
            probe = fetch_details(ids[:1], None, log=lambda *a, **k: None)
            if probe:
                details.update(probe)
                log("  直连可用，走直连")
            else:
                detail_proxy = proxy
                log("  直连不可用，改走代理")
        details.update(fetch_details([i for i in ids if i not in details],
                                     detail_proxy, log=log))

    # 写回缓存，方便反复试验不同的筛选参数
    try:
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump({"appid": args.appid, "total_count": total_count,
                       "fetched_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                       "items": items, "details": details}, f, ensure_ascii=False)
    except Exception as exc:  # noqa: BLE001
        log(f"[缓存] 写入失败（不影响结果）：{exc}")

    log("")
    log("[4/4] 分类、打分、去冲突")
    candidates = build_candidates(items, details, strip_html)
    log(f"  有效候选（未封禁、非空包）：{len(candidates)} 个")
    if not candidates:
        log("没有有效候选，退出。")
        return 3

    selected, rejected = pick(candidates, args.target)
    paths = write_all(out_dir, game_name, args.appid, items, candidates,
                      selected, rejected, total_count)

    log("")
    log(f"完成，用时 {time.time() - t0:.1f}s")
    log(f"  入选 {len(selected)} 个 / 落选 {len(rejected)} 个")
    for k, v in paths.items():
        log(f"  {k:9s} -> {v}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
