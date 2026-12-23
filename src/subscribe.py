#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SteamWorkshopPilot · 批量订阅（带菜单）
==========================================
把精选 JSON 里的模组一次性订阅到 Steam 账号，免去逐个点「订阅」。

两种用法
--------
A) 菜单模式（推荐，双击 run_subscribe.bat 即可）：
    py -3 src\\subscribe.py --menu

B) 命令行模式：
    py -3 src\\subscribe.py --picked output\\时光餐厅_精选58_安全版.json --dry-run
    py -3 src\\subscribe.py --picked ... --cookie "steamLoginSecure=xxx; sessionid=yyy" --save-cookie
    py -3 src\\subscribe.py --picked ... --cookie-file cookie.txt --proxy http://127.0.0.1:7897
    py -3 src\\subscribe.py --check

cookie 存放
-----------
项目根目录 cookie.txt，两行：
    steamLoginSecure=xxxxx
    sessionid=yyyyy
菜单里「5. 重新录入 cookie」会自动写入；下次直接读取，不用再粘。
⚠ cookie 等同账号凭据，明文保存在本机，请勿提交到 Git（已在 .gitignore 中排除）。

原理
----
Steam 网页的订阅按钮 = POST https://steamcommunity.com/actions/SubscribeItem/<文件ID>
本脚本循环发这个请求，与页面点订阅等效，不是模拟鼠标。

退出码
------
0 = 全部成功 / 1 = 有失败 / 2 = 参数或登录态问题
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")

BASE = "https://steamcommunity.com"
SUBSCRIBE_URL = BASE + "/actions/SubscribeItem/{pid}"
CHECK_URL = BASE + "/my/"

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT_DIR = os.path.join(ROOT, "output")
COOKIE_FILE = os.path.join(ROOT, "cookie.txt")
DEFAULT_PICKED = os.path.join(OUT_DIR, "时光餐厅_精选58_安全版.json")
DEFAULT_PROXY = "http://127.0.0.1:7897"


# ---------------------------------------------------------------- 基础工具

def ensure_utf8_stdout():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stdin.reconfigure(encoding="utf-8")
    except Exception:
        pass


def build_opener(proxy):
    handlers = []
    if proxy:
        handlers.append(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    return urllib.request.build_opener(*handlers)


def parse_cookie(raw):
    out = {}
    for part in raw.replace("\n", ";").split(";"):
        part = part.strip()
        if not part or "=" not in part:
            continue
        k, v = part.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def cookie_header(cookie):
    return "; ".join(f"{k}={v}" for k, v in cookie.items())


def load_cookie_file(path=COOKIE_FILE):
    if not os.path.isfile(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return parse_cookie(f.read())


def save_cookie_file(cookie, path=COOKIE_FILE):
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(f"{k}={v}" for k, v in cookie.items()))


def load_ids(picked_path):
    with open(picked_path, encoding="utf-8") as f:
        data = json.load(f)
    mods = data.get("mods") or []
    out = []
    for m in mods:
        pid = str(m.get("id", "")).strip()
        if pid.isdigit():
            out.append({"id": pid, "title": m.get("title", ""), "rank": m.get("rank")})
    return data.get("game", {}), out


# ---------------------------------------------------------------- 网络动作

def check_login(cookie, opener):
    """返回 (是否登录, 说明)。"""
    if "steamLoginSecure" not in cookie:
        return False, "本地没有 steamLoginSecure"
    req = urllib.request.Request(CHECK_URL)
    req.add_header("Cookie", cookie_header(cookie))
    req.add_header("User-Agent", UA)
    try:
        with opener.open(req, timeout=25) as r:
            final = r.geturl()
            body = r.read(80000).decode("utf-8", "replace")
        if "/login" in final:
            return False, "cookie 已失效（被跳到登录页）"
        if "g_steamID" in body or "playerAvatar" in body or "my_profile" in final:
            return True, "登录态有效"
        return True, "请求成功（未明确识别，按有效处理）"
    except urllib.error.HTTPError as e:
        return False, f"HTTP {e.code}"
    except Exception as e:
        return False, f"网络错误：{e}"


def subscribe_one(pid, cookie, opener, timeout=25):
    data = urllib.parse.urlencode({"sessionid": cookie.get("sessionid", "")}).encode("utf-8")
    req = urllib.request.Request(SUBSCRIBE_URL.format(pid=pid), data=data, method="POST")
    req.add_header("Cookie", cookie_header(cookie))
    req.add_header("Referer", BASE + "/")
    req.add_header("Origin", BASE)
    req.add_header("User-Agent", UA)
    req.add_header("X-Requested-With", "XMLHttpRequest")
    req.add_header("Content-Type", "application/x-www-form-urlencoded; charset=UTF-8")
    try:
        with opener.open(req, timeout=timeout) as r:
            return r.status, r.read(400).decode("utf-8", "replace"), None
    except urllib.error.HTTPError as e:
        try:
            text = e.read(400).decode("utf-8", "replace")
        except Exception:
            text = ""
        return e.code, text, None
    except Exception as e:
        return None, "", str(e)


def run_batch(items, cookie, opener, delay=0.4, game_name="result"):
    ok, fail = [], []
    t0 = time.time()
    total = len(items)
    for idx, it in enumerate(items, 1):
        code, text, err = subscribe_one(it["id"], cookie, opener)
        if code == 200:
            ok.append(it["id"])
            print(f"  [{idx:>2}/{total}] OK    {it['title'][:36]}")
        else:
            fail.append({"id": it["id"], "title": it["title"],
                         "code": code, "err": err, "snippet": (text or "")[:120]})
            print(f"  [{idx:>2}/{total}] FAIL  {it['title'][:36]}  -> {code} {err or ''}")
        if idx < total:
            time.sleep(max(0.0, delay))
    dur = time.time() - t0
    print(f"\n[完成] 成功 {len(ok)} / 失败 {len(fail)} / 用时 {dur:.1f}s")
    out_path = os.path.join(OUT_DIR, f"{game_name}_订阅结果.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump({"ok": ok, "fail": fail, "total": total,
                   "elapsed_sec": round(dur, 1)}, f, ensure_ascii=False, indent=2)
    print(f"[记录] {out_path}")
    return ok, fail


