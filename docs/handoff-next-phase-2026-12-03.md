# 小肥鱼控制台（DSH Console）交接文档

> 交接对象：**GPT6.2 Astra**（下一阶段外包开发）
> 交接人：berserkross（本人自用工具的作者）
> 编写时间：2026-12-03，对应版本 **2.9.3**
> 仓库：https://github.com/berserkross/dsh-little-fat-fish-console （MIT）
> 本文是唯一权威交接材料；docs/history/ 下的旧记录只代表当时状态，冲突时以本文 + 当前代码为准。

（说明：为便于跨模型粘贴，本文用 4 空格缩进代替反引号代码块，用「」标注文件与标识符。）

---

## 0. 一页纸

**这是什么。** 一个 Windows 桌面控制台（Python + customtkinter），管的是同一台机器上的 DeepSeek Harness（DSH）网页服务：启动 / 停止 / 重启、把服务开给手机、看状态与日志、导脱敏诊断包、批量控制会话、装缺失的运行环境。作者一个人用，目标做到「一台干净机器下载它就能一路装到能用」。

**代码体量。** Python 20,411 行（含测试）；主程序 dsh_gui.py 4,148 行 / 240 个函数；dshconsole/ 下 34 个 .py 模块（含 __init__.py）；全项目 677 个函数；测试 718 个用例（pytest 报 723 passed + 7 subtests）。

**下一阶段就两件事，别的不要自作主张加：**

1. **源码大刀阔斧地简化**——把复杂度降下来（尤其 dsh_gui.py 这个 4k 行、界面与业务混居的单体），**同时保持甚至提高安全性**（第 5 节的不变量一条都不许破）。
2. **视觉颠覆性优化**——用户原话是「颠覆性」。这不是调色号：现有界面（120px 状态环 + 单主按钮 + 三组网格）是 2.2.5 定的骨架，用户认为不够。先出设计 brief，再做实现。

**别碰的线（一句话版）。** 不伪造状态、不冒充进程身份、不强杀不是自己启动的进程、不把 token 写进任何持久文件或日志正文、不替用户点 UAC、不静默删用户数据。

---

## 1. 背景：为什么会有这个东西

DSH（DeepSeek Harness）是跑在本机 127.0.0.1:3080 的 Web 应用；启动靠 「node <harness>/node_modules/@deepseek-ai/dsh/lib/bin.js」，服务要带 token 才能进，日志写在 harness 目录下。日常有三件烦事：

- 每次开机要手动开终端、cd 到目录、敲 node 拉起来；
- 想把服务临时给手机看一眼（同一 tailnet），得自己折腾 portproxy / tailscale serve + 防火墙 + token；
- 卡住时不知道是「进程没了」「端口在听但不应答」还是「token 过期」，只能猜。

控制台就是为这三件事写的：**把启动/停止/手机访问/状态判断收进一个窗口**，出问题时给出可复盘的证据（日志、诊断包、五态）。

场景固定为「单人、单机、自用、要能开机自启并常驻托盘」。这条决定了取值取向：宁可多一层显式确认，也不要"聪明地"自动改系统设置。

---

## 2. 从零到现在：开发史（按时间，带"为什么"）

版本号只在两处定义：version_info.txt（PE 资源）与 dshconsole/__init__.py 的 __version__；变更历史在 CHANGELOG.md。

### 2.1 v1（1.0.0，2026-11-03）：能跑起来的丑东西
硬编码作者机器上的 harness 路径、依赖 harness 目录下两份外部 ps1、端口 3080 写死、token 日志路径写死。**结论：只能在这台机器上用**——这是后面所有可移植性工作的起点。

