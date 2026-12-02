
"""Editable Chinese three-line tables shared by science PDF and DOCX."""
import re

from gaokao import require


def normalize_table(table):
    require(isinstance(table,dict) and set(table)<={"headers","rows","caption"} and
            "headers" in table and "rows" in table,"表格须包含 headers 与 rows")
    headers,rows=table["headers"],table["rows"]
    require(isinstance(headers,list) and 2<=len(headers)<=8 and isinstance(rows,list)
            and 1<=len(rows)<=20,"表格须为2～8列，1～20行数据")
    require(all(isinstance(row,list) and len(row)==len(headers) for row in rows),"表格列数不一致")
    require(all(isinstance(cell,str) and cell.strip() and len(cell)<=180 and "\n" not in cell
                for row in [headers,*rows] for cell in row),"表格单元格须为简短文本")
    require(len(set(headers))==len(headers),"表头重复")
    caption=table.get("caption","")
    require(isinstance(caption,str) and len(caption)<=140,"表题须为简短文本")
    return {"headers":headers,"rows":rows,**({"caption":caption} if caption else {})}


def _visual_width(cell):
    cleaned = re.sub(r"\\[()]|\$", "", cell)
    cleaned = re.sub(r"\\(?:mathrm|text|rm|mathbf)\s*\{([^{}]*)\}", r"\1", cleaned)
    cleaned = re.sub(r"\\[A-Za-z]+", "xx", cleaned)
    cleaned = re.sub(r"[{}_^]", "", cleaned)
    total = 0.0
    for ch in cleaned:
        if ch.isspace():
            total += 0.5
        elif ord(ch) < 128:
            total += 1.0
        else:
            total += 2.0
    return max(total, 2.0)


def column_widths(table, available_width):
    raw_rows = [table["headers"], *table["rows"]]
    ncols = len(raw_rows[0])
    weights = [max(_visual_width(row[c]) for row in raw_rows) for c in range(ncols)]
    wide = ncols >= 4 or sum(weights) >= 28 or max(weights) >= 14
    total_width = available_width * (0.84 if wide else 0.76)
    min_frac = min(0.12, 0.8 / ncols)
    max_frac = 0.75 if ncols == 2 else 0.62
    fixed = {}
    free = set(range(ncols))
    while free:
        remaining = 1.0 - sum(fixed.values())
        free_weight = sum(weights[c] for c in free) or float(len(free))
        changed = False
        for c in list(free):
            share = remaining * (weights[c] / free_weight)
            if share < min_frac:
                fixed[c] = min_frac
                free.remove(c)
                changed = True
            elif share > max_frac:
                fixed[c] = max_frac
                free.remove(c)
                changed = True
        if not changed:
            for c in free:
                fixed[c] = remaining * (weights[c] / free_weight)
            break
    norm = sum(fixed.values()) or 1.0
    return [total_width * (fixed[c] / norm) for c in range(ncols)]


def pdf_table(table, paragraph, available_width):
    from reportlab.platypus import Table

    rows=[[paragraph(cell) for cell in row] for row in [table["headers"],*table["rows"]]]
    return Table(rows,colWidths=column_widths(table,available_width),repeatRows=1,hAlign="CENTER",spaceAfter=7,style=[
        ("LINEABOVE",(0,0),(-1,0),.85,"#222222"),
        ("LINEBELOW",(0,0),(-1,0),.45,"#222222"),
        ("LINEBELOW",(0,-1),(-1,-1),.85,"#222222"),
        ("VALIGN",(0,0),(-1,-1),"MIDDLE"),
    ])


def markdown_table(table):
    def line(cells):
        return "| "+" | ".join(v.replace("|",r"\|") for v in cells)+" |"
    header=table["headers"]
    return ["", *([table["caption"],""] if table.get("caption") else []),line(header),
            line(["---"]*len(header)),*(line(row) for row in table["rows"]),""]
