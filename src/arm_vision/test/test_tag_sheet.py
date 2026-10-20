"""
Hold up the printed sheet: it fits, it is a real PDF, and it reads back.

The last tests render the PDF itself with poppler's pdftoppm, the way a
printer driver would, and find every tag in it at its listed size. That is
the check that caught the first sheet: one cell of white margin, and not one
tag was found in its own rendering.
"""
import re
import shutil
import subprocess

from conftest import load, PKG
import cv2
import numpy as np
import pytest

DPI = 300


@pytest.fixture
def sheet():
    return load('tag_sheet')


@pytest.fixture
def catalog():
    return load('tags').load_catalog(PKG / 'config' / 'tags.yaml')


def boxes(sheet, page):
    return [(x, y, x + sheet.box_mm(t), y + sheet.box_mm(t) + sheet.LABEL_MM)
            for t, x, y in page]


@pytest.mark.parametrize('paper', ['letter', 'a4'])
def test_the_size_test_is_one_page_inside_the_margins_with_nothing_overlapping(
        sheet, catalog, paper):
    pages = sheet.layout(catalog.with_role('test'), paper)
    assert len(pages) == 1
    width, height = sheet.PAPER_MM[paper]
    placed = boxes(sheet, pages[0])
    for x0, y0, x1, y1 in placed:
        assert x0 >= sheet.MARGIN_MM and x1 <= width - sheet.MARGIN_MM
        assert y0 >= sheet.MARGIN_MM + sheet.HEADER_MM
        assert y1 <= height - sheet.MARGIN_MM - sheet.FOOTER_MM
    for i, a in enumerate(placed):
        for b in placed[i + 1:]:
            assert a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1], (a, b)


def test_more_tags_than_a_page_holds_go_onto_more_pages(sheet, catalog):
    many = [catalog.get(505)] * 5
    assert len(sheet.layout(many)) > 1


def test_a_tag_too_big_for_the_paper_is_an_error_not_a_shrink(sheet, tags):
    giant = tags.Tag(id=1, name='giant', size_mm=200, role='object')
    with pytest.raises(ValueError, match='does not fit'):
        sheet.layout([giant])


def test_the_margin_is_two_cells(sheet, tags):
    tag = tags.Tag(id=1, name='x', size_mm=40, role='object')
    assert sheet.margin_mm(tag) == pytest.approx(10.0)
    assert sheet.box_mm(tag) == pytest.approx(60.0)


def test_text_is_escaped_for_pdf(sheet):
    assert sheet._pdf_text('a (b) \\ c') == '(a \\(b\\) \\\\ c)'
    assert sheet._pdf_text('café') == '(caf?)'


def test_the_cross_reference_table_points_at_every_object(sheet, catalog):
    data = sheet.sheet(catalog, catalog.with_role('test'))
    assert data.startswith(b'%PDF-1.4\n') and data.endswith(b'%%EOF\n')
    start = int(re.search(rb'startxref\n(\d+)\n', data).group(1))
    assert data[start:start + 4] == b'xref'
    offsets = [int(m) for m in re.findall(rb'(\d{10}) 00000 n ', data)]
    assert offsets
    for number, offset in enumerate(offsets, start=1):
        assert data[offset:].startswith(b'%d 0 obj\n' % number), number


def test_ids_name_their_tags_and_an_unknown_one_is_refused(sheet, tmp_path, capsys):
    out = tmp_path / 'two.pdf'
    sheet.main(['--catalog', str(PKG / 'config' / 'tags.yaml'),
                '--ids', '500', '505', '--out', str(out)])
    assert out.read_bytes().startswith(b'%PDF')
    assert '2 tags' in capsys.readouterr().out
    with pytest.raises(SystemExit):
        sheet.main(['--catalog', str(PKG / 'config' / 'tags.yaml'),
                    '--ids', '7', '--out', str(out)])


# --- the PDF as a printer sees it --------------------------------------------

@pytest.fixture
def rendered(sheet, catalog, tmp_path):
    """Return the size test sheet rendered at DPI, grey, as a printer would."""
    if not shutil.which('pdftoppm'):
        pytest.skip('pdftoppm (poppler-utils) is not installed')
    pdf = tmp_path / 'sheet.pdf'
    pdf.write_bytes(sheet.sheet(catalog, catalog.with_role('test')))
    subprocess.run(['pdftoppm', '-r', str(DPI), '-gray', str(pdf),
                    str(tmp_path / 'page')], check=True)
    return cv2.imread(str(tmp_path / 'page-1.pgm'), cv2.IMREAD_GRAYSCALE)


def test_the_page_is_letter_sized(rendered):
    assert rendered.shape == (round(11 * DPI), round(8.5 * DPI))


def test_every_tag_reads_back_at_its_listed_size(rendered, tags, catalog):
    # Measured: within 0.2 px of the size at 300 dpi, 0.02 mm.
    seen = tags.Finder(catalog.dictionary).find(rendered)
    assert [s.id for s in seen] == [t.id for t in catalog.with_role('test')]
    for s in seen:
        expected = catalog.get(s.id).size_mm / 25.4 * DPI
        assert s.side_px == pytest.approx(expected, abs=1.0), s.id


def test_the_check_bar_is_100_mm(rendered, sheet):
    # The bar is the one dark thing that wide and that thin on the page. Its
    # ticks stand on it and stick out a little at each end, so it is measured
    # along a row inside the bar itself, below them.
    dark = (rendered < 128).astype(np.uint8)
    n, _, stats, _ = cv2.connectedComponentsWithStats(dark)
    bars = [s for s in stats[1:] if s[2] > 10 * s[3] and s[2] > DPI]
    assert len(bars) == 1, bars
    x, y, w, h, _ = bars[0]
    row = dark[y + h - 5, x:x + w]
    assert int(row.sum()) == pytest.approx(sheet.BAR_MM / 25.4 * DPI, abs=2)
