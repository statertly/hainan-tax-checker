# 自贸港企业所得税优惠自查 · T003

CodeLand 参赛作品，队伍「咕咕嘎嘎」。沿用赛前准备的 003 三阶界面，展示材料证据、资格判断、税额情景和可出示的结果。工程从 2026 年 12 月 4 日 12:00 后启动。开赛基线记录了 003 的原始界面。

## 本地开发

在仓库根目录使用 Windows Python 3.11 启动。共享工作区已有预检环境时可直接使用：

```bash
../prep/venv-check/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

新环境可先运行：

```bash
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements.txt
.venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

浏览器打开 `http://127.0.0.1:8000/`。开发时用 `/api/health` 查看当前管道。

## 适用范围与来源

资格自查和税额为场景测算。条件缺证据时标为待补证。展示用合成材料与政策原文应分别标明来源。当前项目使用以下政策文件核对规则：

- 财税〔2020〕31 号，企业所得税优惠及鼓励类主营业务收入占收入总额的门槛。[税务总局转载](https://shanxi.chinatax.gov.cn/web/detail/sx-11400-545-1744930)
- 财税〔2025〕3 号，延续政策执行期限至 2027 年 12 月 31 日。[商务部法规库](https://policy.mofcom.gov.cn/claw/clawContent.shtml?id=103253)
- 海南省税务局、海南省财政厅、海南省市场监督管理局 2025 年第 3 号公告，明确企业类型与实质性运营标准。[三亚市投资促进局转载](https://syipb.sanya.gov.cn/tzcjjsite/gsgg/202508/f420e80f1f4a44ff8832cb646b16eef7.shtml)

通用 003 界面来自同一工作区的赛前样板 `../sketches/003-staged-progression/index.html`，基线 SHA-256 为 `e27b440788ce057de72a2aea033d0849eaff7a71a43f98548a10344297318176`。依赖与样本许可见赛前 `../ASSET-TABLE.md` 和随资产提供的许可文件。