# ---------------------------------------------------------------- 交互

def ask(prompt, default=""):
    v = input(prompt).strip()
    return v if v else default


def pick_picked_file():
    path = ask(f"精选 JSON 路径（回车用默认：{DEFAULT_PICKED}）\n> ", DEFAULT_PICKED)
    if not os.path.isfile(path):
        print(f"[错误] 找不到文件：{path}")
        return None
    return path


def input_cookie_interactive():
    print("\n请先在浏览器登录 steamcommunity.com（需要挂代理），然后按 F12：")
    print("  Application/应用 → Cookies → https://steamcommunity.com")
    print("  复制 steamLoginSecure 和 sessionid 两个值（steamLoginSecure 很长，整段复制）\n")
    sls = ask("steamLoginSecure = ").strip()
    sid = ask("sessionid        = ").strip()
    if not sls or not sid:
        print("[取消] 没有输入完整，未保存。")
        return {}
    cookie = {"steamLoginSecure": sls, "sessionid": sid}
    save_cookie_file(cookie)
    print(f"[已保存] {COOKIE_FILE}（已加入 .gitignore，不会提交到仓库）")
    return cookie


def menu():
    ensure_utf8_stdout()
    print("=" * 56)
    print("  SteamWorkshopPilot · 创意工坊批量订阅")
    print("=" * 56)

    picked = DEFAULT_PICKED
    if not os.path.isfile(picked):
        print(f"[提示] 默认清单不存在：{picked}")
        picked = pick_picked_file()
        if not picked:
            return 2
    game, items = load_ids(picked)

    print(f"\n[游戏] {game.get('name', '?')}（appid {game.get('appid', '?')}）")
    print(f"[清单] {os.path.basename(picked)} · {len(items)} 个模组")

    cookie = load_cookie_file()
    if cookie:
        print(f"[登录] 已保存 cookie（steamLoginSecure 长度 {len(cookie.get('steamLoginSecure', ''))}）")
    else:
        print("[登录] 尚未保存 cookie，需先执行 5 录入")

    proxy = DEFAULT_PROXY

    while True:
        print("\n" + "-" * 56)
        print("  1. 检查登录态是否有效")
        print("  2. 演练（只看清单，不发请求）")
        print("  3. 小批量测试（只订前 3 个）")
        print("  4. 正式批量订阅全部")
        print("  5. 重新录入 cookie")
        print("  6. 切换精选 JSON 清单")
        print("  0. 退出")
        print("-" * 56)
        choice = ask("请选择 > ")

        if choice == "0":
            print("再见～")
            return 0

        if choice == "5":
            c = input_cookie_interactive()
            if c:
                cookie = c
            continue

        if choice == "6":
            p = pick_picked_file()
            if p:
                picked = p
                game, items = load_ids(picked)
                print(f"[切换] {os.path.basename(picked)} · {len(items)} 个")
            continue

        if choice == "2":
            print()
            for it in items:
                print(f"  {it['rank']:>3}  {it['id']}  {it['title'][:44]}")
            print("\n[演练] 未发送任何请求。")
            continue

        if choice in ("1", "3", "4"):
            if not cookie:
                print("[错误] 还没有 cookie，请先选 5 录入。")
                continue
            p = ask(f"代理（回车用 {proxy}，输入 none 走直连）> ", proxy)
            use_proxy = None if p.lower() == "none" else p
            opener = build_opener(use_proxy)

            if choice == "1":
                okflag, msg = check_login(cookie, opener)
                print(("[√] " if okflag else "[×] ") + msg)
                continue

            if choice == "3":
                print("\n[小批量测试] 只订前 3 个")
                run_batch(items[:3], cookie, opener, 0.4, game.get("name", "result"))
                continue

            print(f"\n[正式订阅] 共 {len(items)} 个，预计约 {len(items) * 0.4:.0f} 秒")
            if ask("确认开始？(y/N) > ", "n").lower() != "y":
                print("[取消]")
                continue
            ok, fail = run_batch(items, cookie, opener, 0.4, game.get("name", "result"))
            if fail:
                print("\n失败处理：")
                print("  · 全是 302/401 → cookie 过期，选 5 重新录入")
                print("  · 个别 500     → Steam 抽风，隔几分钟重跑（重复订阅无害）")