### 2.2 v2 四批次（2.0.0 → 2.2.5，2026-11-03/04）：变成"能发给别人"的软件
- **批次 A 可移植性**：路径探测 + config.json + 首次运行询问（dshconsole/config.py）；ps1 移进 dshconsole/data/ 随包发布（resources.py 负责源码态 / 冻结态定位）；端口可配。
- **批次 C 体验层**：托盘常驻、日志跟随、脱敏诊断包、地址下拉、串行命令队列；**一次状态刷新从 14.43 秒压到 2.08 秒**——手段是「一次 PowerShell 调用替代七次独立 spawn」，不是加缓存猜答案。
- **批次 D 视觉重排（方案 1「大环 + 抽屉」）**：状态从四行文字变成 120px 状态环，八个按钮收成一颗主按钮 +「⋯」抽屉，常驻二维码改成模态浮层。
- **批次 E 可发布构建**：version_info.txt 给产物加 PE 版本资源，产物名统一 DSHConsole.exe，冻结态自检退出码 0。

### 2.3 假活与进程身份（2.2.1 → 2.2.6，2026-11-03/07）
用户实际踩到的病：**端口在听但服务不应答**、**端口转发残留**让启动按钮误判"已经在跑"、停止后转发没清导致下次 EADDRINUSE、**一条读不到命令行的进程让状态灯永远停在"未知"**。修法确立两条长期原则：

- 进程判定「读不到就报未知」，不猜；
- 进程身份按「命令行含 node_modules/@deepseek-ai/dsh/lib/bin.js」认，不按进程名或端口认（同机可能有多份装法）。

### 2.4 手机访问（2.2.2 / 2.4.0 / 2.9.x）
二维码扫不开的根因是**二维码里编了回环地址**（那是手机自己的 127.0.0.1）。于是确立策略链（dshconsole/phone.py 的 plan() + addresses.py 的 mobile_candidates()）：

1. serve → https://<machine>.<tailnet>.ts.net/ （tailscale serve 代理到回环，不需要管理员、不动防火墙）
2. tailscale → http://100.x.y.z:<port>/?token=… （netsh portproxy 回退）
3. lan → 同一 Wi-Fi 的 http://10.x… （校园网常隔离，未必通）
4. loopback → **只在界面下拉里出现，永不进二维码**

2.4.0 上线手机端只读控制台 /console（3081）：看状态、签 60 秒一次性动作码执行启动/重启/关闭。

### 2.5 可复盘（2.3.0，2026-11-12）
控制台自己的日志落盘（1 MB 轮换、token 脱敏、退出留痕），启动/重启改成轮询播报并直贴 DSH 的 stderr 尾巴。**理由**：出问题时「控制台说它做了 X」必须能事后核对。

### 2.6 投递形态（2.4.2，2026-11-22）
onefile → **onedir**。真事：onefile 每次启动都停在 PyInstaller 引导层弹「Could not create temporary directory!」，双击毫无反应、不写一行日志——因为解包到 %TEMP%\_MEIxxxx 失败。目录形态不再写临时目录。

### 2.7 重启不自杀（2.4.7 / 2.4.8，2026-11-26）
「重启 DSH」把控制台一起带走：控制台常常就是 DSH 拉起的子进程，旧的 taskkill /T 会顺手杀掉整棵子树。改成按进程树逐个 Stop-Process，且**只跳过控制台自己那一个 PID**（2.4.7 曾把整棵子树都跳过，导致"重启"什么都不做——这是 2.4.8 修的收尾漏洞）。

### 2.8 托盘与自启（2.5.0 / 2.6.0，2026-11-27/28）
托盘右键卡片带二级明细（点击行展开、行内点击复制），开机自启读写注册表；主窗 2×2 状态瓦片与启动耗时（「上次启动 04:28:35 · 共 X.X 秒（Ollama a s · 后端 b s · 网页 c s）」）。
> 这段提到的 Ollama / DeepTutor 是作者同机的**另一个**工具链，控制台对它们只做到"展示与停止"，与本项目主线无关，**不要扩展**。

