import zipfile

import pytest

from tempestread.services.library import Library
from tempestread.storage.database import Database

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 32


def make_epub(path, title="Book", author="Author", series=None, index=None, publisher="", chapters=3, epub3=True,
              subjects=(), rtl=False, cover=True):
    meta = [f"<dc:title>{title}</dc:title>", f"<dc:creator>{author}</dc:creator>", "<dc:language>en</dc:language>",
            f"<dc:publisher>{publisher}</dc:publisher>", "<dc:description>&lt;p&gt;A &lt;b&gt;story&lt;/b&gt;.&lt;/p&gt;</dc:description>"]
    meta += [f"<dc:subject>{s}</dc:subject>" for s in subjects]
    if series and epub3:
        meta += [f'<meta property="belongs-to-collection" id="c1">{series}</meta>',
                 f'<meta refines="#c1" property="group-position">{index}</meta>']
    elif series:
        meta += [f'<meta name="calibre:series" content="{series}"/>', f'<meta name="calibre:series_index" content="{index}"/>']
    if cover:
        meta.append('<meta name="cover" content="cover"/>')
    items = ['<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
             '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>']
    if cover:
        items.append('<item id="cover" href="images/cover.png" media-type="image/png"/>')
    items += [f'<item id="c{n}" href="text/ch%20{n}.xhtml" media-type="application/xhtml+xml"/>' for n in range(1, chapters + 1)]
    spine = "".join(f'<itemref idref="c{n}"/>' for n in range(1, chapters + 1))
    opf = f"""<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0">
      <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">{''.join(meta)}</metadata>
      <manifest>{''.join(items)}</manifest><spine {'page-progression-direction="rtl"' if rtl else ''} toc="ncx">{spine}</spine></package>"""
    nav = ('<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"><body><nav epub:type="toc"><ol>'
           + "".join(f'<li><a href="text/ch%20{n}.xhtml">Chapter {n}</a></li>' for n in range(1, chapters + 1)) + "</ol></nav></body></html>")
    ncx = ('<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/"><navMap>'
           + "".join(f'<navPoint><navLabel><text>NCX {n}</text></navLabel><content src="text/ch%20{n}.xhtml"/></navPoint>'
                     for n in range(1, chapters + 1)) + "</navMap></ncx>")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
                   '<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
        z.writestr("OEBPS/content.opf", opf)
        z.writestr("OEBPS/nav.xhtml", nav if epub3 else "<html/>")
        z.writestr("OEBPS/toc.ncx", ncx)
        if cover:
            z.writestr("OEBPS/images/cover.png", PNG)
        for n in range(1, chapters + 1):
            z.writestr(f"OEBPS/text/ch {n}.xhtml", f'<html xmlns="http://www.w3.org/1999/xhtml"><body><p>Chapter {n} {title}</p>'
                       "<script>alert(1)</script></body></html>")
    return path


def make_cbz(path, pages=3, comicinfo=None):
    with zipfile.ZipFile(path, "w") as z:
        for n in range(pages, 0, -1):  # written out of order on purpose
            z.writestr(f"page{n}.png", PNG + bytes([n]))
        z.writestr("__MACOSX/._page1.png", b"junk")
        z.writestr("source.txt", str(path))  # every test archive differs, so none is a duplicate
        if comicinfo:
            z.writestr("ComicInfo.xml", comicinfo)
    return path


@pytest.fixture(autouse=True)
def shared_themes(tmp_path_factory, monkeypatch):
    """Tests never touch the real shared Tempest theme folder (%APPDATA%\\Tempest)."""
    folder = tmp_path_factory.mktemp("tempest")
    monkeypatch.setenv("TEMPEST_DIR", str(folder))
    return folder


@pytest.fixture
def db(tmp_path):
    database = Database(tmp_path / "data" / "library.db")
    yield database
    database.close()


@pytest.fixture
def library(db, tmp_path):
    lib = Library(db, tmp_path / "data" / "covers")
    yield lib
    lib.files.close()


def make_pdf(path, pages=3, size=(300, 400)):
    import pypdfium2 as pdfium

    document = pdfium.PdfDocument.new()
    for _ in range(pages):
        document.new_page(*size).close()
    document.save(str(path))
    document.close()
    return path


def make_text_pdf(path, pages=("Storms gather over the sea.", "Lightning talks to the ground.")):
    """A PDF with real text on each page (Helvetica, one line)."""
    import ctypes

    import pypdfium2 as pdfium
    import pypdfium2.raw as raw

    document = pdfium.PdfDocument.new()
    for text in pages:
        page = document.new_page(400, 300)
        obj = raw.FPDFPageObj_NewTextObj(document.raw, b"Helvetica", ctypes.c_float(14))
        encoded = (text + "\0").encode("utf-16-le")
        raw.FPDFText_SetText(obj, ctypes.cast(ctypes.create_string_buffer(encoded, len(encoded)), ctypes.POINTER(raw.FPDF_WCHAR)))
        raw.FPDFPageObj_Transform(obj, 1, 0, 0, 1, 40, 200)
        raw.FPDFPage_InsertObject(page.raw, obj)
        raw.FPDFPage_GenerateContent(page.raw)
        page.close()
    document.save(str(path))
    document.close()
    return path
