r"""生成《初期答辩》PPT：基于《初期答辩_PPT讲稿.md》10 页内容。

运行：py -3.14 tools/build_ppt.py
输出：初期答辩_舒逸然.pptx（16:9，含每页口播备注）
"""

from __future__ import annotations

import re
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "初期答辩_PPT讲稿.md"
OUT = ROOT / "初期答辩_舒逸然.pptx"

# ---------- 配色 ----------
BG = RGBColor(0xF6, 0xF8, 0xFC)
NAVY = RGBColor(0x10, 0x2A, 0x43)
NAVY2 = RGBColor(0x1B, 0x3A, 0x57)
TEAL = RGBColor(0x0E, 0x9A, 0xA7)
TEAL_L = RGBColor(0xE3, 0xF5, 0xF5)
CORAL = RGBColor(0xE7, 0x6F, 0x51)
CORAL_L = RGBColor(0xFD, 0xEC, 0xE7)
AMBER = RGBColor(0xE9, 0xA8, 0x3C)
TEXT = RGBColor(0x24, 0x3B, 0x53)
MUTED = RGBColor(0x62, 0x7D, 0x98)
BORDER = RGBColor(0xD9, 0xE2, 0xEC)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
CODE_BG = RGBColor(0x0F, 0x22, 0x38)
CODE_FG = RGBColor(0xE6, 0xF1, 0xFF)
CODE_KEY = RGBColor(0x7E, 0xE0, 0xD8)
CODE_DIM = RGBColor(0x8F, 0xB0, 0xC8)

CN_FONT = "Microsoft YaHei"
CODE_FONT = "Consolas"

prs = Presentation()
prs.slide_width = Inches(13.333)
prs.slide_height = Inches(7.5)
BLANK = prs.slide_layouts[6]