### 2.9 会话控制（2.9.0 / 2.9.1 / 2.9.2，2026-12-02）
- 2.9.0「对话控制…」窗：列出本机所有 DSH 会话（运行中置顶，带标题与当前模型），可中断当前一轮、给空闲会话换下一轮模型与思考强度、往在跑的会话投一句话（复用"补一句话"回执看板，盯 30 秒看它进没进历史）。
- 2.9.1 批量：每行勾选框 + 全选/反选/清空 +「已选 N 个 · M 个在跑」+ 批量中断/投话/换模型；无可换对象时按钮灰底。
- 2.9.2 模型下拉按上游供应商分组（标题行以三角标记开头，选中标题行会回退并提示）。

### 2.10 干净机器（2.9.3，2026-12-03）
体检窗查 node/npm/python/git/DSH/Tailscale；缺 DSH 时用包内便携 node 装进 <程序目录>/dsh-prefix（不碰全局），装完能被自动认出；缺 Tailscale 用 winget 装（失败退官方 MSI，两条路都弹 UAC），装完点「登录 Tailscale」跑 tailscale up 走浏览器授权。
**这是"下载即可用"这条线的最后一公里**：只剩 UAC 确认与浏览器授权两个人工动作，这是系统安全模型决定的，不要试图绕过。

---

## 3. 现在的功能清单（用户视角）

### 3.1 桌面主窗
- 一颗 120px 状态环（未运行/启动中/运行中/异常/未知，颜色 + 文字双编码，不靠颜色单独区分）+ 一颗主按钮。
- 服务组：重启 DSH、刷新状态、切换 Web 端口…、关闭 DSH。
- 手机访问组：二维码浮层、复制手机地址、复制本机地址、开启手机访问（UAC）、免 token 直连、恢复本机模式（UAC）。
- 工具组：导出诊断包、暂停日志跟随、免 token 自动开、关闭窗口时收进托盘、取消排队、退出程序、对话控制…。
- 运行日志：默认末尾 15 行，可展开独立全屏窗；跟随、打码、截断自愈共用同一份 logtail。
- 托盘：关闭按钮收进托盘；菜单可显示/隐藏、复制地址、停止 DSH、退出；托盘卡片带明细行。
- 单实例：重复启动只把已有窗口拉到前台（收在托盘里也会先显示再聚焦）。
- 环境体检窗：node/npm/python/git/DSH/Tailscale 探测 + 一键装 DSH + 装/登录 Tailscale。
- 磁盘体检：先量体积再谈清理，只清可再生临时目录，附件与会话只报告。
- 采纳运行中实例：发现「已经跑着但不是记录里那份安装」的 DSH，反推 harness 写回 config.json。
- 对话控制窗（单条 + 批量）：见 2.9.x。

### 3.2 手机端
- 3081 上的只读控制台 /console：状态、60 秒一次性动作码执行启动/重启/关闭。
- 免 token 直连：http://<tailnet-ip>:3081/ 直接拿到会话（仅 tailnet 内可见）。

### 3.3 后台
- 串行命令队列（排队中/执行中/成功/失败/已取消），四入口互斥的启动串行化闸。
- 状态短 TTL 缓存 +「手动刷新」强制穿透。
- 结构化 PowerShell 调用（超时 / 没权限 / 没装 分开表达，不混成一句"失败"）。
- 日志打码（token 以外的一切密钥）、traceback 脱敏摘要、excepthook。
- 脱敏诊断包 zip（meta.json / probe.txt / log-tail.txt / windows.txt），整包打码。

---

## 4. 架构与数据流

