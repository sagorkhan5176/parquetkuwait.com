# Extract embedded data-URI photos into real crawlable files and add
# Open Graph, Twitter card, schema.org image/logo and favicon metadata.
import base64, datetime, hashlib, html, io, json, re
from pathlib import Path
from urllib.parse import urljoin
import xml.etree.ElementTree as ET
from PIL import Image

DOMAIN = 'https://parquetkuwait.com'
ROOT = Path('.')
IMG_DIR = ROOT / 'images'
IMG_DIR.mkdir(exist_ok=True)
DATA_RE = re.compile(r'data:image/(jpeg|jpg|png|webp|gif|avif|svg\+xml);base64,([A-Za-z0-9+/=_-]+)')
IMG_RE = re.compile(r'<img\b[^>]*>', re.I)
ATTR_RE = re.compile(r'([\w:-]+)\s*=\s*(["\'])(.*?)\2', re.S)
EXT = {'jpeg': 'jpg', 'jpg': 'jpg', 'png': 'png', 'webp': 'webp', 'gif': 'gif', 'avif': 'avif', 'svg+xml': 'svg'}
SAVED = {}          # sha256 -> (url_path, (w, h) or None)
BY_PATH = {}        # url_path -> (w, h) or None
PAGES = {}          # url path -> info dict

def attrs(tag):
    return {m.group(1).lower(): html.unescape(m.group(3)) for m in ATTR_RE.finditer(tag)}

def kind_of(text):
    t = (text or '').lower()
    if 'pvc' in t: return 'pvc-flooring'
    if 'spc' in t: return 'spc-flooring'
    if 'foam' in t or 'نعلة' in t or 'فوم' in t: return 'foam-skirting'
    return 'wood-parquet'

def save_image(mime, b64, slug, hint):
    raw = base64.b64decode(b64 + '=' * (-len(b64) % 4))
    h = hashlib.sha256(raw).hexdigest()
    if h in SAVED:
        return SAVED[h][0]
    ext = EXT[mime]
    name = '%s-%s-%03d-%s.%s' % (slug, kind_of(hint), len(SAVED) + 1, h[:8], ext)
    (IMG_DIR / name).write_bytes(raw)
    size = None
    try:
        with Image.open(io.BytesIO(raw)) as im:
            size = im.size
    except Exception:
        pass
    url = '/images/' + name
    SAVED[h] = (url, size)
    BY_PATH[url] = size
    return url

def local_size(url):
    if url in BY_PATH:
        return BY_PATH[url]
    p = ROOT / url.lstrip('/')
    size = None
    if p.is_file():
        try:
            with Image.open(p) as im:
                size = im.size
        except Exception:
            pass
    BY_PATH[url] = size
    return size

def esc(s):
    return html.escape(s or '', quote=True)

