# -*- coding: utf-8 -*-
"""把分拣记录导出成 Excel。"""

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

HEADERS = ["ID", "果实品种", "分拣结果", "置信度", "像素面积", "图片路径", "分拣时间"]
WIDTHS = [10, 16, 12, 10, 12, 42, 22]


def build_records_workbook(records):
    wb = Workbook()
    ws = wb.active
    ws.title = "分拣记录"

    header_fill = PatternFill("solid", fgColor="1677FF")
    header_font = Font(color="FFFFFF", bold=True)

    for col, title in enumerate(HEADERS, start=1):
        cell = ws.cell(row=1, column=col, value=title)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")

    for row_idx, r in enumerate(records, start=2):
        ws.cell(row=row_idx, column=1, value=r.id)
        ws.cell(row=row_idx, column=2, value=r.fruit_type)
        ws.cell(row=row_idx, column=3, value="合格" if r.result == "good" else "不合格")
        ws.cell(row=row_idx, column=4, value=round(float(r.confidence or 0), 3))
        ws.cell(row=row_idx, column=5, value=r.area or 0)
        ws.cell(row=row_idx, column=6, value=r.img_path or "")
        ws.cell(
            row=row_idx,
            column=7,
            value=r.create_time.strftime("%Y-%m-%d %H:%M:%S") if r.create_time else "",
        )

    for i, width in enumerate(WIDTHS, start=1):
        ws.column_dimensions[get_column_letter(i)].width = width

    ws.freeze_panes = "A2"
    return wb


def build_records_workbook_stream(rows):
    """
    流式版本：边取边写，内存里只留当前这一批记录。

    为什么不用普通 Workbook：
        普通模式每写一个 cell 就在内存里留一个 Cell 对象，
        5 万行 × 7 列 = 35 万个对象，导出时进程内存会被顶到几百 MB。
        write_only 模式写一行就落盘到临时缓冲，内存占用与行数无关。

    rows 传入的是 SQLAlchemy 的 ScalarResult（配了 yield_per），
    迭代时按批从数据库游标取，也不会一次把全表读进内存。

    返回 (workbook, 实际写入行数)。
    """
    wb = Workbook(write_only=True)
    ws = wb.create_sheet("分拣记录")

    header_fill = PatternFill("solid", fgColor="1677FF")
    header_font = Font(color="FFFFFF", bold=True)

    # 列宽 / 冻结窗格在 write_only 下属于「尽力设置」，个别版本不支持就跳过，
    # 不能因为样式设置失败把整次导出搞挂。
    try:
        for i, width in enumerate(WIDTHS, start=1):
            ws.column_dimensions[get_column_letter(i)].width = width
        ws.freeze_panes = "A2"
    except Exception:  # pragma: no cover - 取决于 openpyxl 版本
        pass

    header = []
    for title in HEADERS:
        cell = WriteOnlyCell(ws, value=title)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
        header.append(cell)
    ws.append(header)

    count = 0
    for r in rows:
        ws.append(
            [
                r.id,
                r.fruit_type,
                "合格" if r.result == "good" else "不合格",
                round(float(r.confidence or 0), 3),
                r.area or 0,
                r.img_path or "",
                r.create_time.strftime("%Y-%m-%d %H:%M:%S") if r.create_time else "",
            ]
        )
        count += 1

    return wb, count
