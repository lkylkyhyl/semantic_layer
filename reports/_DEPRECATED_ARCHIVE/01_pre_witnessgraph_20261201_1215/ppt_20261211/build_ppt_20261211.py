#!/usr/bin/env python3
"""Build the editable 12/11 presentation from the audited report and 12/04 style."""
from pathlib import Path
import re
import xml.etree.ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parent
REF = ROOT / "ref_1204_style.pptx"
REPORT = ROOT / "weekly_report_audited_20261211.md"
OUTPUT = ROOT / "weekly_report_factocontract_20261211.pptx"

NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
    "ct": "http://schemas.openxmlformats.org/package/2006/content-types",
}
for prefix, uri in NS.items():
    ET.register_namespace(prefix, uri)

SANS = ("SimHei", "SimHei")
SERIF = ("SimHei", "SimHei")
WHITE, PALE_BLUE, PALE_RED = "FFFFFF", "E8EEF5", "FDF2F0"
SIDEBAR_TEXT, SIDEBAR_MUTED = "CBD5E1", "94A3B8"


def q(tag):
    prefix, name = tag.split(":")
    return f"{{{NS[prefix]}}}{name}"


def elem(tag, parent=None, **attrs):
    node = ET.Element(q(tag), {key: str(value) for key, value in attrs.items()})
    if parent is not None:
        parent.append(node)
    return node


def xml(node):
    data = ET.tostring(node, encoding="utf-8", xml_declaration=True)
    for prefix in ("ct", "rel"):
        if node.tag.startswith("{" + NS[prefix] + "}"):
            tag_prefix = prefix.encode() + b":"
            return (data.replace(b"xmlns:" + prefix.encode() + b"=", b"xmlns=")
                    .replace(b"<" + tag_prefix, b"<").replace(b"</" + tag_prefix, b"</"))
    return data


def pt(points):
    return round(points * 12700)


def get_theme(package):
    theme = ET.fromstring(package.read("ppt/theme/theme1.xml"))
    colors = theme.find(".//a:clrScheme", NS)
    return {item.tag.rsplit("}", 1)[1]: item[0].get("val") for item in colors}


def fill(parent, color):
    if color:
        elem("a:srgbClr", elem("a:solidFill", parent), val=color)
    else:
        elem("a:noFill", parent)


def line_fill(parent, color, width=0.75, tag="a:ln"):
    line = elem(tag, parent, w=pt(width))
    fill(line, color)
    return line


def transform(parent, tag, x, y, w, h):
    xf = elem(tag, parent)
    elem("a:off", xf, x=pt(x), y=pt(y))
    elem("a:ext", xf, cx=pt(w), cy=pt(h))
    return xf


def font_props(parent, tag, size, color, bold, family):
    props = elem(tag, parent, lang="zh-CN", sz=round(size * 100),
                 b=int(bold), dirty=0)
    fill(props, color)
    elem("a:latin", props, typeface=family[0])
    elem("a:ea", props, typeface=family[1])
    elem("a:cs", props, typeface=family[0])
    return props


def paragraph(parent, text, size, color, bold=False, family=SANS,
              align="l", leading=None):
    p = elem("a:p", parent)
    style = elem("a:pPr", p, algn=align, marL=0, marR=0, indent=0,
                 eaLnBrk=0, hangingPunct=0)
    elem("a:spcPts", elem("a:lnSpc", style), val=round((leading or size * 1.28) * 100))
    for kind in ("spcBef", "spcAft"):
        elem("a:spcPts", elem("a:" + kind, style), val=0)
    elem("a:buNone", style)
    for chunk in re.split("(A|¬|∧|π|Σ|ᵥ|ᵧ|j|ᵣ|≤|≥|→|×|∈|·|−|€)", text):
        if not chunk:
            continue
        run = elem("a:r", p)
        run_family = ("SimHei", family[1]) if chunk == "A" else family
        font_props(run, "a:rPr", size, color, bold, run_family)
        elem("a:t", run).text = chunk
    font_props(p, "a:endParaRPr", size, color, bold, family)


def add_text_body(parent, tag, text, size, color, bold=False, family=SANS,
                  align="l", margin=0, anchor="ctr", leading=None):
    body = elem(tag, parent)
    props = elem("a:bodyPr", body, wrap="none", lIns=pt(margin), rIns=pt(margin),
                 tIns=0, bIns=0, anchor=anchor)
    elem("a:noAutofit", props)
    elem("a:lstStyle", body)
    for row in text.split("\n"):
        paragraph(body, row, size, color, bold, family, align, leading)


