#!/usr/bin/env python3
"""Save published From the Bench articles from the public Drive folder.

The folder is shared as anyone with the link. This script reads that public
page directly, so it does not use a Google API key. Articles whose filename
date is still in the future are left unpublished.
"""

import html
import json
import re
import shutil
import subprocess
import sys
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
FOLDER_ID = "1yFhxRlGqpzGXZ1qCmpmU6wVCcUJMVoRx"
LIST_URL = f"https://drive.google.com/embeddedfolderview?id={FOLDER_ID}"
SITE = "https://mybookrepair.com"
ARTICLE_DIR = ROOT / "from-the-bench"
IMAGE_DIR = ROOT / "images" / "articles"
LISTING = ROOT / "from-the-bench.html"
SITEMAP = ROOT / "sitemap.xml"

def fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": "MyBookRepairArticleSync/1.0"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()

def today():
    return datetime.now(ZoneInfo("America/New_York")).date()

def list_folder():
    page = fetch(LIST_URL).decode("utf-8", "replace")
    if "flip-entry-title" not in page:
        raise RuntimeError("The articles folder listing was not readable.")
    entries = re.findall(
        r'id="entry-([A-Za-z0-9_-]+)"[\s\S]*?class="flip-entry-title">([^<]+)',
        page,
    )
    files = {}
    for file_id, name in entries:
        files[name.strip()] = file_id
    return files

def download(file_id):
    return fetch(f"https://drive.usercontent.google.com/download?id={file_id}&export=download")

def shrink_image(path):
    if path.stat().st_size <= 200_000:
        return
    # sips ships with macOS only. The sync job runs on Ubuntu, where this
    # call raises FileNotFoundError before the Pillow fallback below.
    sips = shutil.which("sips")
    if sips:
        for edge, quality in ((1600, 60), (1200, 50)):
            try:
                subprocess.run(
                    [sips, "-Z", str(edge), "-s", "format", "jpeg", "-s", "formatOptions", str(quality), str(path), "--out", str(path)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                )
            except FileNotFoundError:
                break
            if path.stat().st_size <= 200_000:
                return
    try:
        from PIL import Image
    except ImportError:
        return
    image = Image.open(path).convert("RGB")
    image.thumbnail((1600, 1600))
    for quality in (60, 45):
        image.save(path, "JPEG", quality=quality, optimize=True)
        if path.stat().st_size <= 200_000:
            return

def unquote(value):
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value

def parse_article(name, text):
    match = re.match(r"^---\r?\n([\s\S]*?)\r?\n---\r?\n?", text)
    meta = {"images": []}
    body = text
    if match:
        body = text[match.end():]
        for line in match.group(1).splitlines():
            image = re.match(
                r"^-\s+(\S+\.(?:jpe?g|png|webp|gif))\s*(?:\(alt:\s*\"(.*)\"\))?\s*$",
                line.strip(),
                re.I,
            )
            if image:
                meta["images"].append({"file": image.group(1), "alt": image.group(2) or ""})
                continue
            if ":" not in line or line.startswith(" ") or line.startswith("-"):
                continue
            key, value = line.split(":", 1)
            if key.strip() == "images":
                continue
            meta[key.strip()] = unquote(value)
    date_match = re.match(r"(\d{4}-\d{2}-\d{2})", name)
    meta["filename_date"] = date_match.group(1) if date_match else ""
    if not meta.get("slug"):
        title = re.sub(r"^\d{4}-\d{2}-\d{2}\s*[-–]\s*", "", name)
        title = re.sub(r"\.md$", "", title, flags=re.I)
        meta["slug"] = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    if not meta.get("title"):
        meta["title"] = re.sub(r"^\d{4}-\d{2}-\d{2}\s*[-–]\s*", "", re.sub(r"\.md$", "", name, flags=re.I))
    meta["body"] = body
    return meta

def inline(text):
    escaped = html.escape(text)
    escaped = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", escaped)
    escaped = re.sub(r"(?<!\*)\*(.+?)\*(?!\*)", r"<em>\1</em>", escaped)
    escaped = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2">\1</a>', escaped)
    return escaped

def image_tag(filename, alt):
    return (
        f'<img src="../images/articles/{html.escape(filename, quote=True)}" '
        f'alt="{html.escape(alt, quote=True)}" loading="lazy">'
    )

def cover_image(article):
    cover_name = f"{article['slug']}-cover.jpg"
    for image in article["saved_images"]:
        if image["file"] == cover_name:
            return image
    return article["saved_images"][0] if article["saved_images"] else None

def render_markdown(body, title, images, skip_files):
    alts = {image["file"]: image["alt"] for image in images}
    used = set()
    html_parts = []
    paragraph = []
    skipped_title = False

    def flush():
        if paragraph:
            html_parts.append("<p>" + inline(" ".join(paragraph)) + "</p>")
            paragraph.clear()

    for raw in body.replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        if not line:
            flush()
            continue
        if line.startswith(">"):
            continue
        if line == "---":
            flush()
            continue
        if not skipped_title and line.lstrip("#").strip() == title:
            skipped_title = True
            continue
        if "From the Bench" in line and "By Ruth" in line:
            continue
        if line.startswith("*Have a book that needs repair?"):
            continue
        if line.startswith("*More from the bench:"):
            continue
        image = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)\s*$", line)
        if image:
            flush()
            filename = image.group(2).rsplit("/", 1)[-1]
            if filename in skip_files:
                used.add(filename)
                continue
            alt = alts.get(filename) or image.group(1)
            used.add(filename)
            html_parts.append(image_tag(filename, alt))
            continue
        heading = re.match(r"^(#{1,3})\s+(.*)$", line)
        if heading:
            flush()
            if len(heading.group(1)) == 1:
                continue
            level = len(heading.group(1))
            html_parts.append(f"<h{level}>{inline(heading.group(2))}</h{level}>")
            continue
        if re.match(r"^[-*]\s+", line):
            flush()
            html_parts.append("<ul class=\"plain\"><li>" + inline(re.sub(r"^[-*]\s+", "", line)) + "</li></ul>")
            continue
        paragraph.append(line)
    flush()
    return "\n".join(html_parts), used

