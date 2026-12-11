# CommonGround EEG

双人脑电实验的行为采集程序。指导者 A 口头描述当前图块，执行者 B 从 24 块候选里选择并放到 6×6 棋盘上。程序记录指定目标和 B 的点击，不记录 A 实际说了什么，也不在页面上打分。

这个仓库基于 [microsoft/CommonGround](https://github.com/microsoft/CommonGround)。原有的人–人、人–AI、AI–AI 模式仍可使用。双人 EEG 规则只在 `python run.py eeg` 下生效。

## 启动

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe run.py eeg --pair P001 --port 8080 --lsl auto
```

已经有 `.venv` 时，跳过前两行。控制台会打印这一次的 `run_id`、房间号，以及指导者、执行者的本机和局域网链接。用两个独立浏览器分别打开这两条链接。端口 5000 被占用时换成 `--port 8080`。

## 怎么协作

指导者页面右上角选择视野和混淆，然后点「开始本题」。金色框是当前要口头描述的图块和格子。执行者先点候选，再点空格。

- 图块或格子和金色框不一致时，这一步停住。执行者点右上角「撤销」把这块拿回来，再放一次。
- 图块和格子都一致后，自动进入下一块。指导者不用点「下一块」。
- 已经进入下一步的图块不能再撤销。
- 刷新后，如果当前步还有一块放错的图块，撤销仍然可用。

每次开始一题都会重新打乱目标位置、步骤顺序和执行者看到的候选排列。高混淆还会随机决定成对相似图块里哪一块是目标。

共享视野时，指导者只能看到已经放下的棋盘，看不到预选。非共享视野时，指导者看不到棋盘。

## 条件

| 视野 | 混淆 | 含义 |
| --- | --- | --- |
| 共享 | 低 | 指导者看得到已提交棋盘；目标没有同屏近邻 |
| 共享 | 高 | 指导者看得到已提交棋盘；每个目标有一块相似但不是目标的图块 |
| 非共享 | 低 | 指导者看不到棋盘；目标没有同屏近邻 |
| 非共享 | 高 | 指导者看不到棋盘；每个目标有一块相似干扰图块 |

低混淆目标是辐射线、波浪、平行错位、嵌套曲线。高混淆的近邻对是顺时针/逆时针螺旋、两组斜线、两组交叉影线、两组同心弧。混淆度不是原来 AI 题目里的 `uncertainty` 字段。

## 记录

每次运行写到 `logs/eeg/<run_id>/`：

- `events.csv`：每个点击、落子、撤销和换步一行
- `steps.csv`：每个目标一行，含首次预选、首次落子和是否与目标一致
- `manifest.json`：题目版本、坐标约定、是否发出 LSL
- `markers.jsonl`：`--lsl simulate` 或成功连接 LSL 时写入

坐标原点在左上角。`第2行第4列` 等于 `row=1, col=3`。浏览器时间和服务器时间并列保存，程序不做相减。

`--lsl auto` 在安装了 `pylsl` 时发标，否则行为采集照常完成。`--lsl off` 不发标。`--lsl simulate` 只把 marker 写进文件。

更细的双机步骤、示例表和仍需实验室核对的事项见 [docs/eeg_双机运行说明.md](docs/eeg_双机运行说明.md)。

## 原来的 CommonGround 模式

```powershell
.\.venv\Scripts\python.exe run.py human-human --port 8080
.\.venv\Scripts\python.exe run.py human-ai --role worker --port 8080
.\.venv\Scripts\python.exe run.py ai-ai --limit 1
```

这些模式仍使用原来的聊天和回合规则。论文与引用见 [microsoft/CommonGround](https://github.com/microsoft/CommonGround)。
