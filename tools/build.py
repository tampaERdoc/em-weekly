"""Build USF EM weekly email web pages for the em-weekly GitHub Pages site.

Usage:
  python3 tools/build.py add <source.html> --week "December 2" --sent 2026-11-25T16:40 \
        [--subject "..."] [--attachments "a.pdf|b.docx"] [--kind full|fragment]
  python3 tools/build.py index

`add` writes <MMDDYYYY>/index.html (folder named by the send date), records the
issue in issues.json and rebuilds the home page. Email images from Mailchimp are
copied into the issue's img/ folder when reachable; Canva images are loaded from
Canva's servers, the same way the email itself loads them.
"""
import argparse, datetime as dt, hashlib, html, json, pathlib, re, sys, urllib.parse, urllib.request
from bs4 import BeautifulSoup

ROOT = pathlib.Path(__file__).resolve().parents[1]
ISSUES = ROOT / 'issues.json'
SITE = 'https://tampaerdoc.github.io/em-weekly/'

CSS = """
  :root { --bg:#f2f4f2; --ink:#1c2420; --muted:#5c6b63; --card:#fff; --line:#dde3de;
          --green:#006747; --green-ink:#fff; --chip:#eaf1ec; }
  @media (prefers-color-scheme: dark) {
    :root { --bg:#141a17; --ink:#e7ece8; --muted:#9db0a5; --card:#1d2521; --line:#2e3a33;
            --green:#0d8a61; --chip:#24322b; } }
  body { background:var(--bg); color:var(--ink); margin:0; padding:0 12px 64px;
         font-family:"Aptos",-apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif; }
  .wrap { max-width:760px; margin:0 auto; }
  header.mast { background:var(--green); color:var(--green-ink); margin:20px 0 0;
                border-radius:10px 10px 0 0; padding:22px 24px 18px; }
  .mast .eyebrow { text-transform:uppercase; letter-spacing:.12em; font-size:11px; opacity:.85; margin:0 0 8px; }
  .mast .eyebrow a { color:inherit; }
  .mast h1 { margin:0; font-size:24px; line-height:1.2; }
  .meta, section.list, section.atts { background:var(--card); border:1px solid var(--line); border-top:0; }
  .meta { padding:14px 24px; display:flex; flex-wrap:wrap; gap:6px 28px; font-size:14px; margin:0; }
  .meta dt { color:var(--muted); font-size:11px; text-transform:uppercase; letter-spacing:.08em; margin:0 0 2px; }
  .meta dd { margin:0; }
  section.atts { padding:14px 24px 16px; font-size:14px; }
  .atts h2, .list h2 { font-size:12px; text-transform:uppercase; letter-spacing:.1em; color:var(--muted);
                       margin:0 0 10px; font-weight:600; }
  .atts ul { margin:0; padding-left:18px; } .atts li { margin:3px 0; overflow-wrap:anywhere; }
  .atts p { margin:8px 0 0; color:var(--muted); font-size:12.5px; }
  .last { border-radius:0 0 10px 10px; }
  .email-shell { margin-top:22px; border:1px solid var(--line); border-radius:10px; background:#f0f1f5; overflow:hidden; }
  .email-shell iframe { display:block; width:100%; border:0; min-height:600px; background:#f0f1f5; }
  .pager { display:flex; justify-content:space-between; gap:12px; margin:18px 0 0; font-size:14px; }
  .pager a { color:var(--green); text-decoration:none; font-weight:600; }
  section.list { padding:16px 24px 20px; }
  a.row { display:flex; align-items:center; gap:14px; border:1px solid var(--line); border-radius:8px;
          padding:11px 14px; margin-bottom:9px; text-decoration:none; color:var(--ink); background:var(--card); }
  a.row:hover { border-color:var(--green); }
  .badge { flex:none; background:var(--chip); color:var(--green); font-size:12px; font-weight:700;
           border-radius:6px; padding:8px 10px; min-width:44px; text-align:center; }
  .rname { font-weight:600; font-size:15px; display:block; }
  .rdesc { font-size:12.5px; color:var(--muted); display:block; }
  .month { font-size:12px; text-transform:uppercase; letter-spacing:.1em; color:var(--muted); margin:16px 0 8px; }
  footer.note { color:var(--muted); font-size:12.5px; text-align:center; margin-top:20px; }
"""

RESIZE_JS = """
<script>
(function(){
  var f=document.getElementById('email'), shell=f.parentNode, natural=0;
  f.style.transformOrigin='0 0';
  function measure(){ try{ f.style.width='100%'; f.style.transform='';
    var d=f.contentDocument; natural=Math.max(d.documentElement.scrollWidth,d.body.scrollWidth); }catch(e){} }
  function fit(){ try{ var d=f.contentDocument; if(!d||!d.body) return;
    var w=shell.clientWidth, s=(natural>w+2)?(w/natural):1;
    f.style.width=(s<1?natural+'px':'100%');
    f.style.transform=(s<1?'scale('+s+')':'');
    var h=Math.max(d.documentElement.scrollHeight,d.body.scrollHeight);
    f.style.height=h+'px'; shell.style.height=Math.ceil(h*s)+'px'; }catch(e){} }
  f.addEventListener('load',function(){ measure(); fit();
    try{ [].forEach.call(f.contentDocument.images,function(i){ i.addEventListener('load',fit); }); }catch(e){}
    setTimeout(fit,800); setTimeout(fit,2500); setTimeout(fit,6000); });
  window.addEventListener('resize',function(){ measure(); fit(); });
})();
</script>
"""


