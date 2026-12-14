"""Local conversation importer and PDF service. No conversation data is persisted."""
from __future__ import annotations
import html, ipaddress, json, re, socket, zipfile
from io import BytesIO
from typing import Any
from urllib.parse import urljoin, urlparse

import bleach
import httpx
from bs4 import BeautifulSoup
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import BaseModel
try:
    from .docx_parser import docx_conversation
except ImportError:  # Running as `uvicorn app:app` from the backend directory.
    from docx_parser import docx_conversation

try:
    from .core import chatgpt_content, from_chatgpt, from_messages, markdown_conversation, normalize_timestamp, package, platform_for, report, text_of
except ImportError:  # Running as `uvicorn app:app` from the backend directory.
    from core import chatgpt_content, from_chatgpt, from_messages, markdown_conversation, normalize_timestamp, package, platform_for, report, text_of


app = FastAPI(title="Universal AI Chat to PDF", version="1.0")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173", "null"], allow_credentials=False, allow_methods=["GET", "POST"], allow_headers=["Content-Type"])
MAX_UPLOAD = 20 * 1024 * 1024
MAX_URL = 8 * 1024 * 1024
MATHML_TAGS = {"math", "mrow", "mi", "mn", "mo", "ms", "mtext", "mspace", "msup", "msub", "msubsup", "mfrac", "msqrt", "mroot", "mfenced", "mtable", "mtr", "mtd", "munder", "mover", "munderover", "mmultiscripts", "mprescripts", "menclose", "mstyle", "mphantom", "semantics", "annotation"}
ALLOWED_TAGS = set(bleach.sanitizer.ALLOWED_TAGS) | {"p", "br", "pre", "code", "h1", "h2", "h3", "h4", "ul", "ol", "li", "blockquote", "hr", "table", "thead", "tbody", "tr", "th", "td", "img", "a", "strong", "em", "u", "del", "sup", "sub"} | MATHML_TAGS
SAFE_ATTRIBUTES = {"a": ["href", "title"], "img": ["src", "alt", "title"], "th": ["colspan", "rowspan"], "td": ["colspan", "rowspan"], "math": ["xmlns", "display"], "mtable": ["columnalign", "rowalign"], "mtd": ["columnalign", "rowalign"], "mstyle": ["mathvariant", "displaystyle", "scriptlevel"], "mo": ["stretchy", "fence", "separator", "lspace", "rspace"], "annotation": ["encoding"]}

class PdfRequest(BaseModel):
    conversation: dict[str, Any]
    title: str = "AI Conversation"
    theme: str = "professional"
    page_size: str = "A4"
    font_size: int = 11
    show_timestamps: bool = True
    show_page_numbers: bool = True







def html_conversation(raw: str, title: str="Imported conversation") -> tuple[str,list[dict]]:
    soup=BeautifulSoup(raw,"lxml")
    safe=bleach.clean(str(soup),tags=ALLOWED_TAGS,attributes=SAFE_ATTRIBUTES,protocols={"http","https","mailto","data"},strip=True)
    soup=BeautifulSoup(safe,"lxml")
    title=(soup.title.get_text(" ",strip=True) if soup.title else title)
    blocks=soup.select("[data-message-author-role], [data-testid*='conversation-turn'], .message, .chat-message, article")
    messages=[]
    if blocks:
        for el in blocks:
            body=str(el)
            if not el.get_text(" ",strip=True) and not el.select("img"): continue
            role="user" if re.search(r"user|human",str(el.attrs).lower()) else "assistant"
            messages.append({"role":role,"content":body,"timestamp":None,"images":[img.get("src") for img in el.select("img[src]")],"format":"html"})
    else:
        body=soup.body or soup
        messages=[{"role":"assistant","content":str(body),"timestamp":None,"images":[img.get("src") for img in body.select("img[src]")],"format":"html"}]
    return title,messages





@app.get("/api/health")
def health(): return {"status":"ok","service":"local"}

