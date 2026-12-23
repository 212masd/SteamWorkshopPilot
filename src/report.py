# -*- coding: utf-8 -*-
"""输出层：写 JSON 快照、精选清单与可读报告。"""
from __future__ import annotations

import json
import os
import time
from collections import Counter


def _dump(path: str, obj) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def write_all(out_dir: str, game_name: str, appid: int,
              all_items: list[dict], candidates: list[dict],
              selected: list[dict], rejected: list[dict],
              total_count: int) -> dict:
    """写出全部产物，返回文件路径字典。"""
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    now = time.strftime("%Y%m%d_%H%M")

    cat_stat = Counter(m["category"] for m in selected)

    snapshot = {
        "game": {"name": game_name, "appid": appid},
        "generated_at": stamp,
        "workshop_total": total_count,
        "scanned": len(all_items),
        "with_details": len(candidates),
        "count": len(candidates),
        "mods": candidates,
    }
    snapshot_path = os.path.join(out_dir, f"{game_name}_全量快照.json")
    _dump(snapshot_path, snapshot)

    picked = {
        "game": {"name": game_name, "appid": appid},
        "generated_at": stamp,
        "workshop_total": total_count,
        "scanned": len(all_items),
        "target": len(selected),
        "count": len(selected),
        "category_stat": dict(cat_stat),
        "how_it_works": [
            "先按热度抓工坊列表，再批量拉详情（订阅数/标签/体积/更新时间/完整描述）。",
            "按「改动目标」分桶：同一目标（如同一剧情线、同一个修改器）只保留分数最高的一个。",
            "按类别配额分配名额，配额未满时从落选池补足。",
            "冲突结论只基于公开信息（描述声明 + 改动目标重叠），实机仍需逐组验证。",
        ],
        "mods": selected,
    }
    picked_path = os.path.join(out_dir, f"{game_name}_精选{len(selected)}.json")
    _dump(picked_path, picked)

    rejected_sorted = sorted(rejected, key=lambda x: x.get("score", 0), reverse=True)[:200]
    reject_path = os.path.join(out_dir, f"{game_name}_落选清单.json")
    _dump(reject_path, {
        "game": {"name": game_name, "appid": appid},
        "generated_at": stamp,
        "count": len(rejected_sorted),
        "mods": rejected_sorted,
    })

    md_path = os.path.join(out_dir, f"{game_name}_模组报告_{now}.md")
    lines = [
        f"# {game_name} · 创意工坊精选 {len(selected)} 个",
        "",
        f"- 生成时间：{stamp}",
        f"- 工坊总量：**{total_count}** 个条目",
        f"- 本次扫描：{len(all_items)} 个（按热度排序的前若干页）",
        f"- 拉到详情：{len(candidates)} 个",
        f"- 最终入选：**{len(selected)}** 个",
        "",
        "## 一、这个方法在判什么",
        "",
        "《苏丹的游戏》这类作品的 mod 大多**直接改游戏 config / json / StreamingAssets**，",
        "所以真正的冲突不是「作者说冲突」，而是**两个 mod 改同一批文件**。",
        "本工具按「改动目标」分桶，同桶只留分数最高的一个，跨桶才认为可以共存。",
        "",
        "| 判断维度 | 依据 | 强度 |",
        "|---|---|---|",
        "| 改动目标重叠 | 标题标准化 + 相似度 | 强（主判据） |",
        "| 作者声明不兼容 | 描述里的「不兼容/冲突/会覆盖」 | 强 |",
        "| 需要前置 | 描述里的「需要先/依赖/前置」 | 强 |",
        "| 版本过期 | 最后更新时间距今 | 中 |",
        "| 冷门/空包 | 订阅数、体积 | 中 |",
        "",
        "## 二、类别分布",
        "",
        "| 类别 | 入选数 |",
        "|---|---|",
    ]
    for k, v in cat_stat.most_common():
        lines.append(f"| {k} | {v} |")

    lines += [
        "",
        "## 三、精选清单",
        "",
        "| # | 名称 | 类别 | 订阅 | 更新时间 | 简介 |",
        "|---|---|---|---|---|---|",
    ]
    for m in selected:
        brief = m["brief"].replace("|", "｜")[:70]
        lines.append(
            f"| {m['rank']} | [{m['title']}]({m['url']}) | {m['category']} | "
            f"{m['subscriptions']} | {m['updated']} | {brief} |"
        )

    lines += [
        "",
        "## 四、冲突与共存说明",
        "",
        "- 同桶被剔除的条目见 `落选清单.json` 的 `reason` 字段，会写明与谁重叠。",
        "- 标注「可共存」表示未发现改动目标重叠，但**仍需进游戏逐组试**：",
        "  这类 mod 都改 json，若作者没写清楚改的是哪一段，只有实机能暴露。",
        "",
        "## 五、建议的安装节奏",
        "",
        "1. 先装「修复优化」与「本地化」，确认游戏能正常启动。",
        "2. 再装「玩法机制」，每装 3~5 个进一次游戏。",
        "3. 最后装「剧情扩展」「美术立绘」「音效音乐」，每次只加一组。",
        "4. 任何一组进游戏报错，就整组禁用，用二分法定位。",
    ]
    with open(md_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

    # 订阅清单：一行一条，方便复制到 Steam 合集 / 逐个打开
    sub_txt = os.path.join(out_dir, f"{game_name}_订阅清单.txt")
    sub_lines = [f"# {game_name} · {len(selected)} 个模组订阅清单",
                 "# 格式：序号 | 名称 | 订阅数 | 链接", ""]
    for m in selected:
        sub_lines.append(f"{m['rank']:>2} | {m['title']} | {m['subscriptions']} | {m['url']}")
    with open(sub_txt, "w", encoding="utf-8") as f:
        f.write("\n".join(sub_lines))

    return {
        "snapshot": snapshot_path,
        "picked": picked_path,
        "rejected": reject_path,
        "report": md_path,
        "subscribe_list": sub_txt,
    }
