# -*- coding: utf-8 -*-
"""生成 Schema.org 落点总览图（SVG）。数据取自 out/schema_remap/report.md 与 remap.sqlite3。

用法（项目根目录）：
    .\\.venv\\Scripts\\python.exe tools\\make_schemaorg_map.py      # 写 docs/kg_schemaorg_map.svg

导出 PNG（用系统 Edge 无头截图，先写 .tmp/wrap.html 引用该 SVG）：
    msedge --headless=new --disable-gpu --hide-scrollbars --window-size=3520,4380
           --screenshot=docs\\kg_schemaorg_map.png file:///.../.tmp/wrap.html
"""

W, H = 1760, 2190
M = 80
CW = W - 2 * M

INK = "#16202B"
BODY = "#3B4854"
MUTED = "#7A8794"
HAIR = "#E4E8EE"
BG = "#F7F8FA"
CARD = "#FFFFFF"
CBORD = "#E3E8EF"

C_ENT = "#2B6CB0"
C_PRO = "#1F8A70"
C_ACT = "#D9622B"
C_OTH = "#8A94A0"
T_ENT = "#EAF1F8"
T_PRO = "#E4F2ED"
T_ACT = "#FBEEE6"
T_OTH = "#EFF1F4"

FONT = "'Microsoft YaHei UI','Microsoft YaHei','Noto Sans SC','Segoe UI',sans-serif"

out = []


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def rect(x, y, w, h, fill, stroke=None, rx=0, sw=1, extra=""):
    s = f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx}" fill="{fill}"'
    if stroke:
        s += f' stroke="{stroke}" stroke-width="{sw}"'
    if extra:
        s += " " + extra
    out.append(s + "/>")


def text(x, y, s, size=14, fill=BODY, weight=400, anchor="start", ls=0, op=None, style=""):
    a = f' text-anchor="{anchor}"' if anchor != "start" else ""
    l = f' letter-spacing="{ls}"' if ls else ""
    o = f' opacity="{op}"' if op is not None else ""
    out.append(
        f'<text x="{x:.1f}" y="{y:.1f}" font-family="{FONT}" font-size="{size}" fill="{fill}"'
        f' font-weight="{weight}"{a}{l}{o}{style}>{esc(s)}</text>'
    )


def hline(x1, x2, y, color=HAIR, sw=1):
    out.append(f'<line x1="{x1}" y1="{y}" x2="{x2}" y2="{y}" stroke="{color}" stroke-width="{sw}"/>')


def vline(x, y1, y2, color=HAIR, sw=1):
    out.append(f'<line x1="{x}" y1="{y1}" x2="{x}" y2="{y2}" stroke="{color}" stroke-width="{sw}"/>')


def barrow(x, y, label, bar_x, bar_w, count_x, value, vmax, color, bar_h=10):
    text(x, y + 4, label, 13.5, BODY, 500)
    rect(bar_x, y - bar_h / 2, bar_w, bar_h, "#EFF2F6", rx=bar_h / 2)
    length = max(4.0, bar_w * value / vmax)
    rect(bar_x, y - bar_h / 2, length, bar_h, color, rx=bar_h / 2)
    text(count_x, y + 4.5, f"{value:,}", 13, MUTED, 600, "end")


# ---------------------------------------------------------------- header
out.append(f'<rect x="0" y="0" width="{W}" height="{H}" fill="{BG}"/>')

text(M, 98, "KNOWLEDGE GRAPH  ×  SCHEMA.ORG  ｜  REMAP OVERVIEW", 11, MUTED, 600, ls=2.6)
text(M, 150, "新闻知识图谱的 Schema.org 落点", 54, INK, 700, ls=0.5)
text(
    M, 188,
    "旧图 10,760 个节点、13,346 条三元组重标之后：全部落在现成术语上，没有一个本地自造的类或谓词。",
    16.5, BODY, 400,
)

