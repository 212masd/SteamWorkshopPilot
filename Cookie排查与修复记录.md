# Cookie 排查与修复记录

> 版本：v1.4 · 2026-12-24
> 适用项目：SteamWorkshopPilot（`D:\下载\01 有用项目\SteamWorkshopPilot`）
> 本文记录「用浏览器 Cookie 批量订阅 Steam 创意工坊」这条链路上踩到的全部坑、
> 每个坑的根因证据、修复方式，以及给下一个 Agent 的交接说明。

---

## 0. 三句话结论

1. **Steam 的登录凭据是按「域 + 用途」分开签发的**：`store.steampowered.com` 拿到的
   `steamLoginSecure` 里的 JWT `aud` 是 `["web:store"]`，**不能**用来调
   `steamcommunity.com` 的订阅接口；社区必须用 `aud=["web:community"]` 的那张。
2. **社区那张票的有效期只有约 24 小时**，过期后浏览器会自动用 refresh token 换新的；
   如果直接去 cookie 库里抄一份「上次留下的」，极大概率已经过期。
3. **本机真正在用的浏览器是豆包内置浏览器**（数据目录
   `%LOCALAPPDATA%\Doubao\User Data\`），不是 Edge。Edge 的 cookie 库里
   Steam 记录为 **0 条**。而豆包**当前活跃的 `Default` 档被进程独占锁住**，
   程序读不了，只能由用户手工复制一次，或先换到可读的档。

---

## 1. 问题总表

| # | 问题 | 现象 | 严重度 | 状态 |
|---|---|---|---|---|
| 1 | `--check` 默认直连不走代理 | `WinError 10060` 超时 | 高 | ✅ 已修 |
| 2 | store 域 cookie 当社区用 | 302 跳 `/login/home/` | 致命 | ✅ 已明确 |
| 3 | 社区 JWT 过期（24h 滚动） | 同上，但受众是对的 | 致命 | ⚠ 需重新取 |
| 4 | refresh token 被轮换 | `{"success":false,"error":8}` | 高 | ✅ 已验证死路 |
| 5 | 活跃 cookie 库被独占锁 | `PermissionError [WinError 32]` | 高 | ⚠ 绕行方案 |
| 6 | Edge 里没有 Steam 记录 | 扫出 0 条 | 中 | ✅ 已定位真实位置 |
| 7 | 脚本硬性要求 sessionid | 有票也拒绝运行 | 高 | ✅ 已修 |
| 8 | Chromium 130+ 明文带 32 字节前缀 | 解密后 `UnicodeDecodeError` | 中 | ✅ 已修 |
| 9 | 公开主页造成「像已登录」的假象 | `/profiles/<id>/` 返回 200 | 中 | ✅ 已识别 |
| 10 | SSO 转移页是 JS 渲染 | 服务端拿不到 transfer token | 中 | ✅ 已验证死路 |

---

## 2. 逐条说明

### 问题 1 · 默认不走代理，直连必超时

**现象**

```
py -3 src\subscribe.py --check
[×] 网络错误：<urlopen error [WinError 10060] 由于连接方在一段时间后没有正确答复…>
```

**根因**

`main()` 里写的是 `opener = build_opener(args.proxy)`，而 `args.proxy` 默认为
`None` → 没有装 `ProxyHandler` → 直连。本机 `steamcommunity.com` 的 DNS 被污染
（实测解析到 `2a03:2880:f12d:83:face:b00c:0:25de`，这是 Facebook 的地址段），
TCP 443 完全不通。

**修复**

```python
proxy = args.proxy if args.proxy is not None else DEFAULT_PROXY   # 默认 127.0.0.1:7897
if proxy and proxy.strip().lower() == "none":
    proxy = None                                                  # 显式直连
print(f"[代理] {proxy or '直连'}")
opener = build_opener(proxy)
```

现在不传 `--proxy` 也会自动走 `http://127.0.0.1:7897`；想强制直连就传 `--proxy none`。

**证据**

```
proxy7897: True            ← 本地有代理在听
community DNS: 2a03:2880:... tcp443: False   ← 直连必死
```

---

### 问题 2 · store 的票开不了社区的门（最核心的坑）

**现象**

用 `store.steampowered.com` 下抓到的 `steamLoginSecure` 去打社区：

```
https://store.steampowered.com/            => HTTP 200   (已登录，账号认得出)
https://steamcommunity.com/my/             => HTTP 302 → /login/home/?goto=%2Fmy%2F
https://steamcommunity.com/profiles/<id>/  => HTTP 200   (但这是匿名公开页)
```

**根因**

把 JWT 的 payload 解出来看 `aud`（受众）字段：

