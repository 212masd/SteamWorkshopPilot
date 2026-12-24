#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SteamWorkshopPilot · 本机浏览器凭据读取
=========================================
从本机 Chromium 系浏览器（豆包内置浏览器 / Edge / Chrome）的 cookie 库里
直接读出 steamcommunity.com 的登录凭据，免去手工 F12 抄一长串 JWT。

原理
----
Chromium 系浏览器把 cookie 值加密存在 <Profile>\\Network\\Cookies（SQLite）：
  1. 主密钥（AES-256）存在 <User Data>\\Local State 的 os_crypt.encrypted_key，
     外层用 Windows DPAPI 保护（仅当前登录的 Windows 用户能解）
  2. 每条 cookie 的 encrypted_value = b"v10" + 12字节nonce + 密文 + 16字节tag
  3. Chromium 130+ 在明文前追加了 32 字节 = sha256(host_key)，解密后要剥掉

注意
----
· 只能在同一台机器、同一个 Windows 用户下解开，换机器/换账号解不开
· 浏览器运行中也能只读打开数据库（SQLite 共享读），不必关浏览器
· 只读取 steam 相关 cookie，不碰其他站点
"""

import base64
import ctypes
import ctypes.wintypes
import hashlib
import json
import os
import sqlite3

try:
    from Cryptodome.Cipher import AES
except ImportError:  # pragma: no cover
    from Crypto.Cipher import AES

WANT_HOSTS = ("steamcommunity.com", "store.steampowered.com", "login.steampowered.com")
WANT_NAMES = ("steamLoginSecure", "sessionid", "steamRefresh_steam")

# 按优先级排列：豆包内置浏览器放最前，因为用户通常在那里登录 Steam
BROWSER_ROOTS = [
    ("豆包内置浏览器", os.path.join(os.environ.get("LOCALAPPDATA", ""), "Doubao", "User Data")),
    ("Edge", os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Edge", "User Data")),
    ("Chrome", os.path.join(os.environ.get("LOCALAPPDATA", ""), "Google", "Chrome", "User Data")),
    ("Brave", os.path.join(os.environ.get("LOCALAPPDATA", ""), "BraveSoftware", "Brave-Browser", "User Data")),
]


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", ctypes.wintypes.DWORD),
                ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi_decrypt(data: bytes) -> bytes:
    """调用 Windows DPAPI 解当前用户加密的数据。"""
    buf = ctypes.create_string_buffer(data, len(data))
    blob_in = _DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = _DATA_BLOB()
    ok = ctypes.windll.crypt32.CryptUnprotectData(
        ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out))
    if not ok:
        raise ctypes.WinError()
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)


def _master_key(local_state_path: str) -> bytes:
    state = json.load(open(local_state_path, encoding="utf-8"))
    enc = base64.b64decode(state["os_crypt"]["encrypted_key"])
    if not enc.startswith(b"DPAPI"):
        raise RuntimeError("主密钥不是 DPAPI 保护的，无法在本机解开")
    return _dpapi_decrypt(enc[5:])


def _decrypt_value(master: bytes, host: str, blob: bytes) -> str:
    if blob[:3] != b"v10":
        raise ValueError(f"不支持的加密版本 {blob[:3]!r}")
    cipher = AES.new(master, AES.MODE_GCM, nonce=blob[3:15])
    raw = cipher.decrypt_and_verify(blob[15:-16], blob[-16:])
    prefix = hashlib.sha256(host.encode("utf-8")).digest()
    if raw[:32] == prefix:
        raw = raw[32:]
    return raw.decode("utf-8")


def _jwt_info(token: str) -> dict:
    """解析 steamLoginSecure 里的 JWT，返回 aud / exp / ip_subject。"""
    try:
        part = token.split(".")[1]
        part += "=" * (-len(part) % 4)
        return json.loads(base64.urlsafe_b64decode(part))
    except Exception:
        return {}


def scan(verbose: bool = False):
    """扫描所有浏览器的所有配置档，返回命中的 cookie 记录列表。"""
    found = []
    for label, root in BROWSER_ROOTS:
        if not os.path.isdir(root):
            continue
        ls = os.path.join(root, "Local State")
        if not os.path.isfile(ls):
            continue
        try:
            master = _master_key(ls)
        except Exception as e:
            if verbose:
                print(f"  [跳过] {label} 主密钥解不开：{e}")
            continue

        for entry in os.listdir(root):
            db = os.path.join(root, entry, "Network", "Cookies")
            if not os.path.isfile(db):
                continue
            try:
                con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5)
                rows = con.execute(
                    "SELECT host_key,name,encrypted_value,expires_utc FROM cookies "
                    "WHERE host_key IN (%s) AND name IN (%s)"
                    % (",".join("?" * len(WANT_HOSTS)), ",".join("?" * len(WANT_NAMES))),
                    WANT_HOSTS + WANT_NAMES,
                ).fetchall()
                con.close()
            except Exception as e:
                if verbose:
                    print(f"  [跳过] {label}/{entry} 读库失败：{e}")
                continue

            for host, name, blob, exp in rows:
                try:
                    val = _decrypt_value(master, host, blob)
                except Exception:
                    continue
                found.append({
                    "browser": label,
                    "profile": entry,
                    "host": host,
                    "name": name,
                    "value": val,
                    "expires_utc": exp,
                })
                if verbose:
                    extra = ""
                    if name in ("steamLoginSecure", "steamRefresh_steam") and "%7C%7C" in val:
                        info = _jwt_info(val.split("%7C%7C", 1)[1])
                        extra = f" aud={info.get('aud')} exp={info.get('exp')}"
                    print(f"  [命中] {label}/{entry} {host} {name} len={len(val)}{extra}")
    return found


def pick_community(found):
    """从扫描结果里挑出最新的 steamcommunity.com/steamLoginSecure。"""
    cand = [r for r in found
            if r["host"] == "steamcommunity.com" and r["name"] == "steamLoginSecure"]
    if not cand:
        return None
    cand.sort(key=lambda r: r["expires_utc"], reverse=True)
    return cand[0]


def cli():
    import sys
    found = scan(verbose=True)
    print(f"\n共命中 {len(found)} 条记录")
    best = pick_community(found)
    if not best:
        print("[×] 没有找到 steamcommunity.com 的 steamLoginSecure")
        print("    请先用浏览器登录 https://steamcommunity.com/ 再读一次")
        return 2
    info = _jwt_info(best["value"].split("%7C%7C", 1)[1])
    print(f"\n[√] 选用：{best['browser']} / {best['profile']}")
    print(f"    aud={info.get('aud')}  exp={info.get('exp')}  ip={info.get('ip_subject')}")
    print(f"    值长度 {len(best['value'])}")
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(cli())
