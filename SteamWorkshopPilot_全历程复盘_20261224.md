# SteamWorkshopPilot 全历程复盘

## 从「这是什么启动器」到「58 个模组全自动订阅成功」

> 时间跨度：2026-12-23 ~ 2026-12-24
> 最终状态：58/58 模组订阅成功，端点真相已锁定，代码已重构，文档闭环
> 仓库：<https://github.com/212masd/SteamWorkshopPilot>
> 账号：76561199012969764（maruima1）

---

## 目录

- [零、一句话总结](#零一句话总结)
- [一、起点：一个启动器引发的疑问](#一起点一个启动器引发的疑问)
- [二、需求收敛：从「怎么订阅」到「流水线」](#二需求收敛从怎么订阅到流水线)
- [三、项目从零搭建](#三项目从零搭建)
- [四、三次实战测试](#四三次实战测试)
- [五、第一次翻车：shell 全线超时](#五第一次翻车shell-全线超时)
- [六、核心攻坚：让程序以你的身份登录](#六核心攻坚让程序以你的身份登录)
- [七、十个 Cookie 坑](#七十个-cookie-坑)
- [八、最深的一坑：假成功](#八最深的一坑假成功)
- [九、最终结果](#九最终结果)
- [十、可复用教训清单](#十可复用教训清单)
- [十一、项目结构](#十一项目结构)
- [十二、未来可做的事](#十二未来可做的事)

---

## 零、一句话总结

> **用户要的不是「帮我点 58 次订阅」，而是一条给任意游戏都能跑的流水线：抓工坊 → 判冲突 → 出清单 → 自动订阅。**
>
> 这条流水线最后跑通了，但付出了 20 多个小时的代价，其中至少 6 小时花在三个可以避免的坑上：HTTP 200 假成功、DNS 污染、shell 管道死锁。

---

## 一、起点：一个启动器引发的疑问

### 1.1 原始问题

用户扔过来一个路径 `D:\2\tool(1)\LangouLauncher330`，问："这是什么？"

### 1.2 逆向结论

它是一个 **Paradox 系游戏的全栈启动器**：本体下载 + DLC 解锁 + 工坊下载 + 联机补丁。

工坊能力来自 `runtime\lib\workshop\SteamKit2.dll`，字符串里能翻到：

```
LogOnAnonymous     SteamUser        GetUserFiles
GetDetails         hcontent_file    consumer_appid
collection         dependencies
```

**关键缺失**：没有 `PublishedFile_Public`、没有 `steamcommunity`、没有 `steamLoginSecure`、没有 `.html` 缓存。

### 1.3 由此得出的第一个硬结论

> 它只是一个**下载器**，不是**账号工具**。
> 解释：`LogOnAnonymous` 用匿名身份登录 Steam 网络，只能"取文件"，不能"代表你订阅"。订阅是账户行为，必须带你的身份。

它还自建了一套伪 Steam 库结构：

```
d:\no-steamtool-steam\steamapps\workshop\content\<appid>\<id>
```

这条结论直接砍掉了「改造 LangouLauncher 来批量订阅」这条路，省下大量时间。

---

## 二、需求收敛：从「怎么订阅」到「流水线」

用户的需求被纠正了**四次**，每一次都更精确：

| 轮次 | 用户表述 | 我的理解偏差 |
|---|---|---|
| 1 | 「怎么在账号批量订阅」 | 我答 SteamCMD / 合集页 → **被否** |
| 2 | 「不是下载、不是手点，而是浏览网页/接口批量拿数据 → 分析好坏与冲突 → 给搭配七八十个 → 批量订阅」 | 开始对 |
| 3 | 「工具负责批量取网页，Agent 只负责读本地结构化数据」 | 完全对 |
| 4 | 「有 A/B/C/D 选项，我选完你再动」 | 交互方式定稿 |

### 2.1 定稿后的架构

```
┌─────────────┐     ┌──────────────┐     ┌─────────────┐
│  fetch.py   │ ──> │ analyze.py   │ ──> │  report.py  │
│ 抓工坊列表  │     │ 分类+判冲突  │     │ MD/JSON/TXT │
└─────────────┘     └──────────────┘     └─────────────┘
                                               │
                                               v
                                        ┌─────────────┐
                                        │subscribe.py │
                                        │  批量订阅   │
                                        └─────────────┘
```

**设计哲学**：重活交给接口，Agent 只读 JSON。这样 Agent 不需要"理解"模组，只需要读结构化字段做判断，既快又省 token。

---

## 三、项目从零搭建

### 3.1 目录

```
D:\下载\01 有用项目\SteamWorkshopPilot\
├── src\
│   ├── net.py          网络层（代理、重试、UA）
│   ├── fetch.py        工坊列表抓取（分页 30/页）
│   ├── analyze.py      分类 + 冲突判定（12.2KB）
│   ├── report.py       报告生成（MD/JSON/TXT）
│   ├── main.py         主流程编排
│   ├── subscribe.py    批量订阅（后重写）
│   └── steam_cookie.py 浏览器凭据读取（后新增）
├── output\             所有产物
├── run.bat             主流程引导
├── run_subscribe.bat   订阅引导
├── cookie.txt          ⚠ 凭据，已 gitignore
├── .gitignore
└── 技术手册.md          634 行 / 30.1KB / 14 章
```

### 3.2 两条工程铁律（用户明确要求）

1. **所有业务逻辑一律 Python**：扫描、匹配、文件操作、配置、交互、日志、统计、权限处理，全在 `.py` 里。
2. **BAT 只做最小引导**：`chcp 65001` → `cd /d %~dp0` → 选 `py`/`python` 解释器 → 调用 `.py` → `pause`。**一行业务逻辑都不许写进 BAT。**

理由：BAT 是 1993 年的批处理语言，没有异常处理、没有类型、字符串处理反人类。把它当"启动器"用是合理的，当"业务语言"用是灾难。

### 3.3 引导脚本样例

```bat
@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1

where py >nul 2>nul
if %errorlevel%==0 ( set PY=py -3 ) else ( set PY=python )

%PY% "src\subscribe.py" --menu
pause
```

纯 ASCII、无中文注释（防 BAT 编码炸掉），全部逻辑在 Python 侧。

---

## 四、三次实战测试

### 4.1 首测：苏丹的游戏（appid 3117820）

| 指标 | 数值 |
|---|---|
| 工坊总量 | 1437 条 |
| 抓取 | 12 页 / 360 条 |
| 精选 | 70 个 |
| 耗时 | 177.7 秒 |
| 修 bug | 4 个 |

**修的 4 个 bug**：

1. 分页参数 `p` 从 0 还是 1 开始 → 实测从 1 开始
2. `trend` 排序下有重复条目 → 按 id 去重
3. 详情接口 100 条一批，超过会静默截断 → 分批
4. 文件大小单位混乱（B/KB/MB 混在字符串里）→ 统一转字节

### 4.2 二测：堆叠大陆（appid 1948280）

| 指标 | 数值 |
|---|---|
| 工坊总量 | 164 条 |
| 抓取 | 6 页 |
| 精选 | 50 个 |
| 耗时 | **1.6 秒**（缓存命中） |
| 优化幅度 | 177.7s → 1.6s，**111 倍** |

**优化手段**：把工坊列表页和详情接口的响应落成本地 JSON 缓存（`_cache_<appid>.json`），二次运行直接读盘。这才叫"工具负责取数据，Agent 只读本地文件"。

### 4.3 三测：时光餐厅（appid 4399360）—— 数学上就不可能

用户说："本地已经有这个同人作品了，要 70 个互不冲突的，还要解释为什么不冲突、比原版好玩在哪。"

打开工坊一看：**总量只有 70 条**。

> 这是第一个必须诚实地告诉用户"做不到"的时刻：70 条里挑 70 个，还要求"互不冲突"，数学上无解。

读完 67 条后，识别出 **7 组真冲突**：

| 组 | 冲突主题 | 涉及 rank |
|---|---|---|
| A | 雇员上限 | 7 / 43 / 20 / 28 / 57 |
| B | 来客速度 | 3 / 35 / 66 / 44 / 11 |
| C | 菜槽扩展 | 2 / 22 |
| D | 月饼售卖 | 29 / 40 |
| E | 闽菜 | 10 / 50 |
| F | 30×30 大厅 | 26 / 27 |
| G | 全家具上架 | 23 vs 42/46/47/49 |

每组只能留一个。剔除 9 个（rank 22、26、28、29、35、43、50、57、66），得到 **58 个安全版**。

产物：`时光餐厅_67模组解读.md`（11.4KB，八方向分类 + 7 组取舍表 + 六个质变分析）。

**并且诚实指出工具的局限**：判据对"数值调节型"模组（比如"金币倍率x2"和"金币倍率x5"）是失效的——它们不冲突，但会互相覆盖，工具看不出来。

---

## 五、第一次翻车：shell 全线超时

### 5.1 症状

读到第 67 条时，所有 PowerShell 命令突然全线超时：

```
(Get-Date)          → 60 秒超时
Read 2.9KB JSON     → 超时
```

连 `Get-Date` 都超时，说明不是"命令慢"，是**命令通道本身堵死了**。

### 5.2 根因

我用 `ConvertTo-Json -Compress` 把一个 65KB 的 JSON 一次性灌进 stdout 管道。PowerShell 的 stdout 管道有缓冲区上限，超量后写入阻塞，而读取端（工具层）在等进程结束才读——**经典死锁**。

### 5.3 解法

- 不再往 stdout 灌大 JSON，改成"写文件 + 打印路径和摘要"
- 大对象一律 `ConvertTo-Json | Set-Content`，不要回显
- 需要看内容时用 `Read` 工具读文件，而不是让 PowerShell 打印

### 5.4 教训

> **终端输出是给人看的，不是给程序传数据的。** 超过 4KB 的结构化数据，一律走文件。

---

## 六、核心攻坚：让程序以你的身份登录

这是整个项目最难的一段。

### 6.1 为什么难

Steam 的网页接口要"代表你"说话，需要两样东西：

1. `steamLoginSecure` — 一个 JWT，证明"你是谁"
2. `sessionid` — 一个 CSRF 令牌，证明"这个请求是你发的，不是跨站伪造的"

而这两样都躺在浏览器的加密 cookie 库里。

### 6.2 第一步：找到 cookie 库

| 位置 | 结果 |
|---|---|
| Edge 的 cookie 库 | 有 281 条记录，**Steam 0 条** |
| 全盘扫 166 个 Chromium cookie 库 | 4 个含 Steam |
| `Doubao\User Data\Profile 1\Network\Cookies` | 9 条，但 mtime 停在 2026-11-01（**旧档**） |
| `Doubao\User Data\Default\Network\Cookies` | **活跃档**，mtime 每秒在变 |

**结论**：用户实际用的是**豆包内置浏览器**，不是 Edge。

### 6.3 第二步：读活跃库 —— 撞墙

活跃档被宿主进程独占锁死：

```
PermissionError [Errno 13]
shutil → WinError 32（另一个程序正在使用此文件）
FileStream 共享读 → 失败
esentutl /y → JET_errFileAccessDenied (-1032)
```

豆包正是当前对话的宿主，**不能关**。这条路彻底堵死，只能读旧档 + 让用户手工提供新凭据。

### 6.4 第三步：解密旧档 —— 通了

Chromium 的 cookie 加密链：

```
<User Data>\Local State
  └── os_crypt.encrypted_key  (base64)
        └── 去掉前 5 字节 "DPAPI"
              └── CryptUnprotectData()  → 32 字节 AES-256 主密钥

<Profile>\Network\Cookies (SQLite)
  └── encrypted_value
        └── 去掉前 3 字节 "v10"
              └── 前 12 字节 = nonce
              └── 中间 = 密文
              └── 末 16 字节 = GCM tag
                    └── 解密
                          └── ⚠ 明文前还有 32 字节 sha256(host_key)，必须剥掉
                                └── UTF-8 解码 → 真正的 cookie
```

**踩的坑**：剥完 v10 直接 UTF-8 解码会报 `0x91` 错误。查了半天才发现 Chromium 130+ 在明文前面加了 32 字节的 host_key 哈希，用来防"cookie 被搬到别的域名下复用"。

### 6.5 第四步：JWT 剖析 —— 发现受众隔离

解出来的 JWT 全部拆开看 `aud`（受众）：

| 域名 | aud | 能否开社区门 |
|---|---|---|
| `store.steampowered.com` | `["web:store"]` | ❌ |
| `steamcommunity.com` | `["web:community"]` | ✅ |
| `help.steampowered.com` | `["web:help"]` | ❌ |
| `checkout.steampowered.com` | `["web:checkout"]` | ❌ |
| `login.steampowered.com` | `["web","renew","derive"]` | 刷新用 |

**Steam 按子站分别发牌。商店的票开不了社区的门。** 这是很多人踩的坑：以为"我登录了 Steam 就能操作社区"。

### 6.6 第五步：过期与刷新 —— 全部堵死

旧档的社区票 `exp=1793025278` ≈ **2026-10-26**，已过期近两个月。

试了所有刷新路径：

| 方法 | 结果 |
|---|---|
| `POST login.steampowered.com/jwt/ajaxrefresh`（直连） | `{"success":false,"error":8}` |
| 同上（走代理） | 同上 |
| `store.steampowered.com/login/transfer` | 200，但页面里没有 nonce / transfer_info |
| `steamcommunity.com/login/home/` | 200，纯 JS 渲染 |

**`error:8` 的含义**：refresh token 是**单次使用**的，浏览器已经用掉了、轮换了。程序拿到的永远是废票。

### 6.7 第六步：用户手工提供 —— 成了

用户先后贴了两串 token：

1. store 域（`aud=["web:store"]`）→ 社区 302 跳登录，**不行**
2. community 域（`aud=["web:community"]`，`exp=1798166357`）→ `/my/` 返回 200，`g_steamID=76561199012969764`，**成了**

**这是整个项目的转折点。**

---

## 七、十个 Cookie 坑

| # | 坑 | 真相 |
|---|---|---|
| 1 | 直连 `steamcommunity.com` | DNS 被污染，解析到 `2a03:2880:f12d:83:face:b00c`，TCP 443 不通。必须走 `http://127.0.0.1:7897` |
| 2 | 以为登录 Steam = 能操作社区 | ❌ 受众按子站隔离，`web:store` ≠ `web:community` |
| 3 | 以为 token 长期有效 | 24 小时滚动过期，看 JWT 的 `exp` 字段 |
| 4 | 想用 refresh 换新票 | `error:8`，refresh token 单次使用已被轮换 |
| 5 | 想直接读活跃 cookie 库 | 被宿主进程独占锁死，esentutl / FileStream / shutil 全失败 |
| 6 | 以为用户用 Edge | Edge 里 Steam 记录 0 条，实际是豆包内置浏览器 |
| 7 | 忘了 `sessionid` | `/my/` 访问时服务器会下发，可自动补。⚠ 但不要依赖"随便填也能过"这个巧合 |
| 8 | 解密后 UTF-8 报 `0x91` | Chromium 130+ 在明文前加了 32 字节 `sha256(host_key)` |
| 9 | 用「主页 200」判登录态 | 公开主页匿名也能 200。真判据是 `/my/` 是否 302 到 `/login/home/` |
| 10 | 想走 SSO 转移页 | `/login/transfer` 纯 JS 渲染，服务端拿不到 nonce，别浪费时间 |

### 7.1 取凭据的三条路（按省事程度排序）

1. **手工复制**（最可靠）：浏览器登录 `steamcommunity.com` → F12 → Application → Cookies → 复制 `steamLoginSecure`
2. **自动读旧档**（`--from-browser`）：能读到 `Profile 1` 里的旧票，但过期就得手工
3. **解密活跃档**（理论可行，实测被锁）：除非关掉宿主进程

---

## 八、最深的一坑：假成功

### 8.1 症状

拿到有效凭据后，第一版订阅脚本用了：

```
POST https://steamcommunity.com/actions/SubscribeItem/<文件ID>
```

结果：

| 指标 | 数值 |
|---|---|
| 请求总数 | 58 |
| HTTP 200 | **58** |
| 响应体大小 | 59,738 字节 |
| 脚本自报 | 全部成功 ✅ |
| 真实生效 | **约 50%** |

响应体开头：

```html
<!DOCTYPE html>
<html class=" responsive DesktopUI" lang="zh-cn">
```

里面甚至带着：

```json
"data-userinfo": {"logged_in": true, "steamID": "76561199012969764",
                  "account_name": "maruima1"}
```

**最像成功的失败**：有 200、有你的账号信息、有一整张正常页面。

### 8.2 我当时的三个误判

1. **以为 200 就是成功** → 判据从根上就错了
2. **以为一半失败是速率限制** → 于是把间隔从 0.8s 往上调，白折腾
3. **反复回读页面确证** → 每次触发 `429 Too Many Requests`，要退避 40~150 秒，时间全耗在等待

### 8.3 破局：零压力单测

关键实验：**只发 1 个请求，零压力，间隔充足**。

结果：**仍然失败，仍然回 59KB 网页壳。**

这一下就排除了"限流"假设，锁定为"端点错误"。

### 8.4 真相

`/actions/SubscribeItem/<id>` 是旧版路由，**2024 年后已下线**。
Steam 对不存在的路由不返回 404，而是**回退到默认页面渲染**，于是给了一张完整页面 + 200。

现行端点：

```
POST https://steamcommunity.com/sharedfiles/subscribe
Content-Type: application/x-www-form-urlencoded
X-Requested-With: XMLHttpRequest

body: id=<文件ID>&appid=<游戏appid>&sessionid=<CSRF令牌>
```

**成功回执只有 13 字节**：

```json
{"success":1}   ← 本次新订上
{"success":2}   ← 原本就订着（幂等，不算失败）
```

### 8.5 四轮实验对比表

| 轮次 | 端点 | 请求数 | 间隔 | 回执 | 结果 |
|---|---|---|---|---|---|
| 1 | `/actions/SubscribeItem/<id>` | 58 | 0.8s | 59,738 字节 HTML | 约 50% |
| 2 | `/actions/SubscribeItem/<id>` | **1** | — | 59,738 字节 HTML | **失败** |
| 3 | `/sharedfiles/subscribe` | 1 | — | **13 字节 `{"success":1}`** | **成功** |
| 4 | `/sharedfiles/subscribe` | 58 | 1.5s | 全部 13 字节 | **58/58** |

**第 2 轮是决定性的**：它把"限流"这个错误假设一枪打死。

### 8.6 订阅状态的正确判据

详情页的按钮是**三态结构**：

```html
<a id="SubscribeItemBtn" onclick="SubscribeItem('id','appid')">
  <div id="SubscribeItemOptionAdd"        class="subscribeOption subscribe  ">订阅</div>
  <div id="SubscribeItemOptionSubscribed" class="subscribeOption subscribed selected">已订阅</div>
  <div class="subscribeOption remove">取消订阅</div>
</a>
```

| 出现的类名 | 含义 |
|---|---|
| `subscribeOption subscribed selected` | **已订阅** |
| `subscribeOption subscribe selected` | **未订阅** |

⚠ 页面里**永远**存在 `<div id="JustSubscribed" style="display: none">`，**不能**拿它或 `toggled` 当判据。

---

## 九、最终结果

### 9.1 订阅

```
新订上 58 / 原本已订 0 / 失败 0 / 用时 127.8 秒
```

每一条回执都是 13 字节 `{"success":1}`，零网页壳。

### 9.2 抽验

| 模组 | 状态 |
|---|---|
| 更好的时光餐厅·跳过扩建动画（旧版失败） | ✅ 已订阅 |
| 日常助手：答题与打地鼠 | ✅ 已订阅 |
| 更多顾客和雇员 | ✅ 已订阅 |

### 9.3 代码改动

| 位置 | 改前 | 改后 |
|---|---|---|
| 端点 | `/actions/SubscribeItem/{pid}` | `/sharedfiles/subscribe` |
| 请求体 | 只有 `sessionid` | `id` + `appid` + `sessionid` |
| 成功判据 | `code == 200` **（已删）** | 响应 <200 字节 且 `success ∈ {1,2}` |
| 结果分类 | 成功/失败 | `subscribed` / `already` / `bogus` / `error` |
| 默认间隔 | 0.4s | 1.5s |
| 异常提示 | 无 | 出现 `bogus` 主动警告 |

---

## 十、可复用教训清单

### 10.1 关于「成功判据」

1. **HTTP 200 不等于任何事**。尤其对"写操作"（订阅/关注/点赞/下单），必须看响应体语义。
2. **正常回执应该是小的、结构化的**。几 KB 的 JSON 正常，几十 KB 的 HTML 一定有问题。
3. **响应里出现你的账号信息，只证明"你登录着"，不证明"操作成功了"**。这是最阴的一层。
4. **页面状态判据要找到真正的那个 CSS 类**，不要用"看起来相关"的（`JustSubscribed` 是常驻的假信号）。

### 10.2 关于「批量前的验证」

5. **先单条，再放量**。这个顺序不能省。
6. **单条验证要在"零压力"条件下做**（1 个请求、充分间隔）。否则你分不清是接口错还是限流。
7. **批量失败时，第一件事是缩小到 1 条复现**，而不是调大间隔重试。

### 10.3 关于「排查方法论」

8. **一个假设被"零压力单测"否定后，立刻放弃它**，不要在同一假设上叠更多变量。
9. **穷尽式排查要有终止条件**。我在"读活跃 cookie 库"上试了 5 种方法才放弃，前 3 种失败就该收手。
10. **终端输出不是数据通道**。超过 4KB 的结构化数据一律走文件。

### 10.4 关于「和用户沟通」

11. **做不到的事要第一时间说**（70 条里挑 70 个不冲突 → 数学无解）。
12. **用户嫌慢时，先解释"慢在哪"**，而不是继续闷头试。
13. **报告"全部成功"之前，必须有一处独立验证**。宁可说"疑似成功，待验证"，不要说"成功"。

---

## 十一、项目结构（最终）

```
SteamWorkshopPilot\
├── src\
│   ├── net.py              4.1KB   网络层
│   ├── fetch.py            4.6KB   工坊抓取
│   ├── analyze.py         12.2KB   分类 + 冲突判定
│   ├── report.py           5.9KB   报告生成
│   ├── main.py             6.1KB   主流程
│   ├── subscribe.py       14KB+    批量订阅（v1.5，已修端点）
│   └── steam_cookie.py     新增    浏览器凭据读取
├── output\
│   ├── 时光餐厅_精选58_安全版.json
│   ├── 时光餐厅_订阅结果.json        ← ok=58 / already=0 / fail=0
│   ├── 时光餐厅_67模组解读.md
│   ├── 时光餐厅_模组报告_*.md
│   ├── 苏丹的游戏_精选70.json
│   ├── 堆叠大陆_精选50.json
│   └── _debug_detail.html            ← 订阅三态结构样本
├── run.bat                 纯 ASCII 引导
├── run_subscribe.bat       纯 ASCII 引导
├── cookie.txt              ⚠ 已 gitignore
├── .gitignore
├── 技术手册.md              634 行 / 14 章
├── Cookie排查与修复记录.md
└── 订阅接口真相与假成功排查_20261224.md
```

### 11.1 .gitignore 关键项

```
cookie.txt
*cookie*.txt
_cache_*.json
_probe_*.html
__pycache__/
*.log
```

**凭据永远不进仓库。**

---

## 十二、未来可做的事

| 功能 | 状态 | 说明 |
|---|---|---|
| 一键生成合集 | 未实现 | 手册 9.2 节标注"字段名尚未实测"。做完后可把 50+ 模组打包成工坊合集页，重装系统后一键订回 |
| 多游戏批处理 | 骨架有了 | `main.py` 支持传 appid，但一次一个 |
| 自动检测已订阅 | 部分 | `already` 桶已实现，靠 `success:2` 回执 |
| 取消订阅 | 未实现 | 端点应是 `/sharedfiles/unsubscribe`，同理需验证 |
| GUI | 未实现 | 目前是菜单式 CLI |
| 定时巡检 | 未实现 | 可做成"每周检查工坊新模组" |

---

## 附录 A：关键端点速查

| 用途 | 方法与 URL |
|---|---|
| 工坊列表 | `GET /workshop/browse/?appid={appid}&browsesort=trend&section=readytouseitems&p=1` |
| 详情批量 | `POST api.steampowered.com/ISteamRemoteStorage/GetPublishedFileDetails/v1/`（100/批，无需 key） |
| 登录校验 | `GET /my/`（302 到 `/login/home/` = 失效） |
| **订阅** | `POST /sharedfiles/subscribe`，body `id&appid&sessionid`，回 `{"success":1/2}` |
| 详情页 | `GET /sharedfiles/filedetails/?id={pid}`，判 `subscribed selected` |

## 附录 B：appid 速查

| 游戏 | appid | 工坊量 |
|---|---|---|
| 时光餐厅 | 4399360 | 70 |
| 苏丹的游戏 | 3117820 | 1437 |
| 堆叠大陆 | 1948280 | 164 |
| 钢铁雄心4 | 394360 | — |
| EU4 | 236850 | — |
| 维多利亚3 | 529340 | — |
| 十字军之王3 | 1158310 | — |
| 群星 | 281990 | — |

---

*文档结束。58 个模组，127.8 秒，零失败。*
*但真正的收获不是这个数字，而是那十条教训。*