@app.post("/api/import/paste")
async def import_paste(text:str=Form(...), format:str=Form("auto")):
    if len(text.encode("utf-8")) > MAX_UPLOAD: raise HTTPException(413,"Pasted content exceeds the 20 MB limit.")
    mode=format.lower()
    if mode=="auto":
        mode="html" if re.search(r"<\s*(?:html|body|div|p|article|table)\b",text,re.I) else "markdown"
    if mode=="html": title,messages=html_conversation(text)
    elif mode in ("markdown","text","latex"): title,messages=markdown_conversation(text)
    else: raise HTTPException(400,"Choose automatic, HTML, Markdown or plain text import.")
    return package(title,messages,"Pasted conversation")

@app.post("/api/import/file")
async def import_file(file: UploadFile=File(...)):
    data=await file.read(MAX_UPLOAD+1)
    if len(data)>MAX_UPLOAD: raise HTTPException(413,"File exceeds the 20 MB import limit.")
    name=file.filename or "conversation.txt"; ext=name.lower().rsplit(".",1)[-1] if "." in name else ""
    source=platform_for(name)
    try:
        if ext=="zip":
            with zipfile.ZipFile(BytesIO(data)) as z:
                candidates=[n for n in z.namelist() if not n.startswith("/") and ".." not in n.split("/") and n.lower().endswith((".json",".html",".htm",".md",".txt")) and z.getinfo(n).file_size<=MAX_UPLOAD]
                if not candidates: raise HTTPException(415,"ZIP contains no supported conversation file.")
                # Do not extract paths; read the largest supported conversation file directly.
                name=max(candidates,key=lambda n:z.getinfo(n).file_size); data=z.read(name); ext=name.lower().rsplit(".",1)[-1]; source=platform_for(name)
        if ext=="docx":
            title,messages=docx_conversation(data)
        elif ext in ("json",):
            obj=json.loads(data.decode("utf-8-sig")); title,messages=from_messages(obj,source)
            if not messages: raise ValueError("No supported message structure found in JSON.")
        elif ext in ("html","htm"): title,messages=html_conversation(data.decode("utf-8-sig",errors="replace"))
        elif ext in ("md","markdown","txt"): title,messages=markdown_conversation(data.decode("utf-8-sig",errors="replace"))
        else: raise HTTPException(415,"Supported formats: JSON, HTML, Markdown, TXT, DOCX and ZIP.")
        return package(title,messages,source)
    except HTTPException: raise
    except Exception as exc: raise HTTPException(400,f"Could not import this file: {exc}")

def validate_public_url(url:str) -> str:
    parsed=urlparse(url)
    if parsed.scheme not in ("http","https") or not parsed.hostname: raise HTTPException(400,"Only complete HTTP or HTTPS public URLs are supported.")
    host=parsed.hostname.lower().rstrip(".")
    if host in ("localhost","metadata.google.internal") or host.endswith((".localhost",".local",".internal")): raise HTTPException(400,"Local and internal network addresses are blocked.")
    try:
        answers=socket.getaddrinfo(host,parsed.port or (443 if parsed.scheme=="https" else 80),type=socket.SOCK_STREAM)
        for answer in answers:
            ip=ipaddress.ip_address(answer[4][0])
            if not ip.is_global: raise HTTPException(400,"This URL points to a private or reserved network address and is blocked.")
    except socket.gaierror: raise HTTPException(400,"The URL host could not be resolved.")
    return url

async def get_public_html(url:str) -> tuple[str,str]:
    current=validate_public_url(url)
    async with httpx.AsyncClient(follow_redirects=False,trust_env=False,timeout=httpx.Timeout(12),headers={"User-Agent":"UniversalChatPDF/1.0 (local user-requested import)"}) as client:
        for _ in range(5):
            validate_public_url(current)
            async with client.stream("GET",current) as response:
                if response.status_code in (301,302,303,307,308):
                    location=response.headers.get("location")
                    if not location: break
                    current=urljoin(current,location); continue
                if response.status_code==401 or response.status_code==403: raise HTTPException(403,"This conversation requires login or is not publicly accessible. Export or paste the conversation instead.")
                response.raise_for_status()
                if "html" not in response.headers.get("content-type","").lower(): raise HTTPException(415,"The URL did not return an HTML page.")
                chunks=[]; total=0
                async for chunk in response.aiter_bytes():
                    total+=len(chunk)
                    if total>MAX_URL: raise HTTPException(413,"The public page exceeds the 8 MB limit.")
                    chunks.append(chunk)
                return current,b"".join(chunks).decode(response.encoding or "utf-8",errors="replace")
    raise HTTPException(400,"Too many redirects or unsupported URL response.")