def long_date(iso_date):
    parsed = datetime.strptime(iso_date, "%Y-%m-%d")
    return f"{parsed.strftime('%B')} {parsed.day}, {parsed.year}"

def relativize(chunk):
    def href(match):
        url = match.group(1)
        if url.startswith(("http://", "https://", "mailto:", "tel:", "#", "../")):
            return match.group(0)
        return f'href="../{url}"'

    def src(match):
        url = match.group(1)
        if url.startswith(("http://", "https://", "../")):
            return match.group(0)
        return f'src="../{url}"'

    chunk = re.sub(r'href="([^"]*)"', href, chunk)
    return re.sub(r'src="([^"]*)"', src, chunk)

def split_page(text):
    pre, rest = text.split("<main", 1)
    _, post = rest.split("</main>", 1)
    post = re.sub(r'\s*<script src="articles\.js"></script>', "", post)
    return pre, post

def write_listing(pre, post, articles):
    if articles:
        cards = []
        for article in articles:
            image = ""
            first = cover_image(article)
            if first:
                image = f'<img src="images/articles/{html.escape(first["file"], quote=True)}" alt="{html.escape(first["alt"], quote=True)}" loading="lazy">'
            cards.append(
                "\n".join([
                    f'<a class="article-card" href="from-the-bench/{html.escape(article["slug"], quote=True)}.html">',
                    image,
                    "<div>",
                    f"<h2>{html.escape(article['title'])}</h2>",
                    f'<p class="date">{html.escape(long_date(article["filename_date"]))}</p>',
                    f"<p>{html.escape(article.get('summary') or '')}</p>",
                    "</div>",
                    "</a>",
                ])
            )
        body = "\n".join(cards)
    else:
        body = '<p class="empty-state">Notes from the bench are being updated. Please check back shortly.</p>'
    main = f'''<main id="content">
<h1 class="page">From the Bench</h1>
<p class="lede">Notes on book repair, materials, and caring for old books</p>
<div class="article-list">
{body}
</div>
</main>'''
    LISTING.write_text(pre + main + post)

