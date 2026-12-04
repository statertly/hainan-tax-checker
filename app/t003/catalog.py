"""公开目录匹配：海南自由贸易港鼓励类产业目录（2024 年本）。

目录是公开文件；这里只做“主营业务描述 → 目录条目”的可解释关键词匹配，
匹配不到就明确写未匹配，不硬套。60% 收入占比另行计算。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

CATALOG_SOURCE = "《海南自由贸易港鼓励类产业目录（2024年本）》（发改区域规〔2024〕227号）"
CATALOG_URL = "https://www.gov.cn/zhengce/zhengceku/202403/P020240305485218952335.pdf"
NATIONAL_SOURCE = "《产业结构调整指导目录（2024年本）》鼓励类（全国性现有产业目录）"

_DATA = json.loads((Path(__file__).with_name("catalog_2024.json")).read_text(encoding="utf-8"))
_ITEMS = {x["id"]: x for x in _DATA["items"]}

# 只做“主营业务关键词 → 目录条目”的显式映射；不按公司名写死。
_RULES = [
    {
        "keywords": ("国际航空货运", "航空客货", "航空货运", "航空客运", "航空运输"),
        "item": None,
        "text": "航空运输",
        "category": "交通运输、仓储和邮政业（全国性现有产业目录）",
        "source": NATIONAL_SOURCE,
    },
    {
        "keywords": ("船舶运输", "轮渡", "客滚", "港口装卸", "水上客货运输"),
        "item": 70,
        "category": "交通运输、仓储和邮政业",
        "source": CATALOG_SOURCE,
    },
    {
        "keywords": ("船舶管理", "船舶维修", "船舶登记", "国际航运"),
        "item": 68,
        "category": "交通运输、仓储和邮政业",
        "source": CATALOG_SOURCE,
    },
    {
        "keywords": ("道路客运", "班车客运", "客运站", "公路旅客运输"),
        "item": 65,
        "category": "交通运输、仓储和邮政业",
        "source": CATALOG_SOURCE,
    },
    {
        "keywords": ("天然橡胶", "橡胶种植", "橡胶加工", "热带农林", "热带经济林"),
        "item": 8,
        "category": "制造业",
        "source": CATALOG_SOURCE,
    },
    {
        "keywords": ("电动滑板车", "平衡车", "短交通", "新能源专用车辆"),
        "item": 17,
        "category": "制造业",
        "source": CATALOG_SOURCE,
    },
]


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def match_catalog(main_business: str | None) -> dict:
    """返回可解释的目录匹配结果；匹配不到就 matched=False。"""
    text = _norm(main_business or "")
    if not text:
        return {"matched": False, "reason": "未从材料中提取到主营业务描述", "source": CATALOG_SOURCE}
    best = None
    for rule in _RULES:
        hit = max((k for k in rule["keywords"] if k in text), key=len, default=None)
        if not hit:
            continue
        score = len(hit)
        if best is None or score > best[0]:
            best = (score, rule, hit)
    if best is None:
        return {"matched": False, "reason": "主营业务描述未匹配到目录条目，需人工确认", "source": CATALOG_SOURCE}
    _, rule, hit = best
    item = _ITEMS.get(rule["item"]) if rule["item"] else None
    item_text = item["text"] if item else rule["text"]
    category = item["category"] if item else rule["category"]
    extra = []
    if "天然橡胶" in text and "种植" in text and rule["item"] == 8:
        extra.append("热带经济林基地建设（第2项）")
    return {
        "matched": True,
        "item_id": rule["item"],
        "item_text": item_text + ("；兼合：" + "、".join(extra) if extra else ""),
        "category": category,
        "source": rule["source"],
        "method": f"主营业务关键词“{hit}”匹配",
    }
