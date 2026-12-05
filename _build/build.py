#!/usr/bin/env python3
"""
Builds the shop pages from products.txt.

Runs automatically on GitHub whenever products.txt or the photos change.
You never need to run this yourself.

Reads:   products.txt, settings.txt, images/images/<page-name>/1.webp ...
Writes:  index.html, products/<page-name>.html, sitemap.xml, soldout.js,
         products.json, llms.txt
"""
import html
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import assets  # noqa: E402

SITE = 'https://ashwinisnackparty.com'
PHOTO_EXTS = ('webp', 'jpg', 'jpeg', 'png')
MAX_PHOTOS = 8
TODAY = os.environ.get('BUILD_DATE') or __import__('datetime').date.today().isoformat()


class Problem(Exception):
    pass


# ---------------------------------------------------------------- reading the text files
def read_blocks(path):
    """Returns a list of (first_line_number, {label: value}) from a plain text file."""
    if not os.path.exists(path):
        raise Problem(f"I cannot find the file {os.path.basename(path)}.")
    blocks, cur, start = [], None, 0
    with open(path, encoding='utf-8-sig') as f:
        lines = f.read().splitlines()
    for n, raw in enumerate(lines, 1):
        line = raw.strip()
        if not line or line.startswith('#'):
            if not line:
                continue
            continue
        if ':' not in line:
            raise Problem(f"{os.path.basename(path)}, line {n}: \"{line[:50]}\" is missing a colon ( : ). "
                          f"Every line must look like  Label: value")
        label, value = line.split(':', 1)
        label = re.sub(r'\s+', ' ', label.strip().lower())
        value = value.strip()
        if label == 'name' and cur is not None and 'name' in cur:
            blocks.append((start, cur))
            cur = None
        if cur is None:
            cur, start = {}, n
        if label in cur:
            raise Problem(f"{os.path.basename(path)}, line {n}: \"{label.title()}\" appears twice in the same product. "
                          f"Is there a blank line / a new \"Name:\" missing before it?")
        cur[label] = value
        cur['_line_' + label] = n
    if cur:
        blocks.append((start, cur))
    return blocks


PRODUCT_LABELS = {'name', 'size', 'price', 'description', 'sold out', 'also called',
                  'ingredients', 'shelf life', 'page name'}


def slugify(text):
    t = re.sub(r"[’']", '', text.lower())
    t = re.sub(r'[^a-z0-9]+', '-', t).strip('-')
    return t


def weight_kg(size):
    m = re.match(r'^\s*([0-9]+(?:\.[0-9]+)?)\s*(kg|g|gm|gms|gram|grams|l|ltr|ml)\s*$', size.lower())
    if not m:
        return 0.2
    v, u = float(m.group(1)), m.group(2)
    return round(v if u in ('kg', 'l', 'ltr') else v / 1000.0, 3)


def yes(value):
    return str(value).strip().lower() in ('yes', 'y', 'true', '1', 'sold out', 'soldout')


def load_settings():
    path = os.path.join(ROOT, 'settings.txt')
    cfg = {'made in': '', 'vegetarian': 'yes'}
    if os.path.exists(path):
        for start, b in read_blocks(path):
            for k, v in b.items():
                if not k.startswith('_line_'):
                    cfg[k] = v
    return cfg


def photos_for(slug):
    found = []
    folder = os.path.join(ROOT, 'images', 'images', slug)
    for i in range(1, MAX_PHOTOS + 1):
        for ext in PHOTO_EXTS:
            if os.path.exists(os.path.join(folder, f'{i}.{ext}')):
                found.append(f'images/images/{slug}/{i}.{ext}')
                break
    return found


def load_products():
    path = os.path.join(ROOT, 'products.txt')
    products, seen_slugs, seen_keys = [], set(), set()
    for start, b in read_blocks(path):
        for k in b:
            if k.startswith('_line_'):
                continue
            if k not in PRODUCT_LABELS:
                close = [x for x in PRODUCT_LABELS if x[:3] == k[:3]]
                hint = f' Did you mean "{close[0].title()}"?' if close else ''
                raise Problem(f'products.txt, line {b["_line_" + k]}: I do not know the label "{k}".{hint} '
                              f'Allowed labels: Name, Size, Price, Description, Sold out, Also called, '
                              f'Ingredients, Shelf life, Page name.')
        where = f'products.txt, the product starting at line {start}'
        name = b.get('name', '')
        size = b.get('size', '')
        if not name:
            raise Problem(f'{where}: there is no "Name:" line.')
        if not size:
            raise Problem(f'{where} ({name}): there is no "Size:" line, for example  Size: 200g')
        price_text = b.get('price', '')
        if not re.fullmatch(r'\s*₹?\s*[0-9]+\s*', price_text):
            raise Problem(f'{where} ({name}): Price must be a whole number like  Price: 65  '
                          f'(you wrote "{price_text}").')
        price = int(re.sub(r'[^0-9]', '', price_text))
        if price < 1 or price > 100000:
            raise Problem(f'{where} ({name}): the price looks wrong ({price}).')
        key = f'{name} ({size})'
        slug = slugify(b.get('page name') or f'{name} {size}')
        if not slug:
            raise Problem(f'{where} ({name}): I could not make a page name from this.')
        if key in seen_keys or slug in seen_slugs:
            raise Problem(f'{where} ({name}): another product already has the same Name and Size.')
        seen_keys.add(key)
        seen_slugs.add(slug)
        desc = b.get('description', '').strip()
        if not desc:
            desc = f'{name} by Ashwini\'s Snack Party, a crunchy South Indian snack.'
        products.append({
            'key': key, 'slug': slug, 'name': name, 'size': size, 'price': price,
            'weight': weight_kg(size), 'desc': desc, 'sold_out': yes(b.get('sold out', 'no')),
            'also': b.get('also called', ''), 'ingredients': b.get('ingredients', ''),
            'shelf': b.get('shelf life', ''), 'photos': photos_for(slug),
        })
    if not products:
        raise Problem('products.txt has no products in it.')
    return products


