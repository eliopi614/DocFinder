"""Lightweight document text extractor for DocFinder.

Uses Python standard library (zipfile + xml.etree.ElementTree) for Office XML
formats (.docx, .xlsx, .pptx) so it works even without third-party packages.
"""

from __future__ import annotations

import html
import mmap
import os
import posixpath
import re
import xml.etree.ElementTree as ET
import zipfile
import zlib


def _clean_text(text: str, max_chars: int) -> str:
    text = text.encode("utf-8", errors="ignore").decode("utf-8")
    text = re.sub(r"\r\n?", "\n", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if max_chars > 0 and len(text) > max_chars:
        return text[:max_chars]
    return text


def _read_plain_text(path: str, max_chars: int) -> str:
    for enc in ("utf-8-sig", "utf-8", "gb18030", "gbk"):
        try:
            with open(path, "r", encoding=enc) as f:
                data = f.read(max_chars * 2 if max_chars > 0 else -1)
            return data
        except UnicodeDecodeError:
            continue
        except OSError:
            return ""
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            return f.read(max_chars * 2 if max_chars > 0 else -1)
    except OSError:
        return ""


def _strip_html(raw: str) -> str:
    raw = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", raw)
    raw = re.sub(r"(?s)<[^>]+>", " ", raw)
    return html.unescape(raw)


def _extract_docx(path: str) -> str:
    parts: list[str] = []
    with zipfile.ZipFile(path, "r") as zf:
        if "word/document.xml" not in zf.namelist():
            return ""
        root = ET.fromstring(zf.read("word/document.xml"))
        for elem in root.iter():
            tag = elem.tag.rsplit("}", 1)[-1]
            if tag == "t" and elem.text:
                parts.append(elem.text)
            elif tag in ("p", "tr", "br"):
                parts.append("\n")
    return "".join(parts)


def _extract_xlsx(path: str) -> str:
    parts: list[str] = []
    with zipfile.ZipFile(path, "r") as zf:
        names = zf.namelist()
        shared: list[str] = []
        if "xl/sharedStrings.xml" in names:
            sroot = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in sroot.iter():
                if si.tag.rsplit("}", 1)[-1] == "si":
                    texts = [
                        t.text
                        for t in si.iter()
                        if t.tag.rsplit("}", 1)[-1] == "t" and t.text
                    ]
                    shared.append("".join(texts))

        sheets = sorted(
            n for n in names if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")
        )
        for sheet in sheets:
            root = ET.fromstring(zf.read(sheet))
            for row in root.iter():
                if row.tag.rsplit("}", 1)[-1] != "row":
                    continue
                row_vals: list[str] = []
                for c in row:
                    if c.tag.rsplit("}", 1)[-1] != "c":
                        continue
                    ctype = c.attrib.get("t", "")
                    val_text = ""
                    for child in c:
                        ctag = child.tag.rsplit("}", 1)[-1]
                        if ctag == "v" and child.text is not None:
                            if ctype == "s":
                                try:
                                    idx = int(child.text)
                                    val_text = shared[idx] if 0 <= idx < len(shared) else ""
                                except ValueError:
                                    val_text = child.text
                            else:
                                val_text = child.text
                        elif ctag == "is":
                            val_text = "".join(
                                t.text
                                for t in child.iter()
                                if t.tag.rsplit("}", 1)[-1] == "t" and t.text
                            )
                    if val_text:
                        row_vals.append(val_text)
                if row_vals:
                    parts.append(" | ".join(row_vals))
    return "\n".join(parts)


_SLIDE_NAME = re.compile(r"ppt/slides/slide(\d+)\.xml$")
_TOC_TITLE = re.compile(r"^(?:目\s*录|contents|table of contents)\s*[:：]?$", re.I)
_TOC_LEADER = re.compile(r"(?:\.{2,}|…+|·{2,}|⋯+)\s*\d*\s*$")
_TOC_SECTION = re.compile(r"^(?:第[\d一二三四五六七八九十]+[章节篇]|\d+(?:\.\d+)+\s*)")


def _skip_toc(text):
    lines = text.splitlines()
    strong = dense = 0
    title = False
    for index, line in enumerate(lines[:100]):
        line = line.strip()
        if _TOC_TITLE.fullmatch(line):
            strong = dense = 0
            title = True
        elif not line:
            continue
        elif _TOC_LEADER.search(line) or (len(line) <= 44 and _TOC_SECTION.match(line)):
            strong += bool(_TOC_LEADER.search(line))
            dense += 1
        else:
            if strong >= 2 or dense >= 3 or (title and dense >= 1):
                return "\n".join(lines[index:]).strip()
            strong = dense = 0
            title = False
    return text


def _sample_document(text, max_chars):
    text = _skip_toc(_clean_text(text, 0))
    if len(text) <= 1700:
        return _clean_text(text, max_chars)
    budget = min(1700, max_chars - 4) if max_chars > 4 else 1700
    head, middle = budget * 750 // 1700, budget * 550 // 1700
    tail = budget - head - middle
    center = (len(text) - middle) // 2
    return _clean_text("\n\n".join((text[:head], text[center:center + middle], text[-tail:])), max_chars)


def _slide_content(archive, name, full=False):
    root = ET.fromstring(archive.read(name))
    paragraphs = []
    titles = []
    for shape in root.iter():
        if shape.tag.rsplit("}", 1)[-1] != "sp":
            continue
        lines = ["".join(node.text or "" for node in para.iter()
                         if node.tag.rsplit("}", 1)[-1] == "t").strip()
                 for para in shape.iter() if para.tag.rsplit("}", 1)[-1] == "p"]
        lines = [line for line in lines if line]
        placeholder = next((node for node in shape.iter() if node.tag.rsplit("}", 1)[-1] == "ph"), None)
        (titles if placeholder is not None and placeholder.get("type") in ("title", "ctrTitle")
         else paragraphs).extend(lines)
    if not titles and not paragraphs:
        paragraphs = [node.text for node in root.iter() if node.tag.rsplit("}", 1)[-1] == "t" and node.text]
    if full:
        return "\n".join(titles + paragraphs)
    if not titles and paragraphs:
        titles, paragraphs = paragraphs[:1], paragraphs[1:]
    first = re.split(r"(?<=[。！？])|(?<=[.!?])\s+", paragraphs[0], maxsplit=1)[0] if paragraphs else ""
    return "\n".join(titles[:1] + ([first] if first else []))


def _slide_order(archive):
    entries = set(archive.namelist())
    names = sorted((name for name in entries if _SLIDE_NAME.fullmatch(name)),
                   key=lambda name: int(_SLIDE_NAME.fullmatch(name)[1]))
    if not {"ppt/presentation.xml", "ppt/_rels/presentation.xml.rels"} <= entries:
        return names
    key = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
    targets = {entry.get("Id"): posixpath.normpath(posixpath.join("ppt", entry.get("Target", ""))).lstrip("/")
               for entry in ET.fromstring(archive.read("ppt/_rels/presentation.xml.rels"))}
    ordered = [targets.get(entry.get(key)) for entry in ET.fromstring(archive.read("ppt/presentation.xml")).iter()
               if entry.tag.rsplit("}", 1)[-1] == "sldId"]
    available = set(names)
    return [name for name in ordered if name in available] or names


def _extract_pptx(path: str, max_chars: int) -> str:
    with zipfile.ZipFile(path, "r") as archive:
        names = _slide_order(archive)
        if not names:
            return ""
        cover = _slide_content(archive, names[0], full=True)
        overview = "\n".join(_slide_content(archive, name, full=True) for name in names[1:3])[:250]
        remaining = names[3:]
        selected = min(6, len(remaining))
        sampled = []
        if selected:
            positions = [round(index * (len(remaining) - 1) / max(1, selected - 1))
                         for index in range(selected)]
            sampled = [f"[{offset + 4}] {_slide_content(archive, remaining[offset])}" for offset in positions]
    budget = min(max_chars, 1800) if max_chars > 0 else 1800
    available = budget - min(len(cover), budget // 2) - len(overview) - 12
    slots = min(245, max(1, available // max(1, len(sampled))))
    details = "\n".join(line[:slots] for line in sampled)
    if sampled:
        cover = cover[:max(0, budget - len(overview) - len(details) - 4)]
    return "\n\n".join(part for part in (cover, overview, details) if part)[:budget]


_PDF_OBJECT = re.compile(rb"\b\d+\s+\d+\s+obj\b(.*?)\bendobj\b", re.S)
_PDF_STREAM = re.compile(rb"(.*?)\bstream(?:\r\n|\r|\n)(.*?)\bendstream\b", re.S)
_PDF_LITERAL = rb"\((?:\\(?:\r\n|[\s\S])|[^\\()])*\)"
_PDF_HEX = rb"<[\da-fA-F\s]+>"
_PDF_TEXT = re.compile(
    rb"(\[(?:[^\[\]]|" + _PDF_LITERAL + rb")*\]\s*TJ|"
    rb"(?:" + _PDF_LITERAL + rb"|" + _PDF_HEX + rb")\s*(?:Tj|'|\x22))"
)
_PDF_STRING = re.compile(_PDF_LITERAL + rb"|" + _PDF_HEX)
_PDF_ESCAPE = re.compile(rb"\\([0-7]{1,3}|\r\n|[\s\S])")
_PDF_ESCAPES = {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"b": b"\b", b"f": b"\f",
                b"\r": b"", b"\n": b"", b"\r\n": b""}


def _decode_pdf_string(token):
    if token.startswith(b"<"):
        digits = b"".join(token[1:-1].split())
        if len(digits) % 2:
            digits += b"0"
        data = bytes.fromhex(digits.decode("ascii"))
    else:
        def unescape(match):
            escaped = match[1]
            if escaped[:1] in b"01234567":
                return bytes([int(escaped, 8) & 255])
            return _PDF_ESCAPES.get(escaped, escaped)

        data = _PDF_ESCAPE.sub(unescape, token[1:-1])
    if data.startswith((b"\xfe\xff", b"\xff\xfe")):
        return data.decode("utf-16", errors="ignore")
    if any(value < 32 and value not in (9, 10, 13) for value in data):
        return ""
    return data.decode("cp1252", errors="ignore")


def _extract_pdf(path: str) -> str:
    """Read common unencrypted PDF text streams using only the standard library."""
    with open(path, "rb") as source:
        if source.read(5) != b"%PDF-":
            return ""
        with mmap.mmap(source.fileno(), 0, access=mmap.ACCESS_READ) as data:
            return _pdf_text(data)


def _pdf_has_encryption(data):
    trailers = iter(_PDF_TRAILER.finditer(data))
    trailer = next(trailers, None)
    dictionaries = []
    for obj in _PDF_OBJECT.finditer(data):
        while trailer is not None and trailer.start() < obj.end():
            if trailer.start() < obj.start():
                dictionaries.append(trailer[1])
            trailer = next(trailers, None)
        stream = _PDF_STREAM.match(data, *obj.span(1))
        if stream and re.search(rb"/Type\s*/XRef\b", stream[1]):
            dictionaries.append(stream[1])
    if trailer is not None:
        dictionaries.append(trailer[1])
        dictionaries.extend(match[1] for match in trailers)
    for dictionary in dictionaries:
        # Ignore strings, comments, and nested dictionaries.
        depth = 1
        for token in _PDF_DICT_TOKENS.findall(dictionary):
            if token == b"<<":
                depth += 1
            elif token == b">>":
                depth -= 1
            elif depth == 1 and token == b"/Encrypt":
                return True
    return False


_PDF_TRAILER = re.compile(rb"(?m)^\s*trailer\s*<<(.*?)>>\s*(?:startxref|%%EOF|\Z)", re.S)
_PDF_DICT_TOKENS = re.compile(rb"\((?:\\.|[^\\)])*\)|%[^\r\n]*|<<|>>|/[^\s<>()\[\]/%]+", re.S)


def _pdf_text(data):
    # Encryption is declared by the trailer (or an xref stream dictionary).
    # Inspect structural dictionaries, excluding document content streams.
    if _pdf_has_encryption(data):
        return ""
    chunks = []
    for obj in _PDF_OBJECT.finditer(data):
        stream = _PDF_STREAM.match(data, *obj.span(1))
        if not stream:
            continue
        header = stream[1]
        start, end = stream.span(2)
        content = data[start:min(end, start + 2 * 1024 * 1024)]
        if b"/Filter" in header:
            if not re.search(rb"/Filter\s*(?:/FlateDecode\b|\[\s*/FlateDecode\s*\])", header):
                continue
            try:
                content = zlib.decompressobj().decompress(content, 2 * 1024 * 1024)
            except zlib.error:
                continue
        for block in re.finditer(rb"\bBT\b(.*?)\bET\b", content, re.S):
            for operation in _PDF_TEXT.finditer(block[1]):
                line = "".join(_decode_pdf_string(value[0]) for value in _PDF_STRING.finditer(operation[0]))
                if line.strip():
                    chunks.append(line)
    return "\n".join(chunks)


_PLAIN_EXTENSIONS = (".txt", ".md", ".csv", ".json", ".xml", ".log", ".ini", ".yaml", ".yml", ".tsv")
_OFFICE_ROOTS = {
    ".docx": ("word", "document", "document"),
    ".xlsx": ("xl", "workbook", "workbook"),
    ".pptx": ("ppt", "presentation", "presentation"),
}
_OFFICE_OBJECTS = {"media", "embeddings", "charts", "diagrams"}
_EMBEDDED_TAGS = {"object", "drawing", "pict", "pic", "graphicFrame"}
_CONTENT_TAGS = {"t", "instrText", "v", "f"} | _EMBEDDED_TAGS
_CONTENT_PARTS = {
    ".docx": re.compile(r"word/(?:document|header\d+|footer\d+|comments|footnotes|endnotes)\.xml$"),
    ".xlsx": re.compile(r"xl/(?:worksheets/[^/]+|sharedStrings)\.xml$"),
    ".pptx": _SLIDE_NAME,
}


def _empty_office_archive(path, extension):
    folder, part, root = _OFFICE_ROOTS[extension]
    primary = f"{folder}/{part}.xml"
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if primary not in names or any(entry.flag_bits & 1 for entry in archive.infolist()):
            return False
        if extension == ".xlsx" and not any(
            name.startswith("xl/worksheets/") and name.endswith(".xml") for name in names
        ):
            return False
        for name in names:
            segments = name.casefold().split("/")
            if not name.endswith("/") and segments[0] == folder and _OFFICE_OBJECTS.intersection(segments[1:-1]):
                return False
            if not name.endswith((".xml", ".rels")):
                continue
            holds_content = bool(_CONTENT_PARTS[extension].fullmatch(name))
            with archive.open(name) as source:
                parser = ET.iterparse(source)
                for _, elem in parser:
                    tag = elem.tag.rsplit("}", 1)[-1]
                    if holds_content and tag in _CONTENT_TAGS:
                        if tag in _EMBEDDED_TAGS or (elem.text or "").strip():
                            return False
                    elem.clear()
                if name == primary and parser.root.tag.rsplit("}", 1)[-1] != root:
                    return False
        return True


def is_empty_document(path: str) -> bool:
    """Return true only when the file can be positively identified as empty."""
    try:
        if not os.path.isfile(path):
            return False
        if os.path.getsize(path) == 0:
            return True
        extension = os.path.splitext(path)[1].lower()
        if extension in _OFFICE_ROOTS:
            return _empty_office_archive(path, extension)
        if extension in _PLAIN_EXTENSIONS:
            with open(path, "rb") as source:
                prefix = source.read(4)
            encoding = ("utf-32" if prefix.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")) else
                        "utf-16" if prefix.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig")
            encodings = (encoding, "gb18030") if encoding == "utf-8-sig" else (encoding,)
            for candidate in encodings:
                try:
                    with open(path, encoding=candidate) as source:
                        return all(not block.strip() for block in iter(lambda: source.read(8192), ""))
                except UnicodeDecodeError:
                    continue
    except (OSError, ValueError, RuntimeError, ET.ParseError, zipfile.BadZipFile):
        return False
    return False


def extract_comparison_text(path: str) -> str:
    """Return unsampled text for the supported Word/PDF conversion pair."""
    try:
        extension = os.path.splitext(path)[1].lower()
        if extension == ".docx":
            return _extract_docx(path)
        if extension == ".pdf":
            return _extract_pdf(path)
    except (OSError, ValueError, RuntimeError, KeyError, ET.ParseError, zipfile.BadZipFile):
        pass
    return ""


def extract_text(path: str, max_chars: int = 4000) -> str:
    """Extract readable text from supported document/text files."""
    if not path or not os.path.isfile(path):
        return ""
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext == ".docx":
            return _sample_document(_extract_docx(path), max_chars)
        elif ext == ".xlsx":
            raw = _extract_xlsx(path)
        elif ext == ".pptx":
            raw = _extract_pptx(path, max_chars)
        elif ext == ".pdf":
            return _sample_document(_extract_pdf(path), max_chars)
        elif ext in (".html", ".htm"):
            raw = _strip_html(_read_plain_text(path, max_chars * 2))
        elif ext in _PLAIN_EXTENSIONS:
            raw = _read_plain_text(path, max_chars)
        else:
            return ""
    except Exception:
        return ""
    return _clean_text(raw, max_chars)
