"""T003 导出：XLSX 台账 + DOCX 自查报告。

只做“把规则结果变成可打开的文件”，不做 UI。
"""
from __future__ import annotations

import os
from datetime import datetime

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

STATUS_CN = {"pass": "通过", "fail": "不通过", "missing": "待补证", "reported": "已披露"}
STATUS_FILL = {
    "pass": PatternFill("solid", fgColor="E8F5E9"),
    "fail": PatternFill("solid", fgColor="FDECEA"),
    "missing": PatternFill("solid", fgColor="FFF4E0"),
    "reported": PatternFill("solid", fgColor="E3F2FD"),
}

SUGGEST = {
    "注册在海南自贸港": "补工商登记/营业执照等注册地证明",
    "鼓励类产业目录 + 主营业务收入占比 ≥ 60%": "补鼓励类目录匹配说明与收入总额构成",
    "实质性运营·生产经营在海南": "补场所租赁/设备清单/管理控制与合同材料",
    "实质性运营·人员在海南（183 天阶梯）": "补 183 天居住证明、社保记录与海南银行发薪流水",
    "实质性运营·账务在海南": "补账务档案存放、基本户与结算户开立证明",
    "实质性运营·财产在海南": "补财产权属/使用权与实际使用材料",
    "负面清单（空壳/走票）": "补实际经营职能与业务合同材料",
    "注册地址与实际经营一致": "补实际经营地址与联系方式材料",
}
DEFAULT_SUGGEST = "补充对应证明材料；补齐后重跑 L3"


def _set_text(cell, value):
    """强制按字符串写入，避免以 = + - @ 开头的公司名/文件名被 Excel 当公式。"""
    cell.value = value
    cell.data_type = "s"
    return cell


def _money(v):
    return None if v is None else float(v)


def export_xlsx(results: list[dict], out_path: str) -> str:
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "三态总表"
    headers = ["公司", "政策结论", "证据强度", "可享受可能性", "判定说明", "报告期", "母公司披露税率", "资格核验",
               "主营收入占比", "人员（183 天）", "负面清单", "应纳税所得额", "15%税额",
               "25%税额", "差额/风险", "适用税率"]
    ws.append(headers)
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1F2937")
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for r in results:
        checks = {c["id"]: c for c in r["checks"]}
        ann = r.get("annual") or {}
        ratio = ""
        if ann.get("revenue_ratio") is not None:
            ratio = f"{ann['revenue_ratio']:.1%}"
        elif ann.get("ratio_proxy") is not None:
            ratio = f"{ann['ratio_proxy']:.1%}"
        tax = r.get("tax") or {}
        qualification = "待补" if ann else STATUS_CN.get(r["verdict"], "待补")
        rtype = ann.get("report_type") or "年报"
        ws.append([
            r["name"], r.get("decision_label", ""), r.get("decision_confidence", ""),
            f"{r.get('probability')}%" if r.get("probability") is not None else "",
            r["verdict_label"],
            f"{ann.get('report_year')} {rtype}" if ann.get("report_year") else "",
            f"{ann.get('disclosed_rate')}%" if ann.get("disclosed_rate") else "",
            qualification, ratio,
            next((c["detail"] for c in r["checks"] if c["id"] == "PERSONNEL"), ""),
            next((c["detail"] for c in r["checks"] if c["id"] == "NEGATIVE"), ""),
            _money(tax.get("taxable_income")), _money(tax.get("t15")), _money(tax.get("t25")),
            _money(tax.get("delta")), f"{tax.get('applied_rate', 0):.0%}" if tax else "",
        ])
        _set_text(ws.cell(row=ws.max_row, column=1), r["name"])
        _set_text(ws.cell(row=ws.max_row, column=2), r.get("decision_label", ""))
        ws.cell(row=ws.max_row, column=5).fill = STATUS_FILL.get(r["verdict"], PatternFill())
        if ann.get("disclosed_rate"):
            ws.cell(row=ws.max_row, column=7).fill = STATUS_FILL["reported"]

    # 税项主体全量清单：卡片可能截断到 6 张，但导出不能丢主体
    seen_subjects = set()
    for r in results:
        for s in (r.get("tax_subjects") or []):
            key = (r.get("document_id"), s.get("name"), s.get("rate"), s.get("page"))
            if key in seen_subjects:
                continue
            seen_subjects.add(key)
            rate = s.get("rate")
            ws.append([
                s.get("name", ""), f"税项披露 {rate}%", "", "", "集团合计，不归属单个主体",
                s.get("period") or "", f"{rate}%" if rate is not None else "", "税项披露",
                "", "", "", None, None, None, None, "",
            ])
            _set_text(ws.cell(row=ws.max_row, column=1), s.get("name", ""))
            _set_text(ws.cell(row=ws.max_row, column=2), f"税项披露 {rate}%")
    widths = [28, 30, 8, 8, 24, 14, 14, 20, 14, 34, 40, 14, 14, 14, 14, 10]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)
        for cell in row[11:15]:
            cell.number_format = "#,##0.00"
    ws.row_dimensions[1].height = 30

    ws2 = wb.create_sheet("检查明细")
    ws2.append(["公司", "检查项", "状态", "说明", "PDF 原文页"])
    for cell in ws2[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1F2937")
    for r in results:
        for c in r["checks"]:
            pages = sorted({ref["page"] for ref in c.get("evidence_refs", [])})
            ws2.append([r["name"], c["label"], STATUS_CN.get(c["status"], c["status"]), c["detail"],
                        "、".join(str(page) for page in pages)])
            _set_text(ws2.cell(row=ws2.max_row, column=1), r["name"])
            ws2.cell(row=ws2.max_row, column=3).fill = STATUS_FILL.get(c["status"], PatternFill())
    for i, w in enumerate([28, 40, 10, 80, 16], start=1):
        ws2.column_dimensions[get_column_letter(i)].width = w
    ws2.freeze_panes = "A2"
    for row in ws2.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)

    ws3 = wb.create_sheet("待补证清单")
    ws3.append(["公司", "缺失项", "补证建议"])
    for cell in ws3[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1F2937")
    for r in results:
        for item in r["missing_evidence"]:
            sugg = SUGGEST.get(item, DEFAULT_SUGGEST)
            ws3.append([r["name"], item, sugg])
            _set_text(ws3.cell(row=ws3.max_row, column=1), r["name"])
            _set_text(ws3.cell(row=ws3.max_row, column=3), sugg)
    for i, w in enumerate([28, 40, 60], start=1):
        ws3.column_dimensions[get_column_letter(i)].width = w
    for row in ws3.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)

    wb.save(out_path)
    return out_path