# ---------------------------------------------------------------- small helpers
E = html.escape


def first_sentence(text, limit=160):
    t = re.sub(r'\s+', ' ', text).strip()
    m = re.match(r'(.+?[.!?])(\s|$)', t)
    out = m.group(1) if m else t
    if len(out) > limit:
        out = out[:limit - 1].rsplit(' ', 1)[0] + '…'
    return out


def js(obj):
    return json.dumps(obj, ensure_ascii=False)


def alt_for(p, i, n):
    return f"{p['name']} {p['size']} pack by Ashwini's Snack Party, a crunchy South Indian snack (photo {i} of {n})"


# ---------------------------------------------------------------- home page
def card_html(p):
    photos = p['photos']
    n = len(photos)
    if n == 0:
        slides = ('<div class="g-slide"><div class="photo-soon"><img src="brand-mark.webp" width="52" height="69" alt="" '
                  'loading="lazy"><span>Photo coming soon</span></div></div>')
    else:
        slides = ''.join(
            f'<div class="g-slide"><div class="photo-soon"><img src="brand-mark.webp" width="52" height="69" alt="" '
            f'loading="lazy"><span>Photo coming soon</span></div><img src="{src}" width="1200" height="1200" '
            f'alt="{E(alt_for(p, i, n))}" loading="lazy" decoding="async"></div>'
            for i, src in enumerate(photos, 1))
    return f'''  <!-- {E(p['name'].upper())} ({E(p['size'].upper())}) -->
  <article class="card" data-product="{E(p['key'])}">
    <div class="card-top">
      <div class="gallery" data-gallery>
        <div class="g-track">{slides}</div>
        <button type="button" class="g-nav g-prev" aria-label="Previous photo">‹</button>
        <button type="button" class="g-nav g-next" aria-label="Next photo">›</button>
        <div class="g-dots"></div>
      </div>
    </div>
    <div class="card-body">
      <h3><a class="pl" href="/products/{p['slug']}.html">{E(p['name'])}</a></h3>
      <div class="product-bottom">
        <strong class="product-price">
          <span class="price-value">₹{p['price']}</span>
          <span>/ {E(p['size'])}</span>
        </strong>
        <div class="product-cart-actions">
          <div class="product-quantity">
            <button type="button">−</button>
            <span>0</span>
            <button type="button">+</button>
          </div>
          <button class="add-cart" type="button" data-product="{E(p['key'])}">Add to Cart</button>
        </div>
      </div>
    </div>
  </article>
'''


def product_ld(p):
    img = f"{SITE}/{p['photos'][0]}" if p['photos'] else f'{SITE}/og-image.jpg'
    return {
        '@type': 'Product', 'name': p['key'], 'description': first_sentence(p['desc']),
        'image': img, 'url': f"{SITE}/products/{p['slug']}.html",
        'brand': {'@type': 'Brand', 'name': "Ashwini's Snack Party"},
        'weight': {'@type': 'QuantitativeValue', 'value': int(round(p['weight'] * 1000)), 'unitCode': 'GRM'},
        'offers': {'@type': 'Offer', 'url': f"{SITE}/products/{p['slug']}.html", 'priceCurrency': 'INR',
                   'price': str(p['price']),
                   'availability': 'https://schema.org/OutOfStock' if p['sold_out'] else 'https://schema.org/InStock',
                   'itemCondition': 'https://schema.org/NewCondition',
                   'seller': {'@id': SITE + '/#business'}},
    }


def blog_home(posts):
    if not posts:
        return ''
    cards = ''
    for p in posts[:3]:
        im = (f'<img src="/images/blog/{E(p["photo"])}" width="600" height="375" alt="{E(p["photo_alt"])}" loading="lazy">'
              if p['photo'] else '<img class="bm" src="/brand-mark.webp" width="56" height="74" alt="" loading="lazy">')
        cards += (f'<a class="bc" href="/blog/{p["slug"]}.html"><div class="bi">{im}</div><div class="bt">'
                  f'<small>{nice_date(p["date"])} · {p["mins"]} min read</small><h3>{E(p["title"])}</h3>'
                  f'<p>{E(p["summary"])}</p></div></a>')
    return ('<style>' + assets.BLOGCSS + '.bloghome{background:#fff;padding:72px 0}.bloghome h2{margin:0 0 26px;font-size:clamp(2.1rem,3.6vw,3.7rem);line-height:1.06;letter-spacing:-.03em;font-weight:800;color:#0a0a0a}'
            '.bc h3{margin:0;font-size:1.18rem;line-height:1.3;font-weight:800;color:#000}'
            '.bloghome .allposts{display:inline-block;margin-top:26px;font-weight:800;color:#000}</style>'
            '<section class="bloghome" id="blog"><div class="container"><div class="kicker">From the blog</div>'
            '<h2>Snack stories &amp; <span class="hl-bar">tips.</span></h2>'
            f'<div class="bgrid">{cards}</div><a class="allposts" href="/blog/">Read all posts →</a></div></section>')


