import io
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from core import from_chatgpt, from_messages, markdown_conversation, report
from docx_parser import docx_conversation

try:
    from app import PdfRequest, build_html_document, export_pdf, typeset_latex, validate_public_url
    APP_IMPORT_ERROR = None
except Exception as exc:
    APP_IMPORT_ERROR = str(exc)


class ImporterCoreTests(unittest.TestCase):
    def test_chatgpt_tree_order_and_roles(self):
        obj={"mapping":{"u":{"parent":None,"children":["a"],"message":{"author":{"role":"user"},"content":{"parts":["Question"]}}},"a":{"parent":"u","children":[],"message":{"author":{"role":"assistant"},"content":{"parts":["Answer"]}}}}}
        out=from_chatgpt(obj)
        self.assertEqual([(x['role'],x['content']) for x in out],[('user','Question'),('assistant','Answer')])

    def test_generic_messages(self):
        title,out=from_messages({"title":"A","messages":[{"role":"human","text":"Hi"},{"role":"assistant","text":"Hello"}]} ,"x")
        self.assertEqual(title,"A")
        self.assertEqual(len(out),2)
        self.assertEqual(out[0]['role'],'user')

    def test_chatgpt_image_asset_pointer_is_reported(self):
        obj={"mapping":{"u":{"parent":None,"children":[],"message":{"author":{"role":"user"},"content":{"parts":["Look at this",{"content_type":"image_asset_pointer","asset_pointer":"file-service://image-1"}]}}}}}
        out=from_chatgpt(obj)
        self.assertEqual(out[0]['images'],['file-service://image-1'])
        self.assertEqual(report(out)['image_count'],1)

    def test_markdown_structure_counts(self):
        raw="User:\nSee $x^2$ https://example.org\n\n|a|b|\n|--|--|\nAssistant:\n```py\nprint(1)\n```"
        _,out=markdown_conversation(raw)
        counts=report(out)
        self.assertEqual(len(out),2)
        self.assertGreaterEqual(counts['formula_count'],1)
        self.assertEqual(counts['table_count'],1)
        self.assertEqual(counts['code_block_count'],1)
        self.assertEqual(counts['link_count'],1)

    def test_docx_keeps_paragraphs_and_table_structure(self):
        from docx import Document
        document=Document()
        document.add_paragraph('Notes from the conversation')
        table=document.add_table(rows=1,cols=2)
        table.cell(0,0).text='Topic'
        table.cell(0,1).text='Value'
        stream=io.BytesIO()
        document.save(stream)
        _,messages=docx_conversation(stream.getvalue())
        self.assertIn('Notes from the conversation',messages[0]['content'])
        self.assertIn('<table>',messages[0]['content'])


@unittest.skipIf(APP_IMPORT_ERROR is not None, f"Backend integration dependencies are unavailable: {APP_IMPORT_ERROR}")
class BackendIntegrationTests(unittest.TestCase):
    def test_formula_converts_offline_and_leaves_code_intact(self):
        rendered=typeset_latex('<p>Energy $E=mc^2$</p><pre><code>print("$literal$")</code></pre>')
        self.assertIn('<math',rendered)
        self.assertIn('$literal$',rendered)

    def test_html_export_is_standalone_and_sanitized(self):
        req=PdfRequest(conversation={"title":"Local report","source":"Test","messages":[{"role":"assistant","content":"Energy is $E=mc^2$.\n\n|A|B|\n|--|--|\n|x|y|\n\n<script>alert(1)</script>","format":"markdown"}]},title="Local report")
        document=build_html_document(req)
        self.assertIn('<!doctype html>',document.lower())
        self.assertIn('<math',document)
        self.assertIn('<table>',document)
        self.assertNotIn('<script>alert(1)</script>',document)

    def test_pdf_contains_long_conversation_content(self):
        import asyncio
        from pypdf import PdfReader
        messages=[{"role":"assistant","content":f"Output checkpoint {i}. This is a realistic paragraph preserved in the rendered document."*10,"format":"text"} for i in range(30)]
        req=PdfRequest(conversation={"title":"Long chat","source":"Test","messages":messages},title="Long chat")
        response=asyncio.run(export_pdf(req))
        self.assertEqual(response.media_type,"application/pdf")
        reader=PdfReader(io.BytesIO(response.body))
        text="\n".join(page.extract_text() or "" for page in reader.pages)
        self.assertGreater(reader.get_num_pages(),1)
        for marker in ("Output checkpoint 0","Output checkpoint 15","Output checkpoint 29"):
            self.assertIn(marker,text)

    def test_rejects_local_and_non_http_url(self):
        for url in ('http://127.0.0.1','file:///etc/passwd','http://localhost:9000'):
            with self.assertRaises(Exception):
                validate_public_url(url)


if __name__=='__main__':
    unittest.main(verbosity=2)
