"""DOCX conversation adapter. Reads embedded assets without extracting files."""
import base64
import html
from io import BytesIO
import re

def docx_conversation(data: bytes) -> tuple[str,list[dict]]:
    """Extract DOCX paragraphs, tables and inline image bytes without writing files."""
    from docx import Document
    from docx.oxml.ns import qn
    from docx.oxml.text.paragraph import CT_P
    from docx.oxml.table import CT_Tbl
    from docx.text.paragraph import Paragraph
    from docx.table import Table
    doc=Document(BytesIO(data)); fragments=[]; image_refs=[]
    def paragraph_html(paragraph):
        content=[]
        for run in paragraph.runs:
            value=html.escape(run.text).replace("\n","<br>")
            if run.bold: value=f"<strong>{value}</strong>"
            if run.italic: value=f"<em>{value}</em>"
            if run.underline: value=f"<u>{value}</u>"
            content.append(value)
            for blip in run._r.xpath('.//a:blip'):
                rid=blip.get(qn('r:embed')); rel=doc.part.related_parts.get(rid) if rid else None
                if rel:
                    mime=rel.content_type if rel.content_type.startswith('image/') else 'application/octet-stream'
                    uri=f"data:{mime};base64,{base64.b64encode(rel.blob).decode('ascii')}"
                    content.append('[Embedded image]'); image_refs.append(uri)
                else:
                    content.append('[DOCX image attachment unavailable]'); image_refs.append("Unavailable DOCX image")
        text="".join(content)
        if not text.strip(): return ""
        style=(paragraph.style.name or "").lower()
        heading=re.fullmatch(r"heading\s+([1-4])",style)
        tag=f"h{heading.group(1)}" if heading else "p"
        return f"<{tag}>{text}</{tag}>"
    # Walk actual body children so tables stay in their original position among paragraphs.
    for child in doc.element.body.iterchildren():
        if isinstance(child,CT_P):
            fragment=paragraph_html(Paragraph(child,doc))
            if fragment: fragments.append(fragment)
        elif isinstance(child,CT_Tbl):
            table=Table(child,doc); rows=[]
            for row in table.rows:
                cells="".join(f"<td>{html.escape(cell.text)}</td>" for cell in row.cells)
                rows.append(f"<tr>{cells}</tr>")
            if rows: fragments.append("<table><tbody>"+"".join(rows)+"</tbody></table>")
    body="".join(fragments)
    if not body: raise ValueError("No readable paragraphs, tables, or images were found in this DOCX.")
    return "Imported DOCX conversation",[{"role":"assistant","content":body,"timestamp":None,"images":image_refs,"format":"html"}]