def page(title, head_extra, body):
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title>
{head_extra}
<style>{CSS}</style>
</head>
<body>
<div class="wrap">
{body}
</div>
</body>
</html>
"""


def unwrap_link(href):
    """Remove Outlook safe-link wrappers and per-recipient tracking parameters."""
    if not href:
        return href
    p = urllib.parse.urlparse(href)
    if 'safelinks.protection.outlook.com' in p.netloc:
        q = urllib.parse.parse_qs(p.query).get('url')
        if q:
            href = q[0]
            p = urllib.parse.urlparse(href)
    if 'list-manage.com' in p.netloc and p.query:
        qs = [(k, v) for k, v in urllib.parse.parse_qsl(p.query) if k not in ('e',)]
        href = urllib.parse.urlunparse(p._replace(query=urllib.parse.urlencode(qs)))
    return href


def fetch_local(url, imgdir):
    ext = pathlib.Path(urllib.parse.urlparse(url).path).suffix.lower()
    if ext not in ('.png', '.jpg', '.jpeg', '.gif', '.webp'):
        ext = '.png'
    name = hashlib.md5(url.encode()).hexdigest() + ext
    dest = imgdir / name
    if not dest.exists():
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
            data = urllib.request.urlopen(req, timeout=40).read()
        except Exception:
            return None
        imgdir.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    return 'img/' + name


def clean_email(raw, kind, imgdir):
    soup = BeautifulSoup(raw, 'lxml')
    for t in soup(['script', 'noscript']):
        t.decompose()
    for t in soup.select('#awesomewrap, #awesomebar, #awesomeshare, #awesomesocial'):
        t.decompose()  # Mailchimp archive toolbar
    styles = ''
    if kind == 'full':
        styles = '\n'.join(str(s) for s in soup.find_all('style'))
        for s in soup.find_all('style'):
            s.decompose()
        root = soup.body or soup
    else:
        root = soup.find(id='mail-editor-reference-message-container') or soup.body or soup
        styles = '\n'.join(str(s) for s in root.find_all('style'))
    for img in root.find_all('img'):
        src = img.get('originalsrc') or img.get('data-imagetype') and img.get('src') or img.get('src') or ''
        src = img.get('originalsrc') or img.get('src') or ''
        w, h = str(img.get('width', '')), str(img.get('height', ''))
        if (w == '1' and h == '1') or re.search(r'list-manage\.com/track|/open\.php|/trk/', src):
            img.decompose()
            continue
        for a in ('originalsrc', 'data-imagetype', 'data-imageerror', 'blockedimagesrc'):
            if a in img.attrs:
                del img.attrs[a]
        if 'mcusercontent.com' in src or 'gallery.mailchimp.com' in src:
            local = fetch_local(src, imgdir)
            if local:
                src = local
        img['src'] = src
        img['loading'] = 'lazy'
        img['referrerpolicy'] = 'no-referrer'
    for a in root.find_all('a'):
        href = a.get('originalsrc') or a.get('href')
        if 'originalsrc' in a.attrs:
            del a.attrs['originalsrc']
        if href:
            a['href'] = unwrap_link(href)
        a['target'] = '_blank'
        a['rel'] = 'noopener'
    inner = root.decode_contents() if root.name in ('body', '[document]') else str(root)
    doc = ('<!doctype html><html><head><meta charset="utf-8">'
           '<meta name="viewport" content="width=device-width, initial-scale=1">'
           '<base target="_blank"><meta name="referrer" content="no-referrer">'
           f'{styles}<style>html,body{{margin:0;background:#f0f1f5;}} img{{max-width:100%;height:auto;}}</style>'
           f'</head><body>{inner}</body></html>')
    return doc


def week_title(week):
    return f'Week of {week}, 2026' if not re.search(r'\d{4}', week) else f'Week of {week}'


def load():
    return json.loads(ISSUES.read_text()) if ISSUES.exists() else []


def save(issues):
    issues.sort(key=lambda i: i['sent'])
    ISSUES.write_text(json.dumps(issues, indent=1) + '\n')


def fmt_sent(sent):
    d = dt.datetime.fromisoformat(sent)
    s = d.strftime('%A, %B %-d, %Y')
    if d.hour or d.minute:
        s += ' · ' + d.strftime('%-I:%M %p') + ' ET'
    return s


def build_issue(src, week, sent, subject, attachments, kind):
    d = dt.datetime.fromisoformat(sent)
    slug = d.strftime('%m%d%Y')
    out = ROOT / slug
    out.mkdir(exist_ok=True)
    raw = pathlib.Path(src).read_text(encoding='utf-8', errors='ignore')
    doc = clean_email(raw, kind, out / 'img')
    title = f'USF EM Weekly Email, {week_title(week)}'
    atts = ''
    if attachments:
        lis = ''.join(f'<li>{html.escape(a)}</li>' for a in attachments)
        atts = (f'<section class="atts"><h2>Attachments sent with this email</h2><ul>{lis}</ul>'
                '<p>Open these from the original email in your USF inbox.</p></section>')
    body = f"""<header class="mast">
  <p class="eyebrow"><a href="../">USF Emergency Medicine · Weekly Email Archive</a></p>
  <h1>{html.escape(week_title(week))}</h1>
