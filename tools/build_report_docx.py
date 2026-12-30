r"""生成《本科毕业设计（论文）初期报告》Word 版式（手机摄像头 + 缓存式语义蓝图 + 语义地图导航）。

运行：py -3.14 tools\build_report_docx.py
输出：初期报告_舒逸然.docx
"""

from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "初期报告_舒逸然.docx"


def set_font(run, name="宋体", size=12, bold=False, color=None):
    run.font.name = name
    run.font.size = Pt(size)
    run.bold = bold
    run._element.rPr.rFonts.set(qn("w:eastAsia"), name)
    if color:
        run.font.color.rgb = RGBColor(*color)


def set_cell_shading(cell, fill="D9E2F3"):
    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:fill"), fill)
    tcPr.append(shd)


def add_body(doc, text, indent=True, size=12):
    p = doc.add_paragraph()
    p.paragraph_format.line_spacing = 1.5
    p.paragraph_format.space_after = Pt(4)
    if indent:
        p.paragraph_format.first_line_indent = Pt(size * 2)
    set_font(p.add_run(text), "宋体", size)
    return p


def add_bullet(doc, text, size=12):
    p = doc.add_paragraph()
    p.paragraph_format.line_spacing = 1.4
    p.paragraph_format.left_indent = Pt(24)
    p.paragraph_format.space_after = Pt(2)
    set_font(p.add_run("• " + text), "宋体", size)
    return p


def add_heading(doc, text, level=1):
    sizes = {1: 16, 2: 14, 3: 12}
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(14 if level == 1 else 10)
    p.paragraph_format.space_after = Pt(6)
    p.paragraph_format.keep_with_next = True
    set_font(p.add_run(text), "黑体", sizes[level], bold=True)
    if level == 1:
        p.style = doc.styles["Heading 1"]
        for r in p.runs:
            set_font(r, "黑体", 16, True)
    elif level == 2:
        p.style = doc.styles["Heading 2"]
        for r in p.runs:
            set_font(r, "黑体", 14, True)
    return p


def add_code(doc, lines):
    p = doc.add_paragraph()
    p.paragraph_format.line_spacing = 1.15
    p.paragraph_format.left_indent = Pt(12)
    p.paragraph_format.space_before = Pt(4)
    p.paragraph_format.space_after = Pt(8)
    pPr = p._p.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:fill"), "F2F2F2")
    pPr.append(shd)
    for i, line in enumerate(lines):
        r = p.add_run(line + ("\n" if i < len(lines) - 1 else ""))
        set_font(r, "Consolas", 9.5)
        r._element.rPr.rFonts.set(qn("w:eastAsia"), "宋体")
    return p


def add_table(doc, headers, rows, widths=None):
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    for j, h in enumerate(headers):
        cell = table.rows[0].cells[j]
        cell.text = ""
        p = cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        set_font(p.add_run(h), "黑体", 10.5, True)
        set_cell_shading(cell)
    for row in rows:
        cells = table.add_row().cells
        for j, val in enumerate(row):
            cells[j].text = ""
            p = cells[j].paragraphs[0]
            p.paragraph_format.line_spacing = 1.2
            set_font(p.add_run(str(val)), "宋体", 10.5)
    if widths:
        for row in table.rows:
            for j, w in enumerate(widths):
                row.cells[j].width = Cm(w)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)
    return table


def add_toc_field(doc):
    p = doc.add_paragraph()
    run = p.add_run()
    f1 = OxmlElement("w:fldChar")
    f1.set(qn("w:fldCharType"), "begin")
    it = OxmlElement("w:instrText")
    it.set(qn("xml:space"), "preserve")
    it.text = 'TOC \\o "1-2" \\h \\z \\u'
    f2 = OxmlElement("w:fldChar")
    f2.set(qn("w:fldCharType"), "separate")
    f3 = OxmlElement("w:fldChar")
    f3.set(qn("w:fldCharType"), "end")
    run._r.append(f1)
    run._r.append(it)
    run._r.append(f2)
    run._r.append(f3)
    update = OxmlElement("w:updateFields")
    update.set(qn("w:val"), "true")
    doc.settings.element.append(update)


