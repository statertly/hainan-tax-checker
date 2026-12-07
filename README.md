# 海南自贸港 15% 企业所得税自查工作台 (`hainan-tax-checker`)

一个面向**代账机构、财税顾问与企业财务**的开源本地工作台与 MCP 服务，用于辅助核查企业是否符合「海南自由贸易港 15% 企业所得税优惠政策」。

它把原本需要人工翻年报、核对纳税主体、对照政策口径、整理底稿的繁琐初审工作整合在一起：**传几份 PDF 即可按主体拆分核查，每条结论都能点开原文坐标裁图核对，并支持一键导出 Excel 台账与 Word 自查报告。**

- 🎬 **55 秒功能演示视频**：[deliverables/T003-DEMO-VOICE-FINAL.mp4](deliverables/T003-DEMO-VOICE-FINAL.mp4)
- 📝 **视频分镜与实现说明**：[deliverables/T003-TIMELINE-FINAL.md](deliverables/T003-TIMELINE-FINAL.md)

---

## 快速开始（开箱即用）

无需任何 API Key 或外部数据库，只需本机装有 **Python 3.10+** 即可直接运行。  
首次启动会自动创建独立虚拟环境 `.venv`、安装依赖、以本地离线模式启动服务，并自动打开浏览器页面。

### Windows 用户