# ---------------------------------------------------------------- 命令行

def main():
    ensure_utf8_stdout()
    ap = argparse.ArgumentParser(description="SteamWorkshopPilot 批量订阅")
    ap.add_argument("--menu", action="store_true", help="进入交互菜单")
    ap.add_argument("--picked", help="精选 JSON 路径")
    ap.add_argument("--cookie", help="cookie 字符串：k=v; k2=v2")
    ap.add_argument("--cookie-file", help="cookie 文件路径")
    ap.add_argument("--save-cookie", action="store_true", help="把 --cookie 写入 cookie.txt")
    ap.add_argument("--proxy", help="如 http://127.0.0.1:7897")
    ap.add_argument("--delay", type=float, default=0.4, help="间隔秒数，默认 0.4")
    ap.add_argument("--limit", type=int, default=0, help="只订前 N 个")
    ap.add_argument("--dry-run", action="store_true", help="只打印，不发请求")
    ap.add_argument("--check", action="store_true", help="只检查登录态")
    args = ap.parse_args()

    if args.menu or len(sys.argv) == 1:
        return menu()

    picked = args.picked or DEFAULT_PICKED
    if not os.path.isfile(picked):
        print(f"[错误] 找不到清单：{picked}")
        return 2
    game, items = load_ids(picked)
    if args.limit:
        items = items[:args.limit]
    if not items:
        print("[错误] 没有读到任何 id")
        return 2

    print(f"[目标] {game.get('name', '?')}（appid {game.get('appid', '?')}）")
    print(f"[数量] {len(items)} 个")

    if args.dry_run:
        for it in items:
            print(f"  {it['rank']:>3}  {it['id']}  {it['title'][:44]}")
        print("\n[演练模式] 未发送任何请求。")
        return 0

    if args.cookie:
        cookie = parse_cookie(args.cookie)
        if args.save_cookie:
            save_cookie_file(cookie)
            print(f"[已保存] {COOKIE_FILE}")
    elif args.cookie_file:
        with open(args.cookie_file, encoding="utf-8") as f:
            cookie = parse_cookie(f.read())
    else:
        cookie = load_cookie_file()

    if "steamLoginSecure" not in cookie or "sessionid" not in cookie:
        print("[错误] cookie 缺少 steamLoginSecure 或 sessionid。")
        print("       可先运行：py -3 src\\subscribe.py --menu  → 选 5")
        return 2

    opener = build_opener(args.proxy)

    if args.check:
        okflag, msg = check_login(cookie, opener)
        print(("[√] " if okflag else "[×] ") + msg)
        return 0 if okflag else 1

    ok, fail = run_batch(items, cookie, opener, args.delay, game.get("name", "result"))
    return 0 if fail == [] and ok else 1


if __name__ == "__main__":
    sys.exit(main())
