# 双人 EEG 行为采集：运行说明

贡献者：Yuhao Fang、Grok。

分支 `eeg-dyad-behavior`。指导者 A 用原来的 Helper 链接，执行者 B 用原来的 Worker 链接，两人用同一个 `session` 房间号。只有 `python run.py eeg` 会进入这套规则。原来的人–人、人–AI、AI–AI 模式仍走各自的落子和等待聊天规则。

程序记录的是系统指定的目标，以及 B 点了什么。它不知道 A 实际说了什么，也不给两边打分。聊天框只是可选备注。

## 安装

在仓库根目录、Windows PowerShell 中：

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

本机若已经有 `.venv`，跳过这两行。测试过的解释器是 Python 3.12。

## 电脑 A 启动

```powershell
cd <仓库根目录>
.\.venv\Scripts\python.exe run.py eeg --pair P001 --port 8080 --lsl auto
```

- `--pair` 是这一对参与者的配对编号，同一次配对以后可以沿用。
- 每一次启动都会新生成一个 `run_id`，并打印在控制台。
- 默认监听 `0.0.0.0`。控制台会打印本机链接和局域网链接。
- 端口默认是 5000。这台机器上 5000 曾被本地代理占用，所以示例用 8080。若 8080 也被占用，换成别的端口。
- 条件顺序默认读 `eeg/schedule.json`：共享低混淆、共享高混淆、非共享低混淆、非共享高混淆。要换顺序，复制该文件后修改 `order`，再用 `--schedule 你的文件.json`。
- 按 Ctrl+C 停止。停止后这一次运行的目录不再继续写入。

题目版本是 `eeg-demo-1`，定义在 `eeg/puzzles.json`。四题都是 24 块候选、4 个目标、同一组格子。高混淆目标的同屏近邻（近邻不是目标）是：

- 顺时针螺旋 `spiral_lines`（6）对逆时针 `spiral_lines_ccw`（7）
- `diagonal_lines_1`（2）对 `diagonal_lines_2`（19）
- `crosshatch_loose`（10）对 `crosshatch_tight`（21）
- `concentric_arcs`（4）对 `concentric_arcs_left`（22）

低混淆目标是辐射线 15、波浪 12、平行错位 23、嵌套曲线 13。这四块在现有 24 块里没有旋转或镜像成对的另一块。这里的混淆度不是原来 AI 题目里的 `uncertainty` 字段。

## 电脑 B 加入

用控制台打印的局域网地址，不要改房间号。例如 A 的地址是 `192.168.1.20`、房间号是 `a1b2c3d4`：

- 指导者 A：`http://192.168.1.20:8080/helper?session=a1b2c3d4&auto_worker=human&auto_helper=human`
- 执行者 B：`http://192.168.1.20:8080/worker?session=a1b2c3d4&auto_worker=human&auto_helper=human`

建房的人可以自己打开 A 或 B 的链接。角色由打开的页面决定，后端拒绝同一种角色的第二个在线连接。刷新后可以回到当前题和当前步。

两台电脑都需要能访问电脑 A 的这个端口。若打不开，先在电脑 A 上用浏览器打开 `127.0.0.1` 的链接，确认服务已经起来，再检查防火墙是否放行该端口。

## 只在一台电脑上演示

开两个独立浏览器会话，分别粘贴 A 和 B 的 `127.0.0.1` 链接。可以用一个普通窗口加一个 InPrivate/无痕窗口，或 Chrome 与 Edge 各开一个。不要在同一个浏览器会话里先后打开两个角色：后打开的页面会改写这台浏览器里保存的房间 cookie。

A 点「开始本题」。金色框是这一步要口头描述的图块和位置。共享视野时，A 只能看到 B 已经放下的棋盘，看不到预选。非共享视野时，A 的进度区会藏起来，消息里也不带棋盘。B 的页面只有候选、自己的棋盘和第几步，没有目标布局。

