"""Dependency-free conversation normalization and import helpers."""
import re
from datetime import datetime, timezone
from typing import Any

def platform_for(name: str) -> str:
    n=name.lower()
    for needle, label in (("chatgpt","ChatGPT"),("claude","Claude"),("gemini","Gemini"),("perplexity","Perplexity"),("copilot","Copilot"),("deepseek","DeepSeek"),("grok","Grok"),("mistral","Mistral")):
        if needle in n: return label
    return "Other / imported text"

def text_of(value: Any) -> str:
    if isinstance(value, str): return value
    if isinstance(value, list):
        parts=[]
        for x in value:
            if isinstance(x, str): parts.append(x)
            elif isinstance(x, dict):
                if isinstance(x.get("text"),str): parts.append(x["text"])
                elif x.get("type") in ("image", "image_url"): parts.append("[Image attachment]")
        return "\n".join(parts)
    if isinstance(value, dict):
        if "parts" in value: return text_of(value["parts"])
        return "\n".join(text_of(v) for v in value.values() if isinstance(v,(str,list)))
    return ""

def chatgpt_content(content: dict) -> tuple[str, list[str]]:
    """Extract text and image asset pointers from ChatGPT's varied content parts."""
    parts=content.get("parts") or []
    if not parts and isinstance(content.get("text"),str): parts=[content["text"]]
    if not isinstance(parts,list): parts=[parts]
    texts=[]; images=[]
    for part in parts:
        if isinstance(part,str):
            texts.append(part); continue
        if not isinstance(part,dict): continue
        kind=str(part.get("content_type") or part.get("type") or "").lower()
        pointer=part.get("asset_pointer") or part.get("image_url") or part.get("url")
        if "image" in kind or part.get("asset_pointer") or part.get("image_url"):
            if isinstance(pointer,dict): pointer=pointer.get("url") or pointer.get("asset_pointer")
            images.append(str(pointer or "Image attachment"))
            texts.append(f"[Image attachment: {pointer or 'image data is not present in this export'}]")
        elif isinstance(part.get("text"),str): texts.append(part["text"])
        elif "text" in kind: texts.append(text_of(part))
    return "\n".join(t for t in texts if t).strip(),images

def normalize_timestamp(value: Any) -> Any:
    if isinstance(value,(int,float)):
        try: return datetime.fromtimestamp(value,tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        except (OverflowError,OSError,ValueError): return str(value)
    return value

def from_chatgpt(data: dict) -> list[dict]:
    mapping=data.get("mapping") or {}
    nodes=list(mapping.values())
    # Walk the explicit parent/child tree first; use timestamps for disconnected nodes.
    roots=[(k,v) for k,v in mapping.items() if not v.get("parent") or v.get("parent") not in mapping]
    ordered=[]; seen=set()
    def visit(key):
        if key in seen or key not in mapping: return
        seen.add(key); node=mapping[key]; ordered.append(node)
        for child in node.get("children",[]) or []: visit(child)
    for key,_ in roots: visit(key)
    ordered += sorted((v for k,v in mapping.items() if k not in seen), key=lambda x: (x.get("message") or {}).get("create_time") or 0)
    out=[]
    for node in ordered:
        m=node.get("message") or {}; author=m.get("author") or {}; role=author.get("role")
        if role not in ("user","assistant","tool"): continue
        if role=="tool": role="assistant"
        content=m.get("content") or {}; body,images=chatgpt_content(content)
        for attachment in (m.get("metadata") or {}).get("attachments",[]) or []:
            if isinstance(attachment,dict):
                ref=attachment.get("name") or attachment.get("asset_pointer") or attachment.get("id") or "file attachment"
                images.append(str(ref)); body += f"\n[Attachment: {ref}]"
        if not body: continue
        out.append({"role":role,"content":body,"timestamp":normalize_timestamp(m.get("create_time")),"images":images,"format":"text"})
    return out

def from_messages(data: Any, source: str) -> tuple[str,list[dict]]:
    title="Imported conversation"
    if isinstance(data,list) and data and isinstance(data[0],dict) and "mapping" in data[0]: data=data[0]
    if isinstance(data,dict):
        title=data.get("title") or data.get("name") or title
        if isinstance(data.get("mapping"),dict): return title,from_chatgpt(data)
        for key in ("messages","chat_messages","conversation","turns"):
            arr=data.get(key)
            if isinstance(arr,list):
                messages=[]
                for item in arr:
                    if not isinstance(item,dict): continue
                    role=str(item.get("role") or item.get("sender") or item.get("author") or "assistant").lower()
                    role="user" if any(x in role for x in ("human","user")) else "assistant"
                    body=text_of(item.get("content",item.get("text",item.get("message",""))))
                    if body: messages.append({"role":role,"content":body,"timestamp":item.get("timestamp") or item.get("created_at"),"images":[],"format":"text"})
                if messages: return title,messages
        # Claude exports can be nested under chat_messages; Gemini JSON may use chunked turns.
    return title,[]

def markdown_conversation(raw: str) -> tuple[str,list[dict]]:
    title="Imported conversation"; role="assistant"; buf=[]; messages=[]
    def flush():
        nonlocal buf
        text="\n".join(buf).strip()
        if text: messages.append({"role":role,"content":text,"timestamp":None,"images":re.findall(r"!\[[^]]*\]\(([^)]+)\)",text),"format":"markdown"})
        buf=[]
    for line in raw.splitlines():
        match=re.match(r"^\s*(?:#{1,4}\s*)?(User|Human|Assistant|Claude|ChatGPT|Gemini)\s*:?\s*$",line,re.I)
        if match:
            flush(); role="user" if match.group(1).lower() in ("user","human") else "assistant"
        else: buf.append(line)
    flush()
    if not messages and raw.strip(): messages=[{"role":"assistant","content":raw,"timestamp":None,"images":re.findall(r"!\[[^]]*\]\(([^)]+)\)",raw),"format":"markdown"}]
    return title,messages

def report(messages:list[dict]) -> dict:
    combined="\n".join(m["content"] for m in messages)
    image_count=sum(len(m.get("images",[])) + (0 if m.get("images") else len(re.findall(r"\[Image attachment(?:[:\]])",m.get("content","")))) for m in messages)
    formula_count=len(re.findall(r"\$\$.*?\$\$|\\\[.*?\\\]|(?<!\\)\$[^$]+\$",combined,re.S))
    warnings=[]
    if formula_count: warnings.append("LaTeX formulas are converted to MathML locally; unsupported expressions remain as source text.")
    if image_count: warnings.append("Unavailable image asset pointers are preserved as placeholders.")
    pipe_lines=re.findall(r"(?m)^\s*\|.*\|\s*$",combined)
    separators=sum(bool(re.fullmatch(r"\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)+\|?\s*",line)) for line in pipe_lines)
    return {"message_count":len(messages),"image_count":image_count,"formula_count":formula_count,"table_count":separators+len(re.findall(r"<table\b",combined,re.I)),"code_block_count":combined.count("```" )//2+len(re.findall(r"<(?:pre|code)\b",combined,re.I)),"link_count":len(re.findall(r"https?://\S+",combined)),"warnings":warnings}

def package(title:str, messages:list[dict], source:str) -> dict:
    return {"title":title,"source":source,"messages":messages,"report":report(messages)}