def build_index(products, posts=()):
    t = open(os.path.join(HERE, 'index.template.html'), encoding='utf-8').read()
    prod_js = '{\n' + ',\n'.join(
        f'  {js(p["key"])}: {{ price: {p["price"]}, weight: {p["weight"]}, pack: {js(p["size"])} }}' for p in products) + '\n}'
    slugs_js = '{' + ', '.join(f'{js(p["key"])}: {js(p["slug"])}' for p in products) + '}'
    thumbs_js = '{\n' + ',\n'.join(
        f'  {js(p["key"])}: {js("/" + p["photos"][0]) if p["photos"] else js("")}' for p in products) + '\n}'
    t = t.replace('{{GEN_PRODUCTS_JS}}', prod_js).replace('{{GEN_SLUGS_JS}}', slugs_js)
    t = t.replace('{{GEN_THUMBS_JS}}', thumbs_js)
    t = t.replace('{{GEN_BLOG_HOME}}', blog_home(list(posts)))
    t = t.replace('{{GEN_ANIM}}', '<style>' + assets.ANIM_CSS + '</style>' + assets.ANIM_JS)
    t = t.replace('{{GEN_CARDS}}', '\n'.join(card_html(p) for p in products))
    # structured data: keep the business entries, replace the product entries
    m = re.search(r'(<script type="application/ld\+json">)(.*?)(</script>)', t, re.S)
    data = json.loads(m.group(2))
    data['@graph'] = [g for g in data['@graph'] if g.get('@type') != 'Product'] + [product_ld(p) for p in products]
    for g in data['@graph']:
        if 'OnlineStore' in (g['@type'] if isinstance(g['@type'], list) else [g['@type']]) and g.get('description'):
            pass
    t = t[:m.start(2)] + json.dumps(data, ensure_ascii=False, indent=1) + t[m.end(2):]
    open(os.path.join(ROOT, 'index.html'), 'w', encoding='utf-8').write(t)


# ---------------------------------------------------------------- product pages
REVIEWS = [("best chakkuli i have ever tasted", "Mohammed Tariq", "Sept 2017"),
           ("Best quality food i have tasted.", "Mamatha Nayak", "June 2018"),
           ("Super chakuli", "Supreeth P", "July 2020"),
           ("Awesome taste", "Shruthi Nayak", "Sept 2021"),
           ("Awesome quality foods", "Bhavish Shetty", "August 2017")]


def icon(d):
    return f'<i><svg viewBox="0 0 24 24"><path d="{d}"/></svg></i>'