@app.post("/api/import/url")
async def import_url(url:str=Form(...)):
    final,raw=await get_public_html(url)
    title,messages=html_conversation(raw)
    # Public share pages frequently expose transcript data as JSON script blobs.
    if len(messages)==1 and len(messages[0]["content"])<500:
        scripts=BeautifulSoup(raw,"lxml").find_all("script",type="application/ld+json")
        for script in scripts:
            try:
                title,messages=from_messages(json.loads(script.string or "{}"),platform_for(urlparse(final).hostname or ""))
                if messages: break
            except Exception: continue
    if not messages: raise HTTPException(422,"No conversation messages were detected on this public page. Try an official export or paste the conversation.")
    return package(title,messages,platform_for(urlparse(final).hostname or ""))

def esc(v:Any)->str: return html.escape(str(v or ""),quote=True)

def safe_export_html(value:str) -> str:
    """Sanitize imported markup and replace remote image loads with clear placeholders."""
    clean=bleach.clean(value,tags=ALLOWED_TAGS,attributes=SAFE_ATTRIBUTES,protocols={"http","https","mailto","data"},strip=True)
    soup=BeautifulSoup(clean,"lxml")
    for image in soup.find_all("img"):
        src=image.get("src","")
        if not src.startswith("data:image/"):
            image.replace_with(f"[Image unavailable for offline PDF: {image.get('alt') or src or 'image'}]")
    return "".join(str(child) for child in (soup.body or soup).contents)

def typeset_latex(value:str) -> str:
    """Convert common LaTeX delimiters to offline MathML without touching code."""
    from latex2mathml.converter import convert
    protected=[]
    def protect(match):
        protected.append(match.group(0))
        return f"MATHCODETOKEN{len(protected)-1}END"
    value=re.sub(r"<pre\b[^>]*>.*?</pre\s*>|<code\b[^>]*>.*?</code\s*>",protect,value,flags=re.I|re.S)
    patterns=[(r"\$\$(.+?)\$\$","block"),(r"\\\[(.+?)\\\]","block"),(r"\\\((.+?)\\\)","inline"),(r"(?<!\\)\$(?!\$)(.+?)(?<!\\)\$","inline")]
    for pattern,display in patterns:
        def replace(match):
            try: return convert(match.group(1).strip(),display=display)
            except Exception: return html.escape(match.group(0))
        value=re.sub(pattern,replace,value,flags=re.S)
    for i,block in enumerate(protected): value=value.replace(f"MATHCODETOKEN{i}END",block)
    return value

def build_html_document(req: PdfRequest) -> str:
    """Build a standalone, script-free HTML document shared with the PDF renderer."""
    messages=req.conversation.get("messages",[])
    cards=[]
    for m in messages:
        content=m.get("content",""); fmt=m.get("format","text")
        if fmt=="html": body=safe_export_html(content)
        else:
            import mistune
            body=safe_export_html(mistune.create_markdown(plugins=["table", "strikethrough"])(content))
        for image_ref in m.get("images",[]) or []:
            if isinstance(image_ref,str) and image_ref.startswith("data:image/") and image_ref not in body:
                body += f'<p><img src="{html.escape(image_ref,quote=True)}" alt="Embedded conversation image"></p>'
        body=safe_export_html(typeset_latex(body))
        role=esc(m.get("role","assistant")).title()
        stamp=f'<time>{esc(m.get("timestamp"))}</time>' if req.show_timestamps and m.get("timestamp") else ""
        cards.append(f'<article class="message {role.lower()}"><header><span>{role}</span>{stamp}</header><section>{body}</section></article>')
    title=esc(req.title or req.conversation.get("title") or "AI Conversation")
    source=esc(req.conversation.get("source","Imported conversation"))
    theme=req.theme if req.theme in ("original","professional","minimal","academic") else "professional"
    font_size=max(8,min(req.font_size,20))
    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title><style>
