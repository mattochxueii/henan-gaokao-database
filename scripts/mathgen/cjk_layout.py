"""Chinese question paragraphs with nonbreaking punctuation and answer spaces."""

import re

from reportlab.platypus import Paragraph
from reportlab.platypus.paragraph import ParaLines, cjkU, makeCJKParaLine

from .export import formatted_plain


OPEN = "（(［[【〔《〈“‘"
CLOSE = "，。．；：、？！）》〉】〕”’］％%）)]"
LATIN_RUN = re.compile(r"[A-Za-z0-9./+\-_=·]+\Z")


UNIT = r"(?:kg/m³|m/s²|km/s|m/s|rad/s|s²/m|kΩ|kPa|MHz|kW|cm|mm|ms|ns|μs|μF|μWb|mWb|eV|kg|Ω|Pa|W|N|K|V|A|T|s|m|g|L|F)(?![A-Za-z])"
MEASUREMENT = re.compile(r"(?<![A-Za-z0-9.])([+-]?\d+(?:\.\d+)?)[ ]+("+UNIT+")")


def measured_markup(text):
    pieces=[]
    last=0
    for match in MEASUREMENT.finditer(text):
        pieces.append(formatted_plain(text[last:match.start()]))
        pieces.append("<nobr>"+formatted_plain(match[1])+"&nbsp;"+formatted_plain(match[2])+"</nobr>")
        last=match.end()
    return "".join(pieces)+formatted_plain(text[last:])


def plain_markup(text, *, blank_cm=0):
    """Draw one continuous rule with base-font spaces, independent of underscore glyphs."""
    # Courier space is exactly 0.6 em. Use an indivisible physical width in practice PDFs.
    from reportlab.lib.units import cm
    from math import ceil

    spaces = (ceil(blank_cm * cm / 6) if blank_cm else 8)
    font = 'name="Courier" size="10"' if blank_cm else 'size="14"'
    chunks = re.split(r"(_{3,})", text)
    return "".join(
        f'<nobr><font {font}><u width="0.65" offset="-1.8">' + "&nbsp;" * (max(spaces, len(chunk)) if blank_cm else spaces)
        + '</u></font><font size="1">&nbsp;</font></nobr>'
        if i % 2 else measured_markup(chunk.lstrip(" ") if i and re.match(r" +(?:Ω|μ|cm|mm|m/s|kPa|[AVNJW])",chunk) else chunk)
        for i, chunk in enumerate(chunks)
    )


def breakable_space(unit):
    return bool(unit and unit != "\xa0" and unit.isspace())


def is_blank(unit):
    return unit == "\xa0" and getattr(unit.frag, "nobr", False)


def inline_groups(frags):
    groups = []
    for index, frag in enumerate(frags):
        for offset, glyph in enumerate(frag.text or ("",)):
            unit = cjkU(glyph, frag, "utf8")
            unit.source = index, offset
            previous = groups[-1][-1] if groups else None
            if not glyph and hasattr(frag, "cbDefn") and unit.width == 0 and previous is not None \
                    and not hasattr(previous.frag, "lineBreak"):
                groups[-1].append(unit)
                continue
            if previous is None or hasattr(previous.frag, "lineBreak") or hasattr(frag, "lineBreak"):
                groups.append([unit])
                continue
            if breakable_space(previous) and ((glyph and glyph in CLOSE) or is_blank(unit)):
                groups[-1].pop()
                if not groups[-1]:
                    groups.pop()
                previous = groups[-1][-1] if groups else None
            joined = previous is not None and (
                bool(glyph and glyph in CLOSE)
                or bool(previous and previous in OPEN)
                or (getattr(previous.frag, "nobr", False) and getattr(frag, "nobr", False))
                or (LATIN_RUN.fullmatch(previous) and LATIN_RUN.fullmatch(glyph))
                or is_blank(unit)
                or (is_blank(previous) and not breakable_space(unit))
            )
            if joined:
                groups[-1].append(unit)
            else:
                groups.append([unit])
    return groups


class ExamParagraph(Paragraph):
    """Use ReportLab's drawing and splitting with line breaks chosen at fragment boundaries."""

    def _get_split_blParaFunc(self):
        if self.style.wordWrap != "CJK":
            return super()._get_split_blParaFunc()
        return self._source_slice

    def _source_slice(self, layout, start, stop):
        # ReportLab's hard split appends a space to line-final fragments, including
        # image callbacks. Rewrap the original markup (including <br/> and spaces)
        # instead: an image has empty text and consumes one fragment, not one glyph.
        first, left = layout.lines[start].source if start else (0, 0)
        last, right = layout.lines[stop].source if stop < len(layout.lines) else (len(self.frags), 0)
        result = self.frags[first:last]
        if right:
            result.append(self.frags[last].clone(text=self.frags[last].text[:right]))
        if left:
            result[0] = result[0].clone(text=result[0].text[left:])
        return result

    def breakLinesCJK(self, maxWidths):
        if getattr(self, "_splitpara", 0) and hasattr(self, "blPara"):
            return self.blPara
        if not isinstance(maxWidths, (list, tuple)):
            maxWidths = [maxWidths]
        lines, row = [], []
        width = 0
        limit = maxWidths[0]
        auto_leading = getattr(self, "autoLeading", getattr(self.style, "autoLeading", ""))

        def finish(hard_break=False):
            nonlocal row, width, limit
            while row and breakable_space(row[-1]):
                width -= row.pop().width
            if row:
                lines.append(makeCJKParaLine(
                    row, limit, width, limit-width, hard_break, auto_leading not in ("", "off")
                ))
                lines[-1].source = row[0].source
            row, width = [], 0
            limit = maxWidths[min(len(lines), len(maxWidths)-1)]

        for group in inline_groups(self.frags):
            if hasattr(group[0].frag, "lineBreak"):
                finish(hard_break=True)
                continue
            size = sum(unit.width for unit in group)
            if row and width + size > limit + 1e-8:
                finish()
            if not row and breakable_space(group[0]):
                continue
            row.extend(group)
            width += size
        finish()
        return ParaLines(kind=1, lines=lines)