def page_html(p, products, cfg):
    slug, name, size, price = p['slug'], p['name'], p['size'], p['price']
    url = f'{SITE}/products/{slug}.html'
    photos = p['photos']
    made = cfg.get('made in', '').strip()
    veg = yes(cfg.get('vegetarian', 'yes'))
    title = f"{name} {size} – Buy Online | Ashwini's Snack Party"
    short = first_sentence(p['desc'])
    desc = f"Buy {name} ({size}) online for ₹{price}. {short} Free shipping above ₹499."
    if len(desc) > 300:
        desc = desc[:297].rsplit(' ', 1)[0] + '…'
    img = f'{SITE}/{photos[0]}' if photos else f'{SITE}/og-image.jpg'

    if photos:
        n = len(photos)
        slides = ''.join(
            f'<div class="slide"><img src="/{src}" width="1200" height="1200" alt="{E(alt_for(p, i, n))}" '
            f'{"fetchpriority=high" if i == 1 else "loading=lazy"}></div>' for i, src in enumerate(photos, 1))
        navs = ('<button type="button" class="gnav p" aria-label="Previous photo">‹</button>'
                '<button type="button" class="gnav n" aria-label="Next photo">›</button>') if n > 1 else ''
        thumbs = ('<div class="thumbs">' + ''.join(
            f'<button type="button" data-i="{i - 1}" class="{"on" if i == 1 else ""}" aria-label="Photo {i}">'
            f'<img src="/{src}" width="86" height="86" alt="" loading="lazy"></button>'
            for i, src in enumerate(photos, 1)) + '</div>') if n > 1 else ''
    else:
        slides = ('<div class="slide"><div class="soon"><img src="/brand-mark.webp" width="64" height="85" alt="">'
                  '<span>Photo coming soon</span></div></div>')
        navs = thumbs = ''

    tiles_def = [("M20 6 9 17l-5-5", "Freshly<br>Made")]
    if made:
        tiles_def.append(("M12 21s-7-6.2-7-11a7 7 0 0 1 14 0c0 4.800-7 11-7 11z", f"Made in<br>{E(made.split(',')[0])}"))
    if veg:
        tiles_def.append(("M5 21c0-9 5-15 15-16-1 10-7 15-15 16zM5 21l8-8", "100%<br>Vegetarian"))
    tiles_def.append(("M3 7h11v9H3zM14 10h4l3 3v3h-7zM7 19a1.500 1.500 0 1 0 0-.1M17 19a1.500 1.500 0 1 0 0-.1",
                      "Free Shipping<br>Above ₹499"))
    tiles = ''.join(f'<div class="tile">{icon(d)}{t}</div>' for d, t in tiles_def)

    bullets_def = [("FRESHLY MADE", f"{E(name)} is made fresh by Ashwini's Snack Party and packed to stay crunchy.")]
    if made:
        bullets_def.append(("MADE IN", f"Prepared in {E(made)}."))
    bullets_def.append(("PACK SIZE", f"{E(size)} pack at ₹{price}."))
    if p['ingredients']:
        bullets_def.append(("INGREDIENTS", E(p['ingredients'])))
    if p['shelf']:
        bullets_def.append(("SHELF LIFE", E(p['shelf'])))
    if veg:
        bullets_def.append(("100% VEGETARIAN", "A vegetarian snack for the whole family."))
    bullets_def.append(("FREE SHIPPING", "Free delivery on orders above ₹499; flat ₹100 below that."))
    bullets = ''.join(f'<li><b>{a}:</b> {b}</li>' for a, b in bullets_def)
    paras = f'<p>{E(p["desc"])}</p>'
    if p['also']:
        paras += f'<p>Also called: {E(p["also"])}.</p>'

    # related products: the next ones in the list
    idx = [q['slug'] for q in products].index(slug)
    rel = [products[(idx + k) % len(products)] for k in range(1, min(4, len(products) - 1) + 1)]

    def mcard(o):
        im = (f'<img class="p" src="/{o["photos"][0]}" width="400" height="400" alt="{E(o["name"])} {E(o["size"])}" loading="lazy">'
              if o['photos'] else '<img class="b" src="/brand-mark.webp" width="54" height="72" alt="" loading="lazy">')
        return (f'<div class="mc"><a class="mi" href="/products/{o["slug"]}.html"><div class="im">{im}</div>'
                f'<h3>{E(o["name"])} {E(o["size"])}</h3></a><p class="pr">₹{o["price"]}.00</p>'
                f'<button type="button" class="qa" data-k="{E(o["key"])}" data-p="{o["price"]}" data-s="{o["slug"]}">Add to cart</button></div>')
    others = ''.join(mcard(o) for o in rel)
    more = (f'<section class="more"><h2 class="sec-h">You may also like</h2><p class="sec-s">See what we got!</p>'
            f'<div class="mgrid">{others}</div></section>') if rel else ''
    revs = ''.join(
        f'<figure class="rvc"><div><div class="st" aria-label="5 out of 5 stars">★★★★★</div><blockquote>“{q}”</blockquote></div>'
        f'<figcaption><b>{n_}</b><small>Google review</small></figcaption></figure>' for q, n_, d in REVIEWS)

    ship_from = f"We ship from {made}. " if made else ''
    faq = [("Where do you ship from, and what does shipping cost?",
            f"{ship_from}Shipping is free on orders above ₹499; below that it is a flat ₹100. See our Shipping &amp; Returns page for details."),
           ("How do I pay?", "Checkout accepts UPI, cards and net banking through Razorpay, a secure payment gateway.")]
    if p['ingredients'] or p['shelf']:
        bits = []
        if p['ingredients']:
            bits.append(f"Ingredients: {E(p['ingredients'])}.")
        if p['shelf']:
            bits.append(f"Shelf life: {E(p['shelf'])}.")
        faq.append(("What are the ingredients and shelf life?", ' '.join(bits)))
    else:
        faq.append(("What are the ingredients and shelf life?",
                    f"Message us on WhatsApp at +91 70192 59405 and we will share the ingredients and shelf-life details for {E(name)}."))
    faq_html = ''.join(f'<details><summary>{q}</summary><p>{a}</p></details>' for q, a in faq)

    ld = {"@context": "https://schema.org", "@graph": [
        dict(product_ld(p), **{"@id": url + "#product", "sku": slug,
                               "description": short + (f" Made fresh in {made}." if made else '')}),
        {"@type": "BreadcrumbList", "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "Home", "item": SITE + "/"},
            {"@type": "ListItem", "position": 2, "name": "Shop", "item": SITE + "/#products"},
            {"@type": "ListItem", "position": 3, "name": name, "item": url}]},
        {"@type": "FAQPage", "mainEntity": [
            {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer",
                                                                 "text": re.sub('<[^>]+>', '', a).replace('&amp;', '&')}}
            for q, a in faq]}]}

    return f'''<!doctype html>
<html lang="en-IN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{E(title)}</title>
<meta name="description" content="{E(desc)}">
<link rel="canonical" href="{url}">
<meta name="robots" content="index, follow, max-image-preview:large">
<meta name="theme-color" content="#fff112">
<link rel="icon" href="/favicon.ico" sizes="any">
<link rel="icon" type="image/png" sizes="192x192" href="/icon-192.png">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<meta property="og:type" content="product">
<meta property="og:site_name" content="Ashwini's Snack Party">
<meta property="og:locale" content="en_IN">
<meta property="og:title" content="{E(title)}">
<meta property="og:description" content="{E(desc)}">
<meta property="og:url" content="{url}">
<meta property="og:image" content="{img}">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{E(title)}">
<meta name="twitter:description" content="{E(desc)}">
<meta name="twitter:image" content="{img}">
<meta name="google-site-verification" content="NjvBoyBBRE1MD6qrsU2FyQ5xGMgKo43pIJxCE67Ri24" />
{assets.FONTS}
{assets.GA}
<script type="application/ld+json">{json.dumps(ld, ensure_ascii=False)}</script>
<style>{assets.CSS}{assets.PCSS}{assets.ANIM_CSS}</style>
<script>
/* always start at the top on reload */
(function(){{
  try{{ if('scrollRestoration' in history) history.scrollRestoration = 'manual'; }}catch(e){{}}
  function top(){{
    var h = document.documentElement, old = h.style.scrollBehavior;
    h.style.scrollBehavior = 'auto'; window.scrollTo(0,0); h.style.scrollBehavior = old;
  }}
  window.addEventListener('pageshow', function(e){{ var n; try{{ n = performance.getEntriesByType('navigation')[0]; }}catch(x){{}} if (e.persisted || (n && n.type === 'reload')) top(); }});
  window.addEventListener('load', function(){{ var n; try{{ n = performance.getEntriesByType('navigation')[0]; }}catch(x){{}} if (n && n.type === 'reload') {{ top(); setTimeout(top,60); }} }});
}})();
</script>
</head>
<body>
{assets.HEADER}
<main style="padding:0">
<section class="pdp">
  <div class="pgw"><div class="pg"><div class="track">{slides}</div>{navs}</div>{thumbs}</div>
  <div class="tiles">{tiles}</div>
  <div class="info">
    <nav class="crumbs" aria-label="Breadcrumb"><a href="/">Home</a><span>/</span><a href="/#products">Shop</a><span>/</span>{E(name)}</nav>
    <h1>{E(name)} {E(size)}</h1>
    <p class="lbl">Price</p>
    <p class="price">₹{price}.00 <small>/ {E(size)}</small></p>
    <p class="ship">Free shipping above ₹499</p>
    <p class="qlbl">Quantity</p>
    <div class="qty"><button type="button" id="minus" aria-label="Decrease quantity">−</button><span id="q">1</span><button type="button" id="plus" aria-label="Increase quantity">+</button></div>
    <button type="button" class="add" id="add">Add to Cart</button>
    <a class="view" id="view" href="/#cart">View cart &amp; checkout →</a>
    <div class="desc">{paras}<ul>{bullets}</ul></div>
  </div>
</section>
<section class="faq"><h2>Questions about {E(name)}</h2>{faq_html}</section>
<section class="rvs" id="reviews"><h2 class="sec-h">Our reviews</h2><p class="sec-s">Loved by snack lovers · 4.9 average from 19 Google reviews</p><div class="rvg">{revs}</div><p class="rvn">Reviews shown as posted by customers on Google.</p></section>
{more}
</main>
{assets.FOOTER}
{assets.ANIM_JS}
<script src="/soldout.js?v={TODAY}"></script>
{assets.SCRIPT_P % (json.dumps(p['key']), price, json.dumps(slug))}
</body>
</html>
'''


