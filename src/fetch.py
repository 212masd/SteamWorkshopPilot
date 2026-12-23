# -*- coding: utf-8 -*-
"""采集层：抓工坊列表页 + 批量拉条目详情。

数据来源（都验证过可用）：
1. 列表页 https://steamcommunity.com/workshop/browse/?appid=<appid>&browsesort=trend
   页面内嵌 React Query 的 JSON，含 publishedfileid / title / short_description，
   每页 30 条，可直接正则提取，不需要登录。
2. 详情 https://api.steampowered.com/ISteamRemoteStorage/GetPublishedFileDetails/v1/
   一次最多 100 个 id，无需 key，返回订阅数、标签、体积、更新时间、完整描述。
"""
from __future__ import annotations

import html
import re
import time

from net import http_get, http_post_form

LIST_URL = ("https://steamcommunity.com/workshop/browse/"
            "?appid={appid}&browsesort=trend&section=readytouseitems"
            "&actualsort=trend&p={page}")
DETAIL_URL = "https://api.steampowered.com/ISteamRemoteStorage/GetPublishedFileDetails/v1/"
DETAIL_PAGE = "https://steamcommunity.com/sharedfiles/filedetails/?id={id}"

# 列表页内嵌 JSON 的字段顺序固定：publishedfileid -> ... -> title -> short_description
RE_PFID = re.compile(r'\\"publishedfileid\\":\\"(\d{6,})\\"')
RE_ITEM = re.compile(
    r'\\"title\\":\\"(.*?)\\",\\"short_description\\":\\"(.*?)\\",\\"workshop_accepted',
    re.S,
)
RE_TOTAL_PAGES = re.compile(r'total_pages\\":(\d+)')
RE_TOTAL_COUNT = re.compile(r'total_count\\":(\d+)')


def _unescape(fragment: str) -> str:
    """把 JSON 片段里的转义还原成普通文本（够用即可，不追求完整 JSON 解析）。"""
    s = fragment.replace("\\\\", "\\")
    s = s.replace('\\"', '"').replace("\\/", "/")
    s = s.replace("\\n", " ").replace("\\r", " ").replace("\\t", " ")
    return html.unescape(s).strip()


def parse_list_page(page_html: str) -> tuple[list[dict], int, int]:
    """解析一页列表 HTML，返回 (条目列表, 总页数, 总条数)。"""
    items: list[dict] = []
    ids = [m.group(1) for m in RE_PFID.finditer(page_html)]
    metas = [(m.group(1), m.group(2)) for m in RE_ITEM.finditer(page_html)]
    for pfid, (title, desc) in zip(ids, metas):
        items.append({
            "id": pfid,
            "title": _unescape(title),
            "brief": _unescape(desc),
            "url": DETAIL_PAGE.format(id=pfid),
        })
    total_pages = int(RE_TOTAL_PAGES.search(page_html).group(1)) if RE_TOTAL_PAGES.search(page_html) else 1
    total_count = int(RE_TOTAL_COUNT.search(page_html).group(1)) if RE_TOTAL_COUNT.search(page_html) else len(items)
    return items, total_pages, total_count


def fetch_list(appid: int, pages: int, proxy: str | None, log=print) -> tuple[list[dict], int]:
    """按热度抓取前 N 页列表，返回 (去重后的条目, 工坊总数)。"""
    collected: dict[str, dict] = {}
    total_count = 0
    real_pages = pages
    for page in range(1, pages + 1):
        if page > real_pages:
            break
        url = LIST_URL.format(appid=appid, page=page)
        page_html = http_get(url, proxy=proxy, timeout=45)
        items, total_pages, total_count = parse_list_page(page_html)
        real_pages = min(pages, total_pages)
        for it in items:
            collected.setdefault(it["id"], it)
        log(f"  列表第 {page}/{real_pages} 页 -> 本页 {len(items)} 条，累计 {len(collected)} 条")
        time.sleep(0.4)
    return list(collected.values()), total_count


def fetch_details(ids: list[str], proxy: str | None, log=print) -> dict[str, dict]:
    """批量拉详情（每批 100 个），返回 id -> 详情 dict。"""
    out: dict[str, dict] = {}
    batches = [ids[i:i + 100] for i in range(0, len(ids), 100)]
    for idx, batch in enumerate(batches, 1):
        form = {"itemcount": str(len(batch))}
        for i, pfid in enumerate(batch):
            form[f"publishedfileids[{i}]"] = pfid
        try:
            data = http_post_form(DETAIL_URL, form, proxy=proxy, timeout=45)
            found = data.get("response", {}).get("publishedfiledetails", []) or []
            for d in found:
                if str(d.get("result")) == "1":
                    out[str(d.get("publishedfileid"))] = d
            log(f"  详情 {idx}/{len(batches)} 批 -> 本批 {len(found)} 条，累计 {len(out)} 条")
        except Exception as exc:  # noqa: BLE001
            log(f"  详情 {idx}/{len(batches)} 批失败：{exc}")
        time.sleep(0.6)
    return out


def strip_html(text: str) -> str:
    """去掉描述里的 HTML 标签与多余空白。"""
    if not text:
        return ""
    t = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    t = re.sub(r"<[^>]+>", " ", t)
    t = html.unescape(t)
    t = re.sub(r"[ \t\u3000]+", " ", t)
    t = re.sub(r"\n{2,}", "\n", t)
    return t.strip()
