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
Steam 现行订阅接口（2024 年后有效，已实测确认）：
    POST https://steamcommunity.com/sharedfiles/subscribe
    body: id=<文件ID>&appid=<游戏appid>&sessionid=<CSRF令牌>

真实成功的回执只有 13 字节：
    {"success":1}  本次新订上
    {"success":2}  你原本就订着（幂等，不算失败）

⚠ 判据红线
  · 绝不能用 HTTP 200 判成功。旧端点 /actions/SubscribeItem/<id> 早已废弃，
    Steam 对它的回应是「返回一整张网页模板 + 200」，几十 KB，看着像成功其实什么都没做。
  · 正确判据：响应体长度 < 200 字节，且能解析出 success 字段。
  · 想二次确认某一条，GET 详情页看 class 是否含
    "subscribeOption subscribed selected"（含=已订，含 "subscribeOption subscribe selected"=未订）。

退出码
------
0 = 全部成功 / 1 = 有失败 / 2 = 参数或登录态问题
"""

import argparse
import http.cookiejar
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")

BASE = "https://steamcommunity.com"
SUBSCRIBE_URL = BASE + "/sharedfiles/subscribe"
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


def build_opener(proxy=None):
    """建 opener，并挂一个 cookie jar 用来接服务器下发的 sessionid。"""
    jar = http.cookiejar.CookieJar()
    handlers = [urllib.request.HTTPCookieProcessor(jar)]
    if proxy:
        handlers.insert(0, urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    op = urllib.request.build_opener(*handlers)
    op.cookie_jar = jar
    return op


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

def check_login(cookie, opener, save=True):
    """访问 /my/ 校验登录态；顺带把服务器下发的 sessionid 收进 cookie。

    sessionid 是 POST 订阅时的 CSRF 令牌，必须与 cookie 里的一致。
    旧版脚本硬性要求手工填 sessionid，其实访问一次 /my/ 服务器就会下发。
    """
    if "steamLoginSecure" not in cookie:
        return False, "本地没有 steamLoginSecure"
    req = urllib.request.Request(CHECK_URL)
    req.add_header("Cookie", cookie_header(cookie))
    req.add_header("User-Agent", UA)
    req.add_header("Accept-Language", "zh-CN,zh;q=0.9")
    try:
        with opener.open(req, timeout=25) as r:
            final = r.geturl()
            body = r.read(150000).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return False, f"HTTP {e.code}"
    except Exception as e:
        return False, f"网络错误：{e}"

    if "/login" in final:
        return False, "cookie 已失效（被跳到登录页）"

    got = {}
    for c in getattr(opener, "cookie_jar", []):
        if "steamcommunity" in c.domain and c.name in ("sessionid", "steamCountry"):
            got[c.name] = c.value
    if got.get("sessionid"):
        cookie["sessionid"] = got["sessionid"]
        if save:
            save_cookie_file(cookie)
    elif "sessionid" not in cookie:
        cookie["sessionid"] = uuid.uuid4().hex[:24]
        if save:
            save_cookie_file(cookie)
        print("[提示] 服务器未下发 sessionid，已生成临时值；若订阅报 CSRF 失败请重新录入 cookie")

    if "g_steamID" in body or "playerAvatar" in body or "my_profile" in final:
        tag = "服务器下发" if got.get("sessionid") else "本地生成"
        return True, f"登录态有效（sessionid {tag}）"
    return True, "请求成功（未明确识别，按有效处理）"


def subscribe_one(pid, appid, cookie, opener, timeout=25):
    """发一次真实订阅请求。

    返回 (code, text, err, verdict)
      verdict: "subscribed" = 新订上 / "already" = 原本已订
               "bogus"      = 回了网页壳，没执行（端点或风控问题）
               "error"      = 网络/HTTP 错误
    """
    payload = {"id": str(pid), "sessionid": cookie.get("sessionid", "")}
    if appid:
        payload["appid"] = str(appid)
    data = urllib.parse.urlencode(payload).encode("utf-8")
    req = urllib.request.Request(SUBSCRIBE_URL, data=data, method="POST")
    req.add_header("Cookie", cookie_header(cookie))
    req.add_header("Referer", BASE + f"/sharedfiles/filedetails/?id={pid}")
    req.add_header("Origin", BASE)
    req.add_header("User-Agent", UA)
    req.add_header("X-Requested-With", "XMLHttpRequest")
    req.add_header("Accept", "application/json, text/javascript, */*; q=0.01")
    req.add_header("Content-Type", "application/x-www-form-urlencoded; charset=UTF-8")
    try:
        with opener.open(req, timeout=timeout) as r:
            raw = r.read(2000)
            code = r.status
    except urllib.error.HTTPError as e:
        try:
            raw = e.read(2000)
        except Exception:
            raw = b""
        return e.code, raw.decode("utf-8", "replace"), f"HTTP {e.code}", "error"
    except Exception as e:
        return None, "", str(e), "error"

    text = raw.decode("utf-8", "replace")
    # 判据：短响应 + 能解析出 success
    if len(raw) < 200:
        try:
            obj = json.loads(text)
            s = obj.get("success")
            if s == 1:
                return code, text, None, "subscribed"
            if s == 2:
                return code, text, None, "already"
        except Exception:
            pass
    return code, text, None, "bogus"


def run_batch(items, appid, cookie, opener, delay=1.5, game_name="result"):
    ok, already, fail = [], [], []
    bogus = 0
    t0 = time.time()
    total = len(items)
    for idx, it in enumerate(items, 1):
        code, text, err, verdict = subscribe_one(it["id"], appid, cookie, opener)
        if verdict == "subscribed":
            ok.append(it["id"])
            print(f"  [{idx:>2}/{total}] 新订上  {it['title'][:34]}")
        elif verdict == "already":
            already.append(it["id"])
            print(f"  [{idx:>2}/{total}] 原本已订 {it['title'][:34]}")
        elif verdict == "bogus":
            bogus += 1
            fail.append({"id": it["id"], "title": it["title"], "code": code,
                         "verdict": "bogus（回网页壳，未执行）",
                         "snippet": (text or "")[:120]})
            print(f"  [{idx:>2}/{total}] ✗未执行 {it['title'][:34]}  ({len(text)} 字节网页壳)")
        else:
            fail.append({"id": it["id"], "title": it["title"], "code": code,
                         "verdict": "error", "err": err,
                         "snippet": (text or "")[:120]})
            print(f"  [{idx:>2}/{total}] ✗失败   {it['title'][:34]}  -> {code} {err or ''}")
        if idx < total:
            time.sleep(max(0.0, delay))

    dur = time.time() - t0
    print(f"\n[完成] 新订 {len(ok)} / 原本已订 {len(already)} / 失败 {len(fail)} / 用时 {dur:.1f}s")
    if bogus:
        print(f"[警告] 有 {bogus} 条返回的是网页壳，说明端点或登录态又被 Steam 挡了，别信这轮的“成功”。")

    out_path = os.path.join(OUT_DIR, f"{game_name}_订阅结果.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump({"ok": ok, "already": already, "fail": fail, "total": total,
                   "elapsed_sec": round(dur, 1),
                   "note": "ok=本次新订上；already=原本已订；判断依据为 13 字节 {\"success\":1/2} 回执"},
                  f, ensure_ascii=False, indent=2)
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
        print("  5. 重新录入 cookie（手工粘贴）")
        print("  6. 切换精选 JSON 清单")
        print("  7. 从本机浏览器自动读取凭据（免手工）")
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

        if choice == "7":
            if HERE not in sys.path:
                sys.path.insert(0, HERE)
            import steam_cookie
            found = steam_cookie.scan(verbose=True)
            best = steam_cookie.pick_community(found)
            if not best:
                print("[×] 没读到社区凭据，请先在浏览器登录 steamcommunity.com")
                continue
            cookie = {"steamLoginSecure": best["value"]}
            save_cookie_file(cookie)
            print(f"[√] 已读取 {best['browser']} / {best['profile']}（{len(best['value'])} 字符）")
            continue

        if choice in ("1", "3", "4"):
            if not cookie:
                print("[错误] 还没有 cookie，请先选 5 录入，或选 7 自动读取。")
                continue
            p = ask(f"代理（回车用 {proxy}，输入 none 走直连）> ", proxy)
            use_proxy = None if p.lower() == "none" else p
            opener = build_opener(use_proxy)

            okflag, msg = check_login(cookie, opener)
            print(("[√] " if okflag else "[×] ") + msg)
            if not okflag:
                print("  提示：cookie 可能已过期，选 5 重录或选 7 自动读取")
                continue
            if choice == "1":
                continue

            appid = game.get("appid", "")
            if choice == "3":
                print("\n[小批量测试] 只订前 3 个")
                run_batch(items[:3], appid, cookie, opener, 1.5, game.get("name", "result"))
                continue

            print(f"\n[正式订阅] 共 {len(items)} 个，间隔 1.5s，预计约 {len(items) * 1.5:.0f} 秒")
            if ask("确认开始？(y/N) > ", "n").lower() != "y":
                print("[取消]")
                continue
            ok, fail = run_batch(items, appid, cookie, opener, 1.5, game.get("name", "result"))
            if fail:
                print("\n失败处理：")
                print("  · 全是 bogus/网页壳 → cookie 过期或端点又变了，选 5 重录")


# ---------------------------------------------------------------- 命令行

def main():
    ensure_utf8_stdout()
    ap = argparse.ArgumentParser(description="SteamWorkshopPilot 批量订阅")
    ap.add_argument("--menu", action="store_true", help="进入交互菜单")
    ap.add_argument("--picked", help="精选 JSON 路径")
    ap.add_argument("--cookie", help="cookie 字符串：k=v; k2=v2")
    ap.add_argument("--cookie-file", help="cookie 文件路径")
    ap.add_argument("--save-cookie", action="store_true", help="把 --cookie 写入 cookie.txt")
    ap.add_argument("--proxy", help="如 http://127.0.0.1:7897；传 none 表示直连；不传则用默认代理")
    ap.add_argument("--from-browser", action="store_true",
                    help="自动从本机浏览器（豆包/Edge/Chrome）读取社区凭据，免手工抄")
    ap.add_argument("--verbose", action="store_true", help="打印浏览器扫描细节")
    ap.add_argument("--delay", type=float, default=1.5, help="间隔秒数，默认 1.5")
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

    if args.from_browser:
        if HERE not in sys.path:
            sys.path.insert(0, HERE)
        import steam_cookie
        found = steam_cookie.scan(verbose=args.verbose)
        best = steam_cookie.pick_community(found)
        if not best:
            print("[错误] 没有从本机浏览器读到 steamcommunity 的 steamLoginSecure。")
            print("       请先在该浏览器登录 https://steamcommunity.com/ 再重试。")
            return 2
        cookie = {"steamLoginSecure": best["value"]}
        info = steam_cookie._jwt_info(best["value"].split("%7C%7C", 1)[1])
        print(f"[来源] {best['browser']} / {best['profile']}")
        print(f"[凭据] aud={info.get('aud')}  exp={info.get('exp')}  ip={info.get('ip_subject')}")
        save_cookie_file(cookie)
    elif args.cookie:
        cookie = parse_cookie(args.cookie)
        if args.save_cookie:
            save_cookie_file(cookie)
            print(f"[已保存] {COOKIE_FILE}")
    elif args.cookie_file:
        with open(args.cookie_file, encoding="utf-8") as f:
            cookie = parse_cookie(f.read())
    else:
        cookie = load_cookie_file()

    if "steamLoginSecure" not in cookie:
        print("[错误] cookie 缺少 steamLoginSecure。")
        print("       可运行：py -3 src\\subscribe.py --menu  → 选 5")
        print("       或：    py -3 src\\subscribe.py --from-browser")
        return 2

    proxy = args.proxy if args.proxy is not None else DEFAULT_PROXY
    if proxy and proxy.strip().lower() == "none":
        proxy = None
    print(f"[代理] {proxy or '直连'}")
    opener = build_opener(proxy)

    okflag, msg = check_login(cookie, opener)
    print(("[√] " if okflag else "[×] ") + msg)
    if not okflag:
        return 1
    if args.check:
        return 0

    ok, fail = run_batch(items, game.get("appid", ""), cookie, opener, args.delay,
                         game.get("name", "result"))
    return 0 if not fail and ok else 1


if __name__ == "__main__":
    sys.exit(main())