### 4.1 分层
| 层 | 文件（行数） | 职责 |
|---|---|---|
| 界面 | dsh_gui.py（4,148）、widgets.py（681）、ui_theme.py（263）、traycard.py（367） | 窗口、状态环、抽屉、浮层、托盘卡片 |
| 领域 | status.py（274）、health.py（266）、sessions.py（267）、control.py（214）、phone.py、addresses.py（235）、tailscale.py（307） | 五态判定、体检、会话、手机策略 |
| 事实 | probe.py（668）、psrun.py、config.py（465）、pkill.py、children.py | 进程 / 端口 / portproxy / 防火墙 / 局域网探测、config.json |
| 基础设施 | logtail.py、tasks.py、snapshot.py、diagnostics.py、textutil.py、errors.py、single.py、tray.py、resources.py、bootstrap.py、autostart.py、journal.py、inbox.py、bridge.py、adopt.py、portal.py、packaging.py | 日志、队列、缓存、脱敏、单实例、打包与安装 |

数据流（一次刷新）：snapshot（TTL 缓存）→ probe（一次结构化 PowerShell 调用取进程/端口/代理/防火墙/Tailscale/网卡）→ status.assemble()（16 个入参、93 行）→ 五态 → ui_theme + widgets 渲染；logtail 独立线程按字节偏移跟随两份日志并逐行打码。

### 4.2 五态状态机
未运行 / 启动中 / 运行中 / 异常 / 未知。要点：

- 「端口在听但 HTTP 不应答」= **异常**，不是运行中；
- 读不到某条进程的命令行 = **未知**，不降级成"没在跑"；
- 启动中显示秒数与最近一行启动日志，避免"点了没反应"的错觉；
- 任何一处探测例外都不能让状态灯卡死（2.3.0 修过）。

### 4.3 进程身份
判据：命令行含 node_modules/@deepseek-ai/dsh/lib/bin.js。**这是安全判定的根**——「停止 DSH」只结束符合该判据的进程；外部启动的实例默认不动，强杀要用户显式确认。简化时**不许**改成按端口 / 进程名 / 父进程判定。

---

## 5. 硬约束与安全不变量（简化时必须原样保留的语义）

1. **不伪造状态**：探测不到就报未知；不得用缓存或默认值冒充"运行中"。
2. **不强杀不属于自己的东西**：只结束命令行符合 bin.js 判据的进程；外部实例要用户确认；控制台永远不杀自己（2.4.7 / 2.4.8 的教训）。
3. **token 不落盘、不进 UI 正文**：日志与诊断包一律打码；地址里的 ?token= 只在需要时拼、显示时遮。
4. **提权动作必须显式**：动防火墙 / netsh portproxy / 装软件，弹 UAC 前先说清"要改什么、会弹什么"；不静默提权。
5. **删除只碰可再生数据**：磁盘清理只清临时目录；附件与会话只报告不删。
6. **单实例与可复盘**：重复启动只唤起已有窗口；控制台日志必须落盘（1 MB 轮换、脱敏、退出留痕）。
7. **失败要可区分**：超时 / 没权限 / 没装，三种失败不能合并成一句"失败"。
8. **文档事实可校验**：README 里的版本号、用例数、路径必须与仓库一致（scripts/check_docs.py 会拦 CI）。

---

## 6. 构建 / 打包 / 发版 / 部署（2026-12-03 实测走过一遍）

### 6.1 本机构建（PyInstaller onedir）

    unset TCL_LIBRARY TK_LIBRARY
    OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 py -3.11 -m PyInstaller --noconfirm DSHConsole.spec

**为什么必须设这三个线程变量**：本机 16 GB 内存常年 90% 占用，不设会在 discover_hook_directories() 阶段报
OpenBLAS error: Memory allocation still failed after 10 retries，随后 SubprocessDiedError: Child process died。
产物：dist/DSHConsole/DSHConsole.exe（onedir，引导器约 6.4 MB，整个目录才是成品）。

### 6.2 装配便携包

    powershell -NoProfile -ExecutionPolicy Bypass -File scripts/pack.ps1 -Version <x.y.z>

只装配不编译：onedir 拷成 app-<ver>、下便携 node（缓存 .dsh-scratch/node-cache）、构建 launcher、写 current.txt、打 zip。
坑：stage 里的 DSHConsoleLauncher.exe 偶发被杀软占用 → CompressArchiveUnauthorizedAccessError；**原样重跑即可**（2.9.3 实测过一次）。

