# -*- coding: utf-8 -*-
"""分析层：给模组分类、打分、分桶去冲突，选出目标数量的一套组合。

核心判断（针对《苏丹的游戏》这类「直接改游戏 json/config」的作品）：
- 这类 mod 天然互斥：它们大多覆盖同一批 config / json / StreamingAssets，
  所以真正的冲突不是「作者说冲突」，而是「改动目标重叠」。
- 因此本工具的做法不是简单排重，而是把模组按「改动目标」分桶，
  同一个桶里只保留分数最高的一个，跨桶视为可共存。
- 另外用描述里的显式声明（不兼容 / 需要前置 / 会覆盖）作为加权信号。
"""
from __future__ import annotations

import math
import re
import time
from difflib import SequenceMatcher

# 分类权重表：命中词 × 权重求和，取分最高的一类。
# 权重依据「这个词出现时，作者想表达的主类别有多确定」来定。
CATEGORY_KEYWORDS: dict[str, dict[str, float]] = {
    "剧情扩展": {"剧情": 3, "故事": 3, "情节": 3, "叙事": 3, "结局": 3, "支线": 3,
             "番外": 3, "事件": 2, "角色": 2, "文本": 2, "对话": 2, "npc": 2, "线": 1},
    "美术立绘": {"立绘": 4, "美术": 4, "贴图": 4, "画风": 4, "字体": 3, "视觉": 3,
             "图标": 2, "皮肤": 2, "模型": 2, "ui": 1},
    "音效音乐": {"音乐": 4, "音效": 4, "配音": 4, "bgm": 4, "ost": 4, "电台": 4,
             "语音": 3, "声音": 3},
    "工具修改器": {"修改器": 4, "控制台": 4, "编辑器": 4, "作弊": 4, "调试": 4,
              "trainer": 4, "工具": 3, "存档": 3},
    "修复优化": {"修复": 3, "优化": 3, "bug": 3, "性能": 3, "崩溃": 3,
             "兼容": 2, "补丁": 2},
    "本地化": {"汉化": 4, "翻译": 4, "i18n": 4, "本地化": 4, "中文补丁": 4},
    "玩法机制": {"玩法": 3, "机制": 3, "难度": 3, "平衡": 3, "规则": 3, "数值": 3,
             "卡牌": 2, "重做": 2, "系统": 2, "职业": 2, "资源": 2, "功能": 2},
}

# 整合包一票制：命中即归整合包（它们会吞掉其他单项，必须单独对待）
BUNDLE_WORDS = ("整合", "合集", "合集包", "一键包", "全内容", "mega pack", "打包")

# 冲突信号
HARD_CONFLICT_WORDS = ("不兼容", "冲突", "不能同时", "二选一", "会覆盖", "不共存",
                       "incompatible", "conflict", "overwrite")
DEPEND_WORDS = ("需要先", "前置", "依赖", "需要搭配", "requires", "必须先装", "需配合")
RESOURCE_WORDS = ("config", "json", "streamingassets", "i18n", "存档", "savedata")

# 只对标题生效的规则（避免描述里顺口提一句「需要前置」就误判整类）
TITLE_ONLY_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("前置框架", ("前置", "框架", "基础库", "依赖库", "framework")),
]

# 各分类的目标配额（总和 = target，可在 pick 时动态调整）
DEFAULT_QUOTA = {
    "剧情扩展": 20,
    "玩法机制": 12,
    "工具修改器": 9,
    "修复优化": 7,
    "美术立绘": 8,
    "音效音乐": 5,
    "前置框架": 4,
    "本地化": 2,
    "整合包": 3,
}

# 分桶时要去掉的通用后缀，避免「XX修改器」和「XX修改器2」被当成不同目标
GENERIC_SUFFIX = ("修改器", "工具", "汉化", "汉化版", "修复", "优化版", "优化", "整合包",
                  "合集", "重置版", "重制版", "移植", "版", "补丁", "模块", "扩展包")


