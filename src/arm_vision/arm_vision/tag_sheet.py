#!/usr/bin/env python3
"""
Print tags from config/tags.yaml as a PDF, each at its listed size.

D-042, docs/fiducial-tags.md. `make_tag_sheet` with no arguments prints the
size test sheet (role test) to tag_sheet.pdf in the current folder:

    ros2 run arm_vision make_tag_sheet
    ros2 run arm_vision make_tag_sheet --ids 500 503 --paper a4 --out ~/tags.pdf

ONE SOURCE FOR THE SIZE. The detector reads each tag's size from the same
catalog this prints from, so a pose cannot be built on a size the paper does
not have - provided the printer does not scale it. Every page carries a
100 mm bar to check that against, and a page printed "fit to page" is to be
thrown away, not measured around.

A VECTOR PDF, WRITTEN BY HAND. Each black cell is a filled rectangle in the
PDF's own units, so sizes are exact at any printer resolution and there is
no picture for a viewer to smooth. The text uses Helvetica, which every PDF
reader has built in, so nothing is embedded and nothing new is installed.
All of a tag's cells are one filled path: separate fills can leave hairline
seams where cells meet on screen.

THE MARGIN IS PART OF THE TAG: TWO CELLS OF WHITE. A tag is only found
against white, and ONE cell is not enough. Measured 2026-10-20 on synthetic
pictures: with one cell, the tag was found neither inside its grey cut line
nor cut out and laid on something dark, because OpenCV drops one of two
candidate squares that close together and keeps the outer one, which does
not decode. 1.5 cells was found both ways; 2 leaves room for tilt. The
first version of this sheet had one cell, and not one of its tags was found
in its own 300 dpi rendering. Cut on the grey line, not at the black.
"""
import argparse
import pathlib
import sys

from arm_vision import tags

PAPER_MM = {'letter': (215.9, 279.4), 'a4': (210.0, 297.0)}
MARGIN_MM = 12.7
GAP_MM = 6.0
LABEL_MM = 5.0
HEADER_MM = 20.0
FOOTER_MM = 16.0
BAR_MM = 100.0

PT_PER_MM = 72.0 / 25.4


MARGIN_CELLS = 2


def margin_mm(tag):
    """Return the white margin drawn around a tag's black square."""
    return MARGIN_CELLS * tag.size_mm / 8.0


def box_mm(tag):
    """Return the edge of a tag's cut line: the black square and its margin."""
    return tag.size_mm + 2 * margin_mm(tag)


def layout(tag_list, paper='letter'):
    """
    Return pages of (tag, x_mm, y_mm): where each cut box's top-left goes.

    Measured from the paper's top-left, left to right and wrapping, largest
    tags first. A tag too big for the paper is an error, not a shrink.
    """
    width, height = PAPER_MM[paper]
    usable_w = width - 2 * MARGIN_MM
    top, bottom = MARGIN_MM + HEADER_MM, height - MARGIN_MM - FOOTER_MM
    pages, page = [], []
    x, y, row_h = MARGIN_MM, top, 0.0
    for tag in sorted(tag_list, key=lambda t: (-t.size_mm, t.id)):
        box = box_mm(tag)
        if box > usable_w or box + LABEL_MM > bottom - top:
            raise ValueError(f'tag {tag.id} at {tag.size_mm:g} mm does not fit on {paper}')
        if x > MARGIN_MM and x + box > width - MARGIN_MM:
            x, y, row_h = MARGIN_MM, y + row_h + GAP_MM, 0.0
        if y + box + LABEL_MM > bottom:
            pages.append(page)
            page, x, y, row_h = [], MARGIN_MM, top, 0.0
        page.append((tag, x, y))
        x += box + GAP_MM
        row_h = max(row_h, box + LABEL_MM)
    if page:
        pages.append(page)
    return pages


def _pdf_text(text):
    """Return `text` as a PDF string: ASCII, brackets and backslashes escaped."""
    text = text.encode('ascii', 'replace').decode('ascii')
    return '(' + text.replace('\\', '\\\\').replace('(', '\\(').replace(')', '\\)') + ')'