### 6.3 CI 与发布
.github/workflows/check.yml：依赖安装 → 文档事实检查 → 语法检查 → 单测 → 打包校验 → 上传产物。手动 workflow_dispatch 带 release_tag 时会自动 gh release upload --clobber 把 zip + msi 挂到 Release。
**MSI 只在 CI 打**（便携 WiX 3.14），本机不打。发版顺序：

    gh release create <tag>            # 不要传 target 位置参数，会报 no matches found
    gh workflow run check.yml --ref main -f release_tag=<tag>
    gh api repos/<owner>/<repo>/releases/tags/<tag> \
      --jq '.assets[] | .name + " | " + (.size|tostring) + " | " + (.digest // "none")'

push 触发的 CI 若 README 声明的版本还没有对应 Release，会在 Docs consistency 失败；建好 Release 后 gh run rerun <id> --failed 即转绿。

### 6.4 部署（作者自用机）
%LOCALAPPDATA%\Programs\DSHConsole\ 下：DSHConsoleLauncher.exe + current.txt（内容形如 app-2.9.3）+ 若干 app-<ver>\（旧的改名 .old-<HHMMSS> 保留回滚）。
日志在 **app-<ver>\logs\console.log**（跟版本目录走，不在安装根）。
验收：127.0.0.1:3080 返 401、<tailnet-ip>:3081 返 302（127.0.0.1:3081 返 000 是正常的：中继只绑 tailnet IP）。

### 6.5 签名
v2.2.5 起用自签名证书签 exe（scripts/sign-self-signed.ps1，证书只本机信任）。真实 CA 未接入，换机器首次运行仍会 SmartScreen「未知发布者」。

---

## 7. 测试与验收门

- 单测：python -m pytest -q → **723 passed, 7 subtests**（README 声明的"718 个用例"按 def test_ 计数，check_docs 以它为准，两者都要对）。
- 自检：python dsh_gui.py --selftest / --stop-selftest，冻结态包内同样跑；marker 文件里能读到 env=True control=True batch=True tail=True tail_login=True 这类能力位。
- 文档一致性：python scripts/check_docs.py。
- 视觉回归：布局/样式改动要 Before + After 截图（同场景、同视口、同主题）；纯逻辑或纯文案不需要。
- **测试注入原则**：单测不碰真实 DSH 进程、不要求 3080 空闲、不依赖本机真实路径（tempfile 造假目录树），所以能在 CI 跑。
- **已知偶发**：tests/test_psrun.py::RealExecutionTests::test_command_spawning_long_lived_grandchild_returns_promptly 在整机高负载时偶发超时（单独跑 1.63 秒通过，2026-12-03 实测一次）；重跑该单例即可，不要为它改产品代码。

---

## 8. 已知债务（第①件事的靶子，全部实测）

| 债务 | 事实 |
|---|---|
| 界面与业务混居 | dsh_gui.py 4,148 行、**240 个函数**，状态机、子进程、窗口、托盘、对话框都在一个文件里 |
| 巨型对话框函数 | _control_dialog() **401 行**；selftest() 223 行；_supply_dialog() 116 行；_env_dialog() 97 行 |
| 长参数表 | status.assemble() 93 行 / **16 个参数**，调用侧靠位置传参，加一个探测项要改多处 |
| 长函数 | ≥80 行的函数共 6 个；health.scan() 76 行 |
| 视图常量散落 | 字号/间距/颜色既在 ui_theme.py，也散在 dsh_gui.py 的 inline configure(...) 里 |
| 自检与产品逻辑耦合 | selftest() 直接遍历真实控件树验证能力位，UI 一改就红 |
| 待核查（未证实） | 手机访问候选、地址拼接、会话列表三处可能存在重复的"取 token / 抠端口"逻辑；先 grep + 读证实再动手 |