def classify(title: str, brief: str, tags: list[str], desc: str = "") -> str:
    """加权打分归类。

    标题里出现的词权重 ×2.5（作者最清楚自己做了什么），
    简介 ×1.0，完整描述 ×0.25（描述里常顺口提别的类别，压低权重防干扰）。
    """
    t_low = title.lower()
    b_low = brief.lower()
    d_low = (desc or "").lower()[:1200]
    tag_low = " ".join(tags).lower()

    # 1) 整合包一票制
    blob = f"{t_low} {b_low} {tag_low}"
    for w in BUNDLE_WORDS:
        if w in blob:
            return "整合包"

    # 2) 标题专属：前置框架
    for name, keys in TITLE_ONLY_RULES:
        for k in keys:
            if k in t_low:
                return name

    # 3) 加权评分
    scores: dict[str, float] = {}
    for name, kws in CATEGORY_KEYWORDS.items():
        s = 0.0
        for kw, w in kws.items():
            if kw in t_low:
                s += w * 2.5
            if kw in b_low:
                s += w * 1.0
            if kw in d_low:
                s += w * 0.25
        scores[name] = s

    best = max(scores, key=scores.get)
    if scores[best] < 2.0:
        return "玩法机制"      # 兜底：无法判断时归玩法（最中性）
    return best


def normalize_title(title: str) -> str:
    """标题标准化：去符号、去通用后缀，用于判断是否同一改动目标。"""
    t = re.sub(r"[\s\-_·・|/\\【】\[\]（）()「」『』:：,，.。!！?？*+]+", "", title.lower())
    for suf in GENERIC_SUFFIX:
        if t.endswith(suf) and len(t) > len(suf) + 1:
            t = t[: -len(suf)]
    return t[:10]


def detect_signals(brief: str, desc: str) -> dict:
    """从简介与完整描述里抽取冲突 / 依赖 / 改文件三类信号。"""
    blob = f"{brief} {desc}".lower()
    return {
        "hard_conflict": [w for w in HARD_CONFLICT_WORDS if w in blob],
        "depends": [w for w in DEPEND_WORDS if w in blob],
        "resource": [w for w in RESOURCE_WORDS if w in blob],
    }


def quality_score(detail: dict, brief_len: int) -> float:
    """质量分：订阅数(对数) + 更新新鲜度 + 描述完整度。"""
    subs = int(detail.get("subscriptions") or 0)
    views = int(detail.get("views") or 0)
    updated = int(detail.get("time_updated") or 0)
    days_old = max(0, (time.time() - updated) / 86400) if updated else 9999

    s_subs = math.log10(subs + 1) / 3.0            # 0~1
    s_views = math.log10(views + 1) / 4.5          # 0~1
    s_fresh = max(0.0, 1.0 - days_old / 730.0)     # 两年线性衰减
    s_desc = min(1.0, brief_len / 300.0)

    score = 100 * (0.46 * s_subs + 0.18 * s_views + 0.24 * s_fresh + 0.12 * s_desc)
    return round(score, 1)


def build_candidates(list_items: list[dict], details: dict[str, dict],
                     clean_desc) -> list[dict]:
    """把列表数据与详情数据合并成候选对象。"""
    out: list[dict] = []
    for it in list_items:
        d = details.get(it["id"])
        if not d:
            continue
        if d.get("banned"):
            continue
        size = int(d.get("file_size") or 0)
        if size <= 0:
            continue
        title = (d.get("title") or it["title"] or "").strip()
        brief = (it.get("brief") or "").strip()
        desc = clean_desc(d.get("description") or "")
        if not brief:
            brief = desc[:220]
        tags = [t.get("tag", "") for t in (d.get("tags") or []) if isinstance(t, dict)]
        category = classify(title, brief, tags, desc)
        signals = detect_signals(brief, desc)
        updated = int(d.get("time_updated") or 0)
        # 整合包互相完全重叠（都打包了同一批单项），统一进同一个桶
        bucket = "整合包/*" if category == "整合包" else f"{category}/{normalize_title(title)}"
        out.append({
            "id": it["id"],
            "title": title,
            "brief": re.sub(r"\s+", " ", brief)[:260],
            "url": it["url"],
            "category": category,
            "bucket": bucket,
            "subscriptions": int(d.get("subscriptions") or 0),
            "lifetime_subscriptions": int(d.get("lifetime_subscriptions") or 0),
            "views": int(d.get("views") or 0),
            "favorited": int(d.get("favorited") or 0),
            "file_size_mb": round(size / 1048576, 2),
            "updated_ts": updated,
            "updated": time.strftime("%Y-%m-%d", time.localtime(updated)) if updated else "",
            "tags": tags,
            "signals": signals,
            "score": quality_score(d, len(brief)),
        })
    out.sort(key=lambda x: x["score"], reverse=True)
    return out