def _docx_set_font(doc):
    style = doc.styles["Normal"]
    style.font.name = "Microsoft YaHei"
    style.font.size = Pt(10.5)
    style.element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")


def export_docx(results: list[dict], out_path: str) -> str:
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    doc = Document()
    _docx_set_font(doc)
    doc.add_heading("海南自贸港 15% 企业所得税自查报告", level=0)
    has_archives = any(not result.get("annual") for result in results)
    has_annual = any(result.get("basis") == "annual_report" for result in results)
    has_audit = any(result.get("basis") == "audit_report" for result in results)
    doc.add_paragraph("本报告根据所选材料自动生成。")
    if has_annual:
        doc.add_paragraph("年报部分记录母公司在所列报告期披露的税率。资格核验按可用证据另列。")
    if has_audit:
        doc.add_paragraph("审计报告部分记录合并报表数据与母公司披露税率；资格核验按可用证据另列。")
    if has_archives:
        doc.add_paragraph("自查档案按海南注册、无岛外分支、实行查账征收的居民企业核验。")
    doc.add_paragraph(f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}")

    for r in results:
        doc.add_heading(f"{r['company_id']} · {r['name']}", level=1)
        annual = r.get("annual")
        if annual:
            year = annual.get("report_year")
            rate = annual.get("disclosed_rate")
            rtype = annual.get("report_type") or "年报"
            doc.add_paragraph(f"{rtype}：报告期为 {year} 年。" if year else f"{rtype}：报告期待核验。")
            if annual.get("group_total_note"):
                doc.add_paragraph(f"主体披露税率为 {rate}%；集团财务数字不归属单个主体。")
            else:
                doc.add_paragraph(f"母公司披露税率为 {rate}%。" if rate is not None else "母公司披露税率待定位。")
            if annual.get("consolidated_revenue") is not None:
                doc.add_paragraph(f"合并营业收入为 {annual['consolidated_revenue']:,.2f} 元。")
        p = doc.add_paragraph()
        run = p.add_run(r["verdict_label"])
        run.bold = True
        run.font.color.rgb = RGBColor(0x1F, 0x29, 0x37)
        dp = doc.add_paragraph()
        prob = f"，可享受可能性 {r.get('probability')}%" if r.get("probability") is not None else ""
        dr = dp.add_run(f"政策结论：{r.get('decision_label', '')}（证据强度 {r.get('decision_confidence', '')}{prob}）")
        dr.bold = True
        if r.get("decision_reason"):
            doc.add_paragraph(r["decision_reason"])
        if r.get("disqualifiers"):
            doc.add_paragraph("不能享受依据：" + "；".join(
                d.get("detail") or d.get("label") for d in r["disqualifiers"] if isinstance(d, dict)))

        table = doc.add_table(rows=1, cols=4)
        table.style = "Table Grid"
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        hdr = table.rows[0].cells
        for i, t in enumerate(["检查项", "状态", "说明", "证据"]):
            hdr[i].text = t
            for pp in hdr[i].paragraphs:
                for rr in pp.runs:
                    rr.bold = True
        for c in r["checks"]:
            row = table.add_row().cells
            row[0].text = c["label"]
            row[1].text = STATUS_CN.get(c["status"], c["status"])
            row[2].text = c["detail"]
            refs = c.get("evidence_refs") or []
            row[3].text = "；".join(f"P{r['page']}" for r in refs[:3]) if refs else "—"

        tax = r.get("tax")
        if tax:
            doc.add_paragraph("")
            t = doc.add_table(rows=2, cols=4)
            t.style = "Light Grid Accent 1"
            t.rows[0].cells[0].text = "应纳税所得额"
            t.rows[0].cells[1].text = "15% 情景"
            t.rows[0].cells[2].text = "25% 情景"
            t.rows[0].cells[3].text = "差额 / 风险敞口"
            t.rows[1].cells[0].text = f"{tax['taxable_income']:,.0f} 元"
            t.rows[1].cells[1].text = f"{tax['t15']:,.0f} 元"
            t.rows[1].cells[2].text = f"{tax['t25']:,.0f} 元"
            t.rows[1].cells[3].text = f"{tax['delta']:,.0f} 元"
            if tax.get("provisional"):
                doc.add_paragraph("注：当前为待补证状态，15%/25% 两组数字仅作风险测算，补齐证据后以重跑结果为准。")

        if r["missing_evidence"]:
            doc.add_paragraph("待补证：" + "；".join(r["missing_evidence"]))
        doc.add_paragraph("")

    doc.add_heading("附：本文件全量纳税主体披露", level=2)
    seen_subjects = set()
    rows = []
    for r in results:
        for s in (r.get("tax_subjects") or []):
            key = (r.get("document_id"), s.get("name"), s.get("rate"), s.get("page"))
            if key in seen_subjects:
                continue
            seen_subjects.add(key)
            rows.append(s)
    if rows:
        t = doc.add_table(rows=1, cols=5)
        t.style = "Table Grid"
        for i, h in enumerate(["纳税主体", "披露税率", "期间", "页码", "归属"]):
            t.rows[0].cells[i].text = h
        for s in rows:
            cells = t.add_row().cells
            cells[0].text = str(s.get("name") or "")
            cells[1].text = f"{s.get('rate')}%"
            cells[2].text = str(s.get("period") or "")
            cells[3].text = f"P{s.get('page')}"
            cells[4].text = "税项披露（集团合计不归属）"
    else:
        doc.add_paragraph("本文件未抽取到纳税主体税率表。")

    doc.add_heading("政策依据", level=2)
    for ref in results[0]["policy_refs"]:
        doc.add_paragraph(ref, style="List Bullet")
    if has_archives:
        doc.add_heading("自查档案口径", level=2)
        doc.add_paragraph("· 15% 与 25% 两组税额只按应纳税所得额直算，未叠小微企业减免等特殊优惠。")
        doc.add_paragraph("· 主营业务收入占收入总额 ≥60%（含 60%）才满足目录与收入占比门槛；分母用“收入总额”，不是营业收入。")
        doc.add_paragraph("· 人员 183 天门槛：从业 <10 人至少 3 人；10–99 人至少 30%；≥100 人至少 30 人。")

    doc.save(out_path)
    return out_path