def page_content(placed, family, paper, title):
    """Return one page's PDF drawing operators."""
    _, height = PAPER_MM[paper]

    def pt(v):
        return f'{v * PT_PER_MM:.3f}'

    def rect(x_mm, y_top_mm, w_mm, h_mm):
        """Return a rectangle, its top-left measured down from the paper's top."""
        return f'{pt(x_mm)} {pt(height - y_top_mm - h_mm)} {pt(w_mm)} {pt(h_mm)} re'

    def text(x_mm, y_top_mm, size_pt, words):
        return (f'BT /F1 {size_pt} Tf {pt(x_mm)} {pt(height - y_top_mm)} Td '
                f'{_pdf_text(words)} Tj ET')

    ops = [text(MARGIN_MM, MARGIN_MM + 5, 13, title),
           text(MARGIN_MM, MARGIN_MM + 11, 9,
                'Print at 100% ("Actual size"), never "fit to page". '
                'Check the bar at the bottom measures 100 mm.'),
           text(MARGIN_MM, MARGIN_MM + 15.5, 9,
                'Cut along the grey line and keep the white border: '
                'a tag is only found against white. Matte paper glares less.')]
    for tag, x, y in placed:
        cell, margin, box = tag.size_mm / 8.0, margin_mm(tag), box_mm(tag)
        ops.append('0.6 G 0.3 w ' + rect(x, y, box, box) + ' S')
        cells = tags.tag_cells(family, tag.id)
        runs = []
        for r, row in enumerate(cells):
            c = 0
            while c < len(row):
                if row[c]:
                    start = c
                    while c < len(row) and row[c]:
                        c += 1
                    runs.append(rect(x + margin + start * cell, y + margin + r * cell,
                                     (c - start) * cell, cell))
                else:
                    c += 1
        ops.append('0 g ' + ' '.join(runs) + ' f')
        ops.append('0 g ' + text(x, y + box + 3.5, 7,
                                 f'#{tag.id}  {tag.size_mm:g} mm  {tag.name}'))
    bar_y = height - MARGIN_MM - 8
    ops.append('0 g ' + rect(MARGIN_MM, bar_y, BAR_MM, 2.5) + ' f')
    for mm in range(0, int(BAR_MM) + 1, 10):
        ops.append(rect(MARGIN_MM + mm - 0.15, bar_y - 2, 0.3, 2) + ' f')
    ops.append(text(MARGIN_MM + BAR_MM + 4, bar_y + 2.5, 8,
                    'this bar is 100 mm if the page printed at actual size'))
    return '\n'.join(ops).encode('ascii')


def pdf(pages, paper):
    """Return a PDF file with these pages' operators, on this paper."""
    width, height = (v * PT_PER_MM for v in PAPER_MM[paper])
    page_ids = [4 + 2 * i for i in range(len(pages))]
    objects = {
        1: b'<< /Type /Catalog /Pages 2 0 R >>',
        2: ('<< /Type /Pages /Count %d /Kids [%s] >>' % (
            len(pages), ' '.join(f'{i} 0 R' for i in page_ids))).encode(),
        3: b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica '
           b'/Encoding /WinAnsiEncoding >>',
    }
    for i, content in zip(page_ids, pages):
        objects[i] = (f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width:.3f} '
                      f'{height:.3f}] /Resources << /Font << /F1 3 0 R >> >> '
                      f'/Contents {i + 1} 0 R >>').encode()
        objects[i + 1] = (b'<< /Length %d >>\nstream\n' % len(content)
                          + content + b'\nendstream')
    out = bytearray(b'%PDF-1.4\n')
    offsets = {}
    for i in sorted(objects):
        offsets[i] = len(out)
        out += b'%d 0 obj\n' % i + objects[i] + b'\nendobj\n'
    xref = len(out)
    count = max(objects) + 1
    out += b'xref\n0 %d\n0000000000 65535 f \n' % count
    for i in range(1, count):
        out += b'%010d 00000 n \n' % offsets[i]
    out += (b'trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n'
            % (count, xref))
    return bytes(out)


def sheet(catalog, tag_list, paper='letter', title='Printed tags (D-042)'):
    """Return the PDF printing `tag_list`, from `catalog`'s family."""
    pages = layout(tag_list, paper)
    return pdf([page_content(p, catalog.dictionary, paper,
                             f'{title}  -  page {n} of {len(pages)}')
                for n, p in enumerate(pages, start=1)], paper)


def default_catalog():
    from ament_index_python.packages import get_package_share_directory
    return (pathlib.Path(get_package_share_directory('arm_vision'))
            / 'config' / 'tags.yaml')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument('--ids', type=int, nargs='+',
                        help='the tags to print (default: every tag of --role)')
    parser.add_argument('--role', default='test', choices=sorted(tags.ROLES),
                        help='print every tag with this role (default: test)')
    parser.add_argument('--paper', default='letter', choices=sorted(PAPER_MM))
    parser.add_argument('--catalog', help='tags.yaml (default: the installed one)')
    parser.add_argument('--out', default='tag_sheet.pdf')
    args = parser.parse_args(argv)

    catalog = tags.load_catalog(args.catalog or default_catalog())
    if args.ids:
        missing = [i for i in args.ids if catalog.get(i) is None]
        if missing:
            parser.error(f'not in the catalog, so no size to print at: {missing}')
        chosen = [catalog.get(i) for i in args.ids]
        title = 'Printed tags (D-042)'
    else:
        chosen = list(catalog.with_role(args.role))
        if not chosen:
            parser.error(f'the catalog has no tags with role {args.role!r}')
        title = 'Tag size test (D-042)' if args.role == 'test' else 'Printed tags (D-042)'
    out = pathlib.Path(args.out).expanduser()
    out.write_bytes(sheet(catalog, chosen, args.paper, title))
    print(f'{out.resolve()}: {len(chosen)} tags, {args.paper}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