# ---------------------------------------------------------------- other files
def write(path, text):
    full = os.path.join(ROOT, path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, 'w', encoding='utf-8') as f:
        f.write(text)


def build_sitemap(products, posts=()):
    imgs = ''.join(
        f'    <image:image><image:loc>{SITE}/{p["photos"][0]}</image:loc><image:title>{E(p["name"])} {E(p["size"])}</image:title></image:image>\n'
        for p in products[:20] if p['photos'])
    urls = ''.join(f'  <url><loc>{SITE}/products/{p["slug"]}.html</loc><lastmod>{TODAY}</lastmod><priority>0.8</priority></url>\n'
                   for p in products)
    blog_urls = f'  <url><loc>{SITE}/blog/</loc><lastmod>{(posts[0]["date"] if posts else TODAY)}</lastmod><priority>0.6</priority></url>\n' + ''.join(
        f'  <url><loc>{SITE}/blog/{q["slug"]}.html</loc><lastmod>{q["date"]}</lastmod><priority>0.6</priority></url>\n' for q in posts)
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:image="http://www.google.com/schemas/sitemap-image/1.1">
  <url>
    <loc>{SITE}/</loc>
    <lastmod>{TODAY}</lastmod>
    <changefreq>weekly</changefreq>
    <priority>1.0</priority>
{imgs}  </url>
{urls}{blog_urls}  <url><loc>{SITE}/shipping.html</loc><lastmod>2026-12-03</lastmod><priority>0.4</priority></url>
  <url><loc>{SITE}/refund.html</loc><lastmod>2026-12-03</lastmod><priority>0.3</priority></url>
  <url><loc>{SITE}/privacy.html</loc><lastmod>2026-12-03</lastmod><priority>0.3</priority></url>
  <url><loc>{SITE}/terms.html</loc><lastmod>2026-12-03</lastmod><priority>0.3</priority></url>
