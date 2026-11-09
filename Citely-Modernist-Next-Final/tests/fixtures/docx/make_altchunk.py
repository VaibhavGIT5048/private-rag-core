"""Builds altchunk.docx from sample.docx: the same document plus an embedded HTML chunk (w:altChunk) whose
markup tries to run script in the page that shows it. The only effect it tries is to set window.__altChunkRan,
which tests/browser/viewer-docx.spec.ts requires to stay unset. Run: python3 make_altchunk.py"""
import re
import zipfile
from pathlib import Path

HERE = Path(__file__).parent
HTML = ('<html><body><p>EMBEDDED_CHUNK_TEXT</p>'
        '<img src="x" onerror="try{parent.__altChunkRan=1;window.__altChunkRan=1}catch(e){}">'
        '<script>try{parent.__altChunkRan=1;window.__altChunkRan=1}catch(e){}</script></body></html>')

with zipfile.ZipFile(HERE / "sample.docx") as src, zipfile.ZipFile(HERE / "altchunk.docx", "w", zipfile.ZIP_DEFLATED) as out:
    for item in src.infolist():
        data = src.read(item.filename)
        if item.filename == "[Content_Types].xml":
            data = data.replace(b"<Default Extension=\"png\"", b'<Default Extension="html" ContentType="text/html"/><Default Extension="png"', 1)
        elif item.filename == "word/_rels/document.xml.rels":
            data = data.replace(b"</Relationships>", b'<Relationship Id="rIdAlt" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/aFChunk" Target="afchunk.html"/></Relationships>')
        elif item.filename == "word/document.xml":
            data = re.sub(rb"(<w:body>)", rb'\1<w:altChunk r:id="rIdAlt"/>', data, count=1)
        out.writestr(item, data)
    out.writestr("word/afchunk.html", HTML)