class Slide:
    def __init__(self, style, number, section, title):
        self.c = style
        self.number = number
        self.title = title
        self.notes = ()
        self.root = elem("p:sld", showMasterSp="0")
        cs = elem("p:cSld", self.root, name=title)
        bg = elem("p:bgPr", elem("p:bg", cs))
        fill(bg, self.c["lt1"])
        elem("a:effectLst", bg)
        self.tree = elem("p:spTree", cs)
        group = elem("p:nvGrpSpPr", self.tree)
        elem("p:cNvPr", group, id=1, name="")
        elem("p:cNvGrpSpPr", group)
        elem("p:nvPr", group)
        xf = transform(elem("p:grpSpPr", self.tree), "a:xfrm", 0, 0, 0, 0)
        elem("a:chOff", xf, x=0, y=0)
        elem("a:chExt", xf, cx=0, cy=0)
        elem("a:masterClrMapping", elem("p:clrMapOvr", self.root))
        self.ids = 1

        if number > 1:
            self.rect(36, 19.5, 30, 2.25, self.c["accent2"])
            self.text(36, 24, 620, 16, f"{number - 1:02d} / {section}", 10.5,
                      self.c["accent5"], bold=True)
            self.text(734, 24, 190, 16, f"P{number:02d} / 10", 10.5,
                      self.c["accent5"], align="r")
            self.text(36, 36, 888, 45, title, 30, self.c["accent1"],
                      bold=True, family=SERIF)
            self.rule(36, 78.5, 888)

    def name(self, parent, label):
        self.ids += 1
        elem("p:cNvPr", parent, id=self.ids, name=label)

    def shape(self, label, x, y, w, h, color=None, border=None, is_text=False):
        assert min(x, y, w, h) >= 0 and x + w <= 960.01 and y + h <= 540.01, label
        shape = elem("p:sp", self.tree)
        non_visual = elem("p:nvSpPr", shape)
        self.name(non_visual, label)
        elem("p:cNvSpPr", non_visual, **({"txBox": 1} if is_text else {}))
        elem("p:nvPr", non_visual)
        props = elem("p:spPr", shape)
        transform(props, "a:xfrm", x, y, w, h)
        elem("a:avLst", elem("a:prstGeom", props, prst="rect"))
        fill(props, color)
        line_fill(props, border)
        return shape

    def rect(self, x, y, w, h, color, border=None, label="Panel"):
        self.shape(label, x, y, w, h, color, border)

    def text(self, x, y, w, h, text, size=13, color=None, bold=False,
             align="l", family=SANS, leading=None, anchor="ctr"):
        shape = self.shape(text.split("\n")[0], x, y, w, h, is_text=True)
        add_text_body(shape, "p:txBody", text, size, color or self.c["dk1"], bold,
                      family, align, anchor=anchor, leading=leading)

    def rule(self, x, y, width, color=None):
        self.rect(x, y, width, 0.75, color or self.c["accent6"], label="Divider")

    def footer(self, caption):
        self.rule(36, 493, 888)
        self.text(36, 500, 888, 19, caption, 10.5, self.c["accent5"])

    def card(self, x, y, w, h, title, text, color=None, fill_color=None,
             top=False, title_size=14, size=13, leading=20):
        accent = color or self.c["accent1"]
        self.rect(x, y, w, h, fill_color or self.c["lt2"],
                  self.c["accent6"] if top else None, label=title + " panel")
        if top:
            self.rect(x, y, w, 3, accent)
        else:
            self.rect(x, y, 3, h, accent)
        self.text(x + 14, y + 10, w - 28, 20, title, title_size, accent, bold=True)
        self.text(x + 14, y + 37, w - 28, h - 43, text, size,
                  leading=leading, anchor="t")

    def arrow(self, x, y, dx, dy):
        assert (dx == 0) != (dy == 0)
        connector = elem("p:cxnSp", self.tree)
        non_visual = elem("p:nvCxnSpPr", connector)
        self.name(non_visual, "Flow arrow")
        elem("p:cNvCxnSpPr", non_visual)
        elem("p:nvPr", non_visual)
        props = elem("p:spPr", connector)
        transform(props, "a:xfrm", x, y, dx, dy)
        elem("a:avLst", elem("a:prstGeom", props, prst="line"))
        line = line_fill(props, self.c["accent2"], 1.1)
        elem("a:tailEnd", line, type="triangle", w="sm", len="sm")

    def table(self, x, y, widths, heights, headings, rows, spec=None,
              centered=(), size=12.5, label="Comparison table"):
        """Add a native PowerPoint table. Cell options map (row, column) to XML styling."""
        cells = spec or {}
        assert len(headings) == len(widths) and len(rows) + 1 == len(heights)
        assert x + sum(widths) <= 924.01 and y + sum(heights) <= 493.01
        shape = elem("p:graphicFrame", self.tree)
        non_visual = elem("p:nvGraphicFramePr", shape)
        self.name(non_visual, label)
        elem("p:cNvGraphicFramePr", non_visual)
        elem("p:nvPr", non_visual)
        transform(shape, "p:xfrm", x, y, sum(widths), sum(heights))
        graphic = elem("a:graphic", shape)
        data = elem("a:graphicData", graphic,
                    uri="http://schemas.openxmlformats.org/drawingml/2006/table")
        table = elem("a:tbl", data)
        elem("a:tblPr", table)
        grid = elem("a:tblGrid", table)
        for w in widths:
            elem("a:gridCol", grid, w=pt(w))
        for i, (h, values) in enumerate(zip(heights, [headings, *rows])):
            assert len(values) == len(widths)
            row = elem("a:tr", table, h=pt(h))
            for j, value in enumerate(values):
                options = cells.get((i, j), {})
                is_header = i == 0
                default_fill = self.c["accent1"] if is_header else (
                    WHITE if i % 2 else self.c["lt2"])
                default_color = WHITE if is_header else self.c["dk1"]
                cell = elem("a:tc", row)
                add_text_body(cell, "a:txBody", value, options.get("size", size),
                              options.get("color", default_color),
                              options.get("bold", is_header or j == 0),
                              align="ctr" if j in centered else "l", margin=0)
                pr = elem("a:tcPr", cell, marL=pt(10), marR=pt(10),
                          marT=0, marB=0, anchor="ctr")
                for edge in ("L", "R", "T", "B", "TlToBr", "BlToTr"):
                    color = self.c["accent6"] if edge == "B" and not is_header else None
                    line_fill(pr, color, 0.55, "a:ln" + edge)
                fill(pr, options.get("fill", default_fill))