</header>
<dl class="meta{'' if atts else ' last'}">
  <div><dt>From</dt><dd>MCOM Emergency Medicine</dd></div>
  <div><dt>Sent</dt><dd>{html.escape(fmt_sent(sent))}</dd></div>
  <div><dt>Subject</dt><dd>{html.escape(subject)}</dd></div>
</dl>
{atts.replace('class="atts"', 'class="atts last"') if atts else ''}
<div class="email-shell"><iframe id="email" title="{html.escape(subject)}" srcdoc="{html.escape(doc, quote=True)}"></iframe></div>
<nav class="pager" id="pager"></nav>
<footer class="note">USF Emergency Medicine weekly email · <a href="../">All issues</a></footer>
{RESIZE_JS}"""
    (out / 'index.html').write_text(page(title, '', body), encoding='utf-8')
    issues = [i for i in load() if i['slug'] != slug]
    issues.append({'slug': slug, 'week': week, 'sent': sent, 'subject': subject})
    save(issues)
    return slug


def build_pagers():
    issues = sorted(load(), key=lambda i: i['sent'])
    for n, it in enumerate(issues):
        f = ROOT / it['slug'] / 'index.html'
        if not f.exists():
            continue
        t = f.read_text(encoding='utf-8')
        prev = issues[n - 1] if n else None
        nxt = issues[n + 1] if n + 1 < len(issues) else None
        nav = (f'<a href="../{prev["slug"]}/">&larr; {html.escape(week_title(prev["week"]))}</a>' if prev else '<span></span>')
        nav += (f'<a href="../{nxt["slug"]}/">{html.escape(week_title(nxt["week"]))} &rarr;</a>' if nxt else '<span></span>')
        t2 = re.sub(r'<nav class="pager" id="pager">.*?</nav>', f'<nav class="pager" id="pager">{nav}</nav>', t, flags=re.S)
        if t2 != t:
            f.write_text(t2, encoding='utf-8')


def build_index():
    issues = sorted(load(), key=lambda i: i['sent'], reverse=True)
    rows, month = [], None
    for it in issues:
        d = dt.datetime.fromisoformat(it['sent'])
        m = d.strftime('%B %Y')
        if m != month:
            rows.append(f'<p class="month">Sent in {m}</p>')
            month = m
        rows.append(f"""<a class="row" href="{it['slug']}/">
  <span class="badge">{d.strftime('%b')}<br>{d.day}</span>
  <span><span class="rname">{html.escape(week_title(it['week']))}</span>
  <span class="rdesc">Sent {html.escape(d.strftime('%A, %B %-d, %Y'))}</span></span>
</a>""")
    latest = issues[0] if issues else None
    lat = (f'<p style="margin:0 0 6px;font-size:14px">Latest issue: <a style="color:var(--green);font-weight:600" '
           f'href="{latest["slug"]}/">{html.escape(week_title(latest["week"]))}</a></p>') if latest else ''
    body = f"""<header class="mast">
  <p class="eyebrow">USF Emergency Medicine</p>
  <h1>Weekly Email Archive, Academic Year 2026-27</h1>
</header>
<section class="list last">
{lat}
<h2 style="margin-top:12px">All issues ({len(issues)})</h2>
{''.join(rows)}
</section>
<footer class="note">Issues are added every Friday afternoon.</footer>"""
    (ROOT / 'index.html').write_text(page('USF EM Weekly Email Archive', '', body), encoding='utf-8')
    build_pagers()


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest='cmd', required=True)
    a = sp.add_parser('add')
    a.add_argument('src'); a.add_argument('--week', required=True); a.add_argument('--sent', required=True)
    a.add_argument('--subject', default=''); a.add_argument('--attachments', default='')
    a.add_argument('--kind', choices=['full', 'fragment'], default='full')
    sp.add_parser('index')
    args = ap.parse_args()
    if args.cmd == 'add':
        atts = [x for x in args.attachments.split('|') if x.strip()]
        subj = args.subject or f'USF EM Weekly Email: {week_title(args.week)}'
        print(build_issue(args.src, args.week, args.sent, subj, atts, args.kind))
    build_index()