def rgb(hexstr: str) -> RGBColor:
    h = hexstr.lstrip("#")
    return RGBColor(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def set_font(run, name=CN_FONT, size=14, bold=False, color=TEXT, italic=False):
    run.font.name = name
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.italic = italic
    run.font.color.rgb = color
    rPr = run._r.get_or_add_rPr()
    ea = rPr.find(qn("a:ea"))
    if ea is None:
        ea = rPr.makeelement(qn("a:ea"), {})
        rPr.append(ea)
    ea.set("typeface", name)


def rect(slide, x, y, w, h, fill=WHITE, line=None, rounded=False, radius=0.08):
    shape_type = MSO_SHAPE.ROUNDED_RECTANGLE if rounded else MSO_SHAPE.RECTANGLE
    shp = slide.shapes.add_shape(shape_type, Inches(x), Inches(y), Inches(w), Inches(h))
    if rounded:
        try:
            shp.adjustments[0] = radius
        except Exception:
            pass
    if fill is None:
        shp.fill.background()
    else:
        shp.fill.solid()
        shp.fill.fore_color.rgb = fill
    if line is None:
        shp.line.fill.background()
    else:
        shp.line.color.rgb = line
        shp.line.width = Pt(1)
    shp.shadow.inherit = False
    return shp


def textbox(slide, x, y, w, h, text="", size=14, bold=False, color=TEXT,
            font=CN_FONT, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP,
            line_spacing=1.25, margin=0.0):
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = Inches(margin)
    tf.margin_top = tf.margin_bottom = Inches(margin)
    tf.vertical_anchor = anchor
    if text:
        p = tf.paragraphs[0]
        p.alignment = align
        p.line_spacing = line_spacing
        r = p.add_run()
        r.text = text
        set_font(r, font, size, bold, color)
    return tb


def paragraph(tf, text, size=14, color=TEXT, bold=False, bullet=None,
              space_after=6, space_before=0, line_spacing=1.25, font=CN_FONT,
              level=0):
    p = tf.paragraphs[0] if (len(tf.paragraphs) == 1 and not tf.paragraphs[0].runs) else tf.add_paragraph()
    p.space_after = Pt(space_after)
    p.space_before = Pt(space_before)
    p.line_spacing = line_spacing
    p.level = level
    if bullet:
        rb = p.add_run()
        rb.text = bullet + "  "
        set_font(rb, font, size, True, TEAL)
    r = p.add_run()
    r.text = text
    set_font(r, font, size, bold, color)
    return p


def rich_text(slide, x, y, w, h, lines, size=14, line_spacing=1.3, space_after=8):
    """lines: list of (text, bold, color, bullet_or_None)"""
    tb = textbox(slide, x, y, w, h)
    tf = tb.text_frame
    for item in lines:
        txt = item[0]
        bold = item[1] if len(item) > 1 else False
        color = item[2] if len(item) > 2 else TEXT
        bullet = item[3] if len(item) > 3 else None
        paragraph(tf, txt, size=size, color=color, bold=bold, bullet=bullet,
                  space_after=space_after, line_spacing=line_spacing)
    return tb


def code_panel(slide, x, y, w, h, code, title="", size=11.5):
    rect(slide, x, y, w, h, CODE_BG, rounded=True, radius=0.04)
    # 顶部小圆点装饰
    for i, c in enumerate((CORAL, AMBER, TEAL)):
        dot = slide.shapes.add_shape(MSO_SHAPE.OVAL, Inches(x + 0.18 + i * 0.18),
                                     Inches(y + 0.14), Inches(0.09), Inches(0.09))
        dot.fill.solid()
        dot.fill.fore_color.rgb = c
        dot.line.fill.background()
    if title:
        textbox(slide, x + 0.72, y + 0.09, w - 0.9, 0.24, title, size=9.5,
                color=CODE_DIM, font=CODE_FONT)
    lines = code.strip("\n").split("\n")
    tb = textbox(slide, x + 0.2, y + 0.38, w - 0.36, h - 0.48)
    tf = tb.text_frame
    for i, ln in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.space_after = Pt(1.5)
        p.line_spacing = 1.15
        r = p.add_run()
        r.text = ln if ln.strip() else " "
        stripped = ln.lstrip()
        if stripped.startswith("#") or stripped.startswith("//"):
            col = CODE_DIM
        elif re.match(r"^(def |class |return |if |else:|for )", stripped):
            col = CODE_KEY
        else:
            col = CODE_FG
        set_font(r, CODE_FONT, size, False, col)
    return tb


def styled_table(slide, x, y, w, h, headers, rows, col_widths=None,
                 header_size=12, body_size=11.5):
    shape = slide.shapes.add_table(len(rows) + 1, len(headers),
                                   Inches(x), Inches(y), Inches(w), Inches(h))
    tbl = shape.table
    if col_widths:
        for i, cw in enumerate(col_widths):
            tbl.columns[i].width = Inches(cw)
    for j, hd in enumerate(headers):
        cell = tbl.cell(0, j)
        cell.fill.solid()
        cell.fill.fore_color.rgb = NAVY
        cell.vertical_anchor = MSO_ANCHOR.MIDDLE
        cell.margin_left = cell.margin_right = Inches(0.12)
        cell.margin_top = cell.margin_bottom = Inches(0.04)
        p = cell.text_frame.paragraphs[0]
        p.alignment = PP_ALIGN.LEFT
        r = p.add_run()
        r.text = hd
        set_font(r, CN_FONT, header_size, True, WHITE)
    for i, row in enumerate(rows):
        for j, val in enumerate(row):
            cell = tbl.cell(i + 1, j)
            cell.fill.solid()
            cell.fill.fore_color.rgb = WHITE if i % 2 == 0 else RGBColor(0xEE, 0xF3, 0xF8)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            cell.margin_left = cell.margin_right = Inches(0.12)
            cell.margin_top = cell.margin_bottom = Inches(0.04)
            p = cell.text_frame.paragraphs[0]
            p.alignment = PP_ALIGN.LEFT
            p.line_spacing = 1.15
            r = p.add_run()
            r.text = str(val)
            set_font(r, CN_FONT, body_size, j == 0, TEXT if j else NAVY)
    return shape


def header(slide, num: int, title: str, tag: str = ""):
    rect(slide, 0, 0, 13.333, 7.5, BG)
    rect(slide, 0, 0, 13.333, 0.10, TEAL)
    # 左侧页码块
    rect(slide, 0.55, 0.42, 0.62, 0.62, TEAL, rounded=True, radius=0.16)
    textbox(slide, 0.55, 0.42, 0.62, 0.62, f"{num:02d}", size=20, bold=True,
            color=WHITE, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
    textbox(slide, 1.36, 0.36, 10.8, 0.42, title, size=25, bold=True, color=NAVY)
    if tag:
        textbox(slide, 1.38, 0.84, 10.8, 0.28, tag, size=11.5, color=MUTED)
    rect(slide, 1.36, 1.20, 11.4, 0.025, BORDER)
    # footer
    rect(slide, 0.55, 7.08, 12.23, 0.012, BORDER)
    textbox(slide, 0.55, 7.12, 8, 0.24, "舒逸然 · 2023090913007 · 基于三维语义地图的视障人士室内目标导航智能体",
            size=9, color=MUTED)
    textbox(slide, 11.8, 7.12, 1.0, 0.24, f"{num} / 10", size=9, color=MUTED,
            align=PP_ALIGN.RIGHT)


def card(slide, x, y, w, h, title, accent=TEAL, bg=WHITE):
    rect(slide, x, y, w, h, bg, BORDER, rounded=True, radius=0.05)
    rect(slide, x, y, 0.08, h, accent)
    textbox(slide, x + 0.26, y + 0.16, w - 0.45, 0.34, title, size=15, bold=True, color=NAVY)


def notes(slide, text: str):
    slide.notes_slide.notes_text_frame.text = text.strip()


# =========================================================
# 第 1 页｜封面
# =========================================================
s = prs.slides.add_slide(BLANK)
rect(s, 0, 0, 13.333, 7.5, NAVY)
# 右侧装饰几何
rect(s, 9.9, 0, 3.433, 7.5, NAVY2)
rect(s, 10.35, 1.05, 2.5, 2.5, None, TEAL, rounded=True, radius=0.12)
rect(s, 10.8, 1.5, 2.5, 2.5, None, RGBColor(0x2E, 0x5E, 0x7A), rounded=True, radius=0.12)
for i, (yy, label) in enumerate([(2.1, "摄像头取帧"), (3.05, "本地建图"), (4.0, "语音带路"), (4.95, "危险告警")]):
    rect(s, 10.2, yy, 2.55, 0.72, RGBColor(0x16, 0x3B, 0x57), rounded=True, radius=0.1)
    rect(s, 10.2, yy, 0.07, 0.72, TEAL if i % 2 == 0 else CORAL)
    textbox(s, 10.45, yy, 2.2, 0.72, label, size=13, bold=True, color=WHITE,
            anchor=MSO_ANCHOR.MIDDLE)

rect(s, 0.85, 1.35, 0.12, 1.0, TEAL)
textbox(s, 1.15, 1.25, 8.5, 0.34, "本科毕业设计 · 初期阶段汇报（第 8 周）",
        size=13, bold=True, color=CODE_KEY)
textbox(s, 1.12, 1.85, 8.7, 2.0,
        "基于三维语义地图的\n视障人士室内目标导航智能体",
        size=34, bold=True, color=WHITE, line_spacing=1.28)
textbox(s, 1.15, 4.18, 8.4, 0.7,
        "手机摄像头边走边建语义地图，用语音带路并主动报危险",
        size=15, color=RGBColor(0xB8, 0xD0, 0xE0))
rect(s, 1.15, 5.15, 7.8, 0.02, RGBColor(0x2E, 0x5E, 0x7A))
textbox(s, 1.15, 5.4, 8.0, 0.9,
        "电子科技大学 · 信息与软件工程学院\n舒逸然　2023090913007　2026 年 12 月 27 日",
        size=12.5, color=RGBColor(0xD0, 0xE2, 0xEE), line_spacing=1.5)
notes(s, "各位老师好，我是舒逸然。今天主要汇报前 8 周已经完成的工作和后面的计划。我的题目是《基于三维语义地图的视障人士室内目标导航智能体》，"
         "简单说就是：手机摄像头朝前看，边走边记室内语义地图，用语音给视障用户带路和报危险。")

# =========================================================
# 第 2 页｜为什么要做这个
# =========================================================
s = prs.slides.add_slide(BLANK)
header(s, 2, "为什么要做这个", "现有工具能「看一眼」，但帮不了「走过去」")
styled_table(s, 0.7, 1.5, 11.9, 2.6,
             ["现状", "问题"],
             [["Seeing AI、Lookout 等辅助 App", "拍一张描述一句，不记路，也不能带路"],
              ["白杖 + GPS", "白杖只探近身，GPS 室内失效"],
              ["手机本身", "算力和电量有限，不能每帧跑大模型"]],
             col_widths=[4.6, 7.3], header_size=13, body_size=13)
card(s, 0.7, 4.42, 11.9, 2.3, "本课题的做法", TEAL)
rich_text(s, 0.98, 4.92, 11.3, 1.6, [
    ("手机后置摄像头取帧", True, NAVY, "1"),
    ("本地增量建语义地图，按需调用云端视觉模型", True, NAVY, "2"),
    ("语音问答 + 语音带路，危险主动提醒", True, NAVY, "3"),
], size=14.5, space_after=10)
notes(s, "现有 App 能帮视障人士“看一眼”，但帮不了“走过去”。我想补上空间记忆和语音导航。"
         "另外手机跑不动逐帧大模型，所以缓存和按需分析是必须做的，不是可选优化。")

# =========================================================
# 第 3 页｜两篇参考论文
# =========================================================
s = prs.slides.add_slide(BLANK)
header(s, 3, "两篇参考论文：只借思路，不复现", "重型模型链路（SAM / CLIP / RTAB-Map）本科阶段不上")
card(s, 0.7, 1.5, 5.8, 5.15, "ConceptGraphs（ICRA 2024）", TEAL)
rich_text(s, 0.96, 2.08, 5.3, 4.3, [
    ("做法：SAM + CLIP + LLaVA 把 RGB-D 做成带对象描述和关系的 3D 场景图", False, TEXT, "•"),
    ("数字：节点标签精度约 0.71，关系边约 0.88", False, TEXT, "•"),
    ("借鉴：每个物体节点带语义和坐标，不存成纯点云", True, TEAL, "→"),
    ("不做：不部署分割、特征与描述生成模型", False, MUTED, "×"),
], size=13, space_after=14)
card(s, 6.83, 1.5, 5.8, 5.15, "语义区 3D 地图管理（arXiv 2025.12）", CORAL)
rich_text(s, 7.09, 2.08, 5.3, 4.3, [
    ("做法：按「大厅/走廊/病房」分块管关键帧，只加载当前及相邻区", False, TEXT, "•"),
    ("数字：医院仿真加载/卸载次数从约 520/700 降到 80/70", False, TEXT, "•"),
    ("借鉴：按语义区分块缓存，语义区顺带当导航图节点", True, CORAL, "→"),
    ("不做：不实现 RTAB-Map 调度", False, MUTED, "×"),
], size=13, space_after=14)
notes(s, "这两篇的系统都挺重，要跑 SAM、CLIP、RTAB-Map，本科阶段复现不现实。"
         "我只取了两个思想：对象节点带语义、地图按语义区组织。不训练模型。")

# =========================================================
# 第 4 页｜技术栈与端云分工
# =========================================================
s = prs.slides.add_slide(BLANK)
header(s, 4, "技术栈与端云分工", "学长建议：整张地图传网络会卡 → 地图留本地，云端只发命令")
# 技术栈条
rect(s, 0.7, 1.42, 11.9, 0.82, WHITE, BORDER, rounded=True, radius=0.06)
textbox(s, 0.95, 1.52, 1.4, 0.28, "技术栈", size=11, bold=True, color=TEAL)
textbox(s, 0.95, 1.82, 11.4, 0.34,
        "Python 3.14 标准库（12 模块）  ·  OpenAI 兼容 VLM（qwen-vl-max-latest）  ·  Pillow 可选  ·  unittest / python-docx",
        size=12.5, bold=True, color=NAVY)
textbox(s, 0.95, 2.06, 11.4, 0.24, "没有 PyTorch、OpenCV、ROS、SLAM；不训练模型",
        size=10.5, color=MUTED)

code_panel(s, 0.7, 2.46, 6.25, 3.45, """
# src/bishe/map_engine.py —— 发给云端只有这些
def compact_context(self, zone_name=""):
    return {
        "zone": zone_name,
        "build_radius_m": self.build_radius,  # 3m 起步，最多 8m
        "nearby": [it[1] for it in items[:8]] # 旧摘要≤8条，不限制本帧识别
    }
""", title="compact_context()", size=11.5)

card(s, 7.2, 2.46, 5.4, 3.45, "端云怎么分", TEAL)
rich_text(s, 7.48, 3.04, 4.9, 2.7, [
    ("云端只看：当前帧 + ≤8 条已知摘要 + 建图半径", False, TEXT, "↗"),
    ("云端只回：UPSERT / REPORT_DYNAMIC 短命令", False, TEXT, "↙"),
    ("本地做：坐标换算、去重、分级、JSON 保存", True, NAVY, "●"),
    ("完整地图始终不出手机", True, CORAL, "●"),
], size=13, space_after=14)
# 底部流程条
rect(s, 0.7, 6.12, 11.9, 0.62, TEAL_L, rounded=True, radius=0.08)
textbox(s, 0.95, 6.12, 11.4, 0.62,
        "渐进建图半径：3 m 起步  →  每分析一帧 +1 m  →  跨语义区 +2 m  →  上限 8 m",
        size=13, bold=True, color=NAVY, anchor=MSO_ANCHOR.MIDDLE, align=PP_ALIGN.CENTER)
notes(s, "这一页是架构上最关键的改动。按学长建议把地图和 AI 拆开：云端看一帧、给短命令，本地执行建图。"
         "8 条上限只约束“已记在地图里的旧摘要”，不是一帧最多识别 8 个物体，也不是地图容量。"
         "摘要按危险优先、其余由近到远挑，复杂场景下危险不会挤掉；建图半径从 3 米逐步扩到 8 米，避免一次传大包。")

# =========================================================
# 第 5 页｜已完成 ①
# =========================================================
s = prs.slides.add_slide(BLANK)
header(s, 5, "已完成 ①：变化检测、分级刷新、中位融合", "先把「要不要调大模型」和「单次误识别」两个问题解决")
code_panel(s, 0.7, 1.5, 6.25, 2.55, """
# src/bishe/refresh.py —— 每帧先做毫秒级廉价检测
change = detector.compare(prev_sig, curr_sig)
# 16×16 灰度差分 + 8×8 dHash
should, reasons = scheduler.should_analyze(frame_idx, change, zone_name)
# 换区 / 变化比 ≥0.15 / 到达分级周期 → 才调大模型
""", title="refresh.py", size=11)
code_panel(s, 0.7, 4.25, 6.25, 2.45, """
# src/bishe/semantic_map.py —— 最近 5 次坐标中位融合
recent = obj.position_samples[-5:]
obj.map_position = Vec3(
    sorted(p.x for p in recent)[len(recent)//2],
    sorted(p.y for p in recent)[len(recent)//2], map_pos.z)
""", title="semantic_map.py", size=11)
card(s, 7.2, 1.5, 5.4, 5.2, "配套规则", TEAL)
rich_text(s, 7.48, 2.1, 4.9, 4.4, [
    ("静态 30 帧复核、半静态 6 帧", False, TEXT, "•"),
    ("动态只留当前帧，不入长期蓝图", False, TEXT, "•"),
    ("位移 >0.35 m 或缺失即降级；连续 ≥5 次一致升为 static", False, TEXT, "•"),
    ("危险标记只增不减", True, CORAL, "•"),
    ("同名远距语义区不误并", False, TEXT, "•"),
], size=13, space_after=15)
notes(s, "逐帧检测不能省，但逐帧调模型手机扛不住。所以每帧先做灰度差分和感知哈希，"
         "只有确实变化大或到了复核周期才请云端看。建图时又加了中位融合，一次误识别不会把已经稳定的物体拖走。")

# =========================================================
# 第 6 页｜已完成 ②
# =========================================================
s = prs.slides.add_slide(BLANK)
header(s, 6, "已完成 ②：位姿换算与语音导航", "地图存地图坐标，问答按「此刻朝向」投影回来")
code_panel(s, 0.7, 1.5, 6.25, 2.5, """
# src/bishe/localization.py
map_pos = pose.position + rotate(obs_angle) * DISTANCE_METERS[level]
# near=0.8m, mid=2.5m, far=5.5m（单目粗略估计）

# 查询时反向投影 → 左前方 / 右侧 / 正前方……
""", title="localization.py", size=11)
card(s, 7.2, 1.5, 5.4, 2.5, "导航怎么来", TEAL)
rich_text(s, 7.48, 2.08, 4.9, 1.75, [
    ("走从一个语义区到另一个 → 自动记一条连通边", False, TEXT, "•"),
    ("A* 求区序列，按当前朝向出「左/右/向后转约 X 米」", False, TEXT, "•"),
    ("用户端只听语音，不报坐标、不做屏幕地图", True, NAVY, "•"),
], size=12.5, space_after=10)
code_panel(s, 0.7, 4.26, 11.9, 2.42, """
[用户] 我在哪，朝向哪里？
[回答] 您现在位于主走廊，面朝东北方向
[用户] 带我去洗手间
[回答] 前往洗手间，注意沿途有楼梯、玻璃门，向后转约4.9米；右转约4.4米；到达洗手间附近
[行走中] 继续向后方走约5.2米
""", title="实际语音输出", size=12)
notes(s, "地图是给导航用的，所以重点是坐标换算。观测时按当时的朝向反算成地图坐标，"
         "回答时再按现在的朝向换算回来。这样用户转了身、走了几步，“电梯在正前方”会自动变成“在右侧”。"
         "区域连通边也是用户走出来的，A* 直接拿它算路。")

# =========================================================
# 第 7 页｜已完成 ③
# =========================================================
s = prs.slides.add_slide(BLANK)
header(s, 7, "已完成 ③：冷启动探索与告警去重", "空地图时不回答「没找到」，也不编造路线")
code_panel(s, 0.7, 1.5, 6.25, 2.35, """
# src/bishe/agent.py —— 目标未入图 → 进入探索模式
plan = self.engine.plan_to(target, self.current_zone_id)
if plan.success:
    return plan
self._last_exploration = target
# 每帧边走边看边建图，命中即切路径导航
""", title="agent.py", size=11)
code_panel(s, 0.7, 4.05, 6.25, 2.6, """
# src/bishe/dialogue.py —— 同一危险目标 6 帧冷却
if msg.kind == "safety_alert" and \\
   self._frame_idx - self._last_alert_frame.get(k, -999) < self.alert_cooldown:
    return  # 不重复刷屏
""", title="dialogue.py", size=11)
card(s, 7.2, 1.5, 5.4, 5.15, "实际语音输出", CORAL)
rich_text(s, 7.48, 2.1, 4.9, 4.35, [
    ("[用户] 带我去洗手间（空地图）", True, NAVY, ""),
    ("「地图还在建立中，暂时没看到洗手间。请先沿当前主走廊缓慢前行并留意标识，我正边走边记录」", False, TEXT, "→"),
    ("…… 走到目标入图 ……", False, MUTED, ""),
    ("「已找到洗手间，前往洗手间，右转约2.5米；到达洗手间附近」", True, TEAL, "→"),
], size=12.5, space_after=14)
notes(s, "这是后半段补的一个实际问题：一开始没地图怎么办。现在的做法是先在当帧找目标线索，"
         "找不到就给保守的探索引导，边走边建图，一旦目标进图就自动切回路径规划，不编造路线。"
         "另外危险告警加了冷却，同一个障碍不会连续几帧反复播报。")

# =========================================================
# 第 8 页｜验证结果
# =========================================================
s = prs.slides.add_slide(BLANK)
header(s, 8, "验证结果", "离线单元测试 + 演示脚本 + 真值模拟器评测")
# 指标卡片
metrics = [("52", "单元测试全部通过", TEAL), ("3", "演示脚本跑通", NAVY),
           ("1.0", "识别 / 告警 / 导航成功率", CORAL), ("0.9", "静止连拍缓存命中率", AMBER)]
for i, (val, lab, col) in enumerate(metrics):
    x = 0.7 + i * 3.05
    rect(s, x, 1.48, 2.85, 1.38, WHITE, BORDER, rounded=True, radius=0.06)
    rect(s, x, 1.48, 2.85, 0.08, col)
    textbox(s, x, 1.68, 2.85, 0.6, val, size=28, bold=True, color=col,
            align=PP_ALIGN.CENTER)
    textbox(s, x, 2.30, 2.85, 0.42, lab, size=10.5, color=TEXT,
            align=PP_ALIGN.CENTER)

code_panel(s, 0.7, 3.08, 7.15, 3.62, """
$ py -3.14 -m unittest discover -s tests
Ran 52 tests in 0.017s — OK

$ py -3.14 tools/evaluate.py        # 4 帧医院行走基准
semantic_precision        1.0      hazard_recall            1.0
semantic_recall           1.0      navigation_success_rate  1.0
stationary_cache_hit_rate 0.9      max_context_objects      3 (≤8)
cold_start_to_navigation  True
""", title="终端输出", size=11.5)
card(s, 8.1, 3.08, 4.5, 3.62, "说明", TEAL)
rich_text(s, 8.38, 3.68, 4.0, 2.8, [
    ("22 个 Python 文件编译通过", False, TEXT, "•"),
    ("文档：需求分析与详细设计、初期报告 Word", False, TEXT, "•"),
    ("评测用的是标注真值模拟器，验证算法链路与指标口径，不是真实图片结果", True, CORAL, "•"),
], size=12.5, space_after=14)
notes(s, "目前所有验证都在离线环境下完成：52 个单元测试覆盖位姿换算、分级刷新、中位融合、"
         "告警冷却、冷启动切换等；离线评测脚本把精确率、召回率、缓存命中、导航成功率都跑了一遍。"
         "要说明的是，这些数是真值模拟器给的，真实图片上的指标得等下一阶段测。")

# =========================================================
# 第 9 页｜指标与安全边界
# =========================================================
s = prs.slides.add_slide(BLANK)
header(s, 9, "指标与安全边界", "指标照着真实测试设计，现在还没在真实图片上验")
styled_table(s, 0.7, 1.5, 11.9, 3.5,
             ["指标", "目标", "测法"],
             [["常见目标识别准确率", "≥ 80%", "≥100 张真实室内图片，人工标注"],
              ["危险告警召回率", "≥ 90%", "危险场景集统计"],
              ["缓存命中帧比例", "≥ 60%", "连续行走视频帧，未调模型的比例"],
              ["缓存问答响应", "≤ 0.5 s", "本地查蓝图计时（不含 ASR/TTS）"],
              ["导航语音指令正确率", "≥ 80%", "≥20 条指令人工核对"]],
             col_widths=[4.2, 2.2, 5.5], header_size=12.5, body_size=12)
rect(s, 0.7, 5.28, 11.9, 1.42, CORAL_L, rounded=True, radius=0.05)
rect(s, 0.7, 5.28, 0.08, 1.42, CORAL)
textbox(s, 1.0, 5.42, 11.3, 0.32, "安全边界", size=14, bold=True, color=CORAL)
textbox(s, 1.0, 5.82, 11.3, 0.72,
        "单目只给近 / 中 / 远粗略等级；定位靠计步 + 航向，不做厘米级 SLAM；不自动避障，只作辅助工具，不能替代盲杖。",
        size=13, color=TEXT)
notes(s, "指标是照着后面真实测试设计的，现在还没在真实图片上验证。"
         "安全上把话说清楚：单目测距不准，我们只报粗略远近，也不做自动避障，定位是辅助级。")

# =========================================================
# 第 10 页｜未来方向
# =========================================================
s = prs.slides.add_slide(BLANK)
header(s, 10, "未来方向（第 9–20 周）", "从离线原型走到真实图片与手机真机")
styled_table(s, 0.7, 1.5, 11.9, 4.35,
             ["周次", "要做的事", "要加的技术"],
             [["9–10", "真实图片接入，跑通多模态 API", "≥100 张室内图标注、VISION_API_KEY 实测、提示词调优"],
              ["11–12", "Android 端与算法联调", "Kotlin、CameraX 取帧、系统 ASR/TTS、IMU 计步航向"],
              ["13–14", "场景实测与中期检查", "≥20 条语音指令、危险场景集、指标统计"],
              ["15–16", "性能优化", "主线程缩略图差分耗时、端侧轻量危险预筛（可选 YOLO/MobileNet）"],
              ["17–20", "论文与答辩", "初稿、修改、定稿、真机演示"]],
             col_widths=[1.4, 4.4, 6.1], header_size=12.5, body_size=12)
rect(s, 0.7, 6.08, 11.9, 0.65, TEAL_L, rounded=True, radius=0.08)
textbox(s, 0.95, 6.08, 11.4, 0.65,
        "当下最要紧：① 真实图片上看识别率和稳定性分级；② 接通 CameraX / 语音 / IMU 做真机演示",
        size=12.5, bold=True, color=NAVY, anchor=MSO_ANCHOR.MIDDLE, align=PP_ALIGN.CENTER)
notes(s, "前 8 周主要是把算法链路和离线原型跑通，接下来最要紧的是两件事："
         "一是接真实图片，看识别率和稳定性分级到底准不准；二是搬到手机上，把 CameraX、语音和 IMU 接通，做真机演示。"
         "谢谢各位老师，请批评指正。")

try:
    prs.save(OUT)
    saved_to = OUT
except PermissionError:
    # PowerPoint 正打开原文件时无法覆盖，自动另存新版本，避免用户手动关闭
    saved_to = OUT.with_name(OUT.stem + "_新版.pptx")
    prs.save(saved_to)
    print(f"原文件被占用，已另存为: {saved_to.name}")
print(f"Saved: {saved_to} ({saved_to.stat().st_size} bytes), slides={len(prs.slides)}")