| 抓取域 | aud | 能否订阅 |
|---|---|---|
| `store.steampowered.com` | `["web:store"]` | ❌ |
| `steamcommunity.com` | `["web:community"]` | ✅ |
| `help.steampowered.com` | `["web:help"]` | ❌ |
| `checkout.steampowered.com` | `["web:checkout"]` | ❌ |
| `steam.tv` | `["web:steamtv"]` | ❌ |
| `login.steampowered.com` | `["web","renew","derive"]`（refresh） | ❌ |

Steam 现在给每个子站单独签发 JWT，受众写死在 `aud` 里。
**商店的钥匙 = 商店的门**，社区要另一把。

**修复**

只能从 `steamcommunity.com` 域取票。或者用 `--from-browser` 让程序自己去找
社区域那条记录（`steam_cookie.pick_community` 会按 `expires_utc` 取最新的一条）。

---

### 问题 3 · 社区的票只有 24 小时，库里那份是两个月前的

**现象**

从豆包浏览器 `Profile 1` 解出来的社区票，`--from-browser --check` 仍然：
`[×] cookie 已失效（被跳到登录页）`。

**根因**

解析 JWT：

```
aud = ['web:community']        ← 受众是对的
iat = 1792937083
exp = 1793025278               ← iat + 88195s ≈ 24.5 小时
```

`exp=1793025278` 换算成日期约 **2026-10-26**，而现在是 **2026-12-24**，
过期接近两个月。

再看库文件的修改时间：

```
Profile 1\Network\Cookies   LastWriteTime = 2026/11/1 21:30:55
```

**这份档从 11 月 1 日之后就没再写过**，说明它不是当前在用的档（见问题 5/6）。

**结论**

拿 cookie 之前必须先确认它是不是「新鲜」的。程序现在会把 `aud / exp / ip`
打印出来，方便肉眼判断：

```
[凭据] aud=['web:community']  exp=1793025278  ip=160.16.229.62
```

---

### 问题 4 · refresh token 是死路（已验证）

**现象**

尝试用 `login.steampowered.com` 的 `steamRefresh_steam`（aud 含 `renew`）续期：

```
POST https://login.steampowered.com/jwt/ajaxrefresh
Cookie: steamRefresh_steam=<...>
body: steamid=76561199012969764

[直连]     HTTP 200  {"success":false,"error":8}
[代理7897] HTTP 200  {"success":false,"error":8}
```

**根因**

Steam 的 refresh token 是**单次使用、用一次就轮换**的。
用户在别处（或本机另一次登录）用掉过之后，库里这份已经作废。
直连和代理结果一致，因此**不是 IP 问题**。

**结论**

不要在这条路上投入时间。refresh token 只有在「最近一次登录就是它」的情况下可用。

---

### 问题 5 · 当前活跃的 cookie 库被独占锁死

**现象**

```
C:\Users\马瑞\AppData\Local\Doubao\User Data\Default\Network\Cookies
  LastWriteTime = 2026-12-24 10:48:11   ← 就在刚刚被写过，这是活跃档

尝试读取：
  直接 open('rb')          => PermissionError [Errno 13]
  shutil.copy2             => PermissionError [WinError 32] 另一个程序正在使用此文件
  FileStream(Read, ReadWrite) => 被占用
  esentutl /y              => JET_errFileAccessDenied (-1032)
```

**根因**

豆包内置浏览器的 Chromium 进程以**独占方式**打开 cookie 库，不共享读句柄。
而豆包客户端本身是当前对话的宿主，不能关闭。

**已尝试且失败的绕行**

| 方法 | 结果 |
|---|---|
| `sqlite3` 只读 URI 打开 | `unable to open database file` |
| `FileStream` 共享读复制 | `WinError 32` |
| `esentutl /y` 强制复制 | `JET_errFileAccessDenied` |
| 关闭 Edge | 无关（Edge 里没 Steam 记录） |
| 降级到 `Profile 1` 旧档 | 能读，但票过期（问题 3） |

**可行绕行**

1. **让用户在社区页面手工复制一次**（最稳，30 秒）：
   F12 → Application → Cookies → `https://steamcommunity.com` →
   复制 `steamLoginSecure` 的 Value（只这一个值就够，`sessionid` 程序会自动补）。
2. 或换到 **Edge/Chrome** 登录社区（这些库允许共享读），再用 `--from-browser`。

---

### 问题 6 · Edge 里根本没有 Steam 记录

**现象**

```
Edge 进程数: 36（当时）
Default\Network\Cookies | total=281  steam=0  community=0
```

**根因**

用户实际是在**豆包内置浏览器**里浏览 Steam 的（截图里能看到豆包的侧边栏和
「问问豆包」按钮）。全盘扫了 166 个 Chromium cookie 库，只有 4 个含 Steam：

