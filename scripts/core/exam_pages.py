
"""Print exact page counts without editing or rerendering completed exam PDFs."""
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.units import cm


def calculation_corners(canvas, left, bottom, width, top, *, label="作答与演算区"):
    canvas.saveState()
    canvas.setStrokeGray(.84)
    canvas.setLineWidth(.35)
    for x, direction in ((left,1),(left+width,-1)):
        for y, leg in ((bottom,1),(top,-1)):
            canvas.lines([(x,y,x+9*direction,y),(x,y,x,y+6*leg)])
    if top - bottom >= 20:
        from mathgen.export import chinese_font

        font = getattr(canvas, "_footer_font", None) or chinese_font()
        canvas.setFont(font, 8)
        canvas.setFillGray(.72)
        canvas.drawString(left + 6, top - 12, label or "作答与演算区")
    canvas.restoreState()


class ExamPages(Canvas):
    def __init__(self,*args,footer_font,extend_blank=False,legacy_single_blank=False,**kwargs):
        super().__init__(*args,**kwargs)
        self.extend_blank = extend_blank
        self.legacy_single_blank = legacy_single_blank
        self._footer_font=footer_font
        self._page_states=[]
        self.question_starts = []
        self.calculation_areas = []

    def showPage(self):
        for i, (x,bottom,width,top,placement) in enumerate(self.calculation_areas):
            number = placement["number"]
            if self.legacy_single_blank:
                extend = len(self.calculation_areas) == 1 and self.question_starts == [number]
                margin = 1.5 * cm
            else:
                # An oversized question can finish on a page with no new question start.
                extend = (self.extend_blank and i == len(self.calculation_areas)-1
                          and (not self.question_starts or self.question_starts[-1] == number))
                margin = 1.8 * cm
            if extend and bottom > margin:
                bottom = margin
                placement.update(y=bottom, height_cm=(top-bottom)/cm)
            calculation_corners(self,x,bottom,width,top,label=placement.get("label") or "作答与演算区")
        self.question_starts.clear()
        self.calculation_areas.clear()
        self._page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        pages=len(self._page_states)
        for state in self._page_states:
            self.__dict__.update(state)
            self.setFont(self._footer_font,9)
            self.drawCentredString(self._pagesize[0]/2,22,f"第 {self._pageNumber} 页　共 {pages} 页")
            super().showPage()
        super().save()