stats = [
    ("10,760", "节点（10,697 已标类）"),
    ("13,346", "三元组"),
    ("21", "实体类"),
    ("20", "Property"),
    ("12", "Action 类"),
]
sw = CW / len(stats)
for i, (v, lab) in enumerate(stats):
    x = M + i * sw
    if i:
        vline(x - 22, 226, 288, HAIR)
    text(x, 258, v, 31, INK, 700)
    text(x, 282, lab, 12.5, MUTED, 400)

hline(M, W - M, 310)

# ---------------------------------------------------------------- section 1
rect(M, 342, 9, 9, C_ACT, rx=2)
text(M + 20, 353, "01　属性怎么选：一条旧三元组走五道关", 19.5, INK, 600)
text(W - M, 351, "处置由模型判定，类名与方向由程序校验", 12.5, MUTED, 400, "end")

# left panel
PX, PY, PW, PH = M, 374, 900, 540
rect(PX, PY, PW, PH, CARD, CBORD, rx=16)

rows = [
    ("1", "谓词本身是一件事？",
     "边重化成动作节点，用 agent / object / result 等角色连两端，",
     "原谓词完整保留在动作节点的 name 上。", "6,455 个动作节点", C_ACT, T_ACT),
    ("2", "实体 ↔ 实体的关系？",
     "14 个方向性 Property 直接连边；方向相反时给 rev=true，",
     "由程序交换主语宾语，不把方向硬编码进谓词。", "4,458 条直接边", C_PRO, T_PRO),
    ("3", "实体 ↔ 字面值？",
     "alternateName / sameAs / startTime / endTime / datePublished",
     "这 5 个取值属性直接连值，不做反向。", "305 条直接边", C_PRO, T_PRO),
    ("4", "属性名 → 值？（规格 · 金额 · 比例 · 状态）",
     "additionalProperty 指向 PropertyValue 节点：",
     "旧谓词写进 name，原宾语写进 value，共生成 3 条边。", "74 个节点", C_ENT, T_ENT),
    ("5", "都不合适",
     "记为 other，不生成边，也不自造属性 —— 宁可丢边，不造词。",
     None, "2,054 条", C_OTH, T_OTH),
]

ry = 388
for num, title, l1, l2, chip, col, tint in rows:
    rect(PX + 12, ry, PW - 24, 96, "#FCFDFE", "#EDF0F4", rx=10)
    out.append(f'<circle cx="{PX + 44}" cy="{ry + 48}" r="15" fill="{tint}"/>')
    text(PX + 44, ry + 53, num, 13, col, 700, "middle")
    text(PX + 72, ry + 34, title, 15.5, INK, 600)
    text(PX + 72, ry + 58, l1, 12.8, BODY, 400)
    if l2:
        text(PX + 72, ry + 78, l2, 12.8, BODY, 400)
    chip_x, chip_w = PX + 610, 250
    rect(chip_x, ry + 26, chip_w, 44, tint, rx=22)
    text(chip_x + chip_w / 2, ry + 53, chip, 13.2, col, 700, "middle")
    ry += 106

# right panel: reification
RX, RPY, RPW = M + 930, 374, 670
rect(RX, RPY, RPW, 540, CARD, CBORD, rx=16)
text(RX + 30, RPY + 40, "动作节点重化 · 一个真实例子", 16, INK, 600)
text(RX + 30, RPY + 64, "原三元组：网易智企 —推出→ Agent Team", 12.5, MUTED, 400)

cx = RX + RPW / 2


def node(x, y, w, h, name, typ, col):
    rect(x, y, w, h, "#FCFDFE", CBORD, rx=9)
    text(x + w / 2, y + 26, name, 14.5, INK, 600, "middle")
    text(x + w / 2, y + 44, typ, 11, MUTED, 400, "middle")