# ---------- favicon / icons / manifest ----------
def make_icons():
    src = ROOT / 'favicon.png'
    if not src.is_file():
        print('WARNING: favicon.png missing')
        return
    im = Image.open(src).convert('RGBA')
    side = max(im.size)
    canvas = Image.new('RGBA', (side, side), (255, 255, 255, 255))
    canvas.paste(im, ((side - im.width) // 2, (side - im.height) // 2), im)
    for s in (48, 96, 192, 512):
        canvas.resize((s, s), Image.LANCZOS).save(ROOT / ('favicon-%dx%d.png' % (s, s)))
    canvas.resize((192, 192), Image.LANCZOS).save(ROOT / 'icon-192.png')
    canvas.resize((512, 512), Image.LANCZOS).save(ROOT / 'icon-512.png')
    canvas.resize((180, 180), Image.LANCZOS).convert('RGB').save(ROOT / 'apple-touch-icon.png')
    canvas.save(ROOT / 'favicon.ico', sizes=[(16, 16), (32, 32), (48, 48)])
    manifest = {
        'name': 'باركيه خشب في الكويت', 'short_name': 'باركيه الكويت',
        'start_url': '/', 'scope': '/', 'display': 'standalone',
        'background_color': '#ffffff', 'theme_color': '#ffffff', 'lang': 'ar', 'dir': 'rtl',
        'icons': [
            {'src': '/icon-192.png', 'sizes': '192x192', 'type': 'image/png', 'purpose': 'any'},
            {'src': '/icon-512.png', 'sizes': '512x512', 'type': 'image/png', 'purpose': 'any'},
        ],
    }
    (ROOT / 'site.webmanifest').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print('icons + manifest written from favicon.png', im.size)

# ---------- head helpers ----------
def meta_map(text):
    out = {}
    for m in re.finditer(r'<meta\b[^>]*>', text, re.I):
        a = attrs(m.group(0))
        key = a.get('property') or a.get('name')
        if key:
            out.setdefault(key.lower(), a.get('content', ''))
    return out

def link_map(text):
    out = []
    for m in re.finditer(r'<link\b[^>]*>', text, re.I):
        a = attrs(m.group(0))
        if a.get('rel'):
            out.append((a['rel'].lower(), a.get('href', '')))
    return out

def strip_tags(text, tag, pred):
    return re.sub(r'<%s\b[^>]*>' % tag,
                  lambda m: '' if pred(attrs(m.group(0))) else m.group(0), text, flags=re.I)

def make_og(candidate_url, dest):
    src = ROOT / candidate_url.lstrip('/') if candidate_url else ROOT / 'favicon.png'
    im = Image.open(src).convert('RGB')
    target = 1200 / 630
    w, h = im.size
    if w / h > target:
        nw = int(h * target); x = (w - nw) // 2; im = im.crop((x, 0, x + nw, h))
    else:
        nh = int(w / target); y = max(0, (h - nh) // 3); im = im.crop((0, y, w, y + nh))
    im = im.resize((1200, 630), Image.LANCZOS)
    im.save(dest, 'JPEG', quality=88, optimize=True)
    return '/' + dest.as_posix()

def schema_graph(page_url, title, desc, og_abs, image_list):
    return {
        '@context': 'https://schema.org',
        '@graph': [
            {'@type': 'WebPage', '@id': page_url + '#webpage', 'url': page_url,
             'name': title, 'description': desc, 'inLanguage': 'ar-KW',
             'isPartOf': {'@id': DOMAIN + '/#website'},
             'about': {'@id': DOMAIN + '/#business'},
             'primaryImageOfPage': {'@type': 'ImageObject', 'url': og_abs,
                                    'contentUrl': og_abs, 'width': 1200, 'height': 630,
                                    'caption': title},
             'thumbnailUrl': og_abs, 'image': image_list},
            {'@type': 'WebSite', '@id': DOMAIN + '/#website', 'url': DOMAIN + '/',
             'name': 'باركيه الكويت', 'inLanguage': 'ar-KW',
             'publisher': {'@id': DOMAIN + '/#business'}},
            {'@type': 'HomeAndConstructionBusiness', '@id': DOMAIN + '/#business',
             'name': 'باركيه الكويت', 'url': DOMAIN + '/',
             'telephone': '+96551767275',
             'image': image_list, 'logo': DOMAIN + '/icon-512.png',
             'areaServed': {'@type': 'Country', 'name': 'Kuwait'},
             'address': {'@type': 'PostalAddress', 'addressCountry': 'KW'},
             'contactPoint': {'@type': 'ContactPoint', 'telephone': '+96551767275',
                              'contactType': 'sales', 'areaServed': 'KW',
                              'availableLanguage': ['ar', 'en']}},
        ],
    }

RELEVANT = {'LocalBusiness', 'HomeAndConstructionBusiness', 'Organization',
            'WebSite', 'WebPage', 'Service', 'Product', 'Store'}

def walk_schema(node, og_abs, image_list, title):
    hit = False
    if isinstance(node, dict):
        types = node.get('@type')
        types = types if isinstance(types, list) else [types]
        if RELEVANT.intersection(t for t in types if t):
            node['image'] = image_list
            if {'LocalBusiness', 'HomeAndConstructionBusiness', 'Organization', 'WebSite', 'Store'}.intersection(types):
                node['logo'] = DOMAIN + '/icon-512.png'
            if 'WebPage' in types:
                node['primaryImageOfPage'] = {'@type': 'ImageObject', 'url': og_abs,
                    'contentUrl': og_abs, 'width': 1200, 'height': 630, 'caption': title}
                node['thumbnailUrl'] = og_abs
            hit = True
        for v in node.values():
            hit = walk_schema(v, og_abs, image_list, title) or hit
    elif isinstance(node, list):
        for v in node:
            hit = walk_schema(v, og_abs, image_list, title) or hit
    return hit

# ---------- per-page processing ----------
def process_page(path):
    text = path.read_text(encoding='utf-8', errors='replace')
    if '</head>' not in text.lower():
        print('skip (no head):', path); return
    rel = path.as_posix()
    if rel == 'index.html':
        url_path, slug = '/', 'parquet-kuwait'
    elif rel.endswith('/index.html'):
        url_path = '/' + rel[:-len('index.html')]
        slug = rel.split('/')[0]
    else:
        url_path, slug = '/' + rel, re.sub(r'[^a-z0-9]+', '-', rel.lower())
    meta = meta_map(text)
    links = link_map(text)
    print('\n==', rel, '%.2f MB' % (len(text) / 1e6),
          '| data-images:', len(DATA_RE.findall(text)),
          '| og:image:', (meta.get('og:image') or 'MISSING')[:90],
          '| twitter:image:', (meta.get('twitter:image') or 'MISSING')[:60],
          '| icons:', [h for r, h in links if 'icon' in r][:4],
          '| ld+json blocks:', len(re.findall(r'application/ld\+json', text)))
    canonical = next((h for r, h in links if r == 'canonical'), '')
    page_url = urljoin(DOMAIN + '/', canonical) if canonical else DOMAIN + url_path
    if not page_url.startswith(DOMAIN):
        page_url = DOMAIN + url_path
    tm = re.search(r'<title[^>]*>(.*?)</title>', text, re.I | re.S)
    title = html.unescape(re.sub(r'<[^>]+>', '', tm.group(1))).strip() if tm else 'باركيه خشب في الكويت'
    desc = meta.get('description') or meta.get('og:description') or title

    counter = [0]
    def img_repl(m):
        tag = m.group(0); a = attrs(tag); counter[0] += 1
        alt = a.get('alt', '')
        src = a.get('src', '')
        dm = DATA_RE.fullmatch(src.strip())
        if dm:
            src = save_image(dm.group(1), dm.group(2), slug, alt + ' ' + title)
            tag = re.sub(r'(src\s*=\s*["\'])[^"\']*(["\'])',
                         lambda x: x.group(1) + src + x.group(2), tag, count=1, flags=re.I)
        add = ''
        if not alt.strip():
            add += ' alt="%s"' % esc(title)
        size = local_size(src) if src.startswith('/') else None
        if size and 'width' not in a and 'height' not in a:
            add += ' width="%d" height="%d"' % size
        if counter[0] > 2 and 'loading' not in a:
            add += ' loading="lazy"'
        if 'decoding' not in a:
            add += ' decoding="async"'
        if add:
            tag = tag[:-2] + add + ' />' if tag.rstrip().endswith('/>') else tag[:-1] + add + '>'
        return tag
    text = IMG_RE.sub(img_repl, text)
    # remaining data URIs: CSS backgrounds, srcset, meta content, JS strings
    text = DATA_RE.sub(lambda m: save_image(m.group(1), m.group(2), slug, title), text)

    # collect page images (src + alt) in order, deduped
    page_images = []
    for m in IMG_RE.finditer(text):
        a = attrs(m.group(0)); src = a.get('src', '')
        if src and not src.startswith('data:'):
            absolute = urljoin(DOMAIN + url_path, src)
            if absolute not in [u for u, _ in page_images]:
                page_images.append((absolute, a.get('alt') or title))
    # pick the best landscape photo for the OG card
    best, best_score = None, None
    for absolute, alt in page_images:
        if not absolute.startswith(DOMAIN):
            continue
        p = absolute[len(DOMAIN):]
        if any(k in p for k in ('favicon', 'icon-', 'logo', 'apple-touch')):
            continue
        size = local_size(p)
        if not size or size[0] < 400:
            continue
        w, h = size
        score = (2 if w >= 1200 and h >= 630 else 1 if w >= 800 else 0,
                 -abs(w / h - 1200 / 630), w * h)
        if best_score is None or score > best_score:
            best, best_score = p, score
    dest = ROOT / 'og-image.jpg' if url_path == '/' else IMG_DIR / ('og-%s.jpg' % slug)
    og_path = make_og(best, dest)
    og_abs = DOMAIN + og_path
    image_list = [og_abs] + [u for u, _ in page_images if u != og_abs][:4]
    print('   photos:', len(page_images), '| og source:', best, '| og:', og_path)

    # refresh maps after extraction, then rebuild the image-related head tags
    meta = meta_map(text)
    noindex = 'noindex' in (meta.get('robots') or '').lower()
    text = strip_tags(text, 'meta', lambda a:
        (a.get('property', '').lower().startswith('og:image') or
         a.get('name', '').lower().startswith('twitter:image') or
         a.get('name', '').lower() == 'twitter:card' or
         a.get('property', '').lower() == 'og:url' or
         (a.get('name', '').lower() == 'robots' and not noindex)))
    text = strip_tags(text, 'link', lambda a:
        a.get('rel', '').lower() in ('icon', 'shortcut icon', 'apple-touch-icon',
                                     'apple-touch-icon-precomposed', 'manifest', 'canonical'))
    meta = meta_map(text)
    add = ['<!-- Image SEO: Open Graph, Twitter, schema image, favicon -->',
           '<link rel="canonical" href="%s" />' % esc(page_url)]
    if not noindex:
        add.append('<meta name="robots" content="index, follow, max-image-preview:large, max-snippet:-1, max-video-preview:-1" />')
    if 'description' not in meta:
        add.append('<meta name="description" content="%s" />' % esc(desc))
    for prop, val in [('og:title', title), ('og:description', desc),
                      ('og:type', 'website'), ('og:site_name', 'باركيه الكويت'),
                      ('og:locale', 'ar_KW')]:
        if prop not in meta:
            add.append('<meta property="%s" content="%s" />' % (prop, esc(val)))
    add += [
        '<meta property="og:url" content="%s" />' % esc(page_url),
        '<meta property="og:image" content="%s" />' % og_abs,
        '<meta property="og:image:secure_url" content="%s" />' % og_abs,
        '<meta property="og:image:type" content="image/jpeg" />',
        '<meta property="og:image:width" content="1200" />',
        '<meta property="og:image:height" content="630" />',
        '<meta property="og:image:alt" content="%s" />' % esc(title),
        '<meta name="twitter:card" content="summary_large_image" />',
        '<meta name="twitter:title" content="%s" />' % esc(title),
        '<meta name="twitter:description" content="%s" />' % esc(desc),
        '<meta name="twitter:image" content="%s" />' % og_abs,
        '<meta name="twitter:image:alt" content="%s" />' % esc(title),
        '<link rel="icon" href="/favicon.ico" sizes="any" />',
        '<link rel="icon" type="image/png" sizes="48x48" href="/favicon-48x48.png" />',
        '<link rel="icon" type="image/png" sizes="96x96" href="/favicon-96x96.png" />',
        '<link rel="icon" type="image/png" sizes="192x192" href="/favicon-192x192.png" />',
        '<link rel="icon" type="image/png" sizes="512x512" href="/favicon-512x512.png" />',
        '<link rel="apple-touch-icon" sizes="180x180" href="/apple-touch-icon.png" />',
        '<link rel="manifest" href="/site.webmanifest" />',
    ]
    # schema: update existing JSON-LD image/logo, else insert a graph
    updated = [False]
    def ld_repl(m):
        try:
            data = json.loads(m.group(2))
        except Exception as e:
            print('   unparsable ld+json left as-is:', e); return m.group(0)
        if walk_schema(data, og_abs, image_list, title):
            updated[0] = True
            body = json.dumps(data, ensure_ascii=False, indent=2)
            return m.group(1) + '\n' + body + '\n</script>'
        return m.group(0)
    text = re.sub(r'(<script[^>]*type=["\']application/ld\+json["\'][^>]*>)(.*?)</script>',
                  ld_repl, text, flags=re.I | re.S)
    if not updated[0]:
        graph = schema_graph(page_url, title, desc, og_abs, image_list)
        add.append('<script type="application/ld+json">\n%s\n</script>'
                   % json.dumps(graph, ensure_ascii=False, indent=2))
        print('   schema: inserted WebPage/WebSite/business graph with image + logo')
    else:
        print('   schema: updated existing JSON-LD image/logo')
    text = re.sub(r'</head>', '\n'.join(add) + '\n</head>', text, count=1, flags=re.I)
    path.write_text(text, encoding='utf-8')
    PAGES[url_path] = {'url': page_url, 'title': title, 'images': page_images,
                       'og': og_abs, 'noindex': noindex}

# ---------- sitemap with image entries ----------
def make_sitemap():
    entries = []
    sm = ROOT / 'sitemap.xml'
    if sm.is_file():
        try:
            ns = {'s': 'http://www.sitemaps.org/schemas/sitemap/0.9'}
            for u in ET.parse(sm).getroot().findall('s:url', ns):
                get = lambda t: (u.findtext('s:' + t, '', ns) or '').strip()
                if get('loc'):
                    entries.append({'loc': get('loc'), 'changefreq': get('changefreq'),
                                    'priority': get('priority')})
        except Exception as e:
            print('sitemap parse failed, rebuilding:', e)
    if not entries:
        entries = [{'loc': p['url'], 'changefreq': 'weekly', 'priority': '0.8'}
                   for p in PAGES.values() if not p['noindex']]
    today = datetime.date.today().isoformat()
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"'
           ' xmlns:image="http://www.google.com/schemas/sitemap-image/1.1">']
    for e in entries:
        loc = e['loc']
        path = loc[len(DOMAIN):] if loc.startswith(DOMAIN) else loc
        if not path.endswith('/') and '.' not in path.rsplit('/', 1)[-1]:
            path += '/'
        page = PAGES.get(path) or PAGES.get(path.rstrip('/') + '/')
        out.append('  <url>')
        out.append('    <loc>%s</loc>' % esc(loc))
        out.append('    <lastmod>%s</lastmod>' % today)
        if e.get('changefreq'):
            out.append('    <changefreq>%s</changefreq>' % esc(e['changefreq']))
        if e.get('priority'):
            out.append('    <priority>%s</priority>' % esc(e['priority']))
        if page:
            seen = set()
            imgs = [(page['og'], page['title'])] + page['images']
            for u, alt in imgs[:11]:
                if u in seen: continue
                seen.add(u)
                out.append('    <image:image>')
                out.append('      <image:loc>%s</image:loc>' % esc(u))
                out.append('      <image:title>%s</image:title>' % esc(alt))
                out.append('      <image:caption>%s</image:caption>' % esc(alt))
                out.append('    </image:image>')
        out.append('  </url>')
    out.append('</urlset>')
    sm.write_text('\n'.join(out) + '\n', encoding='utf-8')
    print('sitemap.xml rewritten with image entries for', len(entries), 'URLs')

def main():
    make_icons()
    html_files = sorted(p for p in ROOT.rglob('*.html')
                        if '.git' not in p.parts and p.name != '404.html'
                        and not p.name.startswith('google'))
    for p in html_files:
        process_page(p)
    for p in sorted(ROOT.rglob('*.css')) + sorted(ROOT.rglob('*.js')):
        if '.git' in p.parts: continue
        t = p.read_text(encoding='utf-8', errors='replace')
        n = DATA_RE.sub(lambda m: save_image(m.group(1), m.group(2), 'site', ''), t)
        if n != t:
            p.write_text(n, encoding='utf-8'); print('extracted data images from', p)
    make_sitemap()
    robots = ROOT / 'robots.txt'
    rt = robots.read_text(encoding='utf-8') if robots.is_file() else 'User-agent: *\nAllow: /\n'
    if 'sitemap.xml' not in rt.lower():
        robots.write_text(rt.rstrip() + '\nSitemap: %s/sitemap.xml\n' % DOMAIN, encoding='utf-8')
    left = sum(len(DATA_RE.findall(p.read_text(encoding='utf-8', errors='replace')))
               for p in html_files)
    print('\nDONE. unique images extracted:', len(SAVED),
          '| pages processed:', len(PAGES), '| data-URI images left:', left)
    assert (ROOT / 'og-image.jpg').is_file(), 'og-image.jpg was not created'
    assert left == 0, 'some data-URI images remain'

if __name__ == '__main__':
    main()

