# 自贸港企业所得税优惠自查 · T003

CodeLand 参赛作品，队伍「咕咕嘎嘎」。沿用赛前准备的 003 三阶界面，展示材料证据、资格判断、税额情景和可出示的结果。工程从 2026 年 12 月 4 日 12:00 后启动。开赛基线记录了 003 的原始界面。

## 本地开发

在仓库根目录使用 Windows Python 3.11 启动。共享工作区已有预检环境时可直接使用（默认端口 8000）：

```bash
../prep/venv-check/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

新环境可先运行：

```bash
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements.txt
.venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

本机演示用 8010 并默认离线（本机 8000 已被记忆库进程占用；端口只由启动参数决定，不改应用配置）：

```bash
T003_OFFLINE=1 QCC_LIVE=0 ../prep/venv-check/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8010
```

浏览器打开 `http://127.0.0.1:8010/`。开发时用 `/api/health` 查看当前管道。

拖入 1–3 个 PDF，或点击拖放区选文件。每个文件最多 20 MiB。点「用这些文件分析」，可核对通过、不通过和待补证结果，打开档案裁图，并下载 XLSX 台账和 DOCX 报告。「整批重跑」使用当前上传批次。「一键开始（预设样例）」运行仓内三家合成企业档案，方便演示。

分析使用 PDF 文本层及可识别的自查字段。纯图片扫描件显示需 OCR，并从本批分析中跳过。缺字段的可读档案显示待补证。上传保存在本机 `uploads/`，运行导出写到 `artifacts/`，两个目录都由 Git 忽略。

可以分次拖入或选择文件，列表会累加到三份，可逐项移除。年报会显示报告期、母公司披露税率和该条披露的原文页。自贸港优惠资格按证据单独列为核验结果。应纳税所得额可在页面手工输入进行情景试算，年报利润总额仅作财报信息展示。

真实年报回归使用海南航空控股 2024 年年报第 131 页和海南海峡航运 2025 年年报第 140 页。这两份报告分别披露母公司报告期企业所得税税率为 15% 和 25%。[海南航空控股 2024 年年报](https://dataclouds.cninfo.com.cn/shgonggao/2025/2025-04-30/68121bc624f411f08044fa163e957f7a.pdf#page=131) · [海南海峡航运 2025 年年报](https://static.cninfo.com.cn/finalpage/2026-03-31/1225061853.PDF#page=140)

运行规则回归：

```bash
../prep/venv-check/Scripts/python.exe -m unittest discover -s tests
```

## 创作记录

参赛者确认选题、产品方向、开工时间与全部对外决策。开发阶段分工：Hermes 负责 PDF 解析、规则引擎、导出与产品 MCP 的实现和回归；Antigravity 负责前端界面、交互接线与 Edge 实测；OpenAI Codex 负责验收口径、独立复跑与集成检查。AI 只承担实现与核验，不代替参赛者做产品决策；复用的赛前 003 界面与政策原文均在下方注明来源。[官方选手手册](https://gocodeland.cn/handbook/#submit)

## 适用范围与来源

资格自查和税额为场景测算。条件缺证据时标为待补证。展示用合成材料与政策原文应分别标明来源。当前项目使用以下政策文件核对规则：

- 财税〔2020〕31 号，企业所得税优惠及鼓励类主营业务收入占收入总额的门槛。[税务总局转载](https://shanxi.chinatax.gov.cn/web/detail/sx-11400-545-1744930)
- 财税〔2025〕3 号，延续政策执行期限至 2027 年 12 月 31 日。[商务部法规库](https://policy.mofcom.gov.cn/claw/clawContent.shtml?id=103253)
- 海南省税务局、海南省财政厅、海南省市场监督管理局 2025 年第 3 号公告，明确企业类型与实质性运营标准。[三亚市投资促进局转载](https://syipb.sanya.gov.cn/tzcjjsite/gsgg/202508/f420e80f1f4a44ff8832cb646b16eef7.shtml)

通用 003 界面来自同一工作区的赛前样板 `../sketches/003-staged-progression/index.html`，基线 SHA-256 为 `e27b440788ce057de72a2aea033d0849eaff7a71a43f98548a10344297318176`。依赖与样本许可见赛前 `../ASSET-TABLE.md` 和随资产提供的许可文件。