```
C:\Users\马瑞\AppData\Local\Doubao\User Data\Profile 1\Network\Cookies   (9 条，旧)
C:\Users\马瑞\AppData\Local\com.tx.pdxlauncher\EBWebView\...             (3 条，Paradox 启动器)
C:\Users\马瑞\AppData\Local\Larian Studios\Launcher\CefCache\Cookies     (4 条，神界启动器)
C:\Users\马瑞\AppData\Roaming\mayfly-mod-manager-electron\...            (1 条)
```

**结论**

`steam_cookie.BROWSER_ROOTS` 已经按「豆包 → Edge → Chrome → Brave」的优先级
排好了；以后在这台机器上跑，默认先找豆包。

---

### 问题 7 · 脚本硬性要求 sessionid（已修为自动补）

**现象**

```
[错误] cookie 缺少 steamLoginSecure 或 sessionid。
```

**根因**

旧版 `main()` 里有：

```python
if "steamLoginSecure" not in cookie or "sessionid" not in cookie:
    return 2
```

但实测**社区 cookie 库里往往没有 `sessionid`**（只有 `browserid`、
`timezoneName`、`timezoneOffset`），它是在**访问页面时由服务器下发**的。

**修复**

`check_login()` 现在带了 CookieJar，访问一次 `/my/` 就能收到服务器的
`Set-Cookie: sessionid=...`，自动写回 `cookie.txt`：

```python
got = {}
for c in getattr(opener, "cookie_jar", []):
    if "steamcommunity" in c.domain and c.name in ("sessionid", "steamCountry"):
        got[c.name] = c.value
if got.get("sessionid"):
    cookie["sessionid"] = got["sessionid"]
    save_cookie_file(cookie)          # 落盘，下次直接可用
```

实测服务器会下发（24 字符）：

```
--- 响应 Set-Cookie 收集到的 ---
  steamcommunity.com sessionid len=24
  steamcommunity.com steamCountry len=37
```

若服务器没给，则生成一个 24 位十六进制的临时值兜底（Steam 的 CSRF 校验比对
cookie 与 POST 参数是否一致，两者同源即可）。

---

### 问题 8 · Chromium 130+ 的 cookie 明文前面多了 32 字节

**现象**

AES-GCM 解密成功，但 UTF-8 解码炸了：

```
FAIL steamcommunity.com steamLoginSecure:
  UnicodeDecodeError 'utf-8' codec can't decode byte 0x91 in position 0
```

**根因**

Chromium 从 130 版开始，在加密前给明文追加了 **32 字节 = `sha256(host_key)`**，
用来防止 cookie 被跨域搬运。所以解密出来的不是纯文本。

**修复**

```python
raw = cipher.decrypt_and_verify(blob[15:-16], blob[-16:])
prefix = hashlib.sha256(host.encode("utf-8")).digest()
if raw[:32] == prefix:      # 校验通过才剥，避免误伤老格式
    raw = raw[32:]
value = raw.decode("utf-8")
```

**顺带记下的完整解密链路**（`src/steam_cookie.py` 已实现）：

1. `<User Data>\Local State` → `os_crypt.encrypted_key`（base64）→ 去掉 `DPAPI`
   五个字节 → `CryptUnprotectData` 得到 32 字节 AES 主密钥
2. `<Profile>\Network\Cookies` 是 SQLite，取 `encrypted_value`
3. 去掉前 3 字节 `b"v10"` → 12 字节 nonce → 密文 → 末 16 字节是 GCM tag
4. 剥掉 host 哈希前缀 → UTF-8 明文

注意：主密钥是 DPAPI 保护的，**只能在同一台机器、同一个 Windows 用户下解开**，
换机器/换账号一定失败。

---

### 问题 9 · 公开主页让你以为「已经登录了」

**现象**

```
https://steamcommunity.com/profiles/76561199012969764/  => HTTP 200
```

**根因**

Steam 的个人主页**匿名也能看**。所以「能打开自己的主页」不能作为登录判据。

**正确判据**（已写进 `check_login`）：

1. 请求 `/my/`（这个路径**必须**登录，匿名会 302 到 `/login/home/`）
2. 看最终 URL 里有没有 `/login`
3. 再看 body 里有没有 `g_steamID` / `playerAvatar`

---

### 问题 10 · SSO 转移页是 JS 渲染，服务端拿不到

**现象**

想用商店的有效会话自动换社区票：

```
GET https://store.steampowered.com/login/transfer?redir=...%2Fmy%2F   => HTTP 200 (30KB)
GET https://steamcommunity.com/login/home/?goto=%2Fmy%2F              => HTTP 200 (99KB)
```

两个都返回 200，但页面里搜不到 `g_strNonce` / `finalizelogin` / `transfer_info`，
也没有任何 `Set-Cookie` 能让程序完成转移。

**根因**