def _similar(a: str, b: str) -> bool:
    return SequenceMatcher(None, a, b).ratio() >= 0.82


def _judge(cand: dict) -> tuple[str, str]:
    """生成冲突说明与兼容性标签（统一口径，避免补足阶段写错说明）。"""
    notes = []
    if cand["signals"]["hard_conflict"]:
        notes.append("作者声明存在不兼容：" + "、".join(cand["signals"]["hard_conflict"]))
    if cand["signals"]["depends"]:
        notes.append("需要前置/搭配：" + "、".join(cand["signals"]["depends"]))
    note = "；".join(notes) if notes else "与其他桶无重叠，可共存"
    if cand["signals"]["depends"]:
        compat = "需前置"
    elif cand["signals"]["hard_conflict"]:
        compat = "有声明冲突"
    else:
        compat = "可共存"
    return note, compat


def pick(candidates: list[dict], target: int = 70) -> tuple[list[dict], list[dict]]:
    """按配额 + 分桶去冲突，挑出 target 个；返回 (入选, 落选)。"""
    quota = dict(DEFAULT_QUOTA)
    # 配额按 target 等比缩放
    total_quota = sum(quota.values())
    quota = {k: max(1, round(v * target / total_quota)) for k, v in quota.items()}

    selected: list[dict] = []
    rejected: list[dict] = []
    used_buckets: list[dict] = []   # 已入选的 {bucket, title, id}
    per_cat: dict[str, int] = {}

    for cand in candidates:
        if len(selected) >= target:
            break
        cat = cand["category"]

        # 1) 同类配额已满 -> 落选
        if per_cat.get(cat, 0) >= quota.get(cat, 0):
            rejected.append({**cand, "reason": f"{cat} 配额已满"})
            continue

        # 2) 同桶 / 标题高度相似 -> 二选一
        dup = None
        for u in used_buckets:
            if u["bucket"] == cand["bucket"] or _similar(u["title"], cand["title"]):
                dup = u
                break
        if dup:
            rejected.append({**cand, "reason": f"与「{dup['title']}」改动目标重叠，二者只能选一个"})
            continue

        # 3) 整合包会吞掉所有单项，排到最后
        if cat == "整合包" and len(selected) < target * 0.9:
            rejected.append({**cand, "reason": "整合包内含其他单项，后置处理"})
            continue

        chosen = {**cand}
        note, compat = _judge(cand)
        chosen["conflict_note"] = note
        chosen["compatibility"] = compat
        chosen["rank"] = len(selected) + 1
        selected.append(chosen)
        used_buckets.append({"bucket": cand["bucket"], "title": cand["title"], "id": cand["id"]})
        per_cat[cat] = per_cat.get(cat, 0) + 1

    # 配额没用满的类，从落选里补（跳过同桶，且每类允许超出配额 1 个）
    if len(selected) < target:
        for cand in rejected[:]:
            if len(selected) >= target:
                break
            cat = cand["category"]
            if per_cat.get(cat, 0) >= quota.get(cat, 0) + 1:
                continue
            if any(u["bucket"] == cand["bucket"] or _similar(u["title"], cand["title"]) for u in used_buckets):
                continue
            chosen = {**cand}
            note, compat = _judge(cand)
            chosen["conflict_note"] = note
            chosen["compatibility"] = compat
            chosen["rank"] = len(selected) + 1
            selected.append(chosen)
            used_buckets.append({"bucket": cand["bucket"], "title": cand["title"], "id": cand["id"]})
            per_cat[cat] = per_cat.get(cat, 0) + 1
            rejected.remove(cand)

    # 第三轮：仍不足则彻底放宽配额，只保证「不同桶」这一条硬约束
    if len(selected) < target:
        for cand in rejected[:]:
            if len(selected) >= target:
                break
            if any(u["bucket"] == cand["bucket"] or _similar(u["title"], cand["title"]) for u in used_buckets):
                continue
            chosen = {**cand}
            note, compat = _judge(cand)
            chosen["conflict_note"] = note
            chosen["compatibility"] = compat
            chosen["rank"] = len(selected) + 1
            selected.append(chosen)
            used_buckets.append({"bucket": cand["bucket"], "title": cand["title"], "id": cand["id"]})
            rejected.remove(cand)

    return selected, rejected