直接下载仓库或 [Release 压缩包](https://github.com/statertly/hainan-tax-checker/releases/latest) 解压后，**双击根目录的 `start.bat`** 即可；也可以在终端中运行：

```powershell
./start.ps1
```

### macOS / Linux 用户

```bash
git clone https://github.com/statertly/hainan-tax-checker.git
cd hainan-tax-checker
chmod +x start.sh
./start.sh
```

> 服务默认打开 `http://127.0.0.1:8000/`（如果 8000 端口已被占用，启动脚本会自动顺延尝试 `8001–8020`）。如需固定端口或绑定地址，可复制 [`.env.example`](.env.example) 为 `.env` 后修改 `HOST` / `PORT`。

### 手动安装与启动（可选）

```bash
python -m venv .venv
# Windows:
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
# macOS / Linux:
# .venv/bin/python -m pip install -r requirements.txt
# .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

---

## 核心特性

1. **零门槛预设体验（通过 / 不通过 / 待补证三态示例）**  
   内置 3 份合成企业示例档案（[samples/t003/archives/](samples/t003/archives/)），打开页面即可一键运行，直观了解政策核查的「通过」「不通过」「倾向通过但待补证」三种典型结果。
2. **批量 PDF 上传与纳税主体智能拆分**  
   支持同时上传 1–3 份 PDF（单份 ≤ 20 MiB），自动识别企业自查档案、上市公司年报、审计报告与招股说明书：
   - **主体隔离**：同一份年报/招股书会按税项附注里的纳税主体拆成多张独立核验卡，绝不把集团合并财务数据直接套用到子公司；
   - **扫描件识别**：遇到纯图片扫描件会明确提示「需 OCR」并跳过，不产生误判。
3. **原文坐标裁图溯源，告别从头翻页**  
   规则抽取出的每一条证据都记录了文档 ID、页码与 PDF 坐标（`bbox`）。在界面点击任意引用标签，右侧立即弹出对应页的高清局部裁图，方便人工复核。
4. **情景税额对比与一键导出底稿**  
   支持手工输入应纳税所得额，实时测算 15% 与 25% 两档税额及风险敞口，并一键导出：
   - 三态明细与待补证清单（`.xlsx`）
   - 结构化企业所得税优惠自查报告（`.docx`）
5. **离线稳态运行 + 可选接入大模型与企查查**
   - **本地优先**：默认 `T003_OFFLINE=1`，问答模块会自动依据已核验证据组织答案，不依赖外部网络；
   - **BYOK 大模型扩展**：如需开启自然语言深度追问、模糊字段兜底抽取或公开渠道补证建议，只需在页面右上角「⚙️ 设置」中填入任意 OpenAI 兼容接口（配置保存在本机 `.runtime/llm.json`，已加入 `.gitignore`，不会上传），或在 `.env` 中配置 `T003_LLM_BASE_URL` 与 `T003_LLM_API_KEY`；
   - **跨期工商事实对照**：支持接入企查查 MCP 核验当前工商注册、参保与开户行信息（默认 `QCC_LIVE=0` 仅读本地缓存），历史报告披露与当前工商状态并列展示，互不覆盖。详见 [docs/QCC-AI-MCP-SYNC.md](docs/QCC-AI-MCP-SYNC.md)。

---

## 作为 MCP Server 接入 AI 客户端

除了 Web 工作台，本项目还内置了 **Model Context Protocol (MCP)** 服务，支持 `stdio`（`python -m app.mcp_server`）和 HTTP（`POST /mcp`）两种传输方式，与 Web 端共用同一套确定性规则引擎，提供 5 个工具：

| 工具名 | 作用说明 |
|---|---|
| `check_file(paths, year?)` | 解析并核验 1–3 份企业 PDF，返回结论、概率与页码引用 |
| `verify_company(name, year?)` | 按企业名称结合工商事实与规则引擎进行核查 |
| `ask(run_ref, question, company_id?)` | 基于已核验证据回答提问，并附带 `page + bbox` 引用 |
| `supplement(run_ref, company_id?)` | 针对待补证条目检索公开渠道线索（不下结论） |
| `export(run_ref, kind)` | 导出 `xlsx` 台账或 `docx` 自查报告 |

在支持 MCP 的客户端（如 Claude Desktop / Codex / Antigravity / Cursor 等）中可参考如下配置（将 `cwd` 替换为你的本地仓库路径）：

```json
{
  "mcpServers": {
    "hainan-tax-checker": {
      "command": "python",
      "args": ["-m", "app.mcp_server"],
      "cwd": "/path/to/hainan-tax-checker"
    }
  }
}
```

---

## 运行测试

运行仓库自带的单元测试与规则回归：

```bash
python -m unittest discover -s tests -v
```

如需运行涉及本地外部真实年报/招股书/公开语料的扩展测试，可通过环境变量指定对应本地路径（未设置时自动跳过）：
- `T003_PROSPECTUS_PDF`：招股说明书 PDF 路径
- `T003_CORPUS_DIR`：审计与财报 PDF 目录路径
- `T003_HNA_PDF` / `T003_STRAIT_PDF`：对比年报 PDF 路径

---

## 适用边界与政策参考

> **声明**：本工具输出的自查结论、可享受概率与税额测算仅作财税初审与底稿整理参考，不构成正式税务行政认定；条件证据缺失时将统一标为「待补证」。

规则逻辑核对参考以下公开政策文件：

- **财税〔2020〕31 号**：海南自由贸易港企业所得税优惠政策及鼓励类主营业务收入占比（≥ 60%）要求。[税务总局转载](https://shanxi.chinatax.gov.cn/web/detail/sx-11400-545-1744930)
- **财税〔2025〕3 号**：延续海南自由贸易港企业所得税优惠政策执行期限至 2027 年 12 月 31 日。[商务部法规库](https://policy.mofcom.gov.cn/claw/clawContent.shtml?id=103253)
- **海南省税务局等三部门 2025 年第 3 号公告**：明确企业类型与实质性运营认定标准（生产经营、人员 183 天阶梯、账务、资产四要素及负面清单）。[三亚市投资促进局转载](https://syipb.sanya.gov.cn/tzcjjsite/gsgg/202508/f420e80f1f4a44ff8832cb646b16eef7.shtml)
- **公开年报回归样例**：[海南航空控股 2024 年年报 P.131](https://dataclouds.cninfo.com.cn/shgonggao/2025/2025-04-30/68121bc624f411f08044fa163e957f7a.pdf#page=131) · [海南海峡航运 2025 年年报 P.140](https://static.cninfo.com.cn/finalpage/2026-03-31/1225061853.PDF#page=140)

---

## 维护者与署名

- **联合署名**：[`statertly`](https://github.com/statertly) & [`statertly2020`](https://github.com/statertly2020)
- **开源协议**：[MIT License](LICENSE)
