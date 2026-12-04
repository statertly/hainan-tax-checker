# QCC + LLM + MCP 同步基线（2026-12-04）

## 已确认事实
- 数据源是**企查查 MCP**（不是天眼查），已调通：`get_company_by_query / get_company_registration_info / get_annual_reports / get_tax_invoice_info / get_branches`。
- 润贝航空科技（海口）有限公司当前企查查：
  - 统一社会信用代码 `91460000MA5TPR9773`
  - 存续；2020-10-15 成立；注册/实缴 500 万元
  - 2025 年报社保（养老）4 人
  - 一般纳税人；开户行 中国农业银行海口江东分行
  - 注册地址 海南省海口市江东新区琼山大道61号（二）-869
  - 无分支机构
- 2022 招股书“目前无实际经营”是**历史披露**，不能直接当当前年度结论；必须按 `period + as_of` 使用。
- 税率按年度：2023/2024 披露 15%，2025 披露 20%，2022 招股书口径 25%。不得把 2025 的 20% 写成 25%。

## 产品架构（冻结）
1. **QCC = 当前事实源**：工商、资本、参保、开户、分支、风险。
2. **PDF = 历史/税率源**：报告期税率、历史子公司状态、营收/利润。
3. **规则引擎 = 裁决**：按年度取事实，算 15/20/25；LLM 不写 decision/probability。
4. **LLM = 复核/补证/解释**：冲突必须带 quote+page，QCC 事实带 url+as_of；无依据不输出。
5. **MCP = 同一引擎的第二接口**：Web 主演示，stdio + POST /mcp 共用 dispatcher；5 个工具：
   - `check_file(paths|path, year?) -> run_ref + companies`
   - `verify_company(name, year?) -> facts + decision + citations`
   - `ask(run_ref, question) -> answer + citations`
   - `supplement(run_ref, company_id?) -> items + sources`
   - `export(run_ref, kind) -> path`

## 事实契约（H1 冻结，H2/AG1 按此接）
```json
{
  "entity": {"name": "...", "credit_code": "...", "source": "qcc", "as_of": "2026-07-29"},
  "facts": [
    {"key": "registered_address", "value": "...", "source": "qcc", "as_of": "2026-07-29", "url": "https://www.qcc.com/firm/..."},
    {"key": "insured_employees", "value": "4", "source": "qcc_annual", "period": "2025", "as_of": "2026-06-18", "url": "..."},
    {"key": "disclosed_rate", "value": "20%", "source": "prospectus", "period": "2025", "page": 126, "bbox": [0,0,0,0]}
  ],
  "conflicts": [
    {"key": "actual_operation", "pdf": {"value": "无实际经营", "period": "2022"}, "qcc": {"value": "4 名参保", "as_of": "2025"}, "resolution": "use_latest"}
  ],
  "decision": {"year": "2025", "label": "不能享受 15%", "rate": "20%", "probability": 0}
}
```
- `source` 枚举：`qcc` / `qcc_annual` / `pdf` / `catalog` / `policy` / `ai_fallback`。
- 每条事实必须有 `as_of` 或 `period`；没有就不进事实库。
- 冲突不隐藏；按最新年度重算，旧文只做历史说明。

## 当前代码状态
- `HEAD=1baa455`：LLM ask / supplement / BYOK / review 已提交。
- 未提交：`app/qcc.py` + `app/supplement.py` 的 QCC-first 补证（已实测 6 项事实、参保 4 人、开户行、无分支）。
- QCC token 只在 `entry/.runtime/qcc.json`（gitignore）；不得入仓、不得回显。
- 39 项单测通过；QCC 模块尚未加单测。
- MCP server 尚未落盘；H2 先写骨架，等 `fact schema` 冻结后接。

## 分工
- H1：QCC 客户端 + 事实 schema + 年度/as_of + supplement 回填 + 测试；先冻结 schema 再通知。
- H2：`/api/supplement` 接 QCC；`run_ref`；MCP 5 工具；不复制规则，import 引擎。
- AG1：暂不动 `HEAD=1baa455` 盘面；schema 冻结后加事实卡/来源+as_of 徽章/名称直查/MCP 折叠口。

## 红线
- 不拿 2022 的“无实际经营”判 2025。
- 不把 QCC 商业聚合数据当“税局结论”；它只做事实/补证。
- 不让 LLM 直接改 `decision` / `probability`。
- 不提交 `.runtime`、uploads、artifacts。
