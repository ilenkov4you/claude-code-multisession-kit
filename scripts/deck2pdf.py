# -*- coding: utf-8 -*-
"""A claude.ai slide deck (an Artifact of the "Slides" type) to PDF without logging in to claude.ai, with a check.

Why. A browser that is not logged in to claude.ai cannot print the deck, but the deck's own files can be
read with the Artifact tool (`read`). The script does the rest in one command: it puts the slides on one
page following the viewing rules of the "Slides" type, prints that page to a 1920x1080 PDF with headless
Chrome, renders every PDF page to an image and checks that every word of every slide is on its own PDF page.

Preparation - the deck's files in one folder (Artifact `read` with `out_dir` = that folder):
  - `paths`: project/deck.json, project/deck.css, project/slides/<id>.html for every id in `order`;
  - slide images `/_blob/<id>`: Artifact `read` with `path` = <id> and `out_dir` = <folder>/blob.

Run (absolute paths):
  python3 -I scripts/deck2pdf.py <deck folder> <file.pdf> [--png <folder for page images>] [--lang en]

Look at the page images yourself (Read) before handing over the PDF: the script checks text, not looks.
Animations are switched off for printing: the final state of each slide is printed. Scripts are cut out of
the slide files, and the network is open only for Google Fonts. Requires Google Chrome in /Applications and
macOS (PDFKit via osascript). Keep large PDFs out of git.
"""
import argparse
import html as htmllib
import json
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'

VIEWER_CSS = """* { margin: 0 }
body { font: 32px/1.2 sans-serif }
body > section { width: 1920px !important; height: 1080px !important; overflow: hidden !important; box-sizing: border-box !important; position: relative; isolation: isolate; break-after: page; page-break-after: always }
section[hidden], aside, noscript { display: none !important }
h1 { font-size: 96px; font-weight: 600 }
h2 { font-size: 64px; font-weight: 600 }
h3 { font-size: 44px; font-weight: 600 }
p, li, h1, h2, h3, td, th { overflow-wrap: break-word; text-wrap: pretty }
table { width: 100%; border-collapse: separate; border-spacing: 0; border: solid #0003; border-width: 2px 0 0 2px }
th, td { padding: .35em .6em; text-align: left; border: solid #0003; border-width: 0 2px 2px 0 }
x-shape, x-icon, x-embed { display: block }
@page { size: 1920px 1080px; margin: 0 }
html, body { -webkit-print-color-adjust: exact; print-color-adjust: exact }
*, *::before, *::after { animation: none !important; transition: none !important }
"""

# Viewing rules of the "Slides" type: absolutely positioned blocks before the first normal block go under
# the text, growing blocks of a column get min-height:0, and all reveal steps are visible.
FIX_JS = """<script>
document.querySelectorAll('body > section').forEach(function(s){
  for (var i=0;i<s.children.length;i++){var c=s.children[i]; if(getComputedStyle(c).position==='absolute'){c.style.zIndex='-1'} else break;}
  if(getComputedStyle(s).flexDirection==='column'){for (var j=0;j<s.children.length;j++){var d=s.children[j]; if(parseFloat(getComputedStyle(d).flexGrow)>0) d.style.minHeight='0'}}
});
document.querySelectorAll('.fragment').forEach(function(f){f.classList.add('visible')});
</script>"""

PDF_JS = """ObjC.import('PDFKit'); ObjC.import('AppKit');
function run(argv){
 var doc=$.PDFDocument.alloc.initWithURL($.NSURL.fileURLWithPath(argv[0]));
 var out=[], n=doc.pageCount;
 for (var i=0;i<n;i++){
  var p=doc.pageAtIndex(i);
  if (argv[1]) {
   var img=p.thumbnailOfSizeForBox($.NSMakeSize(1920,1080), $.kPDFDisplayBoxMediaBox);
   var rep=$.NSBitmapImageRep.imageRepWithData(img.TIFFRepresentation);
   rep.representationUsingTypeProperties($.NSBitmapImageFileTypePNG, $()).writeToFileAtomically(argv[1]+'/p'+(i+1)+'.png', true);
  }
  out.push('=====PAGE '+(i+1)+'\\n'+ObjC.unwrap(p.string));
 }
 return out.join('\\n');
}"""


def clean_slide(h, blobs):
    h = re.sub(r'<script\b.*?</script>', '', h, flags=re.S | re.I)
    h = re.sub(r'\son[a-z]+\s*=\s*("[^"]*"|\'[^\']*\')', '', h, flags=re.I)
    h = re.sub(r'(<x-embed\b[^>]*>).*?(</x-embed>)', r'\1\2', h, flags=re.S | re.I)

    def blob(m):
        f = blobs.get(m.group(1))
        if not f:
            sys.exit('image /_blob/%s is missing in the blob folder: read it with Artifact read, path=%s' % (m.group(1), m.group(1)))
        return f.as_uri()
    return re.sub(r'/_blob/([0-9a-f]{32})', blob, h)