def build():
    doc = Document()
    for section in doc.sections:
        section.top_margin = Cm(2.5)
        section.bottom_margin = Cm(2.5)
        section.left_margin = Cm(2.8)
        section.right_margin = Cm(2.8)
    normal = doc.styles["Normal"]
    normal.font.name = "宋体"
    normal.font.size = Pt(12)
    normal._element.rPr.rFonts.set(qn("w:eastAsia"), "宋体")

    # ===== 封面 =====
    for _ in range(3):
        doc.add_paragraph()
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    set_font(p.add_run("信息与软件工程学院"), "黑体", 20, True)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(24)
    p.paragraph_format.space_after = Pt(36)
    set_font(p.add_run("本科毕业设计（论文）\n初期报告"), "黑体", 26, True)
    info = [
        ("学    号：", "2023090913007"),
        ("姓    名：", "舒逸然"),
        ("专业方向：", "软件工程"),
        ("单位名称：", "电子科技大学"),
        ("毕设课题：", "基于三维语义地图的视障人士室内目标导航智能体"),
        ("校内导师：", ""),
        ("报告日期：", "2026 年 12 月 27 日（第 8 周）"),
    ]
    for label, value in info:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_after = Pt(10)
        set_font(p.add_run(label), "宋体", 14)
        set_font(p.add_run(value), "宋体", 14, label.startswith("毕设"))
    doc.add_page_break()

    # ===== 摘要 =====
    add_heading(doc, "摘要", 1)
    add_body(
        doc,
        "视障人士在陌生室内环境中独立行动时，最需要的是“知道前面有什么、想去的地方在哪、怎么走过去、什么时候有危险”。"
        "本课题设计并实现一套以手机后置摄像头为感知入口、以缓存式三维语义蓝图为核心的空间语义导航智能体系统："
        "用户手持或胸挂手机（镜头朝前），以语音为唯一交互方式。智能体边走边自主构建并维护室内 3D 语义蓝图——"
        "按稳定性把物体分为“静态（一般不移动）/ 半静态（可能移动）/ 动态（经常移动）”三类，"
        "采用“逐帧廉价变化检测 + 分级周期复核”策略，只在必要时调用多模态视觉模型；"
        "蓝图由手机本地地图模块 MapEngine 持有，云端 AI 只看当前一帧和少量附近摘要、只回传简短命令，"
        "避免大图数据经网络传输导致卡顿。地图是为导航服务的：系统随时维护用户在地图中的坐标、朝向与所在语义区，"
        "语音提问本质是对已建蓝图的查询（叠加当前帧动态目标），由本地按用户此刻位姿换算答案方位；"
        "说“带我去 X”时基于语义区连通图与地图坐标构建路径，按个人步长换算成「直行/左转/右转约 X 步」的语音引导（内部仍按米计算，用户端不说米）；"
        "地图未建成时自动进入冷启动探索引导，发现目标后切换为路径规划；"
        "遇到楼梯、玻璃门、临时障碍时以高优先级主动告警，并按目标 ID 与冷却窗口去重。用户端只有语义与语音，不要求看屏幕；"
        "系统不依赖预先手工绘制的地图，也不训练专用模型，具有明确的现实使用价值与本科阶段可完成的工作量。",
    )
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(6)
    set_font(p.add_run("关键词："), "黑体", 12, True)
    set_font(p.add_run("空间语义智能体；手机视觉；缓存式三维语义地图；稳定性分级；目标导航；视障辅助；语音交互；主动告警"), "宋体", 12)
    doc.add_page_break()

    # ===== 目录 =====
    add_heading(doc, "目录", 1)
    add_toc_field(doc)
    p = doc.add_paragraph()
    set_font(p.add_run("（在 Word 中打开后，右键目录选择“更新域”即可自动生成页码）"), "楷体", 10)
    doc.add_page_break()

    # ===== 第一章 =====
    add_heading(doc, "第一章  背景、主要内容和指标", 1)
    add_heading(doc, "1.1 背景", 2)
    add_body(
        doc,
        "医院、商场、教学楼等大型室内场所对视障人士并不友好。GPS 室内失效，盲道覆盖有限，"
        "白杖只能探测近身范围且无法告知“前方是楼梯还是玻璃门”。现实中已有若干辅助应用"
        "（如 Microsoft Seeing AI、Google Lookout、Be My Eyes），说明“用手机摄像头帮视障人士看懂周围环境”"
        "是真实、有价值的需求，但这类工具大多停留在“单次拍照描述”，"
        "缺少随行走持续积累的空间记忆、可导航的语义地图与主动安全提示。",
    )
    add_body(
        doc,
        "学长推荐的两篇论文正好对应本课题的两块理论基础（缩略概述见附录 A）：ConceptGraphs（ICRA 2024）"
        "把视觉观测转成“对象节点 + 空间关系边”的三维场景图，让机器能回答自然语言问题；"
        "语义区 3D 地图管理（arXiv 2025.12）按“大厅/走廊/房间”等功能语义区组织与调度地图，避免按几何距离切分带来的冗余。",
    )
    add_body(
        doc,
        "两篇论文的系统实现较重（涉及 SAM、CLIP、LLaVA、GPT-4、RTAB-Map 与仿真平台），本科阶段不做完整复现，"
        "而是吸收其“对象级语义表达”与“按语义区组织/分级调度地图”两个核心思想，"
        "落到手机摄像头 + 缓存式语义蓝图 + 语音交互 + 语义地图导航这一现实载体上。",
    )

    add_heading(doc, "1.2 主要内容", 2)
    add_body(doc, "本课题研发一套基于手机摄像头与缓存式三维语义蓝图的空间语义导航智能体原型，主要包含五项工作：")
    add_bullet(doc, "手机端视觉采集与语音交互：获取手机后置摄像头画面（用户手持或胸挂，镜头朝前），"
                    "通过系统语音识别（ASR）接收提问，通过语音合成（TTS）播报回答与引导；用户端全程语音，不依赖屏幕可视化。")
    add_bullet(doc, "逐帧廉价变化检测 + 稳定性分级刷新：每帧在本地做低成本画面变化检测（缩略图差分/感知哈希），"
                    "并把物体分为静态层（一般不移动：墙、楼梯、电梯井、固定指示牌）、"
                    "半静态层（可能移动：座椅、桌子、柜台、临时牌）、动态层（经常移动：行人、推车、临时障碍、开合的门）。"
                    "只有新语义区、画面显著变化或到达复核周期才调用多模态视觉模型；动态目标只更新当前帧状态，不污染长期缓存。")
    add_bullet(doc, "自主增量构建并缓存室内 3D 语义蓝图（本地地图模块）：按语义区组织“区域—对象地图坐标—粗略距离—层高线索—"
                    "稳定性—危险标记”，同区同标签且地图坐标接近的观测采用最近 5 次坐标中位融合去重，危险标记只增不减，"
                    "物体连续缺失自动降级；完整蓝图保存在手机本地 MapEngine，"
                    "可导出 JSON。云端 AI 只接收当前帧与按字节预算（≤1 KB）限流的已知旧摘要（聚合/危险与导航关键目标优先，不限制本帧识别数与本地地图容量）、回传 UPSERT 等短命令，地图数据不经网络传输；"
                    "主动危险告警只来自本帧视觉结果，缓存蓝图仅用于问答；真实模式 API 失败不会回退假场景；建图半径由近到远渐进扩张（3m→8m）。")
    add_bullet(doc, "实时位姿维护与自我中心方位换算：由手机计步与航向维护用户在地图中的粗略位姿（坐标、朝向、所在语义区）。"
                    "观测时把当时的相对方位反算为地图坐标；问答与导航时按用户此刻位姿换算方位"
                    "（例如转身 90° 后“前方”变成“右侧”）。")
    add_bullet(doc, "基于蓝图的语音问答、目标导航与主动安全告警：语音提问（当前画面/目标查找/位置朝向/安全确认）本质是查蓝图"
                    "并叠加当前帧动态目标，本地毫秒级回答；“带我去 X”基于语义区连通图与地图坐标构建路径，"
                    "生成“直行/左转/右转约 X 步”的语音指令（内部按米计算、按步长换成步数）并在行走中持续引导；地图尚未建成时进入冷启动探索引导，发现目标即切换路径规划；"
                    "危险目标以高优先级主动告警，可抢占普通播报并按目标 ID + 冷却去重。")
    add_body(doc, "说明：本课题聚焦“感知结果如何转化为可缓存、可导航的语义蓝图，分级刷新与安全决策”，"
                  "不训练视觉模型、不承诺厘米级测距与自动避障；单目距离仅作近/中/远粗略估计，定位为辅助工具，不能替代盲杖。",
             indent=False, size=10.5)

    add_heading(doc, "1.3 指标", 2)
    add_heading(doc, "1.3.1 功能指标", 3)
    for t in [
        "1）支持手机摄像头取帧（或导入真实室内图片/视频帧）与语音问答闭环。",
        "2）能识别常见室内目标 ≥ 10 类（门、楼梯、电梯、走廊、座椅、桌子、洗手间标识、玻璃门、行人、障碍物等），"
        "给出相对方位与粗略远近，并判定静态/半静态/动态类别。",
        "3）能自主建立、缓存并持续更新按语义区组织的室内语义蓝图，支持重复观测合并、跨帧查询与动态目标隔离。",
        "4）能实时维护并语音告知用户所在语义区、朝向与周围目标；支持至少 4 类语音提问：位置朝向（“我在哪，朝向哪里”）、"
        "当前画面询问（“前面是什么”）、目标查找（“电梯在哪”“附近有椅子吗”）、安全确认（“前面安全吗”）。",
        "5）支持“带我去 X”语音目标导航：基于语义区连通图与地图坐标构建路径，输出转向语音指令并在行走中闭环引导。",
        "6）对危险目标（楼梯、玻璃门、低矮障碍、临时障碍等）主动语音告警，且告警优先级高于普通回答，同一目标在冷却窗口内不重复刷屏。",
        "7）支持冷启动探索式导航：地图未建成时不编造路径，按当前帧线索边走边建图，发现目标后自动切换地图路径规划。",
    ]:
        add_body(doc, t, indent=False)

    add_heading(doc, "1.3.2 性能指标", 3)
    add_table(
        doc,
        ["指标", "目标值", "测量方式"],
        [
            ["常见目标识别准确率", "≥ 80%（自建真实室内图片测试集 ≥ 100 张）", "人工标注类别，统计 Top-1 命中"],
            ["危险目标告警召回率", "≥ 90%（安全优先，允许一定误报）", "危险图片集统计成功告警比例"],
            ["缓存命中帧比例", "≥ 60%（连续行走视频帧）", "统计未调用大模型的帧数 / 总帧数"],
            ["缓存命中问答响应", "≤ 0.5 s（不含 ASR/TTS）", "本地蓝图查询计时统计"],
            ["语音问答端到端响应", "≤ 5 s（首次分析含模型调用）", "取帧+模型调用+TTS 计时"],
            ["语义蓝图重复条目", "同一物体多次观测重复条目 ≤ 10%", "连续视频帧建图后人工核查"],
            ["区域/方位判断准确率", "≥ 75%（相对方位：左/中/右）", "标注测试集统计"],
            ["导航语音指令正确率", "≥ 80%（给定目标方向判断正确）", "≥20 条导航指令人工核对"],
        ],
        widths=[4.2, 5.4, 5.8],
    )

    # ===== 第二章 =====
    add_heading(doc, "第二章  设计方案简述", 1)
    add_heading(doc, "2.1 总体说明", 2)
    add_body(doc, "系统采用手机端（地图在本地）+ 云端视觉模型（只发命令）的解耦架构，模块清晰、可用现成 API 实现：")
    add_code(doc, [
        "┌────────────────────────────────────────────────────────────────┐",
        "│ 手机端 App（Android / Kotlin）                                  │",
        "│  后置摄像头取帧 · 逐帧廉价变化检测 · IMU计步航向 · ASR/TTS语音  │",
        "├────────────────────────────────────────────────────────────────┤",
        "│ 手机本地智能体核心（Python 服务，地图不出本机）                  │",
        "│  ① 分级刷新调度：静态长缓存 / 半静态周期复核 / 动态只报当前帧    │",
        "│  ② 本地地图模块 MapEngine：执行 AI 短命令 · 坐标换算 · 融合去重 │",
        "│     · 稳定性自适应 · 危险只增不减 · 建图半径由近到远渐进扩张     │",
        "│  ③ 导航模块 Navigator：语义区连通图A* · 转向语音 · 位置朝向播报  │",
        "│  ④ 语音问答与告警：查本地蓝图 · 告警高优先级抢占播报            │",
        "├────────────────────────────────────────────────────────────────┤",
        "│ 本地数据层   缓存式三维语义蓝图（JSON/SQLite，按语义区组织）     │",
        "└────────────────────────────────────────────────────────────────┘",
        "     ▲ 仅上传：当前一帧 + ≤8条已知旧摘要（危险优先） + 建图半径",
        "     ▼ 仅回传：简短命令（UPSERT / REPORT_DYNAMIC）",
        "                 云端多模态视觉模型 API（OpenAI 兼容）",
    ])
    add_body(doc, "典型使用流程：")
    add_code(doc, [
        "每帧：本地廉价变化检测（缩略图灰度差分/感知哈希，毫秒级）",
        "  → 画面几乎未变：直接命中蓝图缓存，不调用大模型",
        "  → 新语义区 / 显著变化 / 到达复核周期：",
        "        当前帧 + 精简附近摘要 → 云端多模态模型 → 回传简短命令",
        "        → 本地 MapEngine 执行：坐标换算/合并/去重/稳定性自适应",
        "        → 静态/半静态写入蓝图，动态只留当前帧状态",
        "        → 危险目标 → TTS 高优先级主动播报",
        "用户说“我在哪，朝向哪里？” → 本地蓝图 + 当前位姿 → 语音回答",
        "用户说“带我去洗手间” → 语义区连通图 A* → 转向语音“右转约4步…”",
        "行走中 → 每步按当前位姿提示“继续向××走约 X 步” / “已到达”",
    ])

    add_heading(doc, "2.2 稳定性分级与自适应刷新策略", 2)
    add_table(
        doc,
        ["类别", "典型对象", "建图策略", "扫描/复核频率"],
        [
            ["静态层 static", "墙、楼梯、电梯井、门框、固定指示牌", "首次进入区域写入蓝图，长期缓存", "新区域/重访或约每 30 帧低频复核"],
            ["半静态层 semi_static", "座椅、桌子、柜台、垃圾桶、临时牌", "写入蓝图并定期校正位置/存在性", "约每 6 帧或画面变化时校正"],
            ["动态层 dynamic", "行人、推车、临时障碍、开合的门", "不入长期蓝图，只留当前帧状态与告警", "每帧廉价变化检测；显著变化时复核"],
        ],
        widths=[3.0, 4.0, 4.0, 4.4],
    )
    add_bullet(doc, "稳定性不由单帧视觉猜测决定，而由本地多帧观测历史自适应判定——"
                    "地图坐标位移超过 0.35m 或物体在预期位置未再被观测到，立即降为半静态；"
                    "连续 ≥5 次位置一致且可通行，缓慢升为静态。无需训练模型。")
    add_bullet(doc, "安全与一致性：危险标记一旦写入只增不减（danger 只增、traversable 只减）；"
                    "动态目标不污染长期缓存；逐帧廉价检测负责实时性，按需大模型分析负责准确性，本地模块负责地图处理。")

    add_heading(doc, "2.3 语义蓝图与导航数据组织", 2)
    add_body(doc, "蓝图不靠人工预画，而是由手机摄像头逐帧观测增量生长，存的是地图坐标而非拍照时的相对方位：")
    add_code(doc, [
        "{",
        '  "zones": [',
        '    {"id": "zone_1", "name": "主走廊", "zone_type": "corridor", "center": [0.2, 2.0, 0.0]},',
        '    {"id": "zone_2", "name": "电梯厅", "zone_type": "elevator_hall", "center": [0.6, 3.8, 0.0]}',
        "  ],",
        '  "links": [{"a": "zone_1", "b": "zone_2", "cost": 1.9}],',
        '  "objects": [',
        "    {",
        '      "id": "obj_3", "label": "楼梯", "zone_id": "zone_1",',
        '      "map_position": [1.2, 2.6, 0.0],',
        '      "stability": "static", "danger": true, "traversable": false,',
        '      "observations_count": 2, "consistent_count": 1, "missed_count": 0',
        "    }",
        "  ]",
        "}",
    ])
    add_bullet(doc, "语义区（zone）：由画面语义判断（走廊/大厅/电梯厅/洗手间入口等），中心随访问位置增量更新。")
    add_bullet(doc, "连通边（link）：用户从一个语义区走到另一个语义区时自动学习并记录，供 A* 构建区域级路径；"
                    "未走过的区域间仅按中心距离 ≤20m 粗略推测并在播报中注明。")
    add_bullet(doc, "对象节点（object）：地图坐标 + 粗略高度线索 + 稳定性 + 危险属性；"
                    "同区、同标签且地图坐标 ≤1.2m 的观测合并，采用最近 5 次坐标中位融合，观测次数累加。")
    add_bullet(doc, "位姿换算：观测时把相对方位反算为地图坐标；问答与引导时投影回用户此刻位姿，因此转身或行走后方位自动更新。")

    add_heading(doc, "2.4 模块划分与接口", 2)
    add_table(
        doc,
        ["模块", "文件", "主要功能", "对外接口"],
        [
            ["数据模型", "src/bishe/types.py", "画面帧、语义观测、蓝图对象、语义区/连通边、告警等", "CameraFrame, SemanticObservation, MapObject, Pose3D, GuidanceMessage"],
            ["视觉采集", "src/bishe/camera.py", "手机摄像头/离线图片帧采集抽象", "FrameSource.next_frame()"],
            ["端云请求契约", "src/bishe/cloud_client.py", "版本化请求、图片/上下文字节守卫、JSON schema 校验、失败降级", "VisionClient.analyze(), VisionRequest, validate()"],
            ["分级刷新调度", "src/bishe/refresh.py", "18×18 缩略图 3×3 分块差分+dHash / 离线签名 + 分级与安全复核", "FrameChangeDetector.compare_detailed(), RefreshScheduler.should_analyze()"],
            ["空间语义分析", "src/bishe/vision.py", "Facade：离线标注帧或委托 VisionClient", "VisionAnalyzer.analyze(frame, context)"],
            ["空间尺度模型", "src/bishe/spatial_scale.py", "像素/计步 ⇄ 米制换算、参照物与步长标定、ARCore 位姿接入", "ScaleModel, OdometryScale, ArCoreScale"],
            ["粗略定位", "src/bishe/localization.py", "注入 ScaleModel 维护米制位姿；自我中心方位 ⇄ 地图坐标换算", "PoseTracker.update(), observation_to_map(), relative_to_pose()"],
            ["缓存式语义蓝图", "src/bishe/semantic_map.py", "地图坐标蓝图、中位融合去重、稳定性自适应、区域防膨胀、连通边", "SemanticMap.observe(), query(), find_target(), from_dict()"],
            ["本地地图模块", "src/bishe/map_engine.py", "执行 AI 短命令、精简上下文（危险优先）、渐进建图半径", "MapEngine.apply_vision(), compact_context(), plan_to()"],
            ["导航模块", "src/bishe/navigation.py", "区域 A*、转向语音、位置朝向播报、闭环引导", "Navigator.plan_to(), describe_pose(), pose_status()"],
            ["语音问答与告警", "src/bishe/dialogue.py", "蓝图问答、安全优先级队列（告警抢占、冷却去重）", "VoiceAgent.respond(), VoiceGuide.emit()"],
            ["冷启动线索识别", "src/bishe/coldstart.py", "目标别名匹配、视野内线索方位、保守探索引导", "describe_clue(), match_clues()"],
            ["智能体编排", "src/bishe/agent.py", "取帧→检测→按需分析→本地执行→建图→问答/导航/探索/告警", "SpatialAgent.step(frame, question), move()"],
            ["离线评测", "tools/evaluate.py, data/eval_scenarios.py", "可复现基准行走场景与精确率/召回率/缓存命中/导航指标", "run_eval()"],
        ],
        widths=[2.4, 3.8, 5.0, 4.2],
    )

    # ===== 第三章 =====
    add_heading(doc, "第三章  可行性研究", 1)
    add_body(doc, "1. 技术可行：不训练模型；变化检测、蓝图查询、坐标换算、路径规划均为轻量本地计算；"
                  "视觉理解仅在必要时调用现成多模态 API；地理/导航逻辑为常规 Python/Android 开发。")
    add_body(doc, "2. 硬件可行：手机是用户已有设备，后置摄像头、麦克风、扬声器、IMU 均为标配；"
                  "计算负荷被“本地变化检测 + 分级刷新 + 缓存”控制在手机可承受范围内。")
    add_body(doc, "3. 数据可行：初期用公开/自拍真实室内图片构建测试集验证识别与建图；中后期用连续视频帧在手机 App 上实测缓存命中率与响应时延。")
    add_body(doc, "4. 边界清晰：明确“单目粗略距离、辅助级粗略定位、不承诺精确避障、不替代盲杖”；"
                  "面向视障用户无可视化界面，只输出语义化语音，既保证实用性又控制安全风险与工作量。")
    add_body(doc,         "5. 进度可行：第 1–4 周完成调研、方案与原型框架，5–8 周完成需求分析、详细设计、鲁棒性升级与离线评测验证，"
                  "9–12 周核心模块与 Android 联调，13–16 周测试优化，17–20 周论文。")
    add_body(doc, "结论：方案贴近真实使用场景、与题目一致、适配手机端负荷且技术风险可控，具备可行性。")

    # ===== 第四章 =====
    add_heading(doc, "第四章  前期基础", 1)
    add_heading(doc, "4.1 开发环境和工具", 2)
    add_bullet(doc, "操作系统：Windows 11；原型语言：Python 3.14（标准库）；后期手机端：Android Studio / Kotlin。")
    add_bullet(doc, "视觉与问答：预留 OpenAI 兼容多模态 API 接口；测试阶段使用离线标注帧验证流程。")
    add_bullet(doc, "测试：unittest；IDE：VS Code / Cursor；版本管理：Git（待建仓）。")

    add_heading(doc, "4.2 已完成的准备工作（第 1–8 周）", 2)
    add_bullet(doc, "文献调研：精读学长推荐的两篇核心论文（附录 A），选读视障辅助与语义地图方向文献（附录 B）。")
    add_bullet(doc, "方案定稿：从早期“纯仿真 JSON 地图”调整为“手机摄像头真实感知 + 缓存式三维语义蓝图 + "
                    "本地地图模块执行 AI 命令 + 位姿感知问答 + 语义区路径导航 + 冷启动探索 + 主动告警”，并明确用户端纯语音、无可视化。")
    add_bullet(doc, "核心代码原型（第 1–4 周）：搭建 src/bishe/ 模块框架，实现“逐帧变化检测→按需分析→本地执行短命令建图→"
                    "自适应分级→缓存问答→位置朝向播报→语音目标导航与闭环引导→危险告警”完整闭环。")
    add_bullet(doc, "需求分析与详细设计（第 5–6 周）：形成 docs/需求分析与详细设计.md；增强建图鲁棒性——最近 5 次坐标中位融合抗误识别、"
                    "同名远距区域防膨胀、缺失降级、危险告警按目标 ID + 冷却去重。")
    add_bullet(doc, "视觉链路预研与离线评测（第 7–8 周）：变化检测升级为缩略图灰度差分 + dHash（离线用场景签名）；"
                    "实现冷启动探索导航（目标未入图时边走边建图，发现后自动切路径）；建立 data/eval_scenarios.py 基准场景与 tools/evaluate.py 评测脚本。"
                    "目前共 13 个核心模块 + 1 个包入口、66 项单元测试（全部通过），3 个演示脚本与离线评测均跑通。")

    add_heading(doc, "4.3 示例运行流程（节选）", 2)
    add_code(doc, [
        "[frame_001] corridor_seats | 分析画面 | 本地建图半径 3m | 蓝图对象: 2",
        "  [用户] 前面是什么？ → [回答] 左前方不远处有座椅",
        "[frame_002~007] corridor_seats | 命中缓存 | 命中缓存蓝图（未调用大模型）",
        "[frame_008] stairs_ahead | 分析画面 | 画面显著变化，安全优先复核",
        "  [主动告警] 注意，右前方有楼梯（很近），请绕行，注意踏空",
        "[跨帧蓝图查询] 电梯在哪？ → 根据已建地图，正前方很近有电梯（此前经过）",
        "[语音位置] 我在哪，朝向哪里？ → 您现在位于主走廊，面朝东北方向",
        "[语音导航] 带我去洗手间 → 前往洗手间，注意沿途有楼梯、玻璃门，向后转约8步；右转约7步；到达洗手间附近",
        "[行走引导] 走 1 步 → 继续向后方走约8步",
        "大模型调用 5/6 帧；连通区边 3 条；单元测试 66 项通过",
        "[冷启动] “带我去洗手间”（空地图）→ 边走边记录 → 目标入图后自动切地图导航",
        "[离线评测] 精确率 1.0 / 召回率 1.0 / 危险告警召回率 1.0 / 导航成功率 1.0 / 静止连拍缓存命中率 0.9 / 冷启动转导航成功",
    ])

    add_heading(doc, "4.4 第 5–8 周重点产出摘要", 2)
    add_table(doc, ["周次", "产出", "文件"], [
        ["5–6", "需求分析与详细设计、中位融合抗污染、同名区域防膨胀、缺失降级、告警冷却",
         "docs/需求分析与详细设计.md、semantic_map.py、dialogue.py"],
        ["7–8", "灰度差分 + dHash 变化检测、冷启动探索导航、离线评测脚本与基准集",
         "refresh.py、coldstart.py、tools/evaluate.py、data/eval_scenarios.py"],
    ])

    # ===== 第五章 =====
    add_heading(doc, "第五章  后续计划", 1)
    add_table(
        doc,
        ["阶段（周次）", "计划表任务", "具体安排"],
        [
            ["1–2 周（已完成）", "查阅文献、综述初稿、可行性分析", "精读两篇推荐论文，梳理手机视觉辅助与语义地图现状"],
            ["3–4 周（已完成）", "开题报告与开题答辩，明确技术路线", "完成本初期报告与答辩 PPT，确定本地地图模块 + 缓存式蓝图 + 导航方案"],
            ["5–6 周（已完成）", "需求分析、总体架构、模块接口规范", "需求/详细设计文档、中位融合、区域防膨胀、告警冷却"],
            ["7–8 周（已完成）", "详细设计与视觉链路预研", "变化检测升级、冷启动探索、离线评测脚本与基准集"],
            ["9–10 周", "核心模块编码与单元测试", "完善变化检测、分级刷新、增量建图/去重、问答与告警模块"],
            ["11–12 周", "导航模块与集成联调", "完成区域连通图、转向引导与 Android 取帧/ASR/TTS 联调"],
            ["13–14 周", "测试场景与多维度测试、中期检查", "≥20 条语音指令与危险场景集，统计准确率/召回率/缓存命中率/导航正确率/响应时间"],
            ["15–16 周", "功能完善与性能优化", "优化提示词、缓存策略、告警策略与负荷控制"],
            ["17–18 周", "毕业论文初稿撰写与修改", "完成各章节写作并按导师意见修改"],
            ["19–20 周", "论文定稿与答辩准备", "查重、排版、答辩 PPT 与真机演示准备"],
        ],
        widths=[3.4, 5.4, 6.6],
    )

    # ===== 附录 A =====
    add_heading(doc, "附录 A  学长推荐的两篇论文缩略概述", 1)
    add_heading(doc, "A.1 ConceptGraphs: Open-Vocabulary 3D Scene Graphs for Perception and Planning（ICRA 2024）", 2)
    add_bullet(doc, "一句话：用 2D 基础模型把 RGB-D 序列转成“对象节点 + 空间关系边”的开放词汇 3D 场景图，让机器人能听懂自然语言查询。")
    add_bullet(doc, "方法：SAM 分割 + CLIP/DINO 提特征 → 反投影到三维并多视图融合（几何相似度 + 语义相似度）→ "
                    "LLaVA 给对象写描述、GPT-4 推断对象间关系 → 场景图文本化后供 LLM 完成导航/抓取等任务。")
    add_bullet(doc, "关键结果：Replica 数据集上节点标签精度约 0.71、关系边精度约 0.88；"
                    "对“找个能临时固定拉链的东西”这类复杂需求，LLM 检索 R@1 达 1.00，而纯 CLIP 仅 0.40。")
    add_bullet(doc, "对本课题的启发：借鉴“每个物体节点带语义描述与空间关系”的思想；本课题每次识别以"
                    "“对象 + 地图坐标 + 稳定性类别 + 危险属性”记入语义蓝图，而非只输出一句即时描述。不实现其重型模型链路。")

    add_heading(doc, "A.2 Semantic Zone based 3D Map Management for Mobile Robot（arXiv 2025.12）", 2)
    add_bullet(doc, "一句话：把大型室内地图按“大厅/走廊/病房”等功能语义区划分，以区为单位控制 RTAB-Map 工作记忆的加载与卸载，降低内存占用。")
    add_bullet(doc, "方法：建立“语义区 ↔ 关键帧”映射；移动时只加载当前及相邻语义区，超出内存阈值就卸载最久未用的区。")
    add_bullet(doc, "关键结果：Isaac Sim 医院仿真中，签名加载/卸载次数从基线约 520/700 降至约 80/70，并能严格守住内存阈值。")
    add_bullet(doc, "对本课题的启发：借鉴“按语义区组织地图 + 分级调度”的思想；手机语义蓝图按走廊、大厅、电梯厅等分区组织（也是导航路径的骨架），"
                    "按物体稳定性决定复核频率，控制手机端存储、算力与响应开销。不实现 RTAB-Map 调度算法。")

    add_heading(doc, "A.3 两篇论文与本课题的关系", 2)
    add_code(doc, [
        "ConceptGraphs（对象语义表达） ─┐",
        "                              ├─► 手机逐帧变化检测 → 按需语义分析 → 本地 MapEngine 建图",
        "语义区管理（分区与分级调度） ──┘        └─► 缓存式三维语义蓝图 → 语音问答 + 语义地图导航 + 主动告警",
    ])

    # ===== 附录 B =====
    add_heading(doc, "附录 B  扩展论文推荐（选读）", 1)
    add_body(doc, "供撰写“国内外研究现状”时引用，按相关度排序；本科毕设不必全部精读。", indent=False)
    add_table(
        doc,
        ["方向", "论文", "出处", "用途"],
        [
            ["视障视觉问答", "VizWiz: Nearly Real-Time Answers to Visual Questions", "UIST 2010", "了解视障用户真实提问方式与语音交互设计"],
            ["视障导航系统", "Vision-based Mobile Indoor Assistive Navigation Aid for Blind People (ISANA)", "IEEE TMC 2019", "手机视觉 + 避障 + 语音提示的对照系统"],
            ["视障导航综述", "Technological Advancements in Human Navigation for the Visually Impaired: A Systematic Review", "Sensors 2025", "写“国内外研究现状”的综述骨架"],
            ["语言引导地图", "VLMaps: Visual Language Maps for Robot Navigation", "ICRA 2023", "了解自然语言与空间地图结合的方法"],
            ["分层场景图", "HOV-SG: Hierarchical Open-Vocabulary 3D Scene Graphs", "RSS 2024", "了解“楼层—房间—物体”分层表达"],
            ["语义建图综述", "Semantic Mapping in Indoor Embodied AI – A Survey", "arXiv:2501.05750", "了解语义地图前沿与开放问题"],
        ],
        widths=[2.4, 6.0, 2.8, 4.2],
    )

    # ===== 参考文献 =====
    add_heading(doc, "参考文献", 1)
    refs = [
        "[1] Q. Gu, A. Kuwajerwala, S. Morin, et al. ConceptGraphs: Open-Vocabulary 3D Scene Graphs for Perception and Planning[C]//2024 IEEE International Conference on Robotics and Automation (ICRA). 2024: 5021-5028.",
        "[2] H. Yun, S. Yoo. Semantic Zone based 3D Map Management for Mobile Robot[EB/OL]. arXiv:2512.12228, 2025.",
        "[3] B. Li, J. P. Muñoz, X. Rong, et al. Vision-Based Mobile Indoor Assistive Navigation Aid for Blind People[J]. IEEE Transactions on Mobile Computing, 2019, 18(3): 702-714.",
        "[4] J. P. Bigham, C. Jayant, H. Ji, et al. VizWiz: Nearly Real-Time Answers to Visual Questions[C]//Proceedings of the 23nd Annual ACM Symposium on User Interface Software and Technology (UIST). 2010: 333-342.",
        "[5] C. Huang, O. Mees, A. Zeng, et al. Visual Language Maps for Robot Navigation[C]//2023 IEEE International Conference on Robotics and Automation (ICRA). 2023.",
        "[6] T. Werby, A. J. Trevor, X. Y. Lee, et al. Hierarchical Open-Vocabulary 3D Scene Graphs for Language-Grounded Robot Navigation[C]//Robotics: Science and Systems (RSS). 2024.",
        "[7] Technological Advancements in Human Navigation for the Visually Impaired: A Systematic Review[J]. Sensors, 2025, 25(7): 2213.",
        "[8] Semantic Mapping in Indoor Embodied AI – A Survey on Advances, Challenges, and Future Directions[EB/OL]. arXiv:2501.05750, 2025.",
    ]
    for r in refs:
        p = doc.add_paragraph()
        p.paragraph_format.line_spacing = 1.3
        p.paragraph_format.space_after = Pt(3)
        set_font(p.add_run(r), "宋体", 10.5)

    doc.save(OUT)
    print("Saved:", OUT, OUT.stat().st_size, "bytes")


if __name__ == "__main__":
    build()
