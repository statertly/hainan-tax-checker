"""从年报/审计/法律意见书的税项附注里抽“纳税主体 -> 税率”。

只做 P0：把税表行抽出来，不在这里判资格。每个主体带页码/bbox/原文。
"""
from __future__ import annotations

import re

import pymupdf

ENTITY_RE = re.compile(
    r"([\u4e00-\u9fa5A-Za-z（）()·]{2,40}?(?:股份有限公司|有限责任公司|有限公司|公司|企业|中心|合伙))"
)
RATE_RE = re.compile(r"(?<![\d.])(15|20|25|7\.5)\s*%")
TAX_HINT = ("企业所得税", "所得税税率", "税收优惠", "减按", "税率")
GENERIC = {"公司", "企业", "企业名称", "纳税主体", "纳税主体名称", "公司名称",
           "项目", "合计", "小计", "其中", "税率", "所得税税率", "税种", "金额"}
ANONYMOUS_NAMES = {"有限公司", "股份有限公司", "有限责任公司", "贸港企业", "由航空公司", "将航空公司"}
RELATION_PREFIX = re.compile(r"^本公司(?:的|之)?(?:下属)?(?:全资|控股)?(?:子公司|孙公司)")
BAD_WORDS = ("减按", "根据", "对注册", "对小型", "对符合", "满足", "以外的",
             "公司子公司", "公司下属", "公司减按", "标的公司", "企业所得", "税率",
             "实质性", "运营的", "注册在", "规定的", "年度按", "缴纳企业",
             "关于", "通知", "公告", "政策", "自由贸易港企业", "自贸港企业", "年度企业",
             "景区企业", "鼓励类产业企业", "小微企业", "本集团", "金额", "单位", "享受")
REGION_WORDS = ("海南", "海口", "三亚", "儋州", "洋浦", "琼海", "文昌", "陵水",
                "澄迈", "临高", "乐东", "保亭", "屯昌", "昌江", "东方", "万宁",
                "定安", "五指山")


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "")).strip()


def _is_hainan(name: str, quote: str) -> bool:
    return any(w in (name + " " + quote) for w in REGION_WORDS)


def _is_context(text: str) -> bool:
    return any(k in text for k in TAX_HINT)


def _period(text: str) -> str | None:
    m = re.search(r"(20\d{2})\s*年度", text)
    if m:
        return m.group(1) + "年度"
    m = re.search(r"(20\d{2})\s*年\s*(\d{1,2})\s*[-–—至]\s*(\d{1,2})\s*月", text)
    if m:
        return f"{m.group(1)}年{m.group(2)}-{m.group(3)}月"
    m = re.search(r"(20\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日", text)
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    return None


def _valid_name(name: str, allow_short: bool = False) -> bool:
    name = _clean(name)
    if len(name) < 2 or name in GENERIC:
        return False
    if name.startswith(("的", "及", "与", "和", "其中", "包括", "对", "根据", "立", "营", "号", "）", "经")):
        return False
    if any(k in name for k in BAD_WORDS):
        return False
    if name.endswith(("公司", "集团", "厂", "中心", "合伙", "事务所", "企业", "银行")):
        return True
    # 海南税表里常见“三亚凤凰岭文化”“海南高速数字传媒”这类简称
    if any(w in name for w in REGION_WORDS) and len(name) >= 4:
        return True
    return bool(allow_short and 2 <= len(name) <= 15)


