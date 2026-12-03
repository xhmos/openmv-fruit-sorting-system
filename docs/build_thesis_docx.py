# -*- coding: utf-8 -*-
"""
docs 下 Markdown 说明文档 → Word（.docx）批量转换器。

排版约定（答辩常用规格）：
  - 一级标题(#)：黑体 22pt 居中；二级标题(##)：黑体 16pt；三级标题(###)：黑体 14pt
  - 正文：宋体 12pt（小四），1.5 倍行距，首行缩进 2 字符
  - 表格：宋体 10.5pt（五号），表头加粗 + 浅蓝底纹
  - 代码块 / 行内代码：Consolas 9pt
  - 配图居中，图题宋体 10.5pt 居中

运行（项目根目录）：
    .\\backend\\venv\\Scripts\\python.exe docs\\build_thesis_docx.py
不传参数时，按下面 DOCS 映射表批量转换；也可单独指定：
    .\\backend\\venv\\Scripts\\python.exe docs\\build_thesis_docx.py 输入.md 输出.docx
"""

import os
import re
import sys

from docx import Document
from docx.shared import Pt, Cm, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCS = os.path.join(ROOT, "docs")

# 每份文档的配图：[(章节关键字, 图片相对项目根路径, 图题), ...]
FIGURES_BY_FILE = {
    "答辩论文.md": [
        ("六、前端网页实现", os.path.join("logs", "new-dashboard.png"), "图 1 实时监控看板界面"),
        ("5.6 安全审计", os.path.join("logs", "new-operations.png"), "图 2 操作日志审计页面"),
    ],
}

CN_SONG = "宋体"
CN_HEI = "黑体"
EN_FONT = "Times New Roman"
CODE_FONT = "Consolas"


def set_font(run, cn=CN_SONG, en=EN_FONT, size=12, bold=False, color=None):
    run.font.name = en
    run._element.rPr.rFonts.set(qn("w:eastAsia"), cn)
    run.font.size = Pt(size)
    run.bold = bold
    if color is not None:
        run.font.color.rgb = RGBColor(*color)


def add_inline(paragraph, text, size=12, cn=CN_SONG, base_bold=False):
    """解析行内 `code` 与 **bold**，逐个写 run。"""
    tokens = re.split(r"(`[^`]+`)", text)
    for token in tokens:
        if not token:
            continue
        if token.startswith("`") and token.endswith("`"):
            run = paragraph.add_run(token[1:-1])
            set_font(run, cn=CODE_FONT, en=CODE_FONT, size=size - 2, bold=False)
            continue
        parts = re.split(r"(\*\*.+?\*\*)", token)
        for part in parts:
            if not part:
                continue
            if part.startswith("**") and part.endswith("**"):
                run = paragraph.add_run(part[2:-2])
                set_font(run, cn=cn, en=EN_FONT, size=size, bold=True)
            else:
                run = paragraph.add_run(part)
                set_font(run, cn=cn, en=EN_FONT, size=size, bold=base_bold)


def shade_cell(cell, fill="DCE9F7"):
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:fill"), fill)
    tc_pr.append(shd)


def add_table(doc, rows):
    if not rows:
        return
    ncol = max(len(r) for r in rows)
    table = doc.add_table(rows=0, cols=ncol)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    for r_idx, row in enumerate(rows):
        cells = table.add_row().cells
        for c_idx in range(ncol):
            text = row[c_idx] if c_idx < len(row) else ""
            cell = cells[c_idx]
            cell.text = ""
            p = cell.paragraphs[0]
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.space_before = Pt(2)
            add_inline(p, text, size=10.5, base_bold=(r_idx == 0))
            if r_idx == 0:
                shade_cell(cell)
    doc.add_paragraph()


def add_figure(doc, rel_path, caption):
    full = os.path.join(ROOT, rel_path)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    if os.path.exists(full):
        p.add_run().add_picture(full, width=Cm(15.5))
    cap = doc.add_paragraph()
    cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = cap.add_run(caption)
    set_font(r, cn=CN_SONG, size=10.5)
    doc.add_paragraph()


def parse_table_block(lines, start):
    rows = []
    i = start
    while i < len(lines) and lines[i].strip().startswith("|"):
        line = lines[i].strip()
        if not re.match(r"^\|[\s:\-\|]+\|$", line):
            cells = [c.strip() for c in line.strip("|").split("|")]
            rows.append(cells)
        i += 1
    return rows, i


