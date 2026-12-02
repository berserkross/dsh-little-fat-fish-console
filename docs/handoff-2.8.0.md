# 2.8.0 交接：包形态 + 对话控制 + 体检/环境

写于 2026-12-01。这一版把「交付形态」和「网页卡死时还能不能干活」两件事一起改了。

## 一、包里长什么样

```
DSHConsole/                  ← 解压出来的根（或 MSI 装到 %LOCALAPPDATA%\Programs\DSHConsole）
  current.txt                ← 一行：app-2.8.0
  DSHConsoleLauncher.exe     ← 启动器（onefile，读指针，拉起目标版本的 DSHConsole.exe 后自己退出）
  app-2.8.0/
    DSHConsole.exe           ← 真正的界面（onedir，_internal 在这里）
    _internal/
    tools/node/              ← 便携 node + npm（只有便携包带）
```

- 升级：解一份 `app-<新版本>` 进来，把 `current.txt` 改成它。回滚：把指针改回去。
- 指针坏了（空 / 指向不存在的目录 / 目录里没有 exe）：`dshconsole/packaging.py:resolve()` 退回按版本号最大的目录；都没有才报错。
- 指针写入是「先写 current.txt.tmp 再 replace」，不会留下半个文件。
- 启动器只做三件事：解析指针、`Popen` 目标 exe（cwd = 目标目录）、失败弹一个说明框。

## 二、对话控制（补一句话）

网页只有「发送」卡死时（其他 JS 正常），控制台顶上来补一句话：

- 入口在**运行日志的抬头**：「补一句话…」按钮（不是功能网格 —— `tests/test_layout.py`
  断言网格 18 颗、每组不超过 3 行，第 19 颗会顶破版式）。
- 只往**正在跑的会话**里投：`session/list` 取 running，选中一个，`session/prompt`
  带 `mode=queue`；不新建会话、不代答审批。
- 回执四态在 `dshconsole/inbox.py`：`SENDING → QUEUED → LANDED / MISSING / FAILED`。
  `LANDED` 不是「网关收下了」，而是 `session/page` 里真出现了我们那次请求的 `rpcId`
  （`agent/inbox/spliced` 事件的 `data.inserted[].source.rpcId`）。盯 30 秒，超时收成 `MISSING`。
- 之所以要验历史而不是信返回值：`session/prompt` 返回 `accepted` 只代表排队成功。

**已知边界（2026-12-02 排查后补）**：DSH-IM 机器人那种「网页卡死时照样能干活」的体验，并不是「往卡住的那个会话里注入成功」，而是它写进的是**另外两个专门的会话**（`C:\Users\Ibash\Documents\Codex\.dsh\im` 下的私聊与群聊，与浏览器里卡住的那个并行）。所以本功能只保证「话进历史」，不保证那个页面会把它渲染出来 —— 网页正卡着时多半要刷新。要判断冻结时服务端是否还活着，看的是 `session/list` 与 `session/prompt` 的往返时延，不是看页面转不转圈。

## 三、体检与环境

- 「体检…」：只清可再生产物（超过 24 小时的 `dsh-*` / `_MEI*`）。附件、会话、缓存、
  依赖目录**只报体积**，界面上没有删除入口 —— 那几样删了真找不回来。
- 「环境…」：问 node / npm / python / git 的版本与路径；「一键装 DSH」`npm install -g
  --prefix <程序目录>\dsh-prefix @deepseek-ai/dsh`，卸载＝删目录；不写全局 PATH，不动系统 node。

## 四、打包链路（这次踩的坑都在这里）

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\pack.ps1 -Version 2.8.0
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\build-msi.ps1 -Version 2.8.0 -StageDir dist\DSHConsole
```

1. **node 用 curl 下**：PS 5.1 的 `Invoke-WebRequest` 拉 34 MB 会超时（`操作已超时`）；
   `curl.exe -sSL --retry 3` 没问题，下到 `.dsh-scratch/node-cache` 复用。
2. **启动器验证别抢跑**：`DSHConsoleLauncher.exe` 起完子进程立刻 exit 0，marker 是子进程写的；
   要轮询 `%TMP%\dsh-gui-selftest.txt`，本机约 12 秒出现。
3. **MSI 中文**：`light` 按数据库代码页校验字符串。做法是中文全放 `installer\strings.wxl`
   （`WixLocalization Culture="en-us" Codepage="936"`），`product.wxs` 只用 `!(loc.X)` 且保持 ASCII。
   - `<Package>` **没有** `Codepage` 属性（candle 报 CNDL0004），只有 `SummaryCodepage`。
   - `-loc` 只给 `light`：给 `candle` 会把 wxl 当源文件，报 CNDL0048。
4. **重复符号**：`WixUI_InstallDir` 自带 `ARPNOMODIFY`，再写一次是 LGHT0091。
5. **按用户安装的 ICE**：heat 生成的组件会撞 ICE38/43/59/64/91，perUser 场景是假警报，
   `build-msi.ps1` 里逐条 `-sice` 关掉。
6. **`.ps1` 必须有 UTF-8 BOM**：脚本里有中文就会被 PS 5.1 按 ANSI 读，报
   `Unexpected token`；重写脚本时记得补 BOM。
7. **本机跑不了 light**：`LGHT0001 客户端没有所需的特权`（它要建带 ACL 的临时目录），
   换 TMP、换令牌、直接 `[IO.Directory]::CreateDirectory(path, acl)` 都试过 —— 后者能过，
   说明是 `System.CodeDom` 那条路被卡。MSI 交给 CI。

## 五、本机部署（2026-12-01）

- 旧版（2.5.0，onedir）原地改名：`%LOCALAPPDATA%\Programs\DSHConsole.previous-live-2.5.0-20261201`。
- 解压 `DSHConsole-2.8.0-portable.zip` 到 `%LOCALAPPDATA%\Programs`，得到新的 `DSHConsole\`。
- 桌面快捷方式 `小肥鱼控制台.lnk` 目标改成 `...\DSHConsole\DSHConsoleLauncher.exe`。
- 拉起后：PID 9400，日志 09:51:02「托盘已就绪」，09:51:05「免 token 直连已自动开启」；
  `3080=401`（DSH 34976 没动）、`3081=302`、`/console.json` phase=running / relay=true。

## 六、证据

- `artifacts/20261201-m1/`：补一句话窗（含回执看板四态）与主窗口 Before/After 截图。
- `artifacts/20261201-m4/`：环境窗、打包版 selftest marker。
- `artifacts/20261201-m8/`：部署后的 2.8.0 主窗口截图（1444x1097，log 抬头三个新按钮）。
- `.dsh-scratch/ci-artifacts/`（临时）：CI 打出来的 zip/msi，发版后删。