def arrow(x, y1, y2, label):
    out.append(
        f'<line x1="{x}" y1="{y1}" x2="{x}" y2="{y2 - 7}" stroke="#C4CCD6" stroke-width="1.4" '
        f'marker-end="url(#arw)"/>'
    )
    text(x + 9, (y1 + y2) / 2 + 4, label, 11.5, MUTED, 600, ls=0.4)


node(cx - 150, RPY + 86, 300, 56, "网易智企", "schema:Corporation", C_ENT)
arrow(cx, RPY + 142, RPY + 176, "agent")
rect(cx - 168, RPY + 176, 336, 92, "#FFF9F4", "#F3C9AE", rx=10)
text(cx - 148, RPY + 200, "动作节点", 10.5, C_ACT, 700, ls=1.2)
text(cx - 148, RPY + 226, "schema:CreateAction", 14.5, C_ACT, 700)
text(cx - 148, RPY + 250, 'name = "推出"  ←  原谓词原样保留', 11.5, "#8A5A3C", 400)
arrow(cx, RPY + 268, RPY + 302, "result")
node(cx - 150, RPY + 302, 300, 56, "Agent Team", "schema:SoftwareApplication", C_ENT)

text(RX + 30, RPY + 396, "6,006 个动作节点接 2 条角色边，449 个接 1 条，平均 2.0 条；", 12.2, BODY, 400)
text(RX + 30, RPY + 416, "每条边都带 triple_id，可回到原文章与原文引句。", 12.2, BODY, 400)