</urlset>
'''


def build_llms(products, posts=()):
    t = open(os.path.join(HERE, 'llms.template.txt'), encoding='utf-8').read()
    names = ', '.join(p['name'].lower() for p in dict((p['name'], p) for p in products).values())
    lines = '\n'.join(f"- {p['name']}, {p['size']}: ₹{p['price']}" + (' (sold out)' if p['sold_out'] else '')
                      for p in products)
    blog = '\n'.join(f"- {q['title']}: {SITE}/blog/{q['slug']}.html" for q in posts) or '- (no posts yet)'
    return t.replace('{{PRODUCT_NAMES}}', names).replace('{{PRODUCT_LINES}}', lines).replace('{{BLOG_LINES}}', blog)


# ---------------------------------------------------------------- blog
MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August',
          'September', 'October', 'November', 'December']
BLOG_LABELS = {'title', 'date', 'summary', 'photo', 'photo alt', 'draft'}


def nice_date(iso):
    y, m, d = iso.split('-')
    return f'{int(d)} {MONTHS[int(m) - 1]} {y}'


def inline_md(text):
    t = E(text)
    t = re.sub(r'\*\*(.+?)\*\*', r'<strong>\1</strong>', t)

    def link(m):
        url = m.group(2)
        rel = ' rel="noopener"' if url.startswith('http') else ''
        return f'<a href="{url}"{rel}>{m.group(1)}</a>'
    return re.sub(r'\[([^\]]+)\]\(((?:https?://|/|#|mailto:)[^)\s]*)\)', link, t)


def render_body(lines):
    out, para, items, kind = [], [], [], None

    def flush_para():
        nonlocal para
        if para:
            out.append('<p>' + inline_md(' '.join(para)) + '</p>')
            para = []

    def flush_list():
        nonlocal items, kind
        if items:
            out.append(f'<{kind}>' + ''.join(f'<li>{inline_md(i)}</li>' for i in items) + f'</{kind}>')
            items, kind = [], None
    for raw in lines:
        line = raw.strip()
        if not line:
            flush_para(); flush_list(); continue
        m_ul = re.match(r'^[-*]\s+(.*)$', line)
        m_ol = re.match(r'^\d+[.)]\s+(.*)$', line)
        if line.startswith('### '):
            flush_para(); flush_list(); out.append('<h3>' + inline_md(line[4:]) + '</h3>')
        elif line.startswith('## '):
            flush_para(); flush_list(); out.append('<h2>' + inline_md(line[3:]) + '</h2>')
        elif m_ul or m_ol:
            flush_para()
            k = 'ul' if m_ul else 'ol'
            if kind and kind != k:
                flush_list()
            kind = k
            items.append((m_ul or m_ol).group(1))
        else:
            flush_list(); para.append(line)
    flush_para(); flush_list()
    return '\n'.join(out)


def load_posts():
    folder = os.path.join(ROOT, '_blog')
    posts, seen = [], set()
    if not os.path.isdir(folder):
        return posts
    for fn in sorted(os.listdir(folder)):
        if not fn.lower().endswith('.txt') or fn.startswith('_') or fn.upper().startswith('README'):
            continue
        where = f'_blog/{fn}'
        slug = slugify(fn[:-4])
        if not slug:
            raise Problem(f'{where}: the file name must use letters and numbers, for example  my-first-post.txt')
        with open(os.path.join(folder, fn), encoding='utf-8-sig') as f:
            lines = f.read().splitlines()
        if '---' not in [l.strip() for l in lines]:
            raise Problem(f'{where}: I cannot find the line with three dashes ( --- ) that separates the details '
                          f'(Title, Date...) from the article text.')
        cut = [l.strip() for l in lines].index('---')
        meta = {}
        for n, raw in enumerate(lines[:cut], 1):
            line = raw.strip()
            if not line or line.startswith('#'):
                continue
            if ':' not in line:
                raise Problem(f'{where}, line {n}: "{line[:50]}" is missing a colon ( : ). '
                              f'Every detail line looks like  Label: value')
            k, v = line.split(':', 1)
            k = re.sub(r'\s+', ' ', k.strip().lower())
            if k not in BLOG_LABELS:
                raise Problem(f'{where}, line {n}: I do not know the label "{k}". '
                              f'Allowed: Title, Date, Summary, Photo, Photo alt, Draft.')
            meta[k] = v.strip()
        if not meta.get('title'):
            raise Problem(f'{where}: there is no "Title:" line.')
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', meta.get('date', '')):
            raise Problem(f'{where}: Date must look like  Date: 2026-12-05  (year-month-day). '
                          f'You wrote "{meta.get("date", "")}".')
        try:
            __import__('datetime').date.fromisoformat(meta['date'])
        except ValueError:
            raise Problem(f'{where}: "{meta["date"]}" is not a real date.')
        if yes(meta.get('draft', 'no')):
            continue
        body_lines = lines[cut + 1:]
        if not any(l.strip() for l in body_lines):
            raise Problem(f'{where}: the article text under the --- line is empty.')
        photo = meta.get('photo', '').strip()
        if photo and not os.path.exists(os.path.join(ROOT, 'images', 'blog', photo)):
            raise Problem(f'{where}: Photo "{photo}" is not in the folder images/blog/. '
                          f'Upload it there first, or remove the Photo line.')
        text = ' '.join(l.strip() for l in body_lines)
        plain = re.sub(r'[*#\[\]()]', ' ', text)
        words = len(plain.split())
        summary = meta.get('summary') or first_sentence(re.sub(r'\[([^\]]+)\]\([^)]*\)', r'\1', text.replace('**', '')), 170)
        if slug in seen:
            raise Problem(f'{where}: another post has the same file name.')
        seen.add(slug)
        posts.append({'slug': slug, 'title': meta['title'], 'date': meta['date'], 'summary': summary,
                      'photo': photo, 'photo_alt': meta.get('photo alt') or meta['title'],
                      'html': render_body(body_lines), 'mins': max(1, round(words / 200.0))})
    posts.sort(key=lambda p: (p['date'], p['slug']), reverse=True)
    return posts


def shop_box(products):
    cards = []
    for p in [q for q in products if not q['sold_out']][:4]:
        im = (f'<img src="/{p["photos"][0]}" width="400" height="400" alt="{E(p["name"])} {E(p["size"])}" loading="lazy">'
              if p['photos'] else '<img class="bm" src="/brand-mark.webp" width="54" height="72" alt="" loading="lazy">')
        cards.append(f'<a class="sc" href="/products/{p["slug"]}.html"><div class="si">{im}</div>'
                     f'<b>{E(p["name"])} {E(p["size"])}</b><span>₹{p["price"]}</span></a>')
    if not cards:
        return ''
    return ('<section class="shopbox"><h2>Shop our snacks</h2><p class="sub">Freshly made. Free shipping above ₹499.</p>'
            f'<div class="sgrid">{"".join(cards)}</div></section>')


def blog_shell(title, desc, url, body, ld, og_type='website', og_img=None):
    img = og_img or f'{SITE}/og-image.jpg'
    return f'''<!doctype html>