**简化不是"删功能"**：第 3 节的功能面一条都不许少；可以重排、可以抽模块、可以把隐式耦合改成显式接口。

---

## 9. 任务 A：源码大刀阔斧地简化

**目标形态（建议，不强绑）**

- dsh_gui.py 降到 ≤1,200 行，只做「装配 + 事件转发」；窗口/对话框拆进 ui/ 包，每个对话框一个文件，单函数 ≤120 行。
- 领域层纯化：status.assemble() 改收一个 Snapshot（dataclass）而不是 16 个位置参数；探测结果有明确类型。
- 视觉常量 100% 收敛到 ui_theme.py（含字重、间距、圆角、动效时长）。
- 删除死代码与"以防万一"的兼容分支；保留所有对外行为。

**硬要求**

1. 行为等价：723 用例 + 两条 selftest + check_docs 全绿；**不改变任何安全不变量**（第 5 节）。
2. 不引入新依赖（运行依赖只有 requirements.txt 那几项；标准库优先）。
3. 每拆一步都能跑 --selftest；拆出的模块要有对应单测（测试可迁移，但不许删断言换绿）。
4. 一次提交只做一件事，提交信息写"为什么"。

**建议顺序**：先补"行为快照"（把现在的 selftest marker 与关键状态输出存成基线）→ 拆 dsh_gui.py 的三个对话框（_control_dialog / _supply_dialog / _env_dialog）→ 收 status.assemble → 合并重复的 token/端口解析 → 清死代码。

**风险点**：界面拆分很容易顺手改行为，尤其模态/非模态、after 回调时序、CTk 控件的双层包装（按钮查找必须按 type(child).__name__ == "CTkButton" 过滤，否则同一按钮会被找两遍，invoke() 两次等于没点）。

---

## 10. 任务 B：视觉颠覆性优化

**现状**：2.2.5 定的「大环 + 单主按钮 + 三组网格」骨架，深色（近黑底 + 蓝紫主色 + 青色启动中 + 绿色运行中）；后加的对话框（对话控制、体检、诊断包）与主窗风格不完全统一。用户明确说过要做**颠覆性**优化，不是微调。

**这一阶段的第一份产物不是代码，是设计 brief**，必须回答：

1. 视觉立场（一句比喻 + 参考物，避免"科技感/高级感"这类空词）；
2. 主窗信息层级：状态环是否保留？主按钮是否仍是"一颗"？
3. 动效策略：状态迁移（灰→青→绿）、启动中的连续反馈、失败时的视觉语言；必须尊重 reduced-motion；
4. 对话框统一规格（标题栏、按钮条、间距、圆角、遮罩）；
5. 托盘卡片规格（用户每天真正会看的那一屏）；
6. 与手机端只读控制台的一致性策略（可以刻意不同，但要说明）。

**硬要求**

- 只改视觉与信息结构，**不改状态语义**：五态判定、颜色以外的文字/图标编码（现在不靠颜色单独区分状态）必须保留。
- 无障碍底线：对比度、键盘可达（Esc 关浮层、Tab 顺序）、字号可读性（作者机器 150% 缩放）。
- 每处布局改动留 Before/After 截图（同场景、同视口、同主题）。
- 大改必须能跑通 --selftest，并在低内存机器上冻结态实测一次。

**已知渲染坑（直接影响截图与验收）**

- 150% 缩放下打包版是 DPI-unaware：GetWindowRect 给虚拟化尺寸，PrintWindow 按它只抓左上角；正解 DwmGetWindowAttribute(hwnd, 9) 取物理边界，再 PrintWindow(hwnd, mdc, 2)。
- ImageGrab.grab(bbox=(0,0,0,0), all_screens=True) 会永久阻塞。
- tk 下拉弹层抓不到（未映射或抓屏时已关闭）——模型下拉的验收以「控件 values 列表 + 单测」为准，别把时间烧在弹层截图上。

