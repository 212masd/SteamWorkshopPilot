# -*- coding: utf-8 -*-
"""
按 id 白名单 / 黑名单，从精选 JSON 里筛出可订阅子集。

用法：
  py -3 src\\filter_by_ids.py --picked output\\xx_精选43.json --keep 111,222,333 --out output\\xx_共存版.json
  py -3 src\\filter_by_ids.py --picked output\\xx_精选43.json --drop 111,222 --out output\\xx_干净版.json

说明：
  - 只读写 JSON，不联网、不订阅。
  - 输出结构与输入一致（game + mods），额外写入 keep_ids / drop_ids / note 便于复盘。
"""
import argparse
import json
import os
import sys


def parse_ids(text):
    if not text:
        return []
    out = []
    for part in text.replace("，", ",").split(","):
        part = part.strip()
        if part:
            out.append(part)
    return out


def main():
    ap = argparse.ArgumentParser(description="按 id 白名单/黑名单筛选精选 JSON")
    ap.add_argument("--picked", required=True, help="源精选 JSON")
    ap.add_argument("--keep", default="", help="保留的 id，逗号分隔（与 --drop 二选一）")
    ap.add_argument("--drop", default="", help="剔除的 id，逗号分隔")
    ap.add_argument("--out", required=True, help="输出 JSON 路径")
    ap.add_argument("--note", default="", help="附加说明，写进 note 字段")
    args = ap.parse_args()

    if not os.path.isfile(args.picked):
        print(f"[错误] 找不到源清单：{args.picked}")
        return 1

    with open(args.picked, encoding="utf-8") as f:
        data = json.load(f)

    game = data.get("game") or {}
    mods = data.get("mods") or []
    keep_ids = parse_ids(args.keep)
    drop_ids = parse_ids(args.drop)

    if keep_ids and drop_ids:
        print("[错误] --keep 与 --drop 只能用一个")
        return 1

    if keep_ids:
        keep_set = set(keep_ids)
        picked = []
        missing = []
        for mid in keep_ids:
            hit = next((m for m in mods if str(m.get("id")) == mid), None)
            if hit:
                picked.append(hit)
            else:
                missing.append(mid)
        if missing:
            print(f"[警告] 源清单里没有这些 id：{', '.join(missing)}")
    else:
        drop_set = set(drop_ids)
        picked = [m for m in mods if str(m.get("id")) not in drop_set]

    # 按原 rank 排序，保持报告顺序
    picked.sort(key=lambda m: m.get("rank", 10**6))

    result = {
        "game": game,
        "generated_by": "filter_by_ids.py",
        "source": os.path.basename(args.picked),
        "keep_ids": keep_ids or None,
        "drop_ids": drop_ids or None,
        "note": args.note,
        "total": len(picked),
        "mods": picked,
    }

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    print(f"[完成] 源 {len(mods)} 个 → 输出 {len(picked)} 个")
    print(f"[路径] {os.path.abspath(args.out)}")
    for i, m in enumerate(picked, 1):
        print(f"  {i:>2}. {m.get('id')}  {m.get('title')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