def _extract_from_page(page_text: str, lines: list[tuple[float, str]], doc_id: str, pno: int,
                       bbox_of, page_bbox) -> list[dict]:
    out: list[dict] = []
    if not _is_context(page_text):
        return out
    period = _period(page_text)
    flat = _clean(page_text)

    def add(name: str, rate: str, quote: str, bbox):
        name = _clean(RELATION_PREFIX.sub("", _clean(name)))
        if name in ANONYMOUS_NAMES or name.startswith("本公司") or name.endswith("的企业"):
            return
        if not _valid_name(name, allow_short=("标的公司" in page_text)):
            return
        if name in ("企业所得税", "所得税", "应纳税所得额", "应纳税额"):
            return
        out.append({
            "name": name,
            "rate": float(rate) if "." in rate else int(rate),
            "period": period,
            "doc_id": doc_id,
            "page": pno,
            "bbox": [round(float(v), 2) for v in bbox],
            "quote": _clean(quote)[:300],
            "is_hainan": _is_hainan(name, "") or ("标的公司" in page_text and "海南" in page_text),
            "source": "tax_table",
        })

    # 1) 表格行：同一行有完整主体名和税率（田野/三特）
    for yc, text in lines:
        rate_m = RATE_RE.search(text)
        if not rate_m:
            continue
        before = text[:rate_m.start()]
        names = list(ENTITY_RE.finditer(before))
        if names:
            add(names[-1].group(1), rate_m.group(1), text, bbox_of(yc))
            continue
        # 短名表格行（法律意见书：1 交控石化 减按15%）
        short = re.search(r"(?:^|\s|\d{1,2}\s+)([\u4e00-\u9fa5]{2,15})\s+(?:减按|适用|按)", before)
        if short:
            add(short.group(1), rate_m.group(1), text, bbox_of(yc))
            continue
        # 表格单元格被拆行：税率行附近 30pt 内找主体名
        near = []
        for yc2, text2 in lines:
            if abs(yc2 - yc) <= 30 and "%" not in text2:
                nm = ENTITY_RE.search(text2)
                if nm and _valid_name(nm.group(1)):
                    near.append((abs(yc2 - yc), nm.group(1), text2))
                else:
                    sm = re.fullmatch(r"[\u4e00-\u9fa5]{2,15}", text2.strip())
                    if sm and _valid_name(sm.group(0)):
                        near.append((abs(yc2 - yc), sm.group(0), text2))
        if near:
            near.sort(key=lambda x: x[0])
            add(near[0][1], rate_m.group(1), near[0][2] + " " + text, bbox_of(yc))

    # 2) 句子式：“三亚凤凰岭文化为设立在海南…减按15%”
    for m in re.finditer(
        r"([\u4e00-\u9fa5]{2,20})\s*(?:为|是|系)[^。]{0,120}?(?:减按|适用|按)\s*(15|20|25|7\.5)\s*%",
        flat,
    ):
        rate = m.group(2)
        # 取包含税率的页内行 bbox
        bbox = page_bbox
        for yc, text in lines:
            if rate + "%" in text or rate + "％" in text:
                bbox = bbox_of(yc)
                break
        add(m.group(1), rate, m.group(0), bbox)

    # 2b) 短名 + 减按（法律意见书表格被拆成“交控石化 / 减按15%”）
    for m in re.finditer(
        r"([\u4e00-\u9fa5]{2,15})\s*(?:减按|按|适用)\s*(15|20|25|7\.5)\s*%",
        flat,
    ):
        rate = m.group(2)
        bbox = page_bbox
        for yc, text in lines:
            if rate + "%" in text or rate + "％" in text:
                bbox = bbox_of(yc)
                break
        add(m.group(1), rate, m.group(0), bbox)

    # 3) 完整主体名 + 120 字内减按（如“公司下属全资子公司海南达川…”）
    for m in re.finditer(
        r"([\u4e00-\u9fa5A-Za-z（）()·]{2,40}?(?:股份有限公司|有限责任公司|有限公司|公司|企业|中心))"
        r".{0,120}?(?:减按|适用|按)\s*(15|20|25|7\.5)\s*%",
        flat,
    ):
        name = m.group(1)
        if any(k in name for k in ("公司下属", "公司子公司", "子公司")):
            continue
        bbox = page_bbox
        for yc, text in lines:
            if m.group(2) + "%" in text or m.group(2) + "％" in text:
                bbox = bbox_of(yc)
                break
        add(name, m.group(2), m.group(0), bbox)
    return out


def extract_tax_subjects(pdf_path: str, doc_id: str) -> list[dict]:
    """返回去重后的纳税主体；没有税项页返回 []。"""
    doc = pymupdf.open(pdf_path)
    try:
        found: list[dict] = []
        for pno, page in enumerate(doc, start=1):
            page_text = page.get_text("text") or ""
            if not _is_context(page_text):
                continue
            raw = []
            for block in page.get_text("dict").get("blocks", []):
                for line in block.get("lines", []):
                    text = _clean("".join(s.get("text", "") for s in line.get("spans", [])))
                    if text:
                        raw.append((line.get("bbox"), text))
            # 按 y 中心把同一行碎片拼起来
            rows: list[list] = []
            for bb, text in raw:
                if not bb:
                    continue
                yc = (bb[1] + bb[3]) / 2
                for r in rows:
                    if abs(r[0] - yc) <= 4:
                        r[1] = (r[1] + " " + text).strip()
                        r[2] = [min(r[2][0], bb[0]), min(r[2][1], bb[1]),
                                max(r[2][2], bb[2]), max(r[2][3], bb[3])]
                        break
                else:
                    rows.append([yc, text, list(bb)])
            line_pairs = [(yc, text) for yc, text, _ in rows]

            def bbox_of(yc: float) -> list[float]:
                for r in rows:
                    if abs(r[0] - yc) <= 4:
                        return [round(v, 2) for v in r[2]]
                return page_bbox

            page_bbox = [0.0, 0.0, round(page.rect.width, 2), round(page.rect.height, 2)]
            found.extend(_extract_from_page(page_text, line_pairs, doc_id, pno,
                                            bbox_of, page_bbox))
        # 去重：同名同税率同页保留第一条
        seen = set()
        out = []
        for s in found:
            key = (s["name"], s["rate"], s["page"])
            if key in seen:
                continue
            seen.add(key)
            out.append(s)
        return out
    finally:
        doc.close()
