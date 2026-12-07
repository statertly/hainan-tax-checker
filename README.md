# 自贸港企业所得税优惠自查 · T003

CodeLand 2026 赛道二（AI 智能体）参赛作品，队伍「咕咕嘎嘎」。面向代账、财税顾问与企业财务的「海南自由贸易港 15% 企业所得税优惠」初审工作台与 MCP 服务：支持一键预设演示、批量 PDF 上传、多主体拆分、原文坐标裁图溯源、证据问答、XLSX 台账与 DOCX 报告导出。

- 演示视频（55.4 秒配音定稿）：[deliverables/T003-DEMO-VOICE-FINAL.mp4](deliverables/T003-DEMO-VOICE-FINAL.mp4)
- 时间轴与实现说明：[deliverables/T003-TIMELINE-FINAL.md](deliverables/T003-TIMELINE-FINAL.md)

## 开箱即用（快速启动）

前置要求：**Python 3.10+**。首次启动会自动创建 `.venv`、安装依赖并打开浏览器。默认以离线演示模式启动（`T003_OFFLINE=1`、`QCC_LIVE=0`），无需任何 API Key 即可完整体验预设样例、PDF 解析、原文裁图与报告导出。

### Windows

双击根目录的 `start.bat`，或在终端执行：

```powershell
./start.ps1
```

### macOS / Linux

```bash
chmod +x start.sh
./start.sh
```

> 默认监听 `http://127.0.0.1:8000/`（若 8000 端口被占用，启动脚本会自动顺延尝试 8001–8020）。可通过环境变量或 `.env` 指定 `PORT`、`HOST`（参考 [`.env.example`](.env.example)）。

### 手动安装与启动

```bash
python -m venv .venv
# Windows:
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
# macOS / Linux:
# .venv/bin/python -m pip install -r requirements.txt
# .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

浏览器打开 `http://127.0.0.1:8000/`，开发健康检查接口为 `/api/health`。

## 核心功能

- **一键预设样例（A / B / C 三态）**：仓内自带 3 份合成企业档案（[samples/t003/archives/](samples/t003/archives/)），覆盖「通过」「不通过」「倾向通过但待补证」三种典型状态。
- **批量 PDF 解析与多主体拆分**：拖入或选择 1–3 份 PDF（单份 ≤ 20 MiB），自动识别企业自查档案、上市公司年报、审计报告、招股说明书等；同一份年报按纳税主体拆成独立卡片，主体级核验不继承集团合并财务数据；纯图片扫描件提示需 OCR 后跳过。
- **原文坐标定位与裁图溯源**：每条判定证据携带 `doc_id`、页码与 PDF 坐标（`bbox`），点击引用即可调用 `/api/source` 按坐标裁剪原文高清片段对照核验。
- **情景税额测算与一键导出**：支持手工输入应纳税所得额对比 15% 与 25% 税额差异，并生成三态明细台账（`.xlsx`）与自查报告（`.docx`）。
- **离线兜底 + 可选 BYOK LLM / 企查查核验**：
  - 离线模式下问答自动使用证据模板生成（不依赖外部 API）；如需启用 LLM 复核、证据问答与公开渠道补证，可复制 `.env.example` 为 `.env` 配置 `T003_LLM_BASE_URL` / `T003_LLM_API_KEY`，或在页面右上角「设置」中填入（保存在本机 `.runtime/llm.json`，已被 Git 忽略）。
  - 企查查当前工商/参保/开户事实默认只读本地缓存（`QCC_LIVE=0`）；历史披露与当前工商事实并列展示（`keep_both`），不以最新事实覆盖历史年度结论。详情见 [docs/QCC-AI-MCP-SYNC.md](docs/QCC-AI-MCP-SYNC.md)。

## Agent / MCP 接入（5 工具）

项目同时提供 stdio（`python -m app.mcp_server`）与 HTTP（`POST /mcp`）两种 MCP JSON-RPC 2.0 传输方式，与 Web 共享同一规则引擎，暴露 5 个工具：

- `check_file(paths, year?)`：核验 1–3 份企业 PDF 并返回 `run_ref`、结论与页码引用
- `verify_company(name, year?)`：按公司名核查企查查事实与规则裁决
- `ask(run_ref, question, company_id?)`：基于核验证据回答问题并附带 `page + bbox` 引用
- `supplement(run_ref, company_id?)`：对待确认项检索公开渠道补证线索
- `export(run_ref, kind)`：导出 `xlsx` 或 `docx` 台账路径

`mcp.json` 配置示例（将 `cwd` 替换为本仓库路径）：

```json
{
  "mcpServers": {
    "t003-verifier": {
      "command": "python",
      "args": ["-m", "app.mcp_server"],
      "cwd": "/path/to/codeland-2026-t003"
    }
  }
}
```

## 运行测试

运行仓内离线单测与规则回归：

```bash
python -m unittest discover -s tests -v
```

可选：如需附带外部真实年报/招股书/公开语料测试，可通过环境变量指定本地文件路径：
- `T003_PROSPECTUS_PDF`：招股说明书 PDF 路径
- `T003_CORPUS_DIR`：公开审计与财报资料目录路径
- `T003_HNA_PDF` / `T003_STRAIT_PDF`：对比年报 PDF 路径

## 适用范围与政策依据

资格自查和税额为场景测算，条件缺证据时标为待补证；展示用合成材料与政策原文均已分别标明。规则核对依据以下公开政策文件：

- 财税〔2020〕31 号：企业所得税优惠及鼓励类主营业务收入占收入总额的门槛。[税务总局转载](https://shanxi.chinatax.gov.cn/web/detail/sx-11400-545-1744930)
- 财税〔2025〕3 号：延续政策执行期限至 2027 年 12 月 31 日。[商务部法规库](https://policy.mofcom.gov.cn/claw/clawContent.shtml?id=103253)
- 海南省税务局、海南省财政厅、海南省市场监督管理局 2025 年第 3 号公告：明确企业类型与实质性运营标准。[三亚市投资促进局转载](https://syipb.sanya.gov.cn/tzcjjsite/gsgg/202508/f420e80f1f4a44ff8832cb646b16eef7.shtml)
- 真实年报回归参考：[海南航空控股 2024 年年报 P.131](https://dataclouds.cninfo.com.cn/shgonggao/2025/2025-04-30/68121bc624f411f08044fa163e957f7a.pdf#page=131) · [海南海峡航运 2025 年年报 P.140](https://static.cninfo.com.cn/finalpage/2026-03-31/1225061853.PDF#page=140)

## 创作记录与联合署名

- **联合署名**：[`statertly`](https://github.com/statertly) & [`statertly2020`](https://github.com/statertly2020)（CodeLand 2026 队伍「咕咕嘎嘎」）
- **工程分工**：参赛者确认选题、产品方向、开工时间与全部对外决策；开发阶段协同使用 Hermes（PDF 解析、规则引擎、导出与产品 MCP 实现）、Antigravity（前端界面、交互接线与实测）、OpenAI Codex（验收口径、独立复跑与集成检查）。AI 只承担实现与核验，不代替参赛者做产品决策。
- **界面基线**：沿用赛前准备的 003 三阶界面样板（SHA-256 `e27b440788ce057de72a2aea033d0849eaff7a71a43f98548a10344297318176`），工程主体于 2026-12-04 12:00 开赛后完成，并纳入终评现场 QCC 跨期事实并行保留修复。

## License

[MIT](LICENSE)
