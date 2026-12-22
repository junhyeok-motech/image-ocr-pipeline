# encoding: utf-8
"""양일중·호곡중 A4 2단 시험지 레이아웃 strict-OOXML .docx 빌더 (크로스플랫폼).

macOS Ruby 전용 exam_docx_lib.rb의 Python 포팅.
외부 CLI(zip, xmllint) 의존 없이 표준 라이브러리 zipfile + xml.etree로 동작.
"""
import os
import re
import shutil
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

F_GOTHIC = "맑은 고딕"
F_BATANG = "바탕"
COL_W = 4876   # A4(11906) - L(850) - R(850) = 10206; 2 cols with 454 gap -> 4876 each
FULL_W = 10206


def esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;").replace("'", "&apos;"))


class ExamDocxBuilder:
    def __init__(self, header_prefix, school_subject, exam_date="",
                 footer_left="무단 전재 및 복제 금지", footer_right="", assets_dir="."):
        self.header_prefix = header_prefix
        self.school_subject = school_subject
        self.exam_date = exam_date
        self.footer_left = footer_left
        self.footer_right = footer_right if footer_right else school_subject
        self.assets_dir = assets_dir
        self.body_parts = []
        self._images = []
        self._img_counter = 0
        self._answer_section = None

    # ---- runs / paragraphs -------------------------------------------------

    def parse_runs(self, text, font=F_GOTHIC, sz=18, bold=False, color="000000"):
        """인라인 <u>/<b>/<i>/<box> 태그와 탭 문자를 지원하는 run 생성 (중첩 미지원)."""
        tokens = re.findall(
            r"(<u>.*?</u>|<b>.*?</b>|<i>.*?</i>|<box>.*?</box>|[^<]+|<)", text, re.S)
        out = []
        for tok in tokens:
            u = False
            b = bold
            it = False
            bx = False
            content = tok
            if tok.startswith("<u>") and tok.endswith("</u>"):
                u, content = True, tok[3:-4]
            elif tok.startswith("<b>") and tok.endswith("</b>"):
                b, content = True, tok[3:-4]
            elif tok.startswith("<i>") and tok.endswith("</i>"):
                it, content = True, tok[3:-4]
            elif tok.startswith("<box>") and tok.endswith("</box>"):
                bx, content = True, tok[5:-6]
            rpr = (f'<w:rPr><w:rFonts w:ascii="{font}" w:hAnsi="{font}"'
                   f' w:eastAsia="{font}" w:cs="{font}"/>')
            if b:
                rpr += "<w:b/><w:bCs/>"
            if it:
                rpr += "<w:i/><w:iCs/>"
            if color:
                rpr += f'<w:color w:val="{color}"/>'
            rpr += f'<w:sz w:val="{sz}"/><w:szCs w:val="{sz}"/>'
            if u:
                rpr += '<w:u w:val="single"/>'
            if bx:
                rpr += '<w:bdr w:val="single" w:sz="4" w:space="1" w:color="000000"/>'
            rpr += "</w:rPr>"
            parts = content.split("\t")
            for idx, part in enumerate(parts):
                if idx > 0:
                    out.append(f"<w:r>{rpr}<w:tab/></w:r>")
                if part:
                    out.append(f'<w:r>{rpr}<w:t xml:space="preserve">{esc(part)}</w:t></w:r>')
        return "".join(out)

    def para(self, text="", font=F_GOTHIC, sz=18, bold=False, color="000000",
             jc="both", before=0, after=40, line=260, line_rule="auto",
             left=0, right=0, first_line=0, hanging=0,
             keep_next=False, keep_lines=True, tabs=None, runs_xml=None):
        ppr = ["<w:pPr>"]
        if keep_next:
            ppr.append("<w:keepNext/>")
        if keep_lines:
            ppr.append("<w:keepLines/>")
        if tabs:
            ppr.append("<w:tabs>")
            for t in tabs:
                ppr.append(f'<w:tab w:val="{t.get("val", "left")}" w:pos="{t["pos"]}"/>')
            ppr.append("</w:tabs>")
        ppr.append(f'<w:spacing w:before="{before}" w:after="{after}"'
                   f' w:line="{line}" w:lineRule="{line_rule}"/>')
        if left > 0 or right > 0 or first_line > 0 or hanging > 0:
            ind = "<w:ind"
            if left > 0:
                ind += f' w:left="{left}"'
            if right > 0:
                ind += f' w:right="{right}"'
            if first_line > 0:
                ind += f' w:firstLine="{first_line}"'
            if hanging > 0:
                ind += f' w:hanging="{hanging}"'
            ppr.append(ind + "/>")
        if jc:
            ppr.append(f'<w:jc w:val="{jc}"/>')
        ppr.append(f'<w:rPr><w:rFonts w:ascii="{font}" w:hAnsi="{font}"'
                   f' w:eastAsia="{font}" w:cs="{font}"/>'
                   f'<w:sz w:val="{sz}"/><w:szCs w:val="{sz}"/></w:rPr>')
        ppr.append("</w:pPr>")
        if runs_xml is not None:
            body = runs_xml
        else:
            body = "" if not text else self.parse_runs(text, font=font, sz=sz, bold=bold, color=color)
        return f'<w:p>{"".join(ppr)}{body}</w:p>'

    # ---- images ------------------------------------------------------------

    def register_image(self, filename):
        self._img_counter += 1
        rid = f"rIdImg{self._img_counter}"
        src = filename if os.path.isabs(str(filename)) else os.path.join(self.assets_dir, str(filename))
        self._images.append({"rid": rid, "src": src,
                             "target": f"media/image{self._img_counter}.png"})
        return rid

    def image_para(self, filename, width_mm, orig_w=None, orig_h=None, before=30, after=30, jc="center"):
        rid = self.register_image(filename)
        if not orig_w or not orig_h:
            from PIL import Image
            with Image.open(self._images[-1]["src"]) as im:
                orig_w, orig_h = im.size
        cx = round(width_mm * 36000.0)
        cy = round(cx * float(orig_h) / float(orig_w))
        docpr_id = self._img_counter + 100
        n = self._img_counter
        return f'''<w:p>
  <w:pPr>
    <w:keepLines/>
    <w:spacing w:before="{before}" w:after="{after}" w:line="240" w:lineRule="auto"/>
    <w:jc w:val="{jc}"/>
  </w:pPr>
  <w:r>
    <w:drawing>
      <wp:inline distT="0" distB="0" distL="0" distR="0"
        xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing">
        <wp:extent cx="{cx}" cy="{cy}"/>
        <wp:effectExtent l="0" t="0" r="0" b="0"/>
        <wp:docPr id="{docpr_id}" name="Picture {n}"/>
        <wp:cNvGraphicFramePr>
          <a:graphicFrameLocks xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" noChangeAspect="1"/>
        </wp:cNvGraphicFramePr>
        <a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">
          <a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">
            <pic:pic xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">
              <pic:nvPicPr><pic:cNvPr id="{n}" name="image{n}.png"/><pic:cNvPicPr/></pic:nvPicPr>
              <pic:blipFill>
                <a:blip r:embed="{rid}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"/>
                <a:stretch><a:fillRect/></a:stretch>
              </pic:blipFill>
              <pic:spPr>
                <a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>
                <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
              </pic:spPr>
            </pic:pic>
          </a:graphicData>
        </a:graphic>
      </wp:inline>
    </w:drawing>
  </w:r>
</w:p>'''

    # ---- tables / boxes ----------------------------------------------------

    def ensure_tc_ends_with_p(self, inner_xml, keep_next=False):
        safe = str(inner_xml or "").strip()
        if not safe or safe.endswith("</w:tbl>"):
            kn = "<w:keepNext/>" if keep_next else ""
            safe += (f'<w:p><w:pPr>{kn}<w:spacing w:before="0" w:after="0"'
                     f' w:line="20" w:lineRule="exact"/></w:pPr></w:p>')
        return safe

    def box(self, inner_xml, width=COL_W, border_sz=6, pad_v=70, pad_h=110,
            cant_split=True, shd=None, after_gap=50, keep_next=False):
        shd_xml = f'<w:shd w:val="clear" w:color="auto" w:fill="{shd}"/>' if shd else ""
        cs_xml = "<w:cantSplit/>" if cant_split else ""
        safe_inner = inner_xml.strip()
        if keep_next:
            safe_inner = re.sub(r"<w:pPr>(?!<w:keepNext/>)", "<w:pPr><w:keepNext/>", safe_inner)
        safe_inner = self.ensure_tc_ends_with_p(safe_inner, keep_next=keep_next)
        tbl = f'''<w:tbl>
  <w:tblPr>
    <w:tblW w:w="{width}" w:type="dxa"/>
    <w:tblBorders>
      <w:top w:val="single" w:sz="{border_sz}" w:space="0" w:color="000000"/>
      <w:left w:val="single" w:sz="{border_sz}" w:space="0" w:color="000000"/>
      <w:bottom w:val="single" w:sz="{border_sz}" w:space="0" w:color="000000"/>
      <w:right w:val="single" w:sz="{border_sz}" w:space="0" w:color="000000"/>
    </w:tblBorders>
    <w:tblLayout w:type="fixed"/>
    <w:tblCellMar>
      <w:top w:w="{pad_v}" w:type="dxa"/><w:left w:w="{pad_h}" w:type="dxa"/>
      <w:bottom w:w="{pad_v}" w:type="dxa"/><w:right w:w="{pad_h}" w:type="dxa"/>
    </w:tblCellMar>
  </w:tblPr>
  <w:tblGrid><w:gridCol w:w="{width}"/></w:tblGrid>
  <w:tr>
    <w:trPr>{cs_xml}</w:trPr>
    <w:tc><w:tcPr><w:tcW w:w="{width}" w:type="dxa"/>{shd_xml}</w:tcPr>{safe_inner}</w:tc>
  </w:tr>
</w:tbl>'''
        gap_kn = "<w:keepNext/>" if keep_next else ""
        gap = (f'<w:p><w:pPr>{gap_kn}<w:spacing w:before="0" w:after="{after_gap}"'
               f' w:line="40" w:lineRule="exact"/></w:pPr></w:p>') if after_gap > 0 else ""
        return tbl + gap

    def inner_side_by_side(self, left_xml, right_xml, left_w, right_w, valign="top"):
        safe_left = self.ensure_tc_ends_with_p(left_xml)
        safe_right = self.ensure_tc_ends_with_p(right_xml)
        return f'''<w:tbl>
  <w:tblPr>
    <w:tblW w:w="{left_w + right_w}" w:type="dxa"/>
    <w:tblBorders>
      <w:top w:val="none"/><w:left w:val="none"/><w:bottom w:val="none"/><w:right w:val="none"/>
      <w:insideH w:val="none"/><w:insideV w:val="none"/>
    </w:tblBorders>
    <w:tblLayout w:type="fixed"/>
    <w:tblCellMar>
      <w:top w:w="0" w:type="dxa"/><w:left w:w="0" w:type="dxa"/>
      <w:bottom w:w="0" w:type="dxa"/><w:right w:w="0" w:type="dxa"/>
    </w:tblCellMar>
  </w:tblPr>
  <w:tblGrid><w:gridCol w:w="{left_w}"/><w:gridCol w:w="{right_w}"/></w:tblGrid>
  <w:tr>
    <w:trPr><w:cantSplit/></w:trPr>
    <w:tc><w:tcPr><w:tcW w:w="{left_w}" w:type="dxa"/><w:vAlign w:val="{valign}"/></w:tcPr>{safe_left}</w:tc>
    <w:tc><w:tcPr><w:tcW w:w="{right_w}" w:type="dxa"/><w:tcMar><w:left w:w="80" w:type="dxa"/></w:tcMar><w:vAlign w:val="{valign}"/></w:tcPr>{safe_right}</w:tc>
  </w:tr>
</w:tbl>'''

    def simple_table(self, rows, col_widths, bordered=True, font=F_BATANG, sz=16,
                     pad_v=45, pad_h=60, header_shd=None, align_cols=None,
                     after_gap=50, keep_together=False, add_blank=False):
        total_w = sum(col_widths)
        if bordered:
            bdr = ('<w:top w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
                   '<w:left w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
                   '<w:bottom w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
                   '<w:right w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
                   '<w:insideH w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
                   '<w:insideV w:val="single" w:sz="4" w:space="0" w:color="000000"/>')
        else:
            bdr = ('<w:top w:val="none"/><w:left w:val="none"/><w:bottom w:val="none"/>'
                   '<w:right w:val="none"/><w:insideH w:val="none"/><w:insideV w:val="none"/>')
        grid = "".join(f'<w:gridCol w:w="{w}"/>' for w in col_widths)
        trs = []
        for ridx, row in enumerate(rows):
            kn = keep_together and (ridx < len(rows) - 1)
            tcs = []
            for cidx, cell in enumerate(row):
                cw = col_widths[cidx]
                shd = (f'<w:shd w:val="clear" w:color="auto" w:fill="{header_shd}"/>'
                       if (ridx == 0 and header_shd) else "")
                jc = align_cols[cidx] if (align_cols and cidx < len(align_cols) and align_cols[cidx]) else "center"
                if isinstance(cell, (list, tuple)):
                    cell_xml = "".join(
                        self.para(line, font=font, sz=sz, jc=jc, before=0, after=20, line=235,
                                  left=140 if (jc == "left" and line.startswith("• ")) else 0,
                                  hanging=140 if (jc == "left" and line.startswith("• ")) else 0,
                                  keep_next=kn)
                        for line in cell)
                else:
                    cell_xml = self.para(str(cell), font=font, sz=sz, jc=jc,
                                         before=0, after=0, line=235, keep_next=kn)
                tcs.append(f'<w:tc><w:tcPr><w:tcW w:w="{cw}" w:type="dxa"/>{shd}'
                           f'<w:vAlign w:val="center"/></w:tcPr>{cell_xml}</w:tc>')
            trs.append(f'<w:tr><w:trPr><w:cantSplit/></w:trPr>{"".join(tcs)}</w:tr>')
        tbl = f'''<w:tbl>
  <w:tblPr>
    <w:tblW w:w="{total_w}" w:type="dxa"/>
    <w:tblBorders>{bdr}</w:tblBorders>
    <w:tblLayout w:type="fixed"/>
    <w:tblCellMar>
      <w:top w:w="{pad_v}" w:type="dxa"/><w:left w:w="{pad_h}" w:type="dxa"/>
      <w:bottom w:w="{pad_v}" w:type="dxa"/><w:right w:w="{pad_h}" w:type="dxa"/>
    </w:tblCellMar>
  </w:tblPr>
  <w:tblGrid>{grid}</w:tblGrid>
  {"".join(trs)}
</w:tbl>'''
        gap = (f'<w:p><w:pPr><w:spacing w:before="0" w:after="{after_gap}"'
               f' w:line="40" w:lineRule="exact"/></w:pPr></w:p>') if after_gap > 0 else ""
        return tbl + gap + (self.blank_line() if add_blank else "")

    # ---- high-level exam block helpers --------------------------------------

    def add(self, xml):
        self.body_parts.append(xml)

    def blank_line(self, sz=16, line=220):
        return (f'<w:p><w:pPr><w:spacing w:before="0" w:after="0" w:line="{line}"'
                f' w:lineRule="auto"/><w:rPr><w:rFonts w:ascii="{F_GOTHIC}" w:hAnsi="{F_GOTHIC}"'
                f' w:eastAsia="{F_GOTHIC}" w:cs="{F_GOTHIC}"/><w:sz w:val="{sz}"/>'
                f'<w:szCs w:val="{sz}"/></w:rPr></w:pPr></w:p>')

    def col_break(self):
        return ('<w:p><w:pPr><w:spacing w:before="0" w:after="0" w:line="20"'
                ' w:lineRule="exact"/></w:pPr><w:r><w:br w:type="column"/></w:r></w:p>')

    def group_header(self, text):
        return self.para(text, font=F_GOTHIC, sz=18, jc="left", before=90, after=45,
                         line=255, keep_next=True)

    def q_stem(self, text, before=95, after=45):
        hang = 300 if re.match(r"\d{2}\.", text) else 230
        return self.para(text, font=F_GOTHIC, sz=18, jc="both", before=before, after=after,
                         line=255, left=hang, hanging=hang, keep_next=True)

    def bogi_box(self, items, title="< 보 기 >", after_gap=45, jc="both", keep_next=True,
                 pad_v=45, line=235, after_item=20):
        hdr = self.para(title, font=F_BATANG, sz=17, jc="center", before=10, after=12,
                        line=210, keep_next=True)
        inner = []
        for it in items:
            if re.match(r"[ㄱ-ㅁ]\.", it):
                hang = 220
            elif re.match(r"[ⓐ-ⓖ㉠-㉥•◦▪]", it):
                hang = 200
            elif re.match(r"\([A-F]\)", it):
                hang = 300
            else:
                hang = 0
            inner.append(self.para(it, font=F_BATANG, sz=16, jc=jc, before=6, after=after_item,
                                   line=line, left=hang, hanging=hang, keep_next=keep_next))
        return hdr + self.box("".join(inner), cant_split=True, pad_v=pad_v, pad_h=95,
                              after_gap=after_gap, keep_next=keep_next)

    def dialogue_box(self, lines, after_gap=35, pad_v=45, pad_h=95, line=235,
                     after_item=16, keep_next=False, cant_split=True):
        inner = []
        for speaker, text in lines:
            if speaker is None:
                inner.append(self.para(text, font=F_BATANG, sz=16, jc="left", before=2,
                                       after=after_item, line=line, keep_next=keep_next))
            else:
                hang = 280 if len(speaker) <= 3 else (560 if len(speaker) <= 6 else 620)
                inner.append(self.para(f"{speaker} {text}", font=F_BATANG, sz=16, jc="left",
                                       before=2, after=after_item, line=line,
                                       left=hang, hanging=hang, keep_next=keep_next))
        return self.box("".join(inner), cant_split=cant_split, pad_v=pad_v, pad_h=pad_h,
                        after_gap=after_gap, keep_next=keep_next)

    def passage_para(self, text, first_line=170, after=35, jc="both", sz=16, line=250, bold=False):
        return self.para(text, font=F_BATANG, sz=sz, bold=bold, jc=jc, before=0, after=after,
                         line=line, first_line=first_line)

    def choice_lines(self, choices, add_blank=True):
        res = "".join(
            self.para(c, font=F_GOTHIC, sz=16, jc="both", before=8, after=20, line=245,
                      left=200, hanging=200, keep_next=(i < len(choices) - 1))
            for i, c in enumerate(choices))
        return res + self.blank_line() if add_blank else res

    def choice_grid_2_2_1(self, c1, c2, c3, c4, c5, add_blank=True):
        t2 = [{"pos": 2440}]
        res = (self.para(f"{c1}\t{c2}", font=F_GOTHIC, sz=16, jc="left", before=8, after=20,
                         line=240, tabs=t2, keep_next=True)
               + self.para(f"{c3}\t{c4}", font=F_GOTHIC, sz=16, jc="left", before=0, after=20,
                           line=240, tabs=t2, keep_next=True)
               + self.para(f"{c5}", font=F_GOTHIC, sz=16, jc="left", before=0, after=20, line=240))
        return res + self.blank_line() if add_blank else res

    def choice_grid_3_2(self, c1, c2, c3, c4, c5, add_blank=True):
        t3 = [{"pos": 1620}, {"pos": 3240}]
        res = (self.para(f"{c1}\t{c2}\t{c3}", font=F_GOTHIC, sz=16, jc="left", before=8,
                         after=20, line=240, tabs=t3, keep_next=True)
               + self.para(f"{c4}\t{c5}", font=F_GOTHIC, sz=16, jc="left", before=0, after=20,
                           line=240, tabs=t3))
        return res + self.blank_line() if add_blank else res

    def choice_grid_5(self, c1, c2, c3, c4, c5, add_blank=True):
        t5 = [{"pos": 970}, {"pos": 1940}, {"pos": 2910}, {"pos": 3880}]
        res = self.para(f"{c1}\t{c2}\t{c3}\t{c4}\t{c5}", font=F_GOTHIC, sz=16, jc="left",
                        before=12, after=20, line=240, tabs=t5)
        return res + self.blank_line() if add_blank else res

    # ---- answer key page -----------------------------------------------------

    def set_answer_key_page(self, answers, explanations, title="정답 및 해설",
                            split_after=None, exp_sz=15, exp_line=215, exp_jc="left"):
        """answers: [("1","①"), ...] / explanations: [("1. [정답 ①]", "해설..."), ...]"""
        split_idx = split_after if split_after else (len(explanations) + 1) // 2
        half = (len(answers) + 1) // 2
        row1_n = ["문항"] + [a[0] for a in answers[:half]]
        row1_a = ["정답"] + [a[1] for a in answers[:half]]
        row2_items = answers[half:]
        pad = half - len(row2_items)
        row2_n = ["문항"] + [a[0] for a in row2_items] + (["계"] + [""] * (pad - 1) if pad > 0 else [])
        row2_a = ["정답"] + [a[1] for a in row2_items] + ([f"{len(answers)}문항"] + [""] * (pad - 1) if pad > 0 else [])

        num_cols = len(row1_n)
        label_w = 846
        data_w = (FULL_W - label_w) // (num_cols - 1)
        rem = (FULL_W - label_w) - data_w * (num_cols - 1)
        col_widths = [label_w] + [data_w] * (num_cols - 2) + [data_w + rem]

        rows = [row1_n, row1_a, row2_n, row2_a]
        grid = "".join(f'<w:gridCol w:w="{w}"/>' for w in col_widths)
        trs = []
        for ridx, row in enumerate(rows):
            is_hdr = ridx in (0, 2)
            tcs = []
            for cidx, val in enumerate(row):
                shd = ('<w:shd w:val="clear" w:color="auto" w:fill="EFEFEF"/>'
                       if (is_hdr or cidx == 0) else "")
                p = self.para(val, font=F_GOTHIC, sz=15, bold=True, jc="center",
                              before=0, after=0, line=210)
                tcs.append(f'<w:tc><w:tcPr><w:tcW w:w="{col_widths[cidx]}" w:type="dxa"/>{shd}'
                           f'<w:vAlign w:val="center"/></w:tcPr>{p}</w:tc>')
            trs.append(f'<w:tr><w:trPr><w:cantSplit/></w:trPr>{"".join(tcs)}</w:tr>')

        ans_tbl = f'''<w:tbl>
  <w:tblPr>
    <w:tblW w:w="{FULL_W}" w:type="dxa"/>
    <w:tblBorders>
      <w:top w:val="single" w:sz="6" w:space="0" w:color="000000"/>
      <w:left w:val="single" w:sz="6" w:space="0" w:color="000000"/>
      <w:bottom w:val="single" w:sz="6" w:space="0" w:color="000000"/>
      <w:right w:val="single" w:sz="6" w:space="0" w:color="000000"/>
      <w:insideH w:val="single" w:sz="4" w:space="0" w:color="555555"/>
      <w:insideV w:val="single" w:sz="4" w:space="0" w:color="555555"/>
    </w:tblBorders>
    <w:tblLayout w:type="fixed"/>
    <w:tblCellMar>
      <w:top w:w="30" w:type="dxa"/><w:left w:w="25" w:type="dxa"/>
      <w:bottom w:w="30" w:type="dxa"/><w:right w:w="25" w:type="dxa"/>
    </w:tblCellMar>
  </w:tblPr>
  <w:tblGrid>{grid}</w:tblGrid>
  {"".join(trs)}
</w:tbl>'''

        exp_parts = []
        for idx, (head, desc) in enumerate(explanations):
            p = self.para(f"<b>{head}</b> {desc}", font=F_GOTHIC, sz=exp_sz, jc=exp_jc,
                          before=14, after=20, line=exp_line, left=170, hanging=170)
            exp_parts.append(p + self.col_break() if idx == split_idx - 1 else p)

        self._answer_section = {
            "title": self.para(f"<b>{title}</b>", font=F_GOTHIC, sz=22, jc="center",
                               before=0, after=70, line=260),
            "table": ans_tbl,
            "exp_xml": "".join(exp_parts),
        }

    # ---- save ----------------------------------------------------------------

    def save(self, out_docx):
        out_docx = str(out_docx)
        build = tempfile.mkdtemp(prefix="exam_docx_")
        try:
            os.makedirs(f"{build}/_rels", exist_ok=True)
            os.makedirs(f"{build}/word/_rels", exist_ok=True)
            os.makedirs(f"{build}/word/media", exist_ok=True)

            for img in self._images:
                shutil.copy(img["src"], f"{build}/word/{img['target']}")

            self._write(build, "[Content_Types].xml", f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Default Extension="png" ContentType="image/png"/>
  <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
  <Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
  <Override PartName="/word/settings.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml"/>
  <Override PartName="/word/fontTable.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.fontTable+xml"/>
  <Override PartName="/word/header1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"/>
  <Override PartName="/word/footer1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"/>
</Types>
''')

            self._write(build, "_rels/.rels", '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>
''')

            img_rels = "\n".join(
                f'  <Relationship Id="{i["rid"]}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="{i["target"]}"/>'
                for i in self._images)
            self._write(build, "word/_rels/document.xml.rels", f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rIdStyles" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
  <Relationship Id="rIdSettings" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/settings" Target="settings.xml"/>
  <Relationship Id="rIdFonts" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/fontTable" Target="fontTable.xml"/>
  <Relationship Id="rIdHdr" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/header" Target="header1.xml"/>
  <Relationship Id="rIdFtr" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer" Target="footer1.xml"/>
{img_rels}
</Relationships>
''')

            self._write(build, "word/styles.xml", f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:docDefaults>
    <w:rPrDefault><w:rPr>
      <w:rFonts w:ascii="{F_GOTHIC}" w:hAnsi="{F_GOTHIC}" w:eastAsia="{F_GOTHIC}" w:cs="{F_GOTHIC}"/>
      <w:sz w:val="18"/><w:szCs w:val="18"/>
      <w:lang w:val="en-US" w:eastAsia="ko-KR"/>
    </w:rPr></w:rPrDefault>
    <w:pPrDefault><w:pPr><w:spacing w:before="0" w:after="40" w:line="260" w:lineRule="auto"/></w:pPr></w:pPrDefault>
  </w:docDefaults>
  <w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>
</w:styles>
''')

            self._write(build, "word/settings.xml", '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:settings xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:zoom w:percent="100"/><w:defaultTabStop w:val="720"/>
  <w:compat><w:compatSetting w:name="compatibilityMode" w:uri="http://schemas.microsoft.com/office/word" w:val="15"/></w:compat>
</w:settings>
''')

            self._write(build, "word/fontTable.xml", f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:fonts xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:font w:name="{F_GOTHIC}"><w:altName w:val="Malgun Gothic"/><w:charset w:val="81"/><w:family w:val="swiss"/><w:pitch w:val="variable"/></w:font>
  <w:font w:name="{F_BATANG}"><w:altName w:val="Batang"/><w:charset w:val="81"/><w:family w:val="roman"/><w:pitch w:val="variable"/></w:font>
</w:fonts>
''')

            date_run = "" if not self.exam_date else (
                f'<w:r><w:rPr><w:rFonts w:ascii="{F_GOTHIC}" w:hAnsi="{F_GOTHIC}"'
                f' w:eastAsia="{F_GOTHIC}" w:cs="{F_GOTHIC}"/><w:color w:val="444444"/>'
                f'<w:sz w:val="16"/><w:szCs w:val="16"/></w:rPr><w:tab/>'
                f'<w:t>{esc(self.exam_date)}</w:t></w:r>')
            self._write(build, "word/header1.xml", f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:hdr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:p>
    <w:pPr>
      <w:pBdr><w:bottom w:val="single" w:sz="12" w:space="4" w:color="000000"/></w:pBdr>
      <w:tabs><w:tab w:val="right" w:pos="{FULL_W}"/></w:tabs>
      <w:spacing w:before="0" w:after="60" w:line="240" w:lineRule="auto"/>
    </w:pPr>
    <w:r><w:rPr><w:rFonts w:ascii="{F_GOTHIC}" w:hAnsi="{F_GOTHIC}" w:eastAsia="{F_GOTHIC}" w:cs="{F_GOTHIC}"/><w:color w:val="222222"/><w:sz w:val="20"/><w:szCs w:val="20"/></w:rPr><w:t xml:space="preserve">{esc(self.header_prefix)}  </w:t></w:r>
    <w:r><w:rPr><w:rFonts w:ascii="{F_GOTHIC}" w:hAnsi="{F_GOTHIC}" w:eastAsia="{F_GOTHIC}" w:cs="{F_GOTHIC}"/><w:b/><w:bCs/><w:color w:val="000000"/><w:sz w:val="27"/><w:szCs w:val="27"/></w:rPr><w:t>{esc(self.school_subject)}</w:t></w:r>
    {date_run}
  </w:p>
</w:hdr>
''')

            self._write(build, "word/footer1.xml", f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:ftr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:p>
    <w:pPr>
      <w:pBdr><w:top w:val="double" w:sz="6" w:space="6" w:color="000000"/></w:pBdr>
      <w:tabs><w:tab w:val="center" w:pos="{FULL_W // 2}"/><w:tab w:val="right" w:pos="{FULL_W}"/></w:tabs>
      <w:spacing w:before="40" w:after="0" w:line="220" w:lineRule="auto"/>
    </w:pPr>
    <w:r><w:rPr><w:rFonts w:ascii="{F_GOTHIC}" w:hAnsi="{F_GOTHIC}" w:eastAsia="{F_GOTHIC}" w:cs="{F_GOTHIC}"/><w:color w:val="444444"/><w:sz w:val="15"/><w:szCs w:val="15"/></w:rPr><w:t>{esc(self.footer_left)}</w:t></w:r>
    <w:r><w:rPr><w:rFonts w:ascii="{F_BATANG}" w:hAnsi="{F_BATANG}" w:eastAsia="{F_BATANG}" w:cs="{F_BATANG}"/><w:sz w:val="18"/><w:szCs w:val="18"/></w:rPr><w:tab/><w:t xml:space="preserve">- </w:t></w:r>
    <w:fldSimple w:instr=" PAGE "><w:r><w:rPr><w:rFonts w:ascii="{F_BATANG}" w:hAnsi="{F_BATANG}" w:eastAsia="{F_BATANG}" w:cs="{F_BATANG}"/><w:sz w:val="18"/><w:szCs w:val="18"/></w:rPr><w:t>1</w:t></w:r></w:fldSimple>
    <w:r><w:rPr><w:rFonts w:ascii="{F_BATANG}" w:hAnsi="{F_BATANG}" w:eastAsia="{F_BATANG}" w:cs="{F_BATANG}"/><w:sz w:val="18"/><w:szCs w:val="18"/></w:rPr><w:t xml:space="preserve"> -</w:t></w:r>
    <w:r><w:rPr><w:rFonts w:ascii="{F_GOTHIC}" w:hAnsi="{F_GOTHIC}" w:eastAsia="{F_GOTHIC}" w:cs="{F_GOTHIC}"/><w:color w:val="444444"/><w:sz w:val="15"/><w:szCs w:val="15"/></w:rPr><w:tab/><w:t>{esc(self.footer_right)}</w:t></w:r>
  </w:p>
</w:ftr>
''')

            sect_exam = f'''<w:sectPr>
  <w:headerReference w:type="default" r:id="rIdHdr"/>
  <w:footerReference w:type="default" r:id="rIdFtr"/>
  <w:pgSz w:w="11906" w:h="16838"/>
  <w:pgMar w:top="1080" w:right="850" w:bottom="1080" w:left="850" w:header="500" w:footer="500" w:gutter="0"/>
  <w:cols w:num="2" w:sep="1" w:space="454"/>
</w:sectPr>'''

            if self._answer_section:
                a = self._answer_section
                tail = f'''<w:p><w:pPr>{sect_exam}</w:pPr></w:p>
{a["title"]}
{a["table"]}
<w:p><w:pPr><w:spacing w:before="0" w:after="60" w:line="60" w:lineRule="exact"/><w:sectPr><w:headerReference w:type="default" r:id="rIdHdr"/><w:footerReference w:type="default" r:id="rIdFtr"/><w:type w:val="nextPage"/><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1080" w:right="850" w:bottom="1080" w:left="850" w:header="500" w:footer="500" w:gutter="0"/><w:cols w:num="1"/></w:sectPr></w:pPr></w:p>
{a["exp_xml"]}
<w:sectPr><w:headerReference w:type="default" r:id="rIdHdr"/><w:footerReference w:type="default" r:id="rIdFtr"/><w:type w:val="continuous"/><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1080" w:right="850" w:bottom="1080" w:left="850" w:header="500" w:footer="500" w:gutter="0"/><w:cols w:num="2" w:sep="1" w:space="400"/></w:sectPr>
'''
            else:
                tail = sect_exam

            body = "\n".join(self.body_parts)
            self._write(build, "word/document.xml", f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document
  xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
  xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
  xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
  xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
  xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">
  <w:body>
    {body}
    {tail}
  </w:body>
</w:document>
''')

            # XML well-formedness 검증 (xmllint 대체)
            for f in Path(build).rglob("*"):
                if f.suffix in (".xml", ".rels"):
                    try:
                        ET.parse(str(f))
                    except ET.ParseError as e:
                        raise RuntimeError(f"OOXML XML validation failed: {f.name}: {e}")

            # OOXML 스키마 핵심 규칙 검증
            doc_xml = Path(build, "word", "document.xml").read_text(encoding="utf-8")
            if re.search(r"</w:tbl>\s*</w:tc>", doc_xml):
                raise RuntimeError("OOXML violation: table cell ends with </w:tbl> instead of <w:p>")
            if re.search(r"<w:tc>(?:\s*<w:tcPr>.*?</w:tcPr>)?\s*</w:tc>", doc_xml, re.S):
                raise RuntimeError("OOXML violation: empty <w:tc> cell detected")
            for m in re.findall(r"<w:sectPr\b[^>]*>(.*?)</w:sectPr>", doc_xml, re.S):
                if re.search(r"<w:type\b.*?<w:(?:header|footer)Reference\b", m, re.S):
                    raise RuntimeError("OOXML violation: w:type precedes header/footerReference inside w:sectPr")
            for m in re.findall(r"<w:tblPr\b[^>]*>(.*?)</w:tblPr>", doc_xml, re.S):
                if re.search(r"<w:tblCellMar\b.*?<w:tblLayout\b", m, re.S):
                    raise RuntimeError("OOXML violation: w:tblCellMar precedes w:tblLayout inside w:tblPr")

            # zip (외부 zip CLI 대체)
            Path(out_docx).parent.mkdir(parents=True, exist_ok=True)
            if os.path.exists(out_docx):
                os.remove(out_docx)
            with zipfile.ZipFile(out_docx, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.write(f"{build}/[Content_Types].xml", "[Content_Types].xml")
                for root in ("_rels", "word"):
                    for f in sorted(Path(build, root).rglob("*")):
                        if f.is_file():
                            zf.write(str(f), f.relative_to(build).as_posix())
            print(f"Saved valid OOXML docx: {out_docx} "
                  f"({os.path.getsize(out_docx)} bytes, images: {len(self._images)})")
        finally:
            shutil.rmtree(build, ignore_errors=True)

    @staticmethod
    def _write(build, rel, content):
        p = Path(build, rel)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