:root{{color-scheme:light;font-family:Arial,"DejaVu Sans",sans-serif;color:#202633;background:#fff}}*{{box-sizing:border-box}}body{{max-width:900px;margin:0 auto;padding:48px 56px;font-size:{font_size}pt;line-height:1.6}}h1{{font-size:24pt;margin:0 0 4pt}}.meta{{color:#687387;font-size:9pt;margin-bottom:24pt}}.message{{border-left:3px solid #bac2d1;padding:5pt 0 5pt 13pt;margin:0 0 18pt;break-inside:auto}}.message.user{{border-color:#5874d6}}.message header{{font-size:9pt;font-weight:700;color:#566176;margin-bottom:5pt;display:flex;justify-content:space-between}}time{{font-weight:400;color:#8892a3}}p{{margin:0 0 8pt}}pre{{white-space:pre-wrap;overflow-wrap:anywhere;background:#f3f5f8;padding:10pt;border-radius:4pt;font:9pt/1.45 ui-monospace,monospace;overflow-x:auto}}code{{font-family:ui-monospace,monospace}}table{{border-collapse:collapse;width:100%;table-layout:fixed;font-size:9pt;margin:8pt 0}}thead{{display:table-header-group}}tr{{break-inside:avoid}}td,th{{border:1px solid #ccd2dc;padding:5pt;vertical-align:top;overflow-wrap:anywhere}}th{{background:#f3f5f8}}img{{max-width:100%;height:auto;max-height:220mm;object-fit:contain}}blockquote{{margin:7pt 0;padding-left:10pt;border-left:2px solid #abb4c3;color:#596274}}a{{color:#3159bd;overflow-wrap:anywhere}}body.original .message{{background:#f7f8fb;padding:10pt;border-radius:7pt;border:0}}body.minimal .message{{border-color:#333}}body.academic{{font-family:"DejaVu Serif",serif}}math[display="block"]{{display:block;text-align:center;margin:9pt auto;overflow-x:auto}}@media(max-width:700px){{body{{padding:24px 16px}}}}@media print{{@page{{size:{req.page_size if req.page_size in ("A4","Letter","Legal") else "A4"};margin:20mm 18mm 22mm}}body{{max-width:none;padding:0}}.message{{break-inside:auto}}}}
</style></head><body class="{theme}"><header class="document-title"><h1>{title}</h1><div class="meta">{source} · {len(messages)} messages</div></header>{''.join(cards)}</body></html>'''

@app.post("/api/export/html")
async def export_html(req: PdfRequest):
    if not req.conversation.get("messages"): raise HTTPException(400,"There are no messages to export.")
    try:
        document=build_html_document(req)
        return Response(document,media_type="text/html; charset=utf-8",headers={"Content-Disposition":"attachment; filename=conversation.html"})
    except Exception as exc:
        raise HTTPException(500,f"HTML generation failed: {exc}")

@app.post("/api/export/pdf")
async def export_pdf(req:PdfRequest):
    if not req.conversation.get("messages"): raise HTTPException(400,"There are no messages to export.")
    try:
        from playwright.async_api import async_playwright
        messages=req.conversation["messages"]
        cards=[]
        for m in messages:
            content=m.get("content","")
            fmt=m.get("format","text")
            if fmt=="html": body=safe_export_html(content)
            else:
                # Render markdown with raw HTML escaped; links and code remain safe.
                import mistune
                body=safe_export_html(mistune.create_markdown(plugins=["table", "strikethrough"])(content))
            for image_ref in m.get("images",[]) or []:
                if isinstance(image_ref,str) and image_ref.startswith("data:image/") and image_ref not in body:
                    body += f'<p><img src="{html.escape(image_ref,quote=True)}" alt="Embedded conversation image"></p>'
            body=safe_export_html(typeset_latex(body))
            role=esc(m.get("role","assistant")).title()
            stamp=f'<time>{esc(m.get("timestamp"))}</time>' if req.show_timestamps and m.get("timestamp") else ""
            cards.append(f'<article class="message {role.lower()}"><header>{role}{stamp}</header><section>{body}</section></article>')
        title=esc(req.title or req.conversation.get("title") or "AI Conversation")
        source=esc(req.conversation.get("source","Imported conversation"))
        theme=req.theme if req.theme in ("original","professional","minimal","academic") else "professional"
        doc=f'''<!doctype html><html><head><meta charset="utf-8"><title>{title}</title><style>
@page{{size:{req.page_size if req.page_size in ("A4","Letter","Legal") else "A4"};margin:20mm 18mm 22mm}}*{{box-sizing:border-box}}body{{font: {max(8,min(req.font_size,20))}pt/1.55 Inter,"DejaVu Sans",Arial,sans-serif;color:#202633}}h1{{font-size:24pt;margin:0 0 4pt}}.meta{{color:#687387;font-size:9pt;margin-bottom:22pt}}.message{{border-left:3px solid #bac2d1;padding:3pt 0 3pt 13pt;margin:0 0 18pt;break-inside:auto}}.message.user{{border-color:#5874d6}}.message header{{font-size:9pt;font-weight:700;color:#566176;margin-bottom:5pt;display:flex;justify-content:space-between}}time{{font-weight:400;color:#8892a3}}p{{margin:0 0 8pt}}pre{{white-space:pre-wrap;overflow-wrap:anywhere;background:#f3f5f8;padding:10pt;border-radius:4pt;font:9pt/1.45 ui-monospace,monospace;break-inside:auto}}code{{font-family:ui-monospace,monospace}}table{{border-collapse:collapse;width:100%;table-layout:fixed;font-size:9pt;margin:8pt 0;display:table}}thead{{display:table-header-group}}tr{{break-inside:avoid}}td,th{{border:1px solid #ccd2dc;padding:5pt;vertical-align:top;overflow-wrap:anywhere}}th{{background:#f3f5f8}}img{{max-width:100%;height:auto;max-height:220mm;object-fit:contain}}blockquote{{margin:7pt 0;padding-left:10pt;border-left:2px solid #abb4c3;color:#596274}}a{{color:#3159bd;overflow-wrap:anywhere}}.cover{{page-break-after:always;padding-top:35vh}}footer{{position:fixed;bottom:-14mm;left:0;right:0;text-align:center;font-size:8pt;color:#8992a1}}body.original .message{{background:#f7f8fb;padding:10pt;border-radius:7pt;border:0}}body.minimal .message{{border-color:#333}}body.academic{{font-family:"DejaVu Serif",serif}}body.academic h1{{font-family:Arial,sans-serif}}.content{{orphans:3;widows:3}}math[display="block"]{{display:block;text-align:center;margin:9pt auto;overflow-x:auto}}math{{font-size:1em}}{'' if req.show_page_numbers else '@page{ @bottom-center{content:none} }'}
</style></head><body class="{theme}"><div class="cover"><h1>{title}</h1><div class="meta">{source} · {len(messages)} messages</div></div>{''.join(cards)}<footer>{title} · <span class="pageNumber"></span></footer><script>document.querySelectorAll('a[href]').forEach(a=>a.setAttribute('target','_blank'));window.addEventListener('load',()=>setTimeout(()=>window.status='ready',1000));</script></body></html>'''
        async with async_playwright() as p:
            browser=await p.chromium.launch(headless=True)
            page=await browser.new_page()
            await page.route("**/*",lambda route: route.abort() if not route.request.url.startswith("data:") else route.continue_())
            await page.set_content(doc,wait_until="domcontentloaded",timeout=25000)
            pdf=await page.pdf(format=req.page_size if req.page_size in ("A4","Letter","Legal") else "A4",print_background=True,display_header_footer=req.show_page_numbers,footer_template='<div style="font-size:8px;width:100%;text-align:center;color:#889">Page <span class="pageNumber"></span></div>',header_template='<div></div>',margin={"top":"20mm","bottom":"22mm","left":"18mm","right":"18mm"})
            await browser.close()
        return Response(pdf,media_type="application/pdf",headers={"Content-Disposition":f'attachment; filename="conversation.pdf"'})
    except HTTPException: raise
    except Exception as exc: raise HTTPException(500,f"PDF rendering failed. Install Chromium with `playwright install chromium`. Details: {exc}")

