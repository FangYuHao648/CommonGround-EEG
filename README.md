[English](README_EN.md) | **简体中文**

# CommonGround EEG

这个仓库在微软 [CommonGround](https://github.com/microsoft/CommonGround) 上增加了双人脑电行为采集。棋盘、24 块图案和原来的人–人、人–AI、AI–AI 模式都来自该项目；`python run.py eeg` 是在此基础上新加的实验流程。AI、研究和原来的页面收在 [upstream](upstream/) 里，EEG 启动时不加载它们。

本页只有中文。英文说明和未改写的微软原文在 [English](README_EN.md)。

## 双人 EEG 采集

指导者 A 口头描述当前图块，执行者 B 从 24 块候选里选择并放到 6×6 棋盘上。程序记录指定目标和 B 的点击，不记录 A 实际说了什么，也不在页面上打分。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe run.py eeg --pair P001 --port 8080 --lsl auto
```

已经有 `.venv` 时，跳过前两行。控制台会打印 `run_id`、房间号，以及指导者和执行者的链接。用两个独立浏览器打开。端口 5000 被占用时换成 `--port 8080`。

指导者在页面右上角选择视野和混淆，然后点「开始本题」。金色框是当前要口头描述的图块和格子。执行者先点候选，再点空格。

- 图块或格子和金色框不一致时，这一步停住。执行者点「撤销」把这块拿回来再放。
- 图块和格子都一致后，自动进入下一块。指导者不用点「下一块」。
- 已经进入下一步的图块不能再撤销。刷新后，当前步放错的图块仍然可以撤销。
- 每次开题都会重新打乱目标位置、步骤顺序和候选排列。高混淆还会随机决定成对相似图块里哪一块是目标。
- 共享视野时，指导者只能看到已经放下的棋盘。非共享视野时，指导者看不到棋盘。

低混淆目标是辐射线、波浪、平行错位、嵌套曲线。高混淆的近邻对是顺时针/逆时针螺旋、两组斜线、两组交叉影线、两组同心弧。这里的混淆度不是原文 AI 题目里的 `uncertainty`。

每次运行写到 `logs/eeg/<run_id>/`，包含 `events.csv`、`steps.csv`、`manifest.json`。`--lsl simulate` 或成功连接 LSL 时还有 `markers.jsonl`。坐标原点在左上角，`第2行第4列` 等于 `row=1, col=3`。细节见 [docs/eeg_双机运行说明.md](docs/eeg_双机运行说明.md)。

原来的模式仍然可用：

```powershell
.\.venv\Scripts\python.exe run.py human-human --port 8080
.\.venv\Scripts\python.exe run.py human-ai --role worker --port 8080
.\.venv\Scripts\python.exe run.py ai-ai --limit 1
```