def convert(md_path, docx_path, figures=None):
    figures = figures or []
    with open(md_path, encoding="utf-8") as f:
        lines = f.read().splitlines()

    doc = Document()
    section = doc.sections[0]
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.left_margin = Cm(2.8)
    section.right_margin = Cm(2.8)
    section.top_margin = Cm(2.5)
    section.bottom_margin = Cm(2.5)

    normal = doc.styles["Normal"]
    normal.font.name = EN_FONT
    normal._element.rPr.rFonts.set(qn("w:eastAsia"), CN_SONG)
    normal.font.size = Pt(12)

    fig_done = {k: False for k, _, _ in figures}
    in_code = False
    code_buf = []
    title_done = False
    author_done = False

    def maybe_figure(heading_text):
        for key, rel, caption in figures:
            if not fig_done[key] and key in heading_text:
                add_figure(doc, rel, caption)
                fig_done[key] = True

    i = 0
    while i < len(lines):
        line = lines[i].rstrip()
        stripped = line.strip()

        if stripped.startswith("```"):
            if not in_code:
                in_code = True
                code_buf = []
            else:
                for code_line in code_buf:
                    p = doc.add_paragraph()
                    p.paragraph_format.space_after = Pt(0)
                    p.paragraph_format.space_before = Pt(0)
                    r = p.add_run(code_line if code_line else " ")
                    set_font(r, cn=CODE_FONT, en=CODE_FONT, size=9)
                doc.add_paragraph()
                in_code = False
            i += 1
            continue
        if in_code:
            code_buf.append(line)
            i += 1
            continue

        if stripped.startswith("|"):
            rows, i = parse_table_block(lines, i)
            add_table(doc, rows)
            continue

        if stripped == "---":
            i += 1
            continue

        if stripped.startswith("### "):
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(10)
            p.paragraph_format.space_after = Pt(6)
            add_inline(p, stripped[4:], size=14, cn=CN_HEI, base_bold=True)
            maybe_figure(stripped[4:])
            i += 1
            continue
        if stripped.startswith("## "):
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(14)
            p.paragraph_format.space_after = Pt(8)
            add_inline(p, stripped[3:], size=16, cn=CN_HEI, base_bold=True)
            maybe_figure(stripped[3:])
            i += 1
            continue
        if stripped.startswith("# "):
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.space_after = Pt(12)
            add_inline(p, stripped[2:], size=22, cn=CN_HEI, base_bold=True)
            title_done = True
            i += 1
            continue

        if stripped.startswith(">"):
            text = stripped.lstrip(">").strip()
            if not text:
                i += 1
                continue
            p = doc.add_paragraph()
            if title_done and not author_done:
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                author_done = True
            else:
                p.paragraph_format.left_indent = Cm(0.74)
            add_inline(p, text, size=11)
            i += 1
            continue

        m_ol = re.match(r"^(\d+)\.\s+(.*)$", stripped)
        if m_ol:
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.74)
            p.paragraph_format.space_after = Pt(4)
            add_inline(p, f"{m_ol.group(1)}. {m_ol.group(2)}", size=12)
            i += 1
            continue

        if stripped.startswith("- "):
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.74)
            p.paragraph_format.space_after = Pt(4)
            add_inline(p, "• " + stripped[2:], size=12)
            i += 1
            continue

        if not stripped:
            i += 1
            continue

        p = doc.add_paragraph()
        p.paragraph_format.line_spacing = 1.5
        p.paragraph_format.first_line_indent = Cm(0.74)
        p.paragraph_format.space_after = Pt(4)
        add_inline(p, stripped, size=12)
        i += 1

    doc.save(docx_path)
    print("已生成：", os.path.relpath(docx_path, ROOT))


def main():
    # 单文件模式：build_thesis_docx.py 输入.md 输出.docx
    if len(sys.argv) >= 3:
        convert(sys.argv[1], sys.argv[2], FIGURES_BY_FILE.get(os.path.basename(sys.argv[1]), []))
        return

    # 批量模式：docs 下需要交付为 Word 的说明文档
    targets = [
        "答辩论文.md",
        "本地部署与设备适配指南.md",
        "机械臂分拣对接说明.md",
    ]
    for name in targets:
        md = os.path.join(DOCS, name)
        if not os.path.exists(md):
            print("跳过（不存在）：", name)
            continue
        docx = os.path.join(DOCS, os.path.splitext(name)[0] + ".docx")
        convert(md, docx, FIGURES_BY_FILE.get(name, []))


if __name__ == "__main__":
    main()
