# -*- coding: utf-8 -*-
"""把「我的订阅 64 个」跟全量工坊快照对齐，缺的实时补拉详情。

输出：
  output/静脉注射2_已订阅64_详情.json
  output/静脉注射2_已订阅64_对照表.txt   （管道分隔，人工判读用）
"""
import io
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "output")
sys.path.insert(0, os.path.join(ROOT, "src"))
from net import http_post_form, detect_proxy  # noqa: E402

APPID = "2608270"
DETAIL_API = "https://api.steampowered.com/ISteamRemoteStorage/GetPublishedFileDetails/v1/"


def load_snapshot():
    p = os.path.join(OUT, "静脉注射2_全量快照.json")
    d = json.load(io.open(p, encoding="utf-8"))
    return {m["id"]: m for m in d["mods"]}, d


def fetch_details(ids, proxy):
    out = {}
    for i in range(0, len(ids), 100):
        batch = ids[i:i + 100]
        form = {"itemcount": str(len(batch))}
        for n, pid in enumerate(batch):
            form[f"publishedfileids[{n}]"] = pid
        js = http_post_form(DETAIL_API, form, proxy=proxy)
        for f in js.get("response", {}).get("publishedfiledetails", []):
            out[str(f.get("publishedfileid"))] = f
        time.sleep(0.6)
    return out


def brief(text, n=220):
    if not text:
        return ""
    t = re.sub(r"\[/?[a-zA-Z0-9=*\"'#\-\]]+", " ", text)
    t = re.sub(r"https?://\S+", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t[:n]


def main():
    subs = json.load(io.open(os.path.join(OUT, "_mysubs_2608270.json"),
                            encoding="utf-8"))["items"]
    ids = [s["id"] for s in subs]
    snap, snap_raw = load_snapshot()
    print(f"订阅 {len(ids)} 个；快照 {len(snap)} 条（workshop_total={snap_raw.get('workshop_total')}）")

    missing = [x for x in ids if x not in snap]
    print(f"快照里缺 {len(missing)} 个，实时补拉：{missing}")
    proxy = detect_proxy()
    fresh = fetch_details(missing, proxy) if missing else {}

    rows, detail = [], []
    for order, pid in enumerate(ids, 1):
        m = snap.get(pid)
        if m:
            rec = {
                "id": pid, "title": m.get("title", ""),
                "category": m.get("category", ""), "bucket": m.get("bucket", ""),
                "subs": m.get("subscriptions", 0),
                "size_mb": m.get("file_size_mb", 0),
                "tags": m.get("tags", []), "signals": m.get("signals", []),
                "brief": m.get("brief", ""), "score": m.get("score", 0),
                "updated": m.get("updated", ""), "source": "snapshot",
            }
        elif pid in fresh:
            f = fresh[pid]
            tags = [t.get("tag") for t in (f.get("tags") or [])]
            rec = {
                "id": pid, "title": f.get("title", ""),
                "category": "unknown", "bucket": "新上传/快照外",
                "subs": f.get("subscriptions", 0),
                "size_mb": round(f.get("file_size", 0) / 1048576, 2),
                "tags": tags, "signals": [],
                "brief": brief(f.get("description", "")),
                "score": 0, "updated": "", "source": "fresh",
            }
        else:
            rec = {"id": pid, "title": "(拉取失败)", "category": "", "bucket": "",
                   "subs": 0, "size_mb": 0, "tags": [], "signals": [],
                   "brief": "", "score": 0, "updated": "", "source": "missing"}
        rec["order"] = order
        detail.append(rec)
        rows.append("|".join([
            str(order), pid, rec["title"].replace("|", "/"),
            str(rec["subs"]), f'{rec["size_mb"]}',
            rec["category"], rec["bucket"],
            ",".join(rec["tags"][:6]),
            rec["brief"].replace("|", "/")[:200],
        ]))

    json.dump({"appid": APPID, "count": len(detail), "items": detail},
              io.open(os.path.join(OUT, "静脉注射2_已订阅64_详情.json"), "w",
                      encoding="utf-8"), ensure_ascii=False, indent=2)
    io.open(os.path.join(OUT, "静脉注射2_已订阅64_对照表.txt"), "w",
            encoding="utf-8").write("\n".join(rows))
    print(f"已写 {len(detail)} 条")
    print("\n序|id|标题|订阅|MB|类别|桶|标签|摘要")
    for r in rows:
        print(r)


if __name__ == "__main__":
    main()