roles = [("agent", 4980), ("object", 4767), ("result", 1560), ("participant", 1396), ("provider", 207)]
text(RX + 30, RPY + 452, "五个角色属性的出现次数", 12, MUTED, 600)
for i, (name, n) in enumerate(roles):
    px = RX + 30 + (i % 3) * 208
    py = RPY + 464 + (i // 3) * 40
    rect(px, py, 196, 32, T_ACT, rx=8)
    text(px + 12, py + 21, name, 11.8, C_ACT, 600)
    text(px + 184, py + 21, f"{n:,}", 11.8, C_ACT, 700, "end")

# ---------------------------------------------------------------- section 2
SY = 990
rect(M, SY - 32, 9, 9, C_ACT, rx=2)
text(M + 20, SY - 21, "02　特别说 Action：12 个类，都是 Schema.org 现成的", 19.5, INK, 600)
text(W - M, SY - 23, "条数 = 归入该类的旧三元组条数", 12.5, MUTED, 400, "end")

rect(M, SY, CW, 356, CARD, CBORD, rx=16)
text(M + 30, SY + 32, "动作类分布", 13, MUTED, 600)
text(M + 30, SY + 52, "前 5 类占 74.7%：新闻里最常见的是「做出来 / 用起来 / 说出来 / 合作」；"
                      "「说不清是哪一种」时用上位类 Action 兜底，不硬塞。", 12.2, BODY, 400)

actions = [
    ("CreateAction", 1369), ("UseAction", 973), ("CommunicateAction", 895),
    ("InteractAction", 857), ("Action", 729), ("UpdateAction", 427),
    ("OrganizeAction", 371), ("AssessAction", 300), ("TradeAction", 293),
    ("ControlAction", 139), ("JoinAction", 66), ("ReplaceAction", 36),
]
vmax = 1369
for i, (name, n) in enumerate(actions):
    col = i // 6
    row = i % 6
    x = M + 30 + col * 780
    y = SY + 92 + row * 45
    barrow(x, y, name, x + 150, 494, x + 700, n, vmax, C_ACT if n >= 300 else "#E79566")

text(M + 30, SY + 344, "Action 是上位类，仅当其他具体类都不合适时使用；原谓词（如「存储」「带来全新选择」）"
                       "同样写入 name，不丢信息。", 12, MUTED, 400)

# ---------------------------------------------------------------- section 3
TY = 1420
rect(M, TY - 32, 9, 9, C_ENT, rx=2)
text(M + 20, TY - 21, "03　用了哪些类与属性：21 个实体类 · 20 个 Property", 19.5, INK, 600)
text(W - M, TY - 23, "条形长度按数量线性缩放；数值很小的项仍标出准确数", 12.5, MUTED, 400, "end")

# entity panel
EPX, EPW = M, 780
rect(EPX, TY, EPW, 600, CARD, CBORD, rx=16)
text(EPX + 30, TY + 34, "实体类（节点数）", 13, MUTED, 600)
text(EPX + 30, TY + 54, "21 种全部来自 Schema.org，无「其他」类；没有合适类就留空（63 个）", 11.8, BODY, 400)

entities = [
    ("DefinedTerm", 3744), ("Person", 1052), ("Product", 880), ("Organization", 724),
    ("SoftwareApplication", 681), ("Corporation", 674), ("ProductModel", 453),
    ("AdministrativeArea", 431), ("Event", 349), ("GovernmentOrganization", 294),
    ("CreativeWork", 251), ("CivicStructure", 236), ("Place", 235), ("Service", 169),
    ("Project", 164), ("EducationalOrganization", 161), ("NewsMediaOrganization", 91),
    ("Legislation", 41), ("QuantitativeValue", 39), ("ResearchProject", 15),
    ("FinancialProduct", 13),
]
evmax = 3744
for i, (name, n) in enumerate(entities):
    y = TY + 86 + i * 25
    barrow(EPX + 30, y, name, EPX + 210, 470, EPX + 750, n, evmax, C_ENT, bar_h=9)

# property panel
PPX, PPW = M + 820, 780
rect(PPX, TY, PPW, 600, CARD, CBORD, rx=16)
text(PPX + 30, TY + 34, "Property（条数）", 13, MUTED, 600)
text(PPX + 30, TY + 54, "统一词表，不分「数据属性 / 对象关系」；方向按 schema.org 定义", 11.8, BODY, 400)

props = [
    ("hasPart", 1181), ("worksFor", 998), ("location", 987), ("about", 362),
    ("alternateName", 278), ("knowsAbout", 217), ("isBasedOn", 171), ("memberOf", 122),
    ("parentOrganization", 109), ("owns", 104), ("additionalProperty", 74),
    ("provider", 58), ("creator", 50), ("manufacturer", 48), ("mentions", 29),
    ("publisher", 22), ("sameAs", 14), ("startTime", 7), ("datePublished", 5),
    ("endTime", 1),
]
pvmax = 1181
for i, (name, n) in enumerate(props):
    y = TY + 86 + i * 25
    col = C_PRO
    if name == "additionalProperty":
        col = C_ENT
    barrow(PPX + 30, y, name, PPX + 186, 508, PPX + 750, n, pvmax, col, bar_h=9)

# ---------------------------------------------------------------- footer
FY = 2064
rect(M, FY, CW, 96, "#FFFFFF", CBORD, rx=14)
rules = [
    ("只用现成术语", "属性不分类：worksFor 与 alternateName 同属 Property。"),
    ("方向照定义来", "反了才 rev=true，由程序换主语宾语。"),
    ("宁缺不造", "没有合适的词就记 other，不生成边。"),
]
rw = (CW - 60) / 3
for i, (t, d) in enumerate(rules):
    x = M + 30 + i * rw
    if i:
        vline(x - 18, FY + 24, FY + 72, HAIR)
    text(x, FY + 40, f"铁律 {i + 1}", 10.5, C_ACT, 700, ls=1.2)
    text(x, FY + 62, t, 14, INK, 600)
    text(x, FY + 82, d, 11.5, MUTED, 400)

svg = [
    f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">',
    '<defs><marker id="arw" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto">'
    '<path d="M 0 0 L 10 5 L 0 10 z" fill="#C4CCD6"/></marker></defs>',
]
svg.extend(out)
svg.append("</svg>")

with open("docs/kg_schemaorg_map.svg", "w", encoding="utf-8") as f:
    f.write("\n".join(svg))
print("written", W, H)