<html lang="en-IN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{E(title)}</title>
<meta name="description" content="{E(desc)}">
<link rel="canonical" href="{url}">
<meta name="robots" content="index, follow, max-image-preview:large">
<meta name="theme-color" content="#fff112">
<link rel="icon" href="/favicon.ico" sizes="any">
<link rel="icon" type="image/png" sizes="192x192" href="/icon-192.png">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<meta property="og:type" content="{og_type}">
<meta property="og:site_name" content="Ashwini's Snack Party">
<meta property="og:locale" content="en_IN">
<meta property="og:title" content="{E(title)}">
<meta property="og:description" content="{E(desc)}">
<meta property="og:url" content="{url}">
<meta property="og:image" content="{img}">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{E(title)}">
<meta name="twitter:description" content="{E(desc)}">
<meta name="twitter:image" content="{img}">
<meta name="google-site-verification" content="NjvBoyBBRE1MD6qrsU2FyQ5xGMgKo43pIJxCE67Ri24" />
{assets.FONTS}
{assets.GA}
<script type="application/ld+json">{json.dumps(ld, ensure_ascii=False)}</script>
<style>{assets.CSS}{assets.BLOGCSS}{assets.ANIM_CSS}</style>
</head>
<body>
{assets.HEADER}
<main style="padding:0">
{body}
</main>
{assets.FOOTER}
{assets.CARTCOUNT_JS}
{assets.ANIM_JS}
</body>
</html>
'''


def post_page(post, posts, products):
    url = f'{SITE}/blog/{post["slug"]}.html'
    img = f'{SITE}/images/blog/{post["photo"]}' if post['photo'] else None
    photo = (f'<div class="pimg"><img src="/images/blog/{E(post["photo"])}" width="1200" height="750" '
             f'alt="{E(post["photo_alt"])}" fetchpriority="high"></div>') if post['photo'] else ''
    others = [p for p in posts if p['slug'] != post['slug']][:3]
    more = ('<section class="moreposts"><h2>More from the blog</h2>' + ''.join(
        f'<a href="/blog/{o["slug"]}.html">{E(o["title"])}</a>' for o in others) + '</section>') if others else ''
    body = (f'<article class="post"><nav class="crumbs" aria-label="Breadcrumb"><a href="/">Home</a><span> / </span>'
            f'<a href="/blog/">Blog</a><span> / </span>{E(post["title"])}</nav>'
            f'<h1>{E(post["title"])}</h1><p class="meta">{nice_date(post["date"])} · {post["mins"]} min read · '
            f"Ashwini's Snack Party</p>{photo}<div class=\"pbody\">{post['html']}</div></article>"
            f'{shop_box(products)}{more}')
    ld = {'@context': 'https://schema.org', '@graph': [
        {'@type': 'BlogPosting', '@id': url + '#post', 'headline': post['title'], 'description': post['summary'],
         'datePublished': post['date'], 'dateModified': post['date'], 'inLanguage': 'en-IN',
         'mainEntityOfPage': url, 'image': img or f'{SITE}/og-image.jpg',
         'author': {'@type': 'Organization', 'name': "Ashwini's Snack Party", 'url': SITE + '/'},
         'publisher': {'@type': 'Organization', 'name': "Ashwini's Snack Party", 'url': SITE + '/'}},
        {'@type': 'BreadcrumbList', 'itemListElement': [
            {'@type': 'ListItem', 'position': 1, 'name': 'Home', 'item': SITE + '/'},
            {'@type': 'ListItem', 'position': 2, 'name': 'Blog', 'item': SITE + '/blog/'},
            {'@type': 'ListItem', 'position': 3, 'name': post['title'], 'item': url}]}]}
    return blog_shell(f"{post['title']} | Ashwini's Snack Party", post['summary'], url, body, ld, 'article', img)


def blog_index(posts, products):
    url = SITE + '/blog/'
    if posts:
        cards = ''
        for p in posts:
            im = (f'<img src="/images/blog/{E(p["photo"])}" width="600" height="375" alt="{E(p["photo_alt"])}" loading="lazy">'
                  if p['photo'] else '<img class="bm" src="/brand-mark.webp" width="56" height="74" alt="" loading="lazy">')
            cards += (f'<a class="bc" href="/blog/{p["slug"]}.html"><div class="bi">{im}</div><div class="bt">'
                      f'<small>{nice_date(p["date"])} · {p["mins"]} min read</small><h2>{E(p["title"])}</h2>'
                      f'<p>{E(p["summary"])}</p></div></a>')
        grid = f'<div class="bgrid">{cards}</div>'
    else:
        grid = '<p>New posts are coming soon.</p>'
    body = (f'<section class="bw"><h1>The Snack Party <span class="hl-bar">blog</span></h1><p class="lead">Snack stories, storage tips and ideas '
            f'for enjoying chakuli, muruku and more.</p>{grid}</section>{shop_box(products)}')
    ld = {'@context': 'https://schema.org', '@type': 'Blog', 'name': "Ashwini's Snack Party blog", 'url': url,
          'blogPost': [{'@type': 'BlogPosting', 'headline': p['title'], 'url': f'{SITE}/blog/{p["slug"]}.html',
                        'datePublished': p['date']} for p in posts]}
    return blog_shell("Blog – Snack stories & tips | Ashwini's Snack Party",
                      'Snack stories, storage tips and ideas for enjoying chakuli, muruku, koduballe, nippat and more '
                      "from Ashwini's Snack Party.", url, body, ld)


def main():
    cfg = load_settings()
    products = load_products()
    posts = load_posts()
    build_index(products, posts)
    # remove old product pages that no longer exist, then write the current ones
    pdir = os.path.join(ROOT, 'products')
    os.makedirs(pdir, exist_ok=True)
    keep = {p['slug'] + '.html' for p in products}
    for f in os.listdir(pdir):
        if f.endswith('.html') and f not in keep:
            os.remove(os.path.join(pdir, f))
    for p in products:
        write(f'products/{p["slug"]}.html', page_html(p, products, cfg))
    bdir = os.path.join(ROOT, 'blog')
    os.makedirs(bdir, exist_ok=True)
    keep_b = {q['slug'] + '.html' for q in posts} | {'index.html'}
    for f in os.listdir(bdir):
        if f.endswith('.html') and f not in keep_b:
            os.remove(os.path.join(bdir, f))
    write('blog/index.html', blog_index(posts, products))
    for q in posts:
        write(f'blog/{q["slug"]}.html', post_page(q, posts, products))
    write('sitemap.xml', build_sitemap(products, posts))
    write('llms.txt', build_llms(products, posts))
    write('soldout.js',
          '/* Written automatically from products.txt ("Sold out: yes"). Do not edit by hand. */\n'
          'window.SOLD_OUT = ' + js([p['slug'] for p in products if p['sold_out']]) + ';\n')
    write('products.json', json.dumps({'updated': TODAY, 'products': [
        {'key': p['key'], 'name': p['name'], 'size': p['size'], 'price': p['price'], 'weight': p['weight'],
         'soldOut': p['sold_out'], 'page': f'/products/{p["slug"]}.html'} for p in products]},
        ensure_ascii=False, indent=1) + '\n')
    sold = sum(p['sold_out'] for p in products)
    print(f'OK: {len(products)} products built ({sold} sold out), {len(posts)} blog posts.')
    for p in products:
        print(f"  - {p['key']}  ₹{p['price']}  page: /products/{p['slug']}.html  photos: {len(p['photos'])}"
              + ('  [SOLD OUT]' if p['sold_out'] else ''))


if __name__ == '__main__':
    try:
        main()
    except Problem as e:
        print('\nPROBLEM: ' + str(e) + '\n', file=sys.stderr)
        sys.exit(1)
