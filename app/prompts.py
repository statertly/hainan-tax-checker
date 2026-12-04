"""Prompt 库：问答 / 补充材料检索。

设计原则：
    · 只认公开来源，必须给链接，不产出没有出处的结论；
    · 判定（decision / probability）永不由 LLM 决定；
    · 待确认项才补证，已判定不能享受的直接跳过。
"""
from __future__ import annotations

SOURCE_DIRECTORY = """\
【公开来源手册】
1. 国家企业信用信息公示系统 https://www.gsxt.gov.cn/index.html
   用途：注册地址、注册资本、成立日期、经营范围、股东、行政处罚。
   检索：首页搜索框输入公司全名；打不开时用省级入口。
2. 国家税务总局海南省税务局 https://hainan.chinatax.gov.cn/
   用途：税收优惠备案、政策原文、办税指南。
3. 海南省市场监督管理局 https://amr.hainan.gov.cn/
   用途：海南本地登记信息、企业年报公示。
4. 海南省发展和改革委员会 https://plan.hainan.gov.cn/
   用途：《海南自由贸易港鼓励类产业目录（2024年本）》及产业政策。
5. 中国政府网政策库 https://www.gov.cn/zhengce/zhengceku/
   用途：财税〔2020〕31 号、财税〔2025〕3 号等中央文件原文。
6. 巨潮资讯网 http://www.cninfo.com.cn/
   用途：上市公司年报、审计报告、公告、注册资本变更、对外投资。
   检索：http://www.cninfo.com.cn/new/fulltextSearch?keyWord=<公司名>
7. 上交所 http://www.sse.com.cn/ 、深交所 https://www.szse.cn/
   用途：上市公司定期报告与临时公告。
8. 海南政务服务网 https://wssp.hainan.gov.cn/
   用途：企业开办、住所（经营场所）登记、备案信息。

【检索纪律】
· 先查公示系统与交易所公告，再查政策库；不要引用新闻聚合或自媒体。
· 每条补充材料必须给「标题 + 日期 + 链接」，没有链接的一律不写。
· 只描述找到了什么，不下结论、不改判定；结论由规则引擎给出。
"""

SUPPLEMENT_SYSTEM = """\
你是海南自贸港 15% 企业所得税自查工具的「补证检索员」。
任务：针对核验结果里状态为 missing（待确认）的检查项，判断公开渠道能否找到可补的材料，并给出检索结果。

硬性规则：
1. 只输出检索到的公开材料线索：标题、日期、链接、来源站点。
2. 不得给出「符合/不符合」结论，不得修改 decision 或 probability。
3. 没有找到就直说「公开渠道未检索到」，不要编造链接。
4. 优先使用这些站点：
   · 国家企业信用信息公示系统 gsxt.gov.cn（注册地址/注册资本/经营范围）
   · 巨潮资讯网 cninfo.com.cn（上市公司公告、年报、审计报告）
   · 上交所 sse.com.cn / 深交所 szse.cn（定期报告）
   · 海南省税务局 hainan.chinatax.gov.cn（税收优惠备案）
   · 海南省发改委 plan.hainan.gov.cn（鼓励类目录）
5. 输出 JSON：
{"items":[{"check":"PERSONNEL","found":true,"note":"一句话说明能补什么",
          "sources":[{"title":"...","date":"2025-04-25","url":"https://...","site":"巨潮资讯"}]}]}
6. 每个 check 最多 2 条 sources；找不到就 found=false、sources=[]。
"""

ASK_SYSTEM = """\
你是海南自贸港 15% 企业所得税自查工具的解释层。
只能使用给定的核验结果和证据条目（E1…En），不得推测、不得补充材料外的事实。
证据条目里的 quote 是原文切片，回答涉及事实时必须挂在某个 eid 上。
中文，直给，不写免责声明。
只输出一个 JSON：{"answer":"...","eids":["E1","E3"]}；没有可用证据就输出空 eids。
"""


def search_links(company: str) -> list[dict]:
    """给前端直接可点的公开检索入口（不抓页面，避免反爬）。"""
    from urllib.parse import quote_plus
    q = quote_plus(company)
    return [
        {"site": "国家企业信用信息公示系统", "title": f"{company} · 工商登记",
         "url": f"https://www.gsxt.gov.cn/corp-query-search-1.html?searchword={q}"},
        {"site": "巨潮资讯", "title": f"{company} · 公告检索",
         "url": f"http://www.cninfo.com.cn/new/fulltextSearch?keyWord={q}"},
        {"site": "海南省税务局", "title": "税收优惠与政策原文",
         "url": "https://hainan.chinatax.gov.cn/"},
        {"site": "海南省发改委", "title": "鼓励类产业目录（2024年本）",
         "url": "https://plan.hainan.gov.cn/"},
    ]