---

## 11. 环境坑与实测事实

1. **内存**：16 GB 物理、常年 90%+。开并行构建/多子代理前先看可用内存；PyInstaller 必须设 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1。
2. **TCL/TK**：构建前 unset TCL_LIBRARY TK_LIBRARY。
3. **自检的 TEMP**：冻结版直接 export TMP/TEMP 不生效（仍写 %LOCALAPPDATA%\Temp）；必须 env TEMP=… TMP=… app.exe --selftest，否则 PermissionError。
4. **onefile 不可用**（2.4.2 起弃用）：会卡在引导层「Could not create temporary directory!」。
5. **起 GUI**：cmd //c start "" "<exe>" 才稳；bash 里 Start-Process 会把调用拖到超时。
6. **GitHub 会改写非 ASCII 资源名**：发版前把产物 cp 成 ASCII 名。
7. **删目录**：Windows 上递归删除只走 %USERPROFILE%\.agents\safe-delete.ps1 -Path "<绝对路径>" -Recurse。
8. **PowerShell 5.1** 没有 Invoke-WebRequest -SkipHttpErrorCheck，查状态码用 curl -s -o /dev/null -w '%{http_code}'。
9. **日志路径**跟版本目录走：<安装根>\app-<ver>\logs\console.log。

---

## 12. 接手第一天（命令级 checklist）

    git clone https://github.com/berserkross/dsh-little-fat-fish-console
    cd dsh-little-fat-fish-console
    py -3.11 -m pip install -r requirements.txt
    py -3.11 -m pytest -q             # 期望 723 passed, 7 subtests
    py -3.11 scripts/check_docs.py    # 期望：文档一致性检查通过
    py -3.11 dsh_gui.py --selftest    # 期望：SELFTEST OK

然后按这个顺序读（约 1.5 小时能摸到全貌）：

1. README.md（功能 + 界面 + 手机访问策略 + 目录结构 + 版本进度）
2. dsh_gui.py 的类骨架（只看方法名与顺序，别逐行读）
3. dshconsole/status.py、probe.py、phone.py（业务核心三件）
4. tests/test_gui_hooks.py（它编码了"界面必须有哪些能力"的隐性契约）
5. CHANGELOG.md 最近 8 个版本（读"为什么"，不是读"改了什么"）

---

## 13. 留给 Astra 的三个开放问题（请先书面回答再动代码）

1. 简化到什么程度停？（建议：功能面不变、单函数 ≤120 行、dsh_gui.py ≤1,200 行、模块边界清晰即止，不追求"重写"）
2. 视觉颠覆是否允许改变主窗信息架构（例如去掉 120px 状态环、改成横向状态条）？（作者倾向：允许，但要先给 brief 与两版可点原型）
3. 两件事的先后？（建议先 A 再 B：视觉重排会大面积改界面代码，先把结构理顺能省一半返工；若更急视觉，则 B 先做但只动 ui_theme.py + widgets，不碰业务逻辑）

---

## 14. 附录

**版本与产物事实**

- 当前版本 2.9.3（2026-12-03）；Release：https://github.com/berserkross/dsh-little-fat-fish-console/releases/tag/v2.9.3
- 资产：DSHConsole-2.9.3-portable.zip 68,696,640 B / sha256 4af9bdff…dd3c；DSHConsole-2.9.3.msi 56,218,396 B / sha256 498ceb04…97d3
- 许可证 MIT；商标：图标与配色取自 DeepSeek 品牌视觉，仅本机自用，对外分发需自行替换。

**模块清单**：见 README「目录结构」一节（34 个 .py 模块 + data/ 下两份 ps1）。

**本文证据来源**：wc -l 与 AST 统计（677 函数、dsh_gui.py 240、_control_dialog 401 行）、pytest -q、check_docs.py、2.9.3 的构建与部署实测日志、CHANGELOG 与 docs/history。