B 先点候选，再点格子，才算提交。再点同一块候选不会记成改选。选错图块或放错格子都可以提交，页面不会提示对错。A 在口头确认后点「下一块」；最后一步的按钮是「结束本题」。这个按钮不因 B 预选、选对或选错而变化。漏做一步也可以推进，导出里会把这一步标成未作答。

## 导出的表

每次运行写到 `logs/eeg/<run_id>/`：

- `events.csv`：一行一个事件
- `steps.csv`：一行一个目标
- `manifest.json`：题目版本、实际顺序、坐标约定、混淆说明、时钟含义、是否发出 LSL
- `markers.jsonl`：只在 `--lsl simulate` 或成功连接 LSL 时出现；模拟模式一定会写这个文件

坐标：原点在左上角，`col`/`row` 从 0 起，向右、向下增加。`第2行第4列` 等于 `row=1, col=3`，表里的 `row_1based=2`、`col_1based=4`。

三套时间并列保存，程序不会把它们相减：

- `client_time_ms`：该台浏览器的 `Date.now`
- `client_perf_ms`：该页面自己的 `performance.now`，起点是这次打开页面
- `server_time_*`：服务器接到并接受该事件时的本地时间
- LSL 的 `time_meaning=server_emit`：服务器发出 marker 时的本地时间，不是浏览器时间

空单元格表示这件事没有发生。`false` 表示发生了并且和目标不一致。未作答因此不会被写成答错。跨步骤的移动只改 `final_*`，不改该步的首次预选和首次提交。

## 示例：先错后对

文件在 `examples/eeg_sample/`。这是测试客户端实际跑出来的一次运行，不是手写的表。

运行号 `sample-wrong-then-right`，配对 `sample-pair`，房间 `eeg-room`，第 1 题第 1 步。目标是图块 6（顺时针螺旋），位置为第 2 行第 4 列。B 先点了图块 7（逆时针螺旋），又点了一次 7（这一下没有新事件），再改点图块 6，然后放到正确格子。

事件表里对应的三行是：

- `e000004` `first_preselect`，图块 7
- `e000005` `reselect`，图块 6
- `e000006` `submit`，图块 6，`col=3`，`row=1`

同一运行、同一步的步骤表第一行是：`first_preselect_matches_target=false`，`submit_piece_correct=true`，`submit_position_correct=true`。`e000002` 是服务器发出目标提示，`e000003` 是 A 端绘制回报，两者的客户端时间栏不一样。`markers.jsonl` 里用同一个 `event_id` 对上这几行，marker 时间的含义是 `server_emit`。

第 2 到第 4 步在这份示例里还没有做完，所以匹配标签是空的，不是答错。

## 已运行的测试

在仓库根目录执行：

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_eeg_protocol -v
```

2026-12-10 本机结果：11 项全部通过。覆盖先错后对、图块与位置分开、共享/非共享和刷新、跨步移动与漏步、重复提交与重连、四种条件走完并核对模拟 marker、错误角色和越界不会多写事件，以及原来的真人模式仍会在落子后等待 Helper。

这些断言来自两个独立的 Flask-SocketIO 测试客户端，不是真实浏览器，也不是放大器。

## 还要在实验室核对的事

开发时用 Cursor 自带浏览器打开了两个标签，访问同一房间。指导者页面画出了四个目标，并且只给当前这一步加了金色框。执行者页面画出了 24 个候选；点候选之后指导者的棋盘仍是空的，点格子提交之后这块才出现在共享棋盘上。这两个标签在同一个浏览器里，不能代替实验室的两个独立会话，也没有测非共享视野的画面。

- 两台电脑、两个独立浏览器会话：再看一次共享与非共享，并确认刷新后回到当前步。
- 两台放大器：软件回环只说明行为事件和 marker 用的是同一个编号。屏幕亮起和放大器采样之间的时差要实机测量。
- `--lsl auto` 在装了 `pylsl` 并且本机有 LSL 库时才会真正发标。没装时行为采集照常完成，`manifest.json` 的 `lsl.status` 会写成 `unavailable`。不需要发标时用 `--lsl off`。只想检查事件编号是否对齐时用 `--lsl simulate`。