def write_article(pre, post, article):
    page_url = f"{SITE}/from-the-bench/{article['slug']}.html"
    title = article["title"]
    description = article.get("meta_description") or article.get("summary") or ""
    summary = re.sub(r"^In short:\s*", "", article.get("summary") or "", flags=re.I)
    author = article.get("author") or "Ruth, My Book Repair"
    first = cover_image(article)
    image_url = f"{SITE}/images/articles/{first['file']}" if first else f"{SITE}/assets/og.jpg"
    image_alt = first["alt"] if first else "My Book Repair"
    skip_files = {first["file"]} if first else set()
    body_html, used = render_markdown(article["body"], title, article["saved_images"], skip_files)
    used.update(skip_files)
    leftovers = "\n".join(
        image_tag(image["file"], image["alt"])
        for image in article["saved_images"]
        if image["file"] not in used
    )
    cover_html = image_tag(first["file"], first["alt"]) if first else ""
    share = (
        f'<p class="share-links">'
        f'<a href="https://www.facebook.com/sharer/sharer.php?u={html.escape(page_url, quote=True)}" target="_blank" rel="noopener noreferrer">Facebook</a>'
        f'<a href="https://pinterest.com/pin/create/button/?url={html.escape(page_url, quote=True)}&amp;media={html.escape(image_url, quote=True)}&amp;description={html.escape(title, quote=True)}" target="_blank" rel="noopener noreferrer">Pinterest</a>'
        f'<a href="mailto:?subject={html.escape(title, quote=True)}&amp;body={html.escape(title + chr(10) + page_url, quote=True)}">Email</a>'
        f"</p>"
    )
    summary_html = f'<div class="summary-box"><p>In short: {html.escape(summary)}</p></div>' if summary else ""
    schema = {
        "@context": "https://schema.org",
        "@type": "BlogPosting",
        "headline": title,
        "datePublished": article["filename_date"],
        "description": description,
        "image": image_url,
        "author": {"@type": "Person", "name": author},
        "publisher": {"@type": "Organization", "name": "My Book Repair", "url": SITE},
        "mainEntityOfPage": page_url,
    }
    main = f'''<main id="content">
<h1 class="page">{html.escape(title)}</h1>
<p class="byline">{html.escape(long_date(article["filename_date"]))} · From the Bench · By Ruth, My Book Repair</p>
{share}
{summary_html}
<div class="article-body">
{cover_html}
{body_html}
{leftovers}
</div>
<p>Have a book that needs repair? <a href="../contact.html">Contact</a></p>
<p><a href="../from-the-bench.html">From the Bench</a></p>
</main>'''
    page = relativize(pre) + main + relativize(post)
    full_title = f"{title} | From the Bench - My Book Repair"
    page = page.replace("From the Bench | My Book Repair", html.escape(full_title))
    short_title = html.escape(title, quote=True)
    page = re.sub(r'(<meta property="og:title" content=")[^"]*"', rf'\1{short_title}"', page, count=1)
    page = re.sub(r'(<meta name="twitter:title" content=")[^"]*"', rf'\1{short_title}"', page, count=1)
    page = page.replace(
        "Notes on book repair, materials, and caring for old books from My Book Repair in Durham, NC.",
        html.escape(description),
    )
    page = page.replace(f"{SITE}/from-the-bench.html", page_url)
    page = page.replace(f'content="{SITE}/assets/og.jpg"', f'content="{html.escape(image_url, quote=True)}"', 2)
    page = page.replace(
        'content="My Book Repair logo, a book press, with the words Giving old books a second life. Durham, North Carolina."',
        f'content="{html.escape(image_alt, quote=True)}"',
    )
    page = page.replace(
        "</head>",
        '<script type="application/ld+json">\n' + json.dumps(schema, indent=2) + "\n</script>\n</head>",
    )
    (ARTICLE_DIR / f"{article['slug']}.html").write_text(page)

def update_sitemap(articles):
    text = SITEMAP.read_text()
    text = re.sub(r"\s*<url><loc>https://mybookrepair\.com/from-the-bench/[^<]+</loc>.*?</url>", "", text, flags=re.S)
    block = "\n".join(
        f"  <url><loc>{SITE}/from-the-bench/{article['slug']}.html</loc><lastmod>{article['filename_date']}</lastmod><priority>0.6</priority></url>"
        for article in articles
    )
    if block:
        text = text.replace("</urlset>", block + "\n</urlset>")
    SITEMAP.write_text(text)

def main():
    files = list_folder()
    published = []
    for name, file_id in files.items():
        if not name.lower().endswith(".md") or re.search(r"readme", name, re.I):
            continue
        date_match = re.match(r"(\d{4}-\d{2}-\d{2})", name)
        if not date_match or date_match.group(1) > today().isoformat():
            continue
        raw = download(file_id)
        if raw.lstrip().startswith(b"<"):
            raise RuntimeError(f"Download for {name} was not the article file.")
        article = parse_article(name, raw.decode("utf-8"))
        article["file_id"] = file_id
        published.append(article)
    published.sort(key=lambda article: (article["filename_date"], article["title"]), reverse=True)

    IMAGE_DIR.mkdir(parents=True, exist_ok=True)
    ARTICLE_DIR.mkdir(parents=True, exist_ok=True)
    used_images = set()
    for article in published:
        saved = []
        for image in article["images"]:
            filename = image["file"]
            file_id = files.get(filename)
            if not file_id:
                continue
            target = IMAGE_DIR / filename
            if not target.exists():
                data = download(file_id)
                if data[:2] != b"\xff\xd8" and not data[:8] == b"\x89PNG\r\n\x1a\n":
                    raise RuntimeError(f"Download for {filename} was not an image.")
                target.write_bytes(data)
            shrink_image(target)
            saved.append(image)
            used_images.add(filename)
        article["saved_images"] = saved

    pre, post = split_page(LISTING.read_text())
    write_listing(pre, post, published)
    slugs = set()
    for article in published:
        write_article(pre, post, article)
        slugs.add(article["slug"])
    for path in ARTICLE_DIR.glob("*.html"):
        if path.stem not in slugs:
            path.unlink()
    for path in IMAGE_DIR.iterdir():
        if path.is_file() and path.name not in used_images:
            path.unlink()
    update_sitemap(published)
    print(f"Published {len(published)} article(s) dated {today().isoformat()} or earlier.")
    for article in published:
        print(f"  {article['filename_date']} {article['slug']}")

if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(error, file=sys.stderr)
        sys.exit(1)