def slide_words(h):
    h = re.sub(r'<svg\b.*?</svg>', '', h, flags=re.S | re.I)
    h = re.sub(r'<aside\b.*?</aside>', '', h, flags=re.S | re.I)
    txt = htmllib.unescape(re.sub(r'<[^>]+>', ' ', h))
    return re.findall('\\w[\\w\\-–.,%$€₽«»]*', txt)


def main():
    ap = argparse.ArgumentParser(description='A claude.ai slide deck to PDF with a text check')
    ap.add_argument('deck', help='folder with project/ and blob/')
    ap.add_argument('pdf', help='where to put the PDF')
    ap.add_argument('--png', help='folder for images of the PDF pages')
    ap.add_argument('--lang', default='en', help='language of the deck for the HTML lang attribute (hyphenation), default en')
    a = ap.parse_args()
    deck = pathlib.Path(a.deck).resolve()
    idx = json.loads((deck / 'project/deck.json').read_text(encoding='utf-8'))
    css = (deck / 'project/deck.css').read_text(encoding='utf-8') if (deck / 'project/deck.css').exists() else ''
    blobs = {}
    if (deck / 'blob').is_dir():
        for f in (deck / 'blob').iterdir():
            blobs[f.stem] = f.resolve()
    links = ''.join('<link rel="stylesheet" href="%s">' % f['href'] for f in idx.get('faces', {}).values()
                    if str(f.get('href', '')).startswith('https://fonts.googleapis.com/'))
    raw, slides = [], []
    for sid in idx['order']:
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', sid):
            sys.exit('unexpected slide id: %r' % sid)
        h = (deck / 'project/slides' / (sid + '.html')).read_text(encoding='utf-8')
        raw.append(h)
        slides.append(clean_slide(h, blobs))
    title = htmllib.escape(idx.get('title', 'Slides'))
    lang = htmllib.escape(a.lang, quote=True)
    page = ('<!doctype html><html lang="%s"><head><meta charset="utf-8"><title>%s</title>%s<style>%s</style><style>%s</style></head><body>'
            % (lang, title, links, VIEWER_CSS, css)) + '\n'.join(slides) + FIX_JS + '</body></html>'

    tmp = pathlib.Path(tempfile.mkdtemp(prefix='deck2pdf-'))
    try:
        (tmp / 'deck.html').write_text(page, encoding='utf-8')
        (tmp / 'pdf.js').write_text(PDF_JS, encoding='utf-8')
        out = tmp / 'deck.pdf'
        subprocess.run([CHROME, '--headless=new', '--disable-gpu', '--no-first-run',
                        '--user-data-dir=' + str(tmp / 'profile'), '--allow-file-access-from-files',
                        '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE fonts.googleapis.com, EXCLUDE fonts.gstatic.com',
                        '--virtual-time-budget=15000', '--run-all-compositor-stages-before-draw',
                        '--no-pdf-header-footer', '--print-to-pdf=' + str(out), (tmp / 'deck.html').as_uri()],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180)
        png = ''
        if a.png:
            pathlib.Path(a.png).mkdir(parents=True, exist_ok=True)
            png = str(pathlib.Path(a.png).resolve())
        text = subprocess.run(['osascript', '-l', 'JavaScript', str(tmp / 'pdf.js'), str(out), png],
                              check=True, capture_output=True, text=True).stdout
        pages = re.split(r'=====PAGE \d+\n', text)[1:]
        norm = lambda s: re.sub(r'\s+', '', s)
        bad = len(pages) != len(raw)
        print('slides %d, PDF pages %d' % (len(raw), len(pages)))
        for i, (sid, h) in enumerate(zip(idx['order'], raw)):
            p = norm(pages[i]) if i < len(pages) else ''
            words = slide_words(h)
            miss = [w for w in words if norm(w) not in p]
            bad = bad or bool(miss)
            print('%2d %-14s words %3d  missing on the page: %s' % (i + 1, sid, len(words), ', '.join(miss[:8]) or '-'))
        dest = pathlib.Path(a.pdf).expanduser()
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(out, dest)
        print('PDF: %s (%.1f MB)%s' % (dest, dest.stat().st_size / 1e6, ', images: ' + png if png else ''))
        if bad:
            sys.exit('there are mismatches - look at the page images and the lines above')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    main()