def md_table(source, heading):
    section = source.split(heading + "\n", 1)[1].split("\n##", 1)[0]
    rows = [line.strip().strip("|").split("|") for line in section.splitlines()
            if line.startswith("|")]
    return [[cell.strip() for cell in row] for row in rows[2:]]


def slides(style, report):
    blue, teal, red = (style["accent1"], style["accent3"], style["accent2"])
    gray, pale = style["accent5"], style["lt2"]
    deck = []

    def new(section, title):
        page = Slide(style, len(deck) + 1, section, title)
        deck.append(page)
        return page

    s = new("", "周度实验与 FactoContract")
    s.rect(0, 0, 288, 540, blue)
    s.rect(0, 0, 288, 4.5, red)
    s.text(33, 35, 220, 18, "课题组周会", 11, SIDEBAR_TEXT, bold=True)
    s.rule(33, 63, 222, "3B5B87")
    for y, heading, description in [
        (86, "Decision Model", "检索 · 剪枝 · 离线建图\n同步与异步调度的对比"),
        (184, "OntologyBench", "静态 YAML 压缩\n原始判分与沙盒审计"),
        (282, "FactoContract", "不完整语义契约\n执行、消歧与核验"),
    ]:
        s.text(33, y, 222, 23, heading, 15, WHITE, bold=True)
        s.text(33, y + 31, 222, 50, description, 12.5, SIDEBAR_TEXT,
               leading=19, anchor="t")
        s.rule(33, y + 82, 222, "3B5B87")
    s.text(33, 500, 222, 18, "2026-12-11", 11, SIDEBAR_MUTED)
    s.rect(324, 72, 54, 3, red)
    s.text(324, 114, 600, 50, s.title, 33, blue, True, family=SERIF)
    s.text(324, 175, 600, 29, "实证结果与不完整语义契约的可执行编译方案", 16.5)
    s.text(324, 205, 600, 23, "Executing Analytical Queries over Incomplete Semantic Contracts", 13, gray)
    for x, name, metric, description, color in [
        (324, "Decision Model", "1,200 题", "检索覆盖四个基准\n另测剪枝与离线建图", blue),
        (529.5, "OntologyBench", "约 1,776", "静态 YAML 实验题次\n覆盖两类构建器", teal),
        (735, "FactoContract", "3 种输出", "Checked_C / Open / Failed\n按声明域给出回执", red),
    ]:
        s.rect(x, 267, 189, 159, pale)
        s.rect(x, 267, 189, 3, color)
        s.text(x + 16, 284, 157, 20, name, 13.5, color, bold=True)
        s.text(x + 16, 312, 157, 46, metric, 29, color, bold=True)
        s.text(x + 16, 365, 157, 46, description, 11.5, gray, leading=18, anchor="t")
    s.rule(324, 457.5, 600)
    s.notes = ("约 45 秒。先汇报两项实验，再说明新方案的证明条件、执行架构和下周验证。",
               "一千二百题为工作一检索覆盖。约一千七百七十六是跨臂运行题次，逐臂有效数仍待核对。")

    s = new("本周概览", "本周结果与新方向")
    s.card(36, 96, 888, 104, "工作一｜Decision Model 的收益取决于过程",
           "检索、建图的对照趋势偏向同步。剪枝在 DocFinQA 用异步减少 13.8% 输入 token。",
           blue, size=15)
    s.card(36, 218, 888, 104, "工作二｜静态 YAML 压缩减少输入",
           "输入 token 减少 18.8%–28.7%。准确率未见一致改善，仍有表缺失与执行偏差。",
           red, size=15)
    s.card(36, 340, 888, 119, "新方向｜FactoContract",
           "保留表目录，编译可覆写算子和待定槽位。在线共享计算，用证据证明声明域内答案一致。",
           teal, size=15)
    s.footer("同步与异步的覆盖范围见 P04。FactoContract 为拟研究方案。")
    s.notes = ("约 1 分钟。两个结果都说明，增加读取或压缩静态文档之后，执行是否符合规则仍需要测量。",
               "同步子集与异步全量的比较仅作为对照趋势。新方案的核心工作是执行时维护解释域与证明，而非提高压缩比。")

    s = new("工作一 / 评测设计", "Decision Model：三类过程与测法")
    s.table(36, 94, [135, 342, 411], [31.5, 78, 54, 57],
            ["过程", "数据与规模", "状态输入与动作输出"], [
                ("检索 Search", "DABstep B2 100（跨表＋手册）\nDocFinQA 350（长文本财报）\nFinanceBench 150（财报 PDF）\nFinMMDocR 600（多模态跨页）",
                 "证据覆盖与缺项 → 预读、扩页、重读、停搜"),
                ("剪枝 Prune", "DABstep B2 100 ／ DocFinQA 350\n长工具历史、长财报上下文（阈值 12k token）",
                 "历史块占用与依赖 → 保留、卸载（可恢复）"),
                ("建图 Construct", "FinMMDocR 400 文档 → 冻结后测 516 道 QA\n跨页指标、单位与期别；同步 120 文档 → 154 题",
                 "规则卡与待核项 → 抽取、核验、保留冲突、冻结"),
            ], size=12.5)
    s.card(36, 328, 432, 134, "统一输入 / 输出",
           "任务、剩余预算、最近 5 条工具记录、过程状态\n最多 6 个合法动作 → 动作评分 → 执行器选取",
           blue, top=True, fill_color=WHITE, size=13)
    s.card(492, 328, 432, 134, "同步 / 异步",
           "同步：等待决策返回后执行\n异步：主模型继续，返回时校验状态版本\n过期决策作废",
           teal, top=True, fill_color=WHITE, size=13)
    s.footer("Qwen3.8-27B，最多 10 轮；DM 为 gemini-decision-1。下游 QA 阶段无 DM 调用。")
    s.notes = ("约 1 分 10 秒。检索决策改变下一步证据，剪枝改变历史上下文的保留，建图的决策只在离线发生。",
               "三组使用同一主模型和决策模型。同步等待，异步按版本检查。共享页图缓存为 25,530 页。")

    s = new("工作一 / 实测数据", "三过程对比：基线、同步与异步")
    stats = md_table(report, "### 2.2 检索和剪枝结果")
    abbr = [("检索 · DABstep B2", "100 / 100"), ("检索 · DocFinQA", "350 / 100"),
            ("检索 · FinanceBench", "150 / 100"), ("检索 · FinMMDocR", "600 / 100"),
            ("剪枝 · DABstep B2", "100 / 100"), ("剪枝 · DocFinQA", "350 / 120")]
    rows = []
    for (name, sizes), (_, base, sync, async_, changes) in zip(abbr, stats, strict=True):
        entries = [value.split(" ", 1)[1].split(" / ")[0]
                   for value in (base, sync, async_)]
        rows.append((name, sizes, *entries, re.sub(r"[（(][^）)]*[）)]", "", changes)))
    graph_rows = md_table(report, "### 2.3 离线建图结果")
    graph_ns = " / ".join(row[1].split(" / ")[1] for row in graph_rows[:2])
    graph_scores = [row[3].split(" / ")[0].split("（")[0] for row in graph_rows]
    graph_changes = " / ".join(row[4].split("（")[0] for row in graph_rows[1:])
    rows.append(("建图 · FinMMDocR QA", graph_ns, *graph_scores, graph_changes))
    specs = {}
    for row, color, fill_color in [(1, blue, PALE_BLUE), (2, blue, PALE_BLUE),
                                  (4, blue, PALE_BLUE), (6, teal, PALE_BLUE),
                                  (7, blue, PALE_BLUE)]:
        specs[(row, 5)] = {"fill": fill_color, "color": color, "bold": True}
    specs[(6, 4)] = {"fill": PALE_BLUE, "color": teal, "bold": True}
    s.table(36, 94, [205, 133, 112, 109, 154, 175], [31.5] + [31.5] * 7,
            ["过程 / 数据集", "全集 / 同步 N", "基线", "同步 DM", "异步 DM", "配对净题数 同步 / 异步"],
            rows, spec=specs, size=12.5, centered=(1, 2, 3, 4, 5))
    s.card(36, 361, 432, 105, "检索、建图｜配对净变化偏向同步",
           "DABstep 检索同为 100 题，14.0% 对 13.0%。\n建图全量 400 篇，冻结后评测 516 题。",
           blue, size=12.5, leading=18)
    s.card(492, 361, 432, 105, "剪枝｜DocFinQA 异步减少 13.8% token",
           "全量对基线：49.6s 对 50.5s，66.8k 对 77.5k。\nDABstep 同步与异步均为 10.0%。",
           teal, size=12.5, leading=18)
    s.footer("准确率按各臂分母显示。净题数为各臂相对匹配基线的报告值，部分配对判分范围待核。")
    s.notes = ("约 1 分 45 秒。只在同分母下直接读原始百分比。配对净题数为额外纠正减新增错误，分别与匹配基线比较。",
               "FinMMDocR 检索同步另有自动配对判分。若按全量汇总差推算净题数，部分结果无法与轨迹净题数对应，暂按两种口径分别报告。",
               "建图同步 120 篇、154 题，异步和基线 400 篇、516 题。异步 QA 汇总略升，同时报告配对净减五题。")

    s = new("工作一 / 轨迹归因", "证据读取、状态依赖与决策收益")
    s.card(36, 95, 888, 113, "检索｜部分共同错题已读取关键证据",
           "87.0%（120/138）打开财报标注页，99.4%（163/164）读过 DABstep 核心规则并执行代码。\n68.3%（280/410）到达 10 轮上限；异步决策出现过期和无效预取。",
           blue, size=14, leading=23)
    s.card(36, 224, 888, 104, "剪枝｜历史块卸载可延后",
           "旧工具块可在后台卸载。DocFinQA 异步比全量基线少 13.8% 输入 token。",
           teal, size=14)
    s.card(36, 344, 888, 117, "建图｜抽取、核验、保留冲突依赖当前状态",
           "异步共作废 132.7 万 token。\n零样本固定动作菜单相对结构化规则额外纠正 3/453（0.7%）。",
           red, size=14, leading=23)
    s.footer("已读比例使用各自归因子组。DABstep 的 164 条归因计数与 B2 评测样本不同，统计单位待核。")
    s.notes = ("约 1 分 10 秒。八成七和九成九对应不同证据指标，不应合并成总体比例。",
               "强依赖过程的异步结果可能过期。历史块可以延迟卸载。零样本固定动作只额外修复三项，统计范围是底稿中的共同基线错误。")

    s = new("工作二 / 静态语义层", "OntologyBench：静态 YAML 通宵验证")
    s.text(36, 89, 888, 24, "约 1,776 题次 · 802 对分歧轨迹 · YAML 约为原长的 1/3.5",
           14, blue, bold=True)
    ob_rows = []
    for name, n, none, original, compact, control, _ in md_table(
            report, "## 三、工作二：OntologyBench 静态 YAML 实验"):
        ob_rows.append((name.replace(" KramaBench", "\nKramaBench"), n, none,
                        original, compact, control))
    s.table(36, 121, [199, 58, 149, 149, 161, 172], [31.5, 37, 37, 43],
            ["构建器 / 子集", "N", "none", "orig", "compact", "compact_rand"],
            ob_rows, size=13, centered=(1, 2, 3, 4, 5),
            spec={(i, 4): {"fill": PALE_BLUE, "color": blue, "bold": True} for i in (1, 2, 3)})
    s.text(36, 280, 888, 24, "compact vs 等长随机｜GPT BI+FDA 原始 0.0 pp；DeepSeek 原始约 −6.2 pp；KramaBench 审计后 −18.5 pp",
           12.3, gray)
    s.card(36, 327, 432, 133, "静态校验｜解析失败时保留表",
           "DuckDB 读取报错后隐藏表，造成关键表缺失。\n目录保留表、失败记录和可用读取方式。",
           red, top=True, fill_color=WHITE, size=13, leading=21)
    s.card(492, 327, 432, 133, "执行偏差｜YAML 指令未在产物中落实",
           "文档已写粒度或公式，执行仍可能反转筛选，\n提交仍可能多写行，或漏加 CSV 引号。",
           blue, top=True, fill_color=WHITE, size=13, leading=21)
    s.footer("表中每格为原始判分 / 沙盒审计后判分。输入 token 减少 18.8%–28.7%。")
    s.notes = ("约 1 分 15 秒。四臂分别为无本体、原始 YAML、静态校验压缩和等长随机删减。百分号表示对应判分。",
               "KramaBench 的审计后差值是 38.9% 减 57.4%，原始差值是 54.0% 减 61.7%。藏表是轨迹中出现的机制，差值未单独识别其贡献。")

    s = new("FactoContract / 问题定义", "FactoContract：在声明域内证明答案一致")
    for x, accent, title, body in [
        (36, blue, "规则漏录、表缺失", "保留目录与读表诊断\n五类槽位与精确公式"),
        (337, teal, "规则执行偏差", "可覆写算子与共享执行\n绑定渲染和证据回查"),
        (638, red, "轮数、感知和欠定义", "控制预算，记录输入前提\n区分未覆盖与执行失败"),
    ]:
        s.card(x, 93, 286, 91, title, body, accent, size=12.5, leading=19)
    s.rect(36, 199, 888, 180, WHITE, style["accent6"])
    s.rect(36, 199, 888, 3, blue)
    s.text(51, 211, 856, 24, "离线编译    Kᵥ = A (Dᵥ, Eᵥ)    输入冻结快照与证据，产出算子与待定槽位",
           15, blue, bold=True)
    s.text(51, 245, 856, 23, "在线签发    A 为声明域内尚未被硬证据排除的合法解释；G_y 为成功给出规范答案 y 的解释",
           13.5)
    s.text(51, 274, 856, 24, "Checked_C(y) ⇔ has_witness(A ∧ G_y) ∧ prove_unsat(A ∧ ¬G_y)",
           16, teal, bold=True)
    s.text(51, 307, 856, 21, "回执列出覆盖域与输入前提。分歧或未闭合时为 Open；无有效值时为 Failed。",
           13.2)
    s.text(51, 339, 856, 22, "节点求值上界    Σj |π_Sj(H_q)| ≤ |J| × |H_q|；H_q 含根选择，Sj 为节点依赖",
           13.5, blue, bold=True)
    s.table(36, 395, [204, 684], [24, 20, 20, 20], ["对照类别", "拟验证的差异"], [
        ("只读语义层", "运行时可执行算子与可重放核验"),
        ("固定人工契约", "证据状态与覆写策略独立，支持假设查询"),
        ("整句多解释重放", "按算子共享值，保执行语义并分别记录来源"),
    ], size=11.5)
    s.footer("超时、报错、未覆盖和影响答案的并列未穷举均不能提供成功证明。")
    s.notes = ("约 1 分 45 秒。A 是预先声明解释域中未被硬证据排除的合法世界，G_y 要求成功执行并得到规范答案。",
               "两项条件分别排除空域和声明域内的反例。自然语言意图绑定及页图识别仍是回执中的输入前提。",
               "节点上界与逐世界执行使用同一计量单位。共享前缀的净节省达到重放总时长的三分之一，才达到 1.5 倍提速。")

    s = new("FactoContract / 理论与接口", "理论基础、输入输出与 DABstep 算例")
    s.rect(36, 93, 888, 58, pale)
    s.rect(36, 93, 3, 58, teal)
    s.text(51, 101, 855, 20, "五项理论基础", 13, teal, bold=True)
    s.text(51, 123, 855, 20, "确定答案 / c-tables  ·  来源半环 / Choice  ·  多查询优化  ·  Reiter 诊断 / 最小击中集  ·  部分求值作用域保持",
           12.1)
    s.table(36, 163, [83, 402, 403], [25.5, 49.5, 51],
            ["阶段", "输入", "输出"], [
                ("离线", "BuildIn · snapshot_id, sources, offline_budget\n数据表、文件湖、手册、PDF、上游规则",
                 "Bundle · contract_id, snapshot_id, ir_version, sources,\nrules, slots, compatibility_guard"),
                ("在线", "QueryIn · contract_id, snapshot_ref, question,\nexplicit_bindings, requested_output: Ty, budget",
                 "QueryOut · Checked_C / Open / Failed\n状态、有效载荷与可重放回执"),
            ], size=11.8)
    s.text(36, 298, 888, 23, "DABstep 手册 §5    f = c + a·r/10,000    200 EUR · 两条规则各涨 1 bp · 固定费不变",
           13, blue, bold=True)
    s.card(36, 334, 432, 129, "问总费用增量 → Open",
           "累加 0.04 EUR；仅取第一条 0.02 EUR。\n回执给出两种见证，待核实多规则归并口径。",
           red, top=True, fill_color=PALE_RED, size=13, leading=21)
    s.card(492, 334, 432, 129, "问每条规则的增量 → Checked_C",
           "每条均为 0.02 EUR，归并槽位不影响答案。\n须有成功见证，并在声明域内证明无反例。",
           teal, top=True, fill_color=WHITE, size=13, leading=21)
    s.footer("算例用于说明签发条件，原型尚未验证。在线预算含调用数、额外读取数、世界数和墙钟时间。")
    s.notes = ("约 1 分 40 秒。离线输出版本化契约，在线传入查询、显式绑定和预算。三态输出由确定性渲染器格式化。",
               "底稿所引手册的公式给出每条规则 200×1/10,000，即 0.02 欧元。总费用需要知道累加或取首条；按条计算时，此槽位不影响结果。",
               "此处的核验回执只对声明域和已绑定公式有效。算例是推导，尚无原型运行记录。")

    s = new("FactoContract / 端到端执行", "四模块执行流程与下游接入")
    s.card(36, 103, 251, 134, "M1 · 离线契约编译",
           "保留表与读取诊断\nBind 隔离表、规则、PDF\n算子与待定槽位随版本冻结",
           blue, top=True, fill_color=WHITE, size=12.7, leading=21)
    s.arrow(292, 168, 25, 0)
    s.card(324, 103, 288, 134, "下游 Agent · 双通道",
           "提示：按题给 1–2 KB 菜单和依赖\n工具：run_contract_query\n分歧时调用 resolve_disagreement",
           teal, top=True, fill_color=WHITE, size=12.5, leading=21)
    s.arrow(618, 168, 25, 0)
    s.card(650, 103, 274, 134, "M2 · 两阶段、最多三根",
           "主路线＋至多 1 个结构模板\n报错或证据冲突时再生成 1 根\nChoice 隔离，AST 等价去重",
           blue, top=True, fill_color=WHITE, size=12.7, leading=21)
    s.rule(36, 267, 710)
    s.text(36, 275, 888, 19, "候选计划进入执行；只有分歧才调用证据核查", 12.5, gray)
    s.arrow(789, 243, 0, 63)
    s.card(36, 314, 428, 149, "M4 · 无人交互消歧与绑定渲染",
           "差异记录＋编号原文 → 最小事实核查\n模型提供选项与引文，内核核验证据\n硬排除后重查全域，仍不闭合时保留 Open\n可用值和回执由确定性渲染器输出",
           teal, top=True, fill_color=WHITE, size=12.7, leading=21)
    s.card(509, 314, 415, 149, "M3 · 因子化保语义执行",
           "相同输入、参数、语义的确定性节点共享\n保持 SQLite 亲和性、collation 与重复项\n无法证明等价时原生内联\n精确核对后共享值，来源分别记录",
           blue, top=True, fill_color=WHITE, size=12.7, leading=21)
    # Draw the lower row right-to-left while keeping the arrow within the gap.
    s.arrow(472, 387, 28, 0)
    backward = s.tree[-1].find("p:spPr/a:xfrm", NS)
    backward.set("flipH", "1")
    s.footer("只用确定性、可重放证据排除解释。合法的 0、NULL 和空表按查询语义保留。")
    s.notes = ("约 1 分 40 秒。上排离线编译、提示加工具接入、候选生成。右下执行共享，再向左消歧和输出。",
               "第一阶段主路线外最多一个结构模板，第二阶段只在触发条件成立时增补一根。引文由内核核对版本与确定性排除规则。无证据时返回未决或按状态规则记录失败。")

    s = new("FactoContract / 评测与计划", "评测矩阵、验收目标与下周验证")
    s.table(36, 93, [152, 253, 483], [26, 30, 30, 30, 30],
            ["基准", "样本规模", "开发与评测范围"], [
                ("BIRD", "train 1,280 · dev 1,534 / 11 库", "按库隔离与去重，另报 ≥2 底表子集"),
                ("OntologyBench", "311 题 / 94 湖", "BI 94 + FDA 118 报 EX，Krama 99 单列分数；迁移按湖留出"),
                ("DABstep", "200 开发 · 195 封存", "规则组合、假设反转，对标专家契约"),
                ("FinMMDocR", "1,200 题 / 837 文档", "按整篇文档隔离开发和锁测，评估跨模态泛化"),
            ], size=12.1)
    s.card(36, 252, 432, 117, "外部系统与专家｜待测",
           "Direct ≥+10 pp；RAG+Python ≥+8 pp\n较强自动语义层、同 YAML、DoubleTake 各 ≥+5 pp\n报告相对 Gold / manual_summed 的差距",
           blue, size=12.5, leading=18)
    s.card(492, 252, 432, 117, "内部可控对照｜待测",
           "Plain ≥+5 pp；Checked_C 准确率 ≥95%，重放冲突 0\nWhole-Query Replay：同结果，节点求值减少 ≥50%\n重负载 T_exec 中位提速 ≥1.5×，另报 T_e2e",
           teal, size=12.1, leading=18)
    s.text(36, 377, 888, 23, "下周验证顺序", 13.5, blue, bold=True)
    for i, (title, detail, color) in enumerate([
        ("1  内核与语义一致性", "SQLite 反例、跨模态同比、原生重放", blue),
        ("2  候选上限与执行效率", "测 Oracle、T_exec 和回本密度", red),
        ("3  端到端验证", "按条件推进消融、锁测、强模型复核", teal),
    ]):
        x = 36 + i * 301
        s.rect(x, 406, 286, 64, WHITE, style["accent6"])
        s.rect(x, 406, 286, 2.5, color)
        s.text(x + 12, 414, 262, 20, title, 12.5, color, bold=True)
        s.text(x + 12, 438, 262, 20, detail, 11.7)
    s.footer("准确率用全分母，未决和超时计 0。主要增益双侧 p<0.05，聚类 95% CI 下界 >0。")
    s.notes = ("约 1 分 20 秒。四基准分别覆盖多表 SQL、数据湖迁移、业务规则和多模态文档。DABstep 195 题继续封存，本轮不运行。",
               "对外部系统测准确率和专家差距。内部 Plain 控制菜单、工具和预算，整句重放控制候选与缓存。每个目标当前均待实测。",
               "下周先验证最小内核的语义一致性，再测候选 Oracle 和共享收益，达到条件才推进消融与锁测。")
    return deck