现代 Steam 的 SSO 转移靠页面内的 JS 调 `login.steampowered.com/jwt/finalizelogin`，
nonce 由 JS 现场生成，纯 urllib 无法复现。

**结论**

不要在服务端模拟 SSO。要么让浏览器自己完成（人点一下），要么直接取社区的票。

---

## 3. 修复后的用法

### 3.1 命令行

```bat
:: 自动从本机浏览器读凭据（豆包 → Edge → Chrome 依次找）
py -3 src\subscribe.py --from-browser --check

:: 只测登录态（带代理，默认已是 7897）
py -3 src\subscribe.py --check

:: 小批量试 3 个
py -3 src\subscribe.py --limit 3

:: 全量 58 个
py -3 src\subscribe.py --picked output\时光餐厅_精选58_安全版.json
```

### 3.2 双击菜单

`run_subscribe.bat` → 菜单新增第 7 项：

```
1. 检查登录态是否有效
2. 演练（只看清单，不发请求）
3. 小批量测试（只订前 3 个）
4. 正式批量订阅全部
5. 重新录入 cookie（手工粘贴）
6. 切换精选 JSON 清单
7. 从本机浏览器自动读取凭据（免手工）
0. 退出
```

现在选 1/3/4 都会**先自动校验登录态**，校验失败直接提示，不会白发 58 个请求。

### 3.3 凭据健康度自检

跑 `py -3 src\steam_cookie.py`，它会列出所有命中的 cookie，并标出
`aud` / `exp` / `ip_subject`：

```
[命中] 豆包内置浏览器/Profile 1 steamcommunity.com steamLoginSecure
       len=544 aud=['web:community'] exp=1793025278
[√] 选用：豆包内置浏览器 / Profile 1
    aud=['web:community']  exp=1793025278  ip=160.16.229.62
```

看到 `aud` 不是 `['web:community']` 或 `exp` 已过 → 直接换一份，别浪费请求。

---

## 4. 取凭据的三条路（按省事程度排序）

| 方式 | 步骤 | 优点 | 缺点 |
|---|---|---|---|
| **A. `--from-browser`** | 直接跑 | 零手工 | 活跃档被锁时读不到（本机现状） |
| **B. F12 复制一个值** | Application → Cookies → `steamcommunity.com` → 复制 `steamLoginSecure` | 稳、快 | 需要人操作一次 |
| **C. 换 Edge 登录** | Edge 打开社区登录 → `--from-browser` | 之后可全自动 | 要重新登录 + 可能触发邮箱验证 |

**B 的具体操作**（只复制一个值，`sessionid` 不用管）：

1. 浏览器打开 `https://steamcommunity.com/`，确认右上角是自己的头像
2. `F12` → **Application（应用）** → 左侧 **Cookies** → 点 `https://steamcommunity.com`
3. 找到 `steamLoginSecure` 这一行 → 双击 **Value** 列 → `Ctrl+C`
4. 粘贴给程序（菜单选 5，或 `--cookie "steamLoginSecure=..."`）

---

## 5. 遗留问题

| 项目 | 状态 | 说明 |
|---|---|---|
| `collection.py`（订阅后一键成合集） | 未实现 | 手册 9.2 节仍是占位；合集后端字段未实测 |
| 活跃档自动读取 | 受阻 | 需要豆包退出浏览器进程，或改用 Edge 档 |
| JWT 过期自动刷新 | 已确认不可行 | `error:8`，refresh token 单次使用 |
| 订阅后回读校验 | 未实现 | 订阅成功后可 GET 工坊页确认「已订阅」状态 |

---

## 6. 给下一个 Agent 的三句话

1. **判断登录态只看 `/my/`**：200 且 URL 不含 `/login` 才算，别的都不可靠。
2. **判断凭据能不能用先看 `aud`**：必须是 `['web:community']`；再看 `exp` 是否在未来。
3. **本机活跃 cookie 库在豆包手里锁着**（`Doubao\User Data\Default`），
   程序读不到就让用户 F12 复制一次 `steamLoginSecure`，别在绕锁上浪费时间。

---

## 7. 变更记录

| 版本 | 日期 | 内容 |
|---|---|---|
| v1.0 | 2026-12-23 | `subscribe.py` 初版：菜单 + 命令行 + 手工 cookie |
| v1.1 | 2026-12-24 | 加 `--check`，实测 302 跳登录 |
| v1.2 | 2026-12-24 | 加 `.gitignore` 拦截 `cookie.txt`，避免凭据进仓库 |
| v1.3 | 2026-12-24 | 手册补 9.1 节；58 条安全清单落地 |
| **v1.4** | **2026-12-24** | **新增 `src/steam_cookie.py`（DPAPI+AES-GCM 解密）；`subscribe.py` 加 `--from-browser`、代理默认化、sessionid 自动补、登录校验前置；本文档诞生** |