def notes_xml(template, slide):
    page = ET.fromstring(template)
    for shape in page.findall(".//p:sp", NS):
        placeholder = shape.find("p:nvSpPr/p:nvPr/p:ph", NS)
        if placeholder is None or placeholder.get("type") != "body":
            continue
        old = shape.find("p:txBody", NS)
        shape.remove(old)
        body = elem("p:txBody", shape)
        elem("a:bodyPr", body)
        elem("a:lstStyle", body)
        for note in slide.notes:
            paragraph(body, note, 11, slide.c["dk1"])
    return xml(page)


def build():
    report = REPORT.read_text(encoding="utf-8")
    with ZipFile(REF) as reference:
        style = get_theme(reference)
        deck = slides(style, report)
        assert len(deck) == 10
        types = ET.fromstring(reference.read("[Content_Types].xml"))
        pres = ET.fromstring(reference.read("ppt/presentation.xml"))
        size = pres.find("p:sldSz", NS)
        assert (int(size.get("cx")), int(size.get("cy"))) == (pt(960), pt(540))
        rels = ET.fromstring(reference.read("ppt/_rels/presentation.xml.rels"))
        root_rels = ET.fromstring(reference.read("_rels/.rels"))
        ids = pres.find("p:sldIdLst", NS)
        ids.clear()
        pres.remove(pres.find("p:custDataLst", NS))
        for relation in list(rels):
            if relation.get("Type").rsplit("/", 1)[-1] in ("slide", "tags"):
                rels.remove(relation)
        for relation in list(root_rels):
            if relation.get("Target") in ("docProps/thumbnail.jpeg", "docProps/custom.xml"):
                root_rels.remove(relation)

        def replaced(path):
            return (path.startswith(("ppt/slides/", "ppt/notesSlides/", "ppt/tags/"))
                    or path in ("docProps/custom.xml", "docProps/thumbnail.jpeg"))

        for entry in list(types):
            if replaced(entry.get("PartName", "").lstrip("/")):
                types.remove(entry)
        payload = {}
        for slide in deck:
            i = slide.number
            rid = f"rId{20+i}"
            elem("p:sldId", ids, id=255+i).set(q("r:id"), rid)
            elem("rel:Relationship", rels, Id=rid, Type=NS["r"] + "/slide",
                 Target=f"slides/slide{i}.xml")
            for path, kind in [(f"ppt/slides/slide{i}.xml", "slide"),
                               (f"ppt/notesSlides/notesSlide{i}.xml", "notesSlide")]:
                elem("ct:Override", types, PartName="/" + path,
                     ContentType=f"application/vnd.openxmlformats-officedocument.presentationml.{kind}+xml")
            payload[f"ppt/slides/slide{i}.xml"] = xml(slide.root)
            payload[f"ppt/notesSlides/notesSlide{i}.xml"] = notes_xml(
                reference.read("ppt/notesSlides/notesSlide1.xml"), slide)
            for directory, stem, target_stem in (("slides", "slide", "notesSlide"),
                                                 ("notesSlides", "notesSlide", "slide")):
                rel_template = reference.read(f"ppt/{directory}/_rels/{stem}1.xml.rels")
                payload[f"ppt/{directory}/_rels/{stem}{i}.xml.rels"] = rel_template.replace(
                    f"/{target_stem}1.xml".encode(), f"/{target_stem}{i}.xml".encode())
        payload.update({"[Content_Types].xml": xml(types), "ppt/presentation.xml": xml(pres),
                        "_rels/.rels": xml(root_rels), "ppt/_rels/presentation.xml.rels": xml(rels)})
        payload["docProps/app.xml"] = b"""<?xml version="1.0" encoding="UTF-8"?>
<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">
<Application>Microsoft PowerPoint</Application><PresentationFormat>On-screen Show (16:9)</PresentationFormat>
<Slides>10</Slides><Notes>10</Notes><HiddenSlides>0</HiddenSlides></Properties>"""
        payload["docProps/core.xml"] = """<?xml version="1.0" encoding="UTF-8"?>
<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
 xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>周度实验与 FactoContract</dc:title>
 <dc:subject>2026-12-11 课题组周会</dc:subject></cp:coreProperties>""".encode()
        for path in reference.namelist():
            if path not in payload and not path.endswith("/") and not replaced(path):
                payload[path] = reference.read(path)
        with ZipFile(OUTPUT, "w", compression=ZIP_DEFLATED, compresslevel=9) as output:
            for path, data in sorted(payload.items()):
                member = ZipInfo(path, (2026, 12, 11, 0, 0, 0))
                output.writestr(member, data, compress_type=ZIP_DEFLATED, compresslevel=9)
    print(OUTPUT)


if __name__ == "__main__":
    build()
