#!/usr/bin/env python3
"""Generate every CSV-derived page on the site from radio/songs.csv: the
per-album player pages in players/*.html + players/*.js, and the five main
pages (index.html, albums.html, singers.html, all-songs.html, stat.html).

This is the single build script for the whole site — it replaces the old
sync_albums.py (players/*.html/.js), build_landing.py (index.html), and
build_directories.py (albums.html/singers.html), so the shared chrome (nav
links, logo) can't drift out of sync between pages the way it did when each
page had its own copy-pasted template. search.html was dropped from the
site — all-songs.html already covers song-level search — so it is not
generated here and has no nav entry.

Player pages are synced first (see sync_players()) since albums.html's
featured slider reads their titles/art/track-counts back off disk. Sync is
safe to re-run any time: new albums in the CSV get a brand new page
(title/description/static SEO track listing generated once, at creation
time only); existing pages get their track_list and derived fields
(now-playing count, first track, static SEO track list) refreshed from the
CSV, matching track art to the existing page by (name, artist) so manual
art picks survive; anything else on the page (title, meta description,
Drive links, custom edits) is left untouched. A player page whose slug no
longer has any matching CSV rows (album_en renamed or removed) is deleted,
on the assumption the CSV is now the sole source of truth for which albums
have pages — a manual/hybrid album is made by adding rows with a new
album_en, not by hand-authoring a page.

index.html and all-songs.html share one template (render_all_songs_page()):
every song is baked into a <li data-*> at build time (name, artist, album,
filter/search fields), sorted alphabetically, plus all five filter
dropdowns' <option> lists; the inline script only filters/reorders/shuffles
these already-rendered elements and feeds visible ones to the player — it
doesn't fetch or parse songs.csv itself. stat.html is the exception: its
stat numbers are fetched and computed from songs.csv client-side on load,
so they never go stale between CSV changes and the next build.

Run this whenever songs.csv changes.
"""

import csv
import secrets
import glob
import html
import os
import re
from collections import Counter, defaultdict
from urllib.parse import quote

ROOT = os.path.dirname(os.path.abspath(__file__))
CSV_PATH = os.path.join(ROOT, "radio/songs.csv")
PLAYERS = os.path.join(ROOT, "players")

LOGO_PATH = "images/alomoy-clean.png"

# Matches the domain already used in all-songs.html's existing canonical/OG
# tags. It 301-redirects to https://www.alomoy.net/songit/ in production;
# left as-is here for consistency rather than switching just the sitemap.
SITE_BASE_URL = "https://alomoy.github.io/songit"

# Generic site-wide description used by every ALL_SONGS_TEMPLATE-derived page
# (all-songs.html, index.html) except player pages, which get their own
# per-album description -- see make_player_description().
GENERIC_PAGE_DESCRIPTION = (
    "আলোময় সঙ্গীত অনলাইনে ইসলামী সঙ্গীত শোনার শীর্ষ ওয়েবসাইট। অনলাইন প্লেলিস্ট অন করে "
    "কাজের ফাঁকে বা অবসর সময়ে বসে বসে গান শোনার অনন্য সাইট এটি। রয়েছে দেশবরেণ্য "
    "শিল্পীদের সঙ্গীত। মেন্যু থেকে শিল্পী, শিল্পীগোষ্ঠী বা বিভাগ বাছাই করুন। করতে পারবেন সার্চও।"
)

# search.html was removed from the site (all-songs.html already covers
# song-level search), so it has no entry here.
# Menu groups: (key used by css/library.css, caption, [(page, label)]). The
# signed-in links form one more group, written out in render_nav().
NAV_GROUPS = [
    ("home", "শুরু", [("index.html", "হোম")]),
    ("browse", "সংগ্রহ", [
        ("singers.html", "শিল্পী তালিকা"),
        ("albums.html", "অ্যালবাম তালিকা"),
        ("all-songs.html", "সব গান"),
    ]),
    ("trends", "শ্রোতাদের পছন্দ", [
        ("popular.html", "জনপ্রিয়"),
        ("recent.html", "সাম্প্রতিক"),
        ("stat.html", "পরিসংখ্যান"),
    ]),
]

# Menu icons (see css/library.css).
NAV_ICONS = {
    "index.html": "fa-home", "singers.html": "fa-microphone-alt",
    "albums.html": "fa-compact-disc", "all-songs.html": "fa-music",
    "popular.html": "fa-fire", "recent.html": "fa-history", "stat.html": "fa-chart-pie",
}

BENGALI_DIGITS = str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")


def bengali_numeral(n):
    return str(n).translate(BENGALI_DIGITS)


def esc(s):
    return html.escape(s, quote=True)


def ensure_song_ids():
    """Give every row without one a permanent random `id` in songs.csv.
    Favorites and playlists are stored against it (see supabase/schema.sql),
    so an existing id must never change. Lines are appended to rather than
    re-serialised, to leave the rest of the file byte-for-byte alone."""
    with open(CSV_PATH, encoding="utf-8", newline="") as f:
        lines = f.read().splitlines(keepends=True)
    rows = list(csv.reader(lines))
    if len(rows) != len(lines):
        raise SystemExit("songs.csv has a multi-line field; add ids by hand")
    header = rows[0]
    has_column = "id" in header
    if has_column and header[-1] != "id":
        raise SystemExit("keep `id` as the last column of songs.csv")
    width = len(header) - 1 if has_column else len(header)  # columns before id
    used = {r[width] for r in rows[1:] if len(r) > width}
    out, added = [], 0
    for i, (line, row) in enumerate(zip(lines, rows)):
        body = line.rstrip("\r\n")
        end = line[len(body):]
        if i == 0:
            out.append(line if has_column else body + ",id" + end)
            continue
        if not body.strip() or (has_column and len(row) > width and row[width]):
            out.append(line)
            continue
        new_id = secrets.token_hex(5)
        while new_id in used:
            new_id = secrets.token_hex(5)
        used.add(new_id)
        if has_column and len(row) > width:  # the id cell exists but is empty
            out.append(body + new_id + end)
        else:
            out.append(body + "," * max(width - len(row), 0) + "," + new_id + end)
        added += 1
    if added or not has_column:
        with open(CSV_PATH, "w", encoding="utf-8", newline="") as f:
            f.write("".join(out))
    return added


def load_rows():
    with open(CSV_PATH, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def render_nav(active_href, prefix=""):
    def nav_link(href, label):
        cls = ' class="active"' if href == active_href else ''
        return f'    <a href="{prefix}{href}"{cls}><i class="fa {NAV_ICONS[href]}"></i>{label}</a>'

    def nav_group(key, caption, items):
        links = "\n".join(nav_link(href, label) for href, label in items)
        return (f'    <div class="nav-group" data-group="{key}" data-label="{caption}" '
                f'role="group" aria-label="{caption}">\n{links}\n    </div>')

    groups = "\n".join(nav_group(*group) for group in NAV_GROUPS)
    account_cls = ' class="active"' if active_href == "account.html" else ""
    admin_cls = ' class="active"' if active_href == "admin.html" else ""
    return f'''<link rel="stylesheet" href="{prefix}css/library.css">
<div class="topnav" id="myTopnav">
  <div class="logo-section">
    <a href="{prefix}index.html">
      <img src="{prefix}{LOGO_PATH}" alt="Alomoy Sangeet Logo">
      <div class="company-info">
        <strong>আলোময় সঙ্গীত</strong><br>
        <em>সুস্থ সংস্কৃতি চর্চার দীপ্ত প্রত্যয়</em>
      </div>
    </a>
  </div>
  <div class="menu">
{groups}
    <div class="nav-group" data-group="me" data-label="আমার" role="group" aria-label="আমার">
    <a href="{prefix}account.html" id="account-link"{account_cls} hidden><i class="fa fa-user-circle"></i>আমার পাতা</a>
    <a href="{prefix}admin.html" id="admin-link"{admin_cls} hidden><i class="fa fa-user-shield"></i>অ্যাডমিন</a>
    <a href="javascript:void(0);" id="auth-btn" hidden><i class="fa fa-sign-in-alt"></i><span>লগইন</span></a>
    </div>
  </div>
  <a href="javascript:void(0);" class="icon" onclick="toggleMenu()">
    <i class="fa fa-bars"></i>
  </a>
</div>
<script src="https://cdn.jsdelivr.net/npm/@supabase/supabase-js@2"></script>
<script src="{prefix}js/paging.js"></script>
<script src="{prefix}js/persist.js"></script>
<script src="{prefix}js/auth.js"></script>
<script src="{prefix}js/library.js"></script>'''


# ---------------------------------------------------------------------------
# players/<album_en>.html
# ---------------------------------------------------------------------------

# account.html: the signed-in user's recent songs, favorites, playlists and
# feedback form. Same template as all-songs.html with every song baked in;
# js/account.js shows the user's subset.

def list_controls_html(date_hidden=False):
    """all-songs.html's search box and filter panel, plus a date range."""
    hero = _ALL_SONGS_HERO_BLOCK
    controls = hero[hero.index('<div class="search-row">'):hero.rindex("</div>")]
    hidden = " hidden" if date_hidden else ""
    dates = "".join(
        f'    <div class="date-filter"{hidden}>\n      <label for="{key}">{label}</label>\n'
        f'      <input type="date" id="{key}">\n    </div>\n'
        for key, label in (("dateFrom", "তারিখ থেকে"), ("dateTo", "তারিখ পর্যন্ত")))
    end = controls.rindex("</div>")
    return controls[:end] + dates + "  " + controls[end:]


def fill_filter_options(html, songs):
    for key in ("album", "singer", "group", "genre", "subgenre"):
        options = dropdown_options_html(s.get(key) for s in songs)
        html = html.replace("{{%s_OPTIONS}}" % key.upper(), options)
    return html


def build_account_html(rows):
    controls = list_controls_html(date_hidden=False)
    account_hero = f'''<div class="search-hero">
  <h1 class="tagline"><i class="fa fa-user-circle tagline-icon" aria-hidden="true"></i>আমার <span class="accent">পাতা</span></h1>
  <div id="signin-box">
    <p>প্রিয় গান ও প্লেলিস্ট রাখতে লগইন করুন।</p>
    <button type="button" id="signin-btn">Google দিয়ে লগইন</button>
  </div>
  <div id="profile" hidden>
    <img id="profile-photo" alt="" referrerpolicy="no-referrer" hidden>
    <strong id="profile-name"></strong>
    <span id="profile-email"></span>
    <button type="button" id="profile-edit">নাম পরিবর্তন</button>
    <form id="profile-form" hidden>
      <input type="text" id="profile-input" maxlength="40" required aria-label="প্রদর্শিত নাম">
      <button type="submit">সংরক্ষণ</button>
    </form>
    <p id="profile-message" role="status"></p>
  </div>
  <div id="account-tabs" hidden>
    <button type="button" data-tab="recent" class="on">সাম্প্রতিক</button>
    <button type="button" data-tab="top">বেশি শোনা</button>
    <button type="button" data-tab="favorites">প্রিয় গান</button>
    <button type="button" data-tab="playlists">প্লেলিস্ট</button>
    <button type="button" data-tab="feedback">মতামত</button>
  </div>
  <div id="playlist-bar" hidden>
    <select id="playlistSelect" aria-label="প্লেলিস্ট"></select>
    <button type="button" id="playlist-delete">প্লেলিস্ট মুছুন</button>
  </div>
  <div id="list-controls" hidden>
  {controls}  </div>
  <form id="feedback-form" hidden>
    <textarea id="feedback-text" maxlength="2000" required placeholder="আপনার মতামত লিখুন..."></textarea>
    <button type="submit">পাঠান</button>
  </form>
  <a href="privacy.html" class="privacy-link">গোপনীয়তা</a>
</div>'''

    songs = load_all_songs(rows)
    items_html = "\n".join(song_li_html(s, i) for i, s in enumerate(songs))
    html = (
        ALL_SONGS_TEMPLATE
        .replace(_ALL_SONGS_HERO_BLOCK, account_hero)
        .replace(_ALL_SONGS_SCRIPT_BLOCK, '    <script src="js/account.js"></script>\n    <script src="js/profile.js"></script>')
        .replace("{{NAV}}", render_nav("account.html"))
        .replace('content="index, follow"', 'content="noindex"')
        .replace("{{PAGE_TITLE}}", "আমার পাতা | আলোময় সঙ্গীত")
        .replace("{{PAGE_DESCRIPTION}}", esc(GENERIC_PAGE_DESCRIPTION))
        .replace("{{CANONICAL_URL}}", f"{SITE_BASE_URL}/account.html")
        .replace("{{BREADCRUMB_NAME}}", "আমার পাতা")
        .replace("{{SONG_ITEMS}}", items_html)
        .replace("{{TOTAL_COUNT_LINE}}", "")
    )
    return fill_filter_options(html, songs)


# popular.html / recent.html: songs ranked across all users. Same template as
# all-songs.html (for the player), with no baked rows; js/charts.js fills them.

def build_chart_html(kind, title_word, accent_word, rows):
    tabs = '''
  <div class="chart-tabs">
    <button type="button" data-view="song" class="on">গান</button>
    <button type="button" data-view="singer">শিল্পী</button>
    <button type="button" data-view="group">শিল্পীগোষ্ঠী</button>
    <button type="button" data-view="album">অ্যালবাম</button>
    <button type="button" data-view="genre">বিভাগ</button>
  </div>
  <div class="chart-tabs">
    <button type="button" data-order="favorites" class="on">সবচেয়ে প্রিয়</button>
    <button type="button" data-order="plays">সবচেয়ে বেশি শোনা</button>
  </div>''' if kind == "popular" else ""
    if kind == "recent":
        controls = list_controls_html().replace("{{TOTAL_COUNT_LINE}}", "")
    else:
        controls = '''<div class="search-row">
    <i class="fa fa-search"></i>
    <input type="text" id="search-input" placeholder="গান খুঁজুন..." autocomplete="off">
  </div>
  <div class="count-line" id="count-line"></div>
'''
    hero = f'''<div class="search-hero" data-chart="{kind}">
  <h1 class="tagline"><i class="fa {NAV_ICONS[kind + '.html']} tagline-icon" aria-hidden="true"></i>{title_word} <span class="accent">{accent_word}</span></h1>{tabs}
  {controls}</div>'''
    title = f"{title_word} {accent_word}"
    html = (
        ALL_SONGS_TEMPLATE
        .replace(_ALL_SONGS_HERO_BLOCK, hero)
        .replace(_ALL_SONGS_SCRIPT_BLOCK, '    <script src="js/charts.js"></script>')
        .replace("{{NAV}}", render_nav(f"{kind}.html"))
        .replace("{{PAGE_TITLE}}", f"{title} | আলোময় সঙ্গীত")
        .replace("{{PAGE_DESCRIPTION}}", esc(f"{title}: আলোময় সঙ্গীতের শ্রোতারা যা শুনছেন।"))
        .replace("{{CANONICAL_URL}}", f"{SITE_BASE_URL}/{kind}.html")
        .replace("{{BREADCRUMB_NAME}}", title)
        .replace("{{SONG_ITEMS}}", "")
    )
    return fill_filter_options(html, load_all_songs(rows))


def build_privacy_html():
    return PRIVACY_TEMPLATE.replace("{{NAV}}", render_nav("privacy.html"))


# What the site stores. Keep it in step with supabase/*.sql and the scripts
# the pages load.
PRIVACY_TEMPLATE = r'''<!DOCTYPE html>
<html lang="bn">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>গোপনীয়তা | আলোময় সঙ্গীত</title>
<link rel="stylesheet" href="css/header.css">
<link rel="stylesheet" href="players/style.css">
<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.0.0-beta3/css/all.min.css">
<link rel="icon" href="favicon.ico">
<style>
  body { background: var(--bg); }
  .privacy { max-width: 700px; margin: 0 auto; padding: 100px 20px 120px; line-height: 1.8; text-align: left; }
  .privacy h2 { font-size: 1.05rem; margin: 22px 0 6px; }
</style>
</head>
<body>
{{NAV}}
<main class="privacy">
  <h1 class="tagline"><i class="fa fa-user-shield tagline-icon" aria-hidden="true"></i>গোপনীয়তা</h1>

  <h2>লগইন ছাড়া শুনলে</h2>
  <p>আমরা শুধু রাখি কোন গান, কোন দিন, কতবার এবং শেষ কখন শোনা হয়েছে। কে শুনেছেন তা রাখা হয় না।
  আপনার ব্রাউজারে থাকে আজ কোন গানগুলো গোনা হয়েছে, আর এই ট্যাবে কোন গান বাজছে।</p>

  <h2>লগইন করলে</h2>
  <p>Google থেকে আপনার নাম, ইমেইল ও ছবি পাওয়া যায়। এর সঙ্গে রাখা হয় আপনার প্রদর্শিত নাম, প্রিয় গান,
  প্লেলিস্ট, মতামত এবং শোনার ইতিহাস: কোন গান, শেষ কখন, মোট কতবার এবং কোন দিন কতবার।</p>

  <h2>কে দেখতে পান</h2>
  <p>সবাই দেখতে পান জনপ্রিয় ও সাম্প্রতিক গানের তালিকা, তবে কে শুনেছেন তা নয়। সাইটের অ্যাডমিনরা
  অ্যাকাউন্টের নাম ও ইমেইল, প্রিয় গান, প্লেলিস্ট এবং শোনার সংখ্যা দেখতে পারেন।</p>

  <h2>অন্য যেসব সেবা ব্যবহার হয়</h2>
  <p>তথ্য রাখা হয় Supabase-এ। লগইন ও পরিদর্শনের হিসাবের জন্য Google (Analytics), এবং কিছু পাতায়
  ShareThis-এর স্ক্রিপ্ট ব্যবহৃত হয়। গানের ফাইল আসে Dropbox-এর মতো বাইরের সার্ভার থেকে।
  এসব সেবা আপনার আইপি ঠিকানার মতো তথ্য পেতে পারে।</p>

  <h2>তথ্য মুছতে চাইলে</h2>
  <p>প্রিয় গান ও প্লেলিস্ট আপনি নিজেই মুছতে পারেন। পুরো অ্যাকাউন্ট ও শোনার ইতিহাস মুছতে
  <a href="account.html">আমার পাতা</a>-র “মতামত” অংশে লিখে জানান।</p>
</main>
</body>
</html>
'''


def build_admin_html():
    return ADMIN_TEMPLATE.replace("{{NAV}}", render_nav("admin.html"))


ADMIN_TEMPLATE = r'''<!DOCTYPE html>
<html lang="bn">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta name="robots" content="noindex">
<title>অ্যাডমিন | আলোময় সঙ্গীত</title>
<link rel="stylesheet" href="css/header.css">
<link rel="stylesheet" href="players/style.css">
<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.0.0-beta3/css/all.min.css">
<link rel="icon" href="favicon.ico">
<style>body { background: var(--bg); }</style>
</head>
<body>
{{NAV}}
<main class="admin-page">
  <h1>অ্যাডমিন</h1>
  <p id="admin-denied">এই পাতা শুধু অ্যাডমিনদের জন্য। অ্যাডমিন অ্যাকাউন্টে লগইন করুন।</p>
  <p id="admin-message" role="status"></p>
  <div id="admin-app" hidden>
    <div id="admin-tabs">
      <button type="button" data-tab="users">অ্যাকাউন্ট</button>
      <button type="button" data-tab="stats">পরিসংখ্যান</button>
      <button type="button" data-tab="admins">অ্যাডমিন</button>
    </div>
    <section id="panel-users" hidden>
      <input type="search" id="user-filter" placeholder="নাম বা ইমেইল দিয়ে খুঁজুন">
      <p id="user-count"></p>
      <div class="admin-scroll" id="user-table"></div>
      <div id="user-detail"></div>
    </section>
    <section id="panel-stats" hidden>
      <div id="stat-cards"></div>
      <div id="stat-summary"></div>
      <div class="admin-scroll" id="song-table"></div>
    </section>
    <section id="panel-admins" hidden>
      <ul id="admin-list"></ul>
      <form id="admin-form">
        <input type="email" id="admin-email" placeholder="ইমেইল" required>
        <label><input type="checkbox" id="can_users"> অ্যাকাউন্ট</label>
        <label><input type="checkbox" id="can_stats"> পরিসংখ্যান</label>
        <label><input type="checkbox" id="can_admins"> অ্যাডমিন</label>
        <button type="submit">সংরক্ষণ</button>
      </form>
    </section>
  </div>
</main>
<script src="js/admin.js"></script>
</body>
</html>
'''


def group_rows_by_album(rows):
    by_album = defaultdict(list)
    for r in rows:
        a = r["album_en"].strip()
        if a and a != "Uncat":
            by_album[a].append(r)
    return by_album


def sync_players(rows):
    by_album = group_rows_by_album(rows)
    album_en_lower = set(a.lower() for a in by_album)
    existing = set(f[:-5] for f in os.listdir(PLAYERS) if f.endswith(".html") and f != "template.html")
    existing_lower = set(e.lower() for e in existing)

    deleted = []
    for slug in sorted(existing):
        if slug.lower() not in album_en_lower:
            os.remove(os.path.join(PLAYERS, slug + ".html"))
            deleted.append(slug)

    # Bengali-alphabetical (by display name, same order as albums.html) prev/
    # next neighbors for each album, wrapping around at the ends -- see
    # how-txt item 16.
    ordered_albums = build_albums(rows)
    n = len(ordered_albums)
    nav_by_slug = {
        a["slug"]: (
            ordered_albums[(i - 1) % n] if n > 1 else None,
            ordered_albums[(i + 1) % n] if n > 1 else None,
        )
        for i, a in enumerate(ordered_albums)
    }

    created, updated, unchanged = [], [], []
    for album_en, album_rows in sorted(by_album.items()):
        slug = album_en.lower()
        prev_album, next_album = nav_by_slug.get(slug, (None, None))
        status = write_player_page(slug, album_rows, prev_album, next_album)
        if status == "created":
            created.append(slug)
        elif status == "updated":
            updated.append(slug)
        else:
            unchanged.append(slug)

    # Per-album track data now lives in the page itself, not a companion
    # .js file, so any left over from before this migration (or a deleted
    # album) are dead weight -- main.js/template.js are the only .js files
    # this directory should still carry.
    for f in os.listdir(PLAYERS):
        if f.endswith(".js") and f not in ("main.js", "template.js"):
            os.remove(os.path.join(PLAYERS, f))

    return {"deleted": deleted, "created": created, "updated": updated, "unchanged": unchanged}


# ---------------------------------------------------------------------------
# index.html
# ---------------------------------------------------------------------------

def normalize_image(img):
    if img.startswith("http"):
        return img
    filename = re.sub(r'^(\.\./)?images/', '', img)
    return "images/" + filename


def load_albums_for_index():
    albums = []
    for f in sorted(glob.glob(f"{ROOT}/players/*.html")):
        if f.endswith("template.html"):
            continue
        slug = f.split("/")[-1][:-5]
        text = open(f, encoding="utf-8").read()
        # Tolerant of the couple of legacy title formats that don't follow
        # the standard "অ্যালবাম: X ~ Y | আলোময় সঙ্গীত" pattern exactly
        # (missing "অ্যালবাম:" prefix, missing "| আলোময় সঙ্গীত" suffix, or
        # a genuinely blank singer).
        title_m = re.search(r'<title>(?:অ্যালবাম:\s*)?(.*?)\s*~\s*(.*?)(?:\s*\|.*)?</title>', text)
        album = title_m.group(1).strip() if title_m and title_m.group(1).strip() else slug
        singer = title_m.group(2).strip() if title_m else ""
        count = len(re.findall(r'<li [^>]*data-name=', text))
        img_m = re.search(r'data-image="([^"]+)"', text)
        image = normalize_image(img_m.group(1)) if img_m else "images/mount.jpg"
        albums.append({"slug": slug, "album": album, "singer": singer, "count": count, "image": image})
    return albums


def featured_card_html(a):
    return f'''      <a class="fcard" href="players/{a['slug']}.html">
        <div class="fcard-art">
          <img src="{esc(a['image'])}" alt="{esc(a['album'])}" loading="lazy" onerror="this.onerror=null;this.src='{LOGO_PATH}';this.classList.add('fallback');">
        </div>
        <div class="fcard-body">
          <div class="fcard-title">{esc(a['album'])}</div>
          <div class="fcard-singer">{esc(a['singer'])}</div>
          <div class="fcard-count">{esc(bengali_numeral(a['count']))}টি গান</div>
        </div>
      </a>'''


def build_stat_html():
    return STAT_TEMPLATE.replace("{{NAV}}", render_nav("stat.html"))


# ---------------------------------------------------------------------------
# albums.html / singers.html
# ---------------------------------------------------------------------------

def build_albums(rows):
    by_album = {}
    for r in rows:
        slug = (r.get("album_en") or "").strip().lower()
        if not slug or slug == "uncat":
            continue
        info = by_album.setdefault(slug, {"name": (r.get("album") or "").strip() or slug, "count": 0})
        info["count"] += 1
    albums = [{"slug": slug, **info} for slug, info in by_album.items()]
    albums.sort(key=lambda a: a["name"])
    return albums


def build_singers(rows):
    by_singer = {}
    for r in rows:
        singer = (r.get("singer") or "").strip()
        slug = (r.get("album_en") or "").strip().lower()
        if not singer or not slug or slug == "uncat":
            continue
        entry = by_singer.setdefault(singer, {"count": 0, "albums": {}})
        entry["count"] += 1
        if slug not in entry["albums"]:
            entry["albums"][slug] = (r.get("album") or "").strip() or slug

    singers = []
    for name, info in by_singer.items():
        albums = sorted(info["albums"].items(), key=lambda kv: kv[1])
        singers.append({"name": name, "count": info["count"], "albums": albums})
    # Default sort is by album count (most first) rather than name: singers
    # with a similar number of albums end up adjacent in the grid, so cards
    # of similar height sit next to each other instead of a very tall
    # many-album card next to a one-album card. Name/song-count sorting are
    # still available client-side via the sort dropdown.
    singers.sort(key=lambda s: (-len(s["albums"]), s["name"]))
    return singers


def album_card_html(album, index):
    return f'''      <a class="card" href="players/{album['slug']}.html" data-search="{esc(album['name'].lower())}">
        <div class="card-index">{bengali_numeral(index)}</div>
        <div class="card-title">{esc(album['name'])}</div>
      </a>'''


def singer_card_html(singer):
    album_items = "".join(
        f'        <li><a href="players/{slug}.html">{esc(name)}</a></li>\n'
        for slug, name in singer["albums"]
    )
    all_href = f'all-songs.html?query={quote(singer["name"])}'
    return f'''    <div class="singer-card" data-search="{esc(singer['name'].lower())}" data-name="{esc(singer['name'])}" data-albums="{len(singer['albums'])}" data-songs="{singer['count']}">
      <div class="singer-name">{esc(singer['name'])}</div>
      <div class="singer-count">{bengali_numeral(singer['count'])}টি গান</div>
      <ul class="singer-albums">
{album_items}        <li class="singer-all"><a href="{all_href}">সব</a></li>
      </ul>
    </div>'''


def filter_script(item_selector):
    return '''
function setupSearch() {
    const searchInput = document.getElementById('search-input');
    const cards = Array.from(document.querySelectorAll('SELECTOR_PLACEHOLDER'));
    const noResults = document.getElementById('no-results');
    searchInput.addEventListener('input', function () {
        const q = this.value.trim().toLowerCase();
        let visible = 0;
        cards.forEach(function (card) {
            const match = !q || card.dataset.search.includes(q);
            card.style.display = match ? '' : 'none';
            if (match) visible++;
        });
        noResults.style.display = visible === 0 ? 'block' : 'none';
    });
}
setupSearch();

// Nav
function toggleMenu() {
  var menu = document.querySelector(".topnav .menu");
  menu.classList.toggle("show");
}
'''.replace('SELECTOR_PLACEHOLDER', item_selector)


SORT_SCRIPT = '''
function setupSort() {
    const sortSelect = document.getElementById('sort-select');
    const ascBtn = document.getElementById('sort-asc');
    const descBtn = document.getElementById('sort-desc');
    const list = document.getElementById('singer-list');
    let direction = 'desc';

    const getters = {
        albums: el => Number(el.dataset.albums),
        name: el => el.dataset.name,
        songs: el => Number(el.dataset.songs),
    };

    function compare(a, b) {
        const get = getters[sortSelect.value];
        const va = get(a), vb = get(b);
        let result = sortSelect.value === 'name' ? va.localeCompare(vb, 'bn') : va - vb;
        if (direction === 'desc') result = -result;
        return result || a.dataset.name.localeCompare(b.dataset.name, 'bn');
    }

    function applySort() {
        const cards = Array.from(list.querySelectorAll('.singer-card'));
        cards.sort(compare);
        cards.forEach(card => list.appendChild(card));
        ascBtn.classList.toggle('active', direction === 'asc');
        descBtn.classList.toggle('active', direction === 'desc');
    }

    sortSelect.addEventListener('change', applySort);
    ascBtn.addEventListener('click', function () { direction = 'asc'; applySort(); });
    descBtn.addEventListener('click', function () { direction = 'desc'; applySort(); });
}
setupSort();
'''


def build_albums_html(rows):
    albums = build_albums(rows)
    cards = "\n".join(album_card_html(a, i + 1) for i, a in enumerate(albums))
    slider_cards = "\n".join(featured_card_html(a) for a in load_albums_for_index())
    return (
        ALBUMS_TEMPLATE
        .replace("{{CARDS}}", cards)
        .replace("{{SLIDER_CARDS}}", slider_cards)
        .replace("{{COUNT}}", bengali_numeral(len(albums)))
        .replace("{{FILTER_SCRIPT}}", filter_script(".card"))
        .replace("{{NAV}}", render_nav("albums.html"))
    ), len(albums)


def build_singers_html(rows):
    singers = build_singers(rows)
    items = "\n".join(singer_card_html(s) for s in singers)
    return (
        SINGERS_TEMPLATE
        .replace("{{LIST}}", items)
        .replace("{{COUNT}}", bengali_numeral(len(singers)))
        .replace("{{FILTER_SCRIPT}}", filter_script(".singer-card"))
        .replace("{{SORT_SCRIPT}}", SORT_SCRIPT)
        .replace("{{NAV}}", render_nav("singers.html"))
    ), len(singers)


# ---------------------------------------------------------------------------
# all-songs.html
# ---------------------------------------------------------------------------
# Every song is baked into a <li data-*="..."> at build time (name, artist,
# album, and the filter/search fields), sorted alphabetically by name, so
# the full list is crawlable without running any JS. The inline <script> in
# ALL_SONGS_TEMPLATE only filters/reorders these already-rendered elements
# (search box, the five dropdowns, and a once-per-load shuffle for variety
# on repeat visits) and feeds whichever are currently visible to the
# player -- it never fetches or parses songs.csv itself.

ALL_SONGS_STOCK_IMAGES = [
    "images/mount.jpg", "images/nature.jpg", "images/trail.jpg", "images/karakoram.jpg", "images/hillroad.jpg",
    "images/mtroad.jpg", "images/tunnel.jpg", "images/train.jpg", "images/sajek.jpg", "images/mosque.jpg",
    "images/laptop.jpg",
]


def load_all_songs(rows):
    songs = [r for r in rows if (r.get("Song") or "").strip() and (r.get("src") or "").strip()]
    songs.sort(key=lambda r: r["Song"].strip())
    return songs


def song_tag_link_html(text, href):
    return (
        f'<a class="song-tag" href="{esc(href)}" target="_blank" rel="noopener" '
        f'onclick="event.stopPropagation()">{esc(text)}</a>'
    )


# A small coupler between consecutive pills (song name/group/singer/album)
# so they read as linked cars of one song's info rather than unrelated
# floating chips -- see how-txt item 3.
SONG_LINK_HTML = '<span class="song-link" aria-hidden="true"></span>'

# A dedicated play affordance at the right edge of the info area, since most
# of the row is now taken up by clickable name/tag pills that navigate away
# instead of playing -- see how-txt item 5.
SONG_PLAY_HTML = '<span class="song-play" aria-hidden="true"><i class="fa fa-play"></i></span>'


def song_download_link_html(path):
    # Mirrors players/main.js's own download-link handling: dl=0 forces an
    # inline preview on Dropbox links, dl=1 forces a real download.
    href = path.replace("dl=0", "dl=1")
    return (
        f'<a class="song-download" href="{esc(href)}" download target="_blank" rel="noopener" '
        f'aria-label="ডাউনলোড" onclick="event.stopPropagation()"><i class="fa fa-solid fa-download"></i></a>'
    )


def song_li_html(song, index, href_prefix="", show_album=True):
    name = song["Song"].strip()
    album = (song.get("album") or "").strip()
    singer = (song.get("singer") or "").strip()
    group = (song.get("group") or "").strip()
    genre = (song.get("genre") or "").strip()
    subgenre = (song.get("subgenre") or "").strip()
    artist = group or singer
    image = href_prefix + ALL_SONGS_STOCK_IMAGES[index % len(ALL_SONGS_STOCK_IMAGES)]
    path = (song.get("src") or "").strip()
    album_en = (song.get("album_en") or "").strip().lower()

    search_fields = [
        name, album, singer, group, genre, subgenre,
        song.get("writer") or "", song.get("tune") or "",
        song.get("language") or "", song.get("tags") or "",
    ]
    search_text = " ".join(f for f in search_fields if f).lower()

    parts = [
        f'<a class="song-name" href="{href_prefix}all-songs.html?query={quote(name)}" target="_blank" rel="noopener" '
        f'onclick="event.stopPropagation()">{esc(name)}</a>'
    ]
    if group:
        parts.append(song_tag_link_html(group, f"{href_prefix}all-songs.html?query={quote(group)}"))
    if singer:
        parts.append(song_tag_link_html(singer, f"{href_prefix}all-songs.html?query={quote(singer)}"))
    if show_album and album:
        album_href = (
            f"{href_prefix}players/{album_en}.html" if album_en and album_en != "uncat"
            else f"{href_prefix}all-songs.html?query={quote(album)}"
        )
        parts.append(song_tag_link_html(album, album_href))
    chained_html = SONG_LINK_HTML.join(parts)

    return (
        f'<li data-id="{esc(song["id"])}" data-name="{esc(name)}" data-artist="{esc(artist)}" data-album="{esc(album)}" '
        f'data-singer="{esc(singer)}" data-group="{esc(group)}" data-genre="{esc(genre)}" '
        f'data-subgenre="{esc(subgenre)}" data-image="{esc(image)}" data-path="{esc(path)}" '
        f'data-search="{esc(search_text)}">'
        f'<div class="song-info">{chained_html}</div>'
        f'<div class="song-actions">{SONG_PLAY_HTML}{song_download_link_html(path)}</div></li>'
    )


def dropdown_options_html(values):
    uniq = sorted(set(v.strip() for v in values if v and v.strip()))
    opts = "".join(f'<option value="{esc(v)}">{esc(v)}</option>' for v in uniq)
    return f'<option value="">সকল</option>{opts}'


def render_all_songs_page(rows, nav_active, page_title, canonical_url, page_description=GENERIC_PAGE_DESCRIPTION):
    songs = load_all_songs(rows)
    items_html = "\n".join(song_li_html(s, i) for i, s in enumerate(songs))
    total_bn = bengali_numeral(len(songs))

    return (
        ALL_SONGS_TEMPLATE
        .replace("{{NAV}}", render_nav(nav_active))
        .replace("{{PAGE_TITLE}}", page_title)
        .replace("{{PAGE_DESCRIPTION}}", esc(page_description))
        .replace("{{CANONICAL_URL}}", canonical_url)
        .replace("{{BREADCRUMB_NAME}}", "সব গান")
        .replace("{{SONG_ITEMS}}", items_html)
        .replace("{{TOTAL_COUNT_LINE}}", f"{total_bn} / {total_bn}টি গান")
        .replace("{{ALBUM_OPTIONS}}", dropdown_options_html(s.get("album") for s in songs))
        .replace("{{SINGER_OPTIONS}}", dropdown_options_html(s.get("singer") for s in songs))
        .replace("{{GROUP_OPTIONS}}", dropdown_options_html(s.get("group") for s in songs))
        .replace("{{GENRE_OPTIONS}}", dropdown_options_html(s.get("genre") for s in songs))
        .replace("{{SUBGENRE_OPTIONS}}", dropdown_options_html(s.get("subgenre") for s in songs))
    ), len(songs)


def build_all_songs_html(rows):
    return render_all_songs_page(
        rows, "all-songs.html",
        "আলোময় সঙ্গীত: সব গান",
        f"{SITE_BASE_URL}/all-songs.html",
    )


# index.html is derived from ALL_SONGS_TEMPLATE by swapping out three blocks
# (hero, song-list-wrap, and the trailing script) for a lighter homepage
# version -- everything else (head/CSS incl. the player bar, nav, and the
# #player-root markup/JS wiring) stays byte-identical to all-songs.html so
# the two pages' player behavior can never drift apart. Unlike all-songs.html
# (which bakes every song into the page at build time), the homepage fetches
# songs.csv client-side on load and renders a fresh random 20 each visit,
# with a link to all-songs.html for the full list/search/filters.

_ALL_SONGS_HERO_BLOCK = '''<div class="search-hero">
  <h1 class="tagline"><i class="fa fa-music tagline-icon" aria-hidden="true"></i>সব <span class="accent">গান</span></h1>
  <div class="search-row">
    <i class="fa fa-search"></i>
    <input type="text" id="search-input" placeholder="গান, শিল্পী বা অ্যালবামের নাম লিখুন..." autocomplete="off">
  </div>
  <div class="count-line" id="count-line">{{TOTAL_COUNT_LINE}}</div>

  <button type="button" class="filter-toggle" id="filter-toggle" aria-expanded="false">
    <i class="fa fa-sliders-h"></i> ফিল্টার
  </button>

  <div class="filter-panel" id="filter-panel">
    <div>
      <label for="albumSelect">অ্যালবাম</label>
      <select id="albumSelect">{{ALBUM_OPTIONS}}</select>
    </div>
    <div>
      <label for="singerSelect">শিল্পী</label>
      <select id="singerSelect">{{SINGER_OPTIONS}}</select>
    </div>
    <div>
      <label for="groupSelect">শিল্পীগোষ্ঠী</label>
      <select id="groupSelect">{{GROUP_OPTIONS}}</select>
    </div>
    <div>
      <label for="genreSelect">বিভাগ</label>
      <select id="genreSelect">{{GENRE_OPTIONS}}</select>
    </div>
    <div>
      <label for="subgenreSelect">উপ-বিভাগ</label>
      <select id="subgenreSelect">{{SUBGENRE_OPTIONS}}</select>
    </div>
  </div>
</div>'''

_ALL_SONGS_LIST_WRAP_BLOCK = '''<div class="list-loading" id="list-loading"><i class="fa fa-spinner fa-spin"></i></div>
<div class="song-list-wrap js-reveal" id="song-list-wrap">
  <ol class="song-list" id="song-list">
{{SONG_ITEMS}}
    <li class="song-list-loading" id="no-match-row" style="display:none">কোনো গান পাওয়া যায়নি।</li>
  </ol>
</div>'''

_ALL_SONGS_SCRIPT_BLOCK = '''    <script>
let mainJsLoaded = false;
let searchDebounce = null;
let currentList = [];

const allItems = Array.from(document.querySelectorAll('#song-list li[data-name]'));
const noMatchRow = document.getElementById('no-match-row');
const totalCount = allItems.length;

function convertToBanglaNumber(number) {
    const banglaDigits = ['০', '১', '২', '৩', '৪', '৫', '৬', '৭', '৮', '৯'];
    return String(number).split('').map(d => banglaDigits[d] ?? d).join('');
}

function updateCount(visible) {
    document.getElementById('count-line').textContent =
        `${convertToBanglaNumber(visible)} / ${convertToBanglaNumber(totalCount)}টি গান`;
}

function applyFilters() {
    const q = document.getElementById('search-input').value.trim().toLowerCase();
    const selectedAlbum = document.getElementById('albumSelect').value;
    const selectedSinger = document.getElementById('singerSelect').value;
    const selectedGroup = document.getElementById('groupSelect').value;
    const selectedGenre = document.getElementById('genreSelect').value;
    const selectedSubgenre = document.getElementById('subgenreSelect').value;

    const visible = [];
    allItems.forEach(li => {
        const match =
            (!selectedAlbum || li.dataset.album === selectedAlbum) &&
            (!selectedSinger || li.dataset.singer === selectedSinger) &&
            (!selectedGroup || li.dataset.group === selectedGroup) &&
            (!selectedGenre || li.dataset.genre === selectedGenre) &&
            (!selectedSubgenre || li.dataset.subgenre === selectedSubgenre) &&
            (!q || li.dataset.search.includes(q));
        li.style.display = match ? '' : 'none';
        if (match) visible.push(li);
    });

    currentList = visible;
    updateCount(visible.length);
    noMatchRow.style.display = visible.length === 0 ? '' : 'none';
    pageRows(visible);
}

// Mirrors the currently-active row's .song-play icon to the shared
// <audio> element's real play/paused state, whatever caused it to change
// (this row, the main player controls, a track ending, media keys, ...).
function syncPlayIcon() {
    document.querySelectorAll('#song-list li .song-play i').forEach(i => { i.className = 'fa fa-play'; });
    const activeLi = document.querySelector('#song-list li.active');
    if (activeLi && typeof curr_track !== 'undefined' && curr_track && !curr_track.paused) {
        const icon = activeLi.querySelector('.song-play i');
        if (icon) icon.className = 'fa fa-pause';
    }
}

// Flags each row's .song-info with .wrapped when its pills actually span
// two lines, so the CSS arc connecting the first pill of each line only
// shows up where there's a second line to connect to.
function markWrappedRows() {
    // Measure every row before changing any: alternating the two makes the
    // browser lay the whole list out again for each row.
    const infos = Array.from(document.querySelectorAll('#song-list .song-info'));
    const wrapped = infos.map(info => {
        const children = Array.from(info.children);
        return children.some(el => el.offsetHeight &&
            el.offsetTop >= children[0].offsetTop + children[0].offsetHeight);
    });
    infos.forEach((info, i) => info.classList.toggle('wrapped', wrapped[i]));
}

let markWrappedResizeTimer = null;
window.addEventListener('resize', () => {
    clearTimeout(markWrappedResizeTimer);
    markWrappedResizeTimer = setTimeout(markWrappedRows, 150);
});

function loadPlayer(list, index, autoplay) {
    if (list.length === 0) return;

    const newTrackList = list.map(li => ({
        id: li.dataset.id,
        name: li.dataset.name,
        artist: li.dataset.artist,
        album: li.dataset.album,
        image: li.dataset.image,
        path: li.dataset.path,
    }));

    allItems.forEach(li => li.classList.remove('active'));
    list[index].classList.add('active');

    if (!mainJsLoaded) {
        mainJsLoaded = true;
        window.track_list = newTrackList;
        const script = document.createElement('script');
        script.src = 'players/main.js';
        script.onload = () => {
            curr_track.addEventListener('play', syncPlayIcon);
            curr_track.addEventListener('pause', syncPlayIcon);
            curr_track.addEventListener('ended', syncPlayIcon);
            syncPlayIcon();
        };
        document.body.appendChild(script);
    } else {
        track_list = newTrackList;
        track_index = index;
        loadTrack(index);
        if (autoplay) playTrack();
    }
}

function playFromList(li) {
    const index = currentList.indexOf(li);
    if (index === -1) return;
    loadPlayer(currentList, index, true);
}

allItems.forEach(li => {
    li.addEventListener('click', () => playFromList(li));
});

const searchInput = document.getElementById('search-input');
searchInput.addEventListener('input', function () {
    clearTimeout(searchDebounce);
    searchDebounce = setTimeout(applyFilters, 250);
});

const filterToggle = document.getElementById('filter-toggle');
const filterPanel = document.getElementById('filter-panel');
filterToggle.addEventListener('click', () => {
    const open = filterPanel.classList.toggle('open');
    filterToggle.classList.toggle('open', open);
    filterToggle.setAttribute('aria-expanded', String(open));
});

['albumSelect', 'singerSelect', 'groupSelect', 'genreSelect', 'subgenreSelect'].forEach(id => {
    document.getElementById(id).addEventListener('change', applyFilters);
});

// A ?query= param (e.g. linked from a singer's "সব" card on singers.html)
// prefills and runs the search instead of the usual shuffle, so that link
// actually lands on a filtered list.
const initialQuery = new URLSearchParams(window.location.search).get('query') || '';
if (initialQuery) {
    searchInput.value = initialQuery;
    applyFilters();
    loadPlayer(currentList, 0, false);
} else {
    // Shuffle the visual order once on load so repeat visits don't always
    // see the same handful of songs first. Every song is still present in
    // the page source regardless of this order -- it's a display-only
    // reorder of already-rendered elements, not a re-render.
    const listEl = document.getElementById('song-list');
    const shuffled = [...allItems].sort(() => Math.random() - 0.5);
    shuffled.forEach(li => listEl.insertBefore(li, noMatchRow));
    currentList = shuffled;
    pageRows(shuffled);
    updateCount(totalCount);
    loadPlayer(shuffled, 0, false);
}

// The list was hidden (see .js-reveal) until the shuffle/filter above
// finished, so the reorder never flashes in front of the user.
document.getElementById('list-loading').classList.add('hidden');
document.getElementById('song-list-wrap').classList.add('ready');
markWrappedRows();

// Nav
function toggleMenu() {
  var menu = document.querySelector(".topnav .menu");
  menu.classList.toggle("show");
}
    </script>'''

# A per-album player page shares all-songs.html's list/search/player
# machinery, minus the multi-dimension filter panel (pointless when every
# row is already the same album) -- see how-txt item 15. main.js loads
# from the same directory ('main.js', not 'players/main.js') since this
# page already lives in players/.
_PLAYER_SCRIPT_BLOCK = '''    <script>
let mainJsLoaded = false;
let searchDebounce = null;
let currentList = [];

const allItems = Array.from(document.querySelectorAll('#song-list li[data-name]'));
const noMatchRow = document.getElementById('no-match-row');
const totalCount = allItems.length;

function convertToBanglaNumber(number) {
    const banglaDigits = ['০', '১', '২', '৩', '৪', '৫', '৬', '৭', '৮', '৯'];
    return String(number).split('').map(d => banglaDigits[d] ?? d).join('');
}

function updateCount(visible) {
    document.getElementById('count-line').textContent =
        `${convertToBanglaNumber(visible)} / ${convertToBanglaNumber(totalCount)}টি গান`;
}

function applyFilters() {
    const q = document.getElementById('search-input').value.trim().toLowerCase();
    const visible = [];
    allItems.forEach(li => {
        const match = !q || li.dataset.search.includes(q);
        li.style.display = match ? '' : 'none';
        if (match) visible.push(li);
    });

    currentList = visible;
    updateCount(visible.length);
    noMatchRow.style.display = visible.length === 0 ? '' : 'none';
    pageRows(visible);
}

function syncPlayIcon() {
    document.querySelectorAll('#song-list li .song-play i').forEach(i => { i.className = 'fa fa-play'; });
    const activeLi = document.querySelector('#song-list li.active');
    if (activeLi && typeof curr_track !== 'undefined' && curr_track && !curr_track.paused) {
        const icon = activeLi.querySelector('.song-play i');
        if (icon) icon.className = 'fa fa-pause';
    }
}

function markWrappedRows() {
    // Measure every row before changing any: alternating the two makes the
    // browser lay the whole list out again for each row.
    const infos = Array.from(document.querySelectorAll('#song-list .song-info'));
    const wrapped = infos.map(info => {
        const children = Array.from(info.children);
        return children.some(el => el.offsetHeight &&
            el.offsetTop >= children[0].offsetTop + children[0].offsetHeight);
    });
    infos.forEach((info, i) => info.classList.toggle('wrapped', wrapped[i]));
}

let markWrappedResizeTimer = null;
window.addEventListener('resize', () => {
    clearTimeout(markWrappedResizeTimer);
    markWrappedResizeTimer = setTimeout(markWrappedRows, 150);
});

function loadPlayer(list, index, autoplay) {
    if (list.length === 0) return;

    const newTrackList = list.map(li => ({
        id: li.dataset.id,
        name: li.dataset.name,
        artist: li.dataset.artist,
        album: li.dataset.album,
        image: li.dataset.image,
        path: li.dataset.path,
    }));

    allItems.forEach(li => li.classList.remove('active'));
    list[index].classList.add('active');

    if (!mainJsLoaded) {
        mainJsLoaded = true;
        window.track_list = newTrackList;
        const script = document.createElement('script');
        script.src = 'main.js';
        script.onload = () => {
            curr_track.addEventListener('play', syncPlayIcon);
            curr_track.addEventListener('pause', syncPlayIcon);
            curr_track.addEventListener('ended', syncPlayIcon);
            syncPlayIcon();
        };
        document.body.appendChild(script);
    } else {
        track_list = newTrackList;
        track_index = index;
        loadTrack(index);
        if (autoplay) playTrack();
    }
}

function playFromList(li) {
    const index = currentList.indexOf(li);
    if (index === -1) return;
    loadPlayer(currentList, index, true);
}

allItems.forEach(li => {
    li.addEventListener('click', () => playFromList(li));
});

const searchInput = document.getElementById('search-input');
searchInput.addEventListener('input', function () {
    clearTimeout(searchDebounce);
    searchDebounce = setTimeout(applyFilters, 250);
});

const initialQuery = new URLSearchParams(window.location.search).get('query') || '';
if (initialQuery) {
    searchInput.value = initialQuery;
    applyFilters();
    loadPlayer(currentList, 0, false);
} else {
    // Shuffle the visual order once on load so repeat visits don't always
    // see the same handful of songs first.
    const listEl = document.getElementById('song-list');
    const shuffled = [...allItems].sort(() => Math.random() - 0.5);
    shuffled.forEach(li => listEl.insertBefore(li, noMatchRow));
    currentList = shuffled;
    pageRows(shuffled);
    updateCount(totalCount);
    loadPlayer(shuffled, 0, false);
}

document.getElementById('list-loading').classList.add('hidden');
document.getElementById('song-list-wrap').classList.add('ready');
markWrappedRows();

function toggleMenu() {
  var menu = document.querySelector(".topnav .menu");
  menu.classList.toggle("show");
}
    </script>'''


def _index_hero_html(total_bn):
    return f'''<div class="search-hero">
  <h1 class="tagline"><i class="fa fa-headphones tagline-icon" aria-hidden="true"></i>আলোময় <span class="accent">সঙ্গীত</span></h1>
  <div class="mini-stats" id="mini-stats">
    <div class="mini-stat"><i class="fas fa-record-vinyl"></i><span class="mini-stat-number" id="mini-stat-albums">-</span><span class="mini-stat-label">অ্যালবাম</span></div>
    <div class="mini-stat"><i class="fas fa-user"></i><span class="mini-stat-number" id="mini-stat-singers">-</span><span class="mini-stat-label">শিল্পী</span></div>
    <div class="mini-stat"><i class="fas fa-users"></i><span class="mini-stat-number" id="mini-stat-groups">-</span><span class="mini-stat-label">শিল্পীগোষ্ঠী</span></div>
    <div class="mini-stat"><i class="fas fa-music"></i><span class="mini-stat-number" id="mini-stat-songs">-</span><span class="mini-stat-label">গান</span></div>
  </div>
  <p class="tagline-desc">
    <span class="tagline-desc-line">𝄟 ইসলামী সঙ্গীতের সবচেয়ে বড় অনলাইন ভাণ্ডার।</span>
    <span class="tagline-desc-line">𝇟 কাজের তালে তালে শুনুন ইসলামী সঙ্গীত।</span>
    <span class="tagline-desc-line">মনকে রাখুন পবিত্র। 𝄤</span>
  </p>
  <p class="sub">বাছাইকৃত কিছু গান</p>
  <a href="all-songs.html" class="all-songs-link"><i class="fa fa-music"></i> {total_bn}টির সঙ্গীতের সব দেখুন</a>
</div>'''


_INDEX_LIST_WRAP_BLOCK = '''<div class="song-list-wrap">
  <ol class="song-list" id="song-list">
    <li class="song-list-loading" id="loading-row"><i class="fa fa-spinner fa-spin"></i> গান লোড হচ্ছে...</li>
  </ol>
  <a href="all-songs.html" class="all-songs-link all-songs-link-bottom"><i class="fa fa-music"></i> সব গান দেখুন</a>
  <a href="privacy.html" class="privacy-link">গোপনীয়তা</a>
</div>'''

_INDEX_SCRIPT_BLOCK = r'''    <script>
const RANDOM_SONG_COUNT = 20;
const STOCK_IMAGES = [
  "images/mount.jpg", "images/nature.jpg", "images/trail.jpg", "images/karakoram.jpg", "images/hillroad.jpg",
  "images/mtroad.jpg", "images/tunnel.jpg", "images/train.jpg", "images/sajek.jpg", "images/mosque.jpg",
  "images/laptop.jpg",
];
let mainJsLoaded = false;
let currentList = [];

function parseCSV(text) {
    const lines = text.split('\n').filter(line => line.trim() !== '');
    const headers = lines[0].split(',').map(h => h.trim());
    return lines.slice(1).map(line => {
        const values = line.split(',');
        return headers.reduce((obj, h, i) => {
            obj[h] = values[i] ? values[i].trim() : '';
            return obj;
        }, {});
    });
}

function convertToBanglaNumber(number) {
    const banglaDigits = ['০', '১', '২', '৩', '৪', '৫', '৬', '৭', '৮', '৯'];
    return String(number).split('').map(d => banglaDigits[d] ?? d).join('');
}

// Mirrors the currently-active row's .song-play icon to the shared
// <audio> element's real play/paused state, whatever caused it to change
// (this row, the main player controls, a track ending, media keys, ...).
function syncPlayIcon() {
    document.querySelectorAll('#song-list li .song-play i').forEach(i => { i.className = 'fa fa-play'; });
    const activeLi = document.querySelector('#song-list li.active');
    if (activeLi && typeof curr_track !== 'undefined' && curr_track && !curr_track.paused) {
        const icon = activeLi.querySelector('.song-play i');
        if (icon) icon.className = 'fa fa-pause';
    }
}

// Flags each row's .song-info with .wrapped when its pills actually span
// two lines, so the CSS arc connecting the first pill of each line only
// shows up where there's a second line to connect to.
function markWrappedRows() {
    // Measure every row before changing any: alternating the two makes the
    // browser lay the whole list out again for each row.
    const infos = Array.from(document.querySelectorAll('#song-list .song-info'));
    const wrapped = infos.map(info => {
        const children = Array.from(info.children);
        return children.some(el => el.offsetHeight &&
            el.offsetTop >= children[0].offsetTop + children[0].offsetHeight);
    });
    infos.forEach((info, i) => info.classList.toggle('wrapped', wrapped[i]));
}

let markWrappedResizeTimer = null;
window.addEventListener('resize', () => {
    clearTimeout(markWrappedResizeTimer);
    markWrappedResizeTimer = setTimeout(markWrappedRows, 150);
});

function loadPlayer(list, index, autoplay) {
    if (list.length === 0) return;

    const newTrackList = list.map(li => ({
        id: li.dataset.id,
        name: li.dataset.name,
        artist: li.dataset.artist,
        album: li.dataset.album,
        image: li.dataset.image,
        path: li.dataset.path,
    }));

    currentList.forEach(li => li.classList.remove('active'));
    list[index].classList.add('active');

    if (!mainJsLoaded) {
        mainJsLoaded = true;
        window.track_list = newTrackList;
        const script = document.createElement('script');
        script.src = 'players/main.js';
        script.onload = () => {
            curr_track.addEventListener('play', syncPlayIcon);
            curr_track.addEventListener('pause', syncPlayIcon);
            curr_track.addEventListener('ended', syncPlayIcon);
            syncPlayIcon();
        };
        document.body.appendChild(script);
    } else {
        track_list = newTrackList;
        track_index = index;
        loadTrack(index);
        if (autoplay) playTrack();
    }
}

function playFromList(li) {
    const index = currentList.indexOf(li);
    if (index === -1) return;
    loadPlayer(currentList, index, true);
}

function makeTagLink(text, href) {
    const a = document.createElement('a');
    a.className = 'song-tag';
    a.href = href;
    a.target = '_blank';
    a.rel = 'noopener';
    a.textContent = text;
    a.addEventListener('click', e => e.stopPropagation());
    return a;
}

function makeSongLink() {
    const s = document.createElement('span');
    s.className = 'song-link';
    s.setAttribute('aria-hidden', 'true');
    return s;
}

function makeSongPlay() {
    const s = document.createElement('span');
    s.className = 'song-play';
    s.setAttribute('aria-hidden', 'true');
    s.innerHTML = '<i class="fa fa-play"></i>';
    return s;
}

function makeSongDownload(path) {
    const a = document.createElement('a');
    a.className = 'song-download';
    a.href = path.replace('dl=0', 'dl=1');
    a.download = true;
    a.target = '_blank';
    a.rel = 'noopener';
    a.setAttribute('aria-label', 'ডাউনলোড');
    a.innerHTML = '<i class="fa fa-solid fa-download"></i>';
    a.addEventListener('click', e => e.stopPropagation());
    return a;
}

fetch('radio/songs.csv')
    .then(r => r.text())
    .then(csvText => {
        const allRows = parseCSV(csvText);
        const uniq = key => new Set(allRows.map(r => r[key]).filter(v => v && v !== 'Uncat')).size;
        document.getElementById('mini-stat-albums').textContent = convertToBanglaNumber(uniq('album_en'));
        document.getElementById('mini-stat-singers').textContent = convertToBanglaNumber(uniq('singer'));
        document.getElementById('mini-stat-groups').textContent = convertToBanglaNumber(uniq('group'));
        document.getElementById('mini-stat-songs').textContent = convertToBanglaNumber(allRows.length);

        const rows = allRows.filter(r => (r.Song || '').trim() && (r.src || '').trim());
        const picked = [...rows].sort(() => Math.random() - 0.5).slice(0, RANDOM_SONG_COUNT);

        const listEl = document.getElementById('song-list');
        const loadingRow = document.getElementById('loading-row');

        picked.forEach((song, i) => {
            const name = song.Song.trim();
            const album = (song.album || '').trim();
            const singer = (song.singer || '').trim();
            const group = (song.group || '').trim();
            const albumEn = (song.album_en || '').trim().toLowerCase();
            const artist = group || singer;
            const image = (song.album_art || '').trim() || STOCK_IMAGES[i % STOCK_IMAGES.length];

            const li = document.createElement('li');
            li.dataset.id = song.id;
            li.dataset.name = name;
            li.dataset.artist = artist;
            li.dataset.album = album;
            li.dataset.image = image;
            li.dataset.path = song.src.trim();

            const nameLink = document.createElement('a');
            nameLink.className = 'song-name';
            nameLink.href = 'all-songs.html?query=' + encodeURIComponent(name);
            nameLink.target = '_blank';
            nameLink.rel = 'noopener';
            nameLink.textContent = name;
            nameLink.addEventListener('click', e => e.stopPropagation());

            const tagLinks = [];
            if (group) tagLinks.push(makeTagLink(group, 'all-songs.html?query=' + encodeURIComponent(group)));
            if (singer) tagLinks.push(makeTagLink(singer, 'all-songs.html?query=' + encodeURIComponent(singer)));
            if (album) {
                const albumHref = (albumEn && albumEn !== 'uncat')
                    ? `players/${albumEn}.html`
                    : 'all-songs.html?query=' + encodeURIComponent(album);
                tagLinks.push(makeTagLink(album, albumHref));
            }

            const infoDiv = document.createElement('div');
            infoDiv.className = 'song-info';
            infoDiv.appendChild(nameLink);
            tagLinks.forEach(a => {
                infoDiv.appendChild(makeSongLink());
                infoDiv.appendChild(a);
            });

            const actionsDiv = document.createElement('div');
            actionsDiv.className = 'song-actions';
            actionsDiv.appendChild(makeSongPlay());
            actionsDiv.appendChild(makeSongDownload(song.src.trim()));

            li.appendChild(infoDiv);
            li.appendChild(actionsDiv);
            li.addEventListener('click', () => playFromList(li));
            listEl.insertBefore(li, loadingRow);
        });

        loadingRow.style.display = picked.length ? 'none' : '';
        currentList = Array.from(listEl.querySelectorAll('li[data-name]'));
        markWrappedRows();
        if (currentList.length) loadPlayer(currentList, 0, false);
    })
    .catch(error => console.error('গান লোডে সমস্যা:', error));

// Nav
function toggleMenu() {
  var menu = document.querySelector(".topnav .menu");
  menu.classList.toggle("show");
}
    </script>'''


def build_index_html(rows):
    total = len(load_all_songs(rows))
    html = (
        ALL_SONGS_TEMPLATE
        .replace(_ALL_SONGS_HERO_BLOCK, _index_hero_html(bengali_numeral(total)))
        .replace(_ALL_SONGS_LIST_WRAP_BLOCK, _INDEX_LIST_WRAP_BLOCK)
        .replace(_ALL_SONGS_SCRIPT_BLOCK, _INDEX_SCRIPT_BLOCK)
        .replace("{{NAV}}", render_nav("index.html"))
        .replace("{{PAGE_TITLE}}", "আলোময় সঙ্গীত — সকল গান শুনুন")
        .replace("{{PAGE_DESCRIPTION}}", esc(GENERIC_PAGE_DESCRIPTION))
        .replace("{{CANONICAL_URL}}", f"{SITE_BASE_URL}/")
        .replace("{{BREADCRUMB_NAME}}", "হোম")
    )
    return html, total


# ---------------------------------------------------------------------------
# players/<album_en>.html
# ---------------------------------------------------------------------------
# Player pages share all-songs.html's whole design/list/search/player
# machinery (see how-txt item 15) rather than a bespoke template with a
# hand-maintained per-track JS array -- every track's data is baked
# straight into its <li data-*> from the CSV, same as all-songs.html, so
# there's no more per-track art matched-and-preserved across builds; art
# just rotates through the same stock set every song list uses.

def _album_nav_link_html(cls, icon_html, label, album):
    name_html = f'<span class="album-nav-name">{esc(album["name"])}</span>' if album else ""
    label_html = (
        '<span class="album-nav-label">'
        f'<span class="album-nav-caption">{label}</span>{name_html}'
        '</span>'
    )
    if not album:
        return f'<span class="album-nav-link {cls} disabled">{icon_html}{label_html}</span>'
    href = f'{esc(album["slug"])}.html'
    return f'<a href="{href}" class="album-nav-link {cls}">{icon_html}{label_html}</a>'


def _player_hero_html(album, singer, total_bn, prev_album, next_album):
    singer_html = f'\n  <p class="sub">{esc(singer)}</p>' if singer else ""
    prev_html = _album_nav_link_html(
        "prev", '<i class="fa fa-chevron-left"></i>', "আগের অ্যালবাম", prev_album
    )
    next_html = _album_nav_link_html(
        "next", '<i class="fa fa-chevron-right"></i>', "পরের অ্যালবাম", next_album
    )
    return f'''<div class="search-hero">
  <h1 class="tagline"><i class="fa fa-compact-disc tagline-icon" aria-hidden="true"></i>{esc(album)}</h1>{singer_html}
  <div class="search-row">
    <i class="fa fa-search"></i>
    <input type="text" id="search-input" placeholder="গান খুঁজুন..." autocomplete="off">
  </div>
  <div class="count-line" id="count-line">{total_bn} / {total_bn}টি গান</div>
  <a href="../albums.html" class="all-songs-link"><i class="fa fa-list"></i> সব অ্যালবাম দেখুন</a>
</div>
<div class="album-nav">
  {prev_html}
  {next_html}
</div>'''


def build_player_html(slug, rows, prev_album=None, next_album=None):
    songs = sorted(rows, key=lambda r: r["Song"].strip())
    album = rows[0]["album"].strip()
    singer_counts = Counter(
        (r["group"].strip() or r["singer"].strip())
        for r in rows if r["group"].strip() or r["singer"].strip()
    )
    singer = singer_counts.most_common(1)[0][0] if singer_counts else ""
    total = len(songs)
    total_bn = bengali_numeral(total)
    items_html = "\n".join(
        song_li_html(s, i, href_prefix="../", show_album=False) for i, s in enumerate(songs)
    )

    description = f"{singer} পরিবেশিত অ্যালবাম {album}। এই অ্যালবামে রয়েছে {total_bn}টি গান।" if singer \
        else f"অ্যালবাম {album}। এই অ্যালবামে রয়েছে {total_bn}টি গান।"

    html = (
        ALL_SONGS_TEMPLATE
        .replace(_ALL_SONGS_HERO_BLOCK, _player_hero_html(album, singer, total_bn, prev_album, next_album))
        .replace(_ALL_SONGS_SCRIPT_BLOCK, _PLAYER_SCRIPT_BLOCK)
        .replace("{{NAV}}", render_nav("", prefix="../"))
        .replace("{{PAGE_TITLE}}", f"অ্যালবাম: {esc(album)} ~ {esc(singer)} | আলোময় সঙ্গীত")
        .replace("{{PAGE_DESCRIPTION}}", esc(description))
        .replace("{{CANONICAL_URL}}", f"{SITE_BASE_URL}/players/{slug}.html")
        .replace("{{BREADCRUMB_NAME}}", album)
        .replace("{{SONG_ITEMS}}", items_html)
    )
    # ALL_SONGS_TEMPLATE assumes it's served from the site root; this page
    # lives one directory down in players/, so fix up every root-relative
    # asset/page reference it carries.
    html = (
        html
        .replace('href="css/header.css"', 'href="../css/header.css"')
        .replace('href="players/style.css"', 'href="style.css"')
        .replace('href="manifest.json"', 'href="../manifest.json"')
        .replace('href="images/alomoy-clean.png"', 'href="../images/alomoy-clean.png"')
        .replace('register("sw.js")', 'register("../sw.js")')
        .replace('href="all-songs.html', 'href="../all-songs.html')
    )
    return html, total


def write_player_page(slug, rows, prev_album=None, next_album=None):
    html_text, count = build_player_html(slug, rows, prev_album, next_album)
    path = os.path.join(PLAYERS, slug + ".html")
    existing = open(path, encoding="utf-8").read() if os.path.exists(path) else None
    if existing == html_text:
        return "unchanged"
    is_new = existing is None
    with open(path, "w", encoding="utf-8") as f:
        f.write(html_text)
    return "created" if is_new else "updated"


STAT_TEMPLATE = r'''<!DOCTYPE html>
<html lang="bn">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>আলোময় সঙ্গীত — পরিসংখ্যান</title>
<meta name="description" content="আলোময় সঙ্গীতের অ্যালবাম, শিল্পী ও গানের সার্বিক পরিসংখ্যান।">
<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/5.13.0/css/all.min.css">
<link rel="stylesheet" href="css/header.css">
<link rel="icon" href="favicon.ico">

<!-- PWA -->
<link rel="manifest" href="manifest.json">
<meta name="theme-color" content="#060a16">
<link rel="apple-touch-icon" href="{{LOGO}}">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<meta name="apple-mobile-web-app-title" content="আলোময় সঙ্গীত">
<script>
  if ("serviceWorker" in navigator) {
    window.addEventListener("load", function () {
      navigator.serviceWorker.register("sw.js").catch(function () {});
    });
  }
</script>

<!-- Google tag (gtag.js) -->
<script async src="https://www.googletagmanager.com/gtag/js?id=G-RN5RYTV144"></script>
<script>
  window.dataLayer = window.dataLayer || [];
  function gtag(){dataLayer.push(arguments);}
  gtag('js', new Date());
  gtag('config', 'G-RN5RYTV144');
</script>

<style>
  :root {
    --bg: #060a16;
    --bg-2: #0b1224;
    --panel: rgba(255, 255, 255, 0.05);
    --panel-border: rgba(255, 255, 255, 0.09);
    --text: #eaf0ff;
    --text-dim: #9aa7c7;
    --accent-a: #35e6ff;
    --accent-b: #b06bff;
    --accent-c: #ff4fd8;
  }

  * { box-sizing: border-box; }

  body {
    margin: 0;
    min-height: 100vh;
    background: var(--bg);
    color: var(--text);
    font-family: 'Noto Sans Bengali', 'Noto Sans', 'Helvetica Neue', Arial, sans-serif;
    overflow-x: hidden;
  }

  /* Ambient futuristic backdrop: soft glow blobs + a faint moving grid */
  .backdrop {
    position: fixed;
    inset: 0;
    z-index: 0;
    overflow: hidden;
    pointer-events: none;
  }

  .backdrop::before {
    content: "";
    position: absolute;
    inset: 0;
    background-image:
      linear-gradient(rgba(255, 255, 255, 0.035) 1px, transparent 1px),
      linear-gradient(90deg, rgba(255, 255, 255, 0.035) 1px, transparent 1px);
    background-size: 42px 42px;
    mask-image: radial-gradient(ellipse 80% 60% at 50% 0%, black 40%, transparent 100%);
  }

  .glow {
    position: absolute;
    border-radius: 50%;
    filter: blur(90px);
    opacity: 0.35;
  }

  .glow-1 { top: -10%; left: -8%; width: 46vw; height: 46vw; background: var(--accent-a); }
  .glow-2 { bottom: -14%; right: -10%; width: 52vw; height: 52vw; background: var(--accent-b); }
  .glow-3 { top: 35%; right: 20%; width: 30vw; height: 30vw; background: var(--accent-c); opacity: 0.22; }

  /* .topnav itself is now styled directly in css/header.css (shared by
     every page that uses it), so no page-specific override is needed here. */

  .wrap {
    position: relative;
    z-index: 1;
    width: 100%;
    max-width: 1200px;
    margin: 0 auto;
    padding: 100px 20px 80px;
  }

  @media screen and (max-width: 600px) {
    .wrap { padding-top: 70px; }
  }

  header.hero {
    text-align: center;
    padding: 30px 0 44px;
  }

  h1.tagline {
    font-size: clamp(1.6rem, 4vw, 2.6rem);
    line-height: 1.35;
    margin: 0 0 14px;
    font-weight: 700;
  }

  h1.tagline .accent {
    background: linear-gradient(90deg, var(--accent-a), var(--accent-c));
    -webkit-background-clip: text;
    background-clip: text;
    color: transparent;
  }

  p.sub {
    color: var(--text-dim);
    max-width: 560px;
    margin: 0 auto;
    font-size: 1rem;
  }

  .stats-strip {
    display: flex;
    flex-wrap: wrap;
    justify-content: center;
    gap: 28px;
    max-width: 1000px;
    margin: 50px auto 0;
  }

  .stat-box {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 10px;
    background: var(--panel);
    border: 1px solid var(--panel-border);
    border-radius: 22px;
    padding: 34px 40px;
    backdrop-filter: blur(10px);
    flex: 1 1 200px;
    text-decoration: none;
    transition: transform .22s ease, border-color .22s ease, box-shadow .22s ease;
  }

  a.stat-box {
    cursor: pointer;
  }

  a.stat-box:hover {
    transform: translateY(-6px);
    border-color: var(--accent-a);
    box-shadow: 0 14px 34px rgba(0, 0, 0, 0.45), 0 0 0 1px rgba(53, 230, 255, 0.25), 0 0 26px rgba(176, 107, 255, 0.25);
  }

  .stat-box i {
    font-size: clamp(4.5rem, 9vw, 7.7rem);
    background: linear-gradient(135deg, var(--accent-a), var(--accent-b));
    -webkit-background-clip: text;
    background-clip: text;
    color: transparent;
  }

  .stat-box .stat-number {
    font-size: clamp(2.4rem, 5vw, 4.4rem);
    font-weight: 700;
    color: var(--text);
  }

  .stat-box .stat-label {
    font-size: 1.05rem;
    color: var(--text-dim);
  }

  footer {
    position: relative;
    z-index: 1;
    text-align: center;
    color: var(--text-dim);
    font-size: 0.78rem;
    padding: 30px 20px 50px;
  }

  footer a { color: var(--accent-a); text-decoration: none; }
</style>
</head>
<body>

{{NAV}}

<div class="backdrop">
  <div class="glow glow-1"></div>
  <div class="glow glow-2"></div>
  <div class="glow glow-3"></div>
</div>

<div class="wrap">
  <header class="hero">
    <h1 class="tagline"><i class="fa fa-chart-pie tagline-icon" aria-hidden="true"></i>আলোময় সঙ্গীতের <span class="accent">পরিসংখ্যান</span></h1>
    <div class="stats-strip" id="stats-strip">
      <a class="stat-box" href="albums.html"><i class="fas fa-record-vinyl"></i><span class="stat-number" id="stat-albums">-</span><span class="stat-label">অ্যালবাম</span></a>
      <a class="stat-box" href="singers.html"><i class="fas fa-user"></i><span class="stat-number" id="stat-singers">-</span><span class="stat-label">শিল্পী</span></a>
      <div class="stat-box"><i class="fas fa-users"></i><span class="stat-number" id="stat-groups">-</span><span class="stat-label">শিল্পীগোষ্ঠী</span></div>
      <a class="stat-box" href="all-songs.html"><i class="fas fa-music"></i><span class="stat-number" id="stat-songs">-</span><span class="stat-label">গান</span></a>
    </div>
  </header>
</div>

<footer>
  &copy; আলোময় সঙ্গীত — <a href="albums.html">সকল অ্যালবাম দেখুন</a> · <a href="privacy.html">গোপনীয়তা</a>
</footer>

<script>
  function toggleMenu() {
    document.querySelector(".topnav .menu").classList.toggle("show");
  }

  // Stats are computed live from the CSV on each visit, so they never drift
  // out of sync the way a build-time snapshot would.
  function convertToBanglaNumber(number) {
    const banglaDigits = ['০', '১', '২', '৩', '৪', '৫', '৬', '৭', '৮', '৯'];
    return String(number).split('').map(d => banglaDigits[d] ?? d).join('');
  }

  function parseCSV(text) {
    const lines = text.split('\n').filter(line => line.trim() !== '');
    const headers = lines[0].split(',').map(h => h.trim());
    return lines.slice(1).map(line => {
      const values = line.split(',');
      return headers.reduce((obj, h, i) => {
        obj[h] = values[i] ? values[i].trim() : '';
        return obj;
      }, {});
    });
  }

  fetch('radio/songs.csv')
    .then(r => r.text())
    .then(csvText => {
      const rows = parseCSV(csvText);
      const uniq = key => new Set(rows.map(r => r[key]).filter(v => v && v !== 'Uncat')).size;
      document.getElementById('stat-albums').textContent = convertToBanglaNumber(uniq('album_en'));
      document.getElementById('stat-singers').textContent = convertToBanglaNumber(uniq('singer'));
      document.getElementById('stat-groups').textContent = convertToBanglaNumber(uniq('group'));
      document.getElementById('stat-songs').textContent = convertToBanglaNumber(rows.length);
    })
    .catch(error => console.error('পরিসংখ্যান লোডে সমস্যা:', error));
</script>

</body>
</html>
'''.replace("{{LOGO}}", LOGO_PATH)


ALBUMS_TEMPLATE = r'''<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>আলোময় সঙ্গীত: অ্যালবাম তালিকা</title>
    <link rel="stylesheet" href="css/header.css">
    <script src="js/header.js"></script>
        <!-- Google tag (gtag.js) -->
<script async src="https://www.googletagmanager.com/gtag/js?id=G-RN5RYTV144"></script>
<script>
  window.dataLayer = window.dataLayer || [];
  function gtag(){dataLayer.push(arguments);}
  gtag('js', new Date());

  gtag('config', 'G-RN5RYTV144');
</script>
    <!-- ShareThis removed for now (see how-txt item 51):
    <script type="text/javascript" src="https://platform-api.sharethis.com/js/sharethis.js#property=6760d0c4a0922d001f328006&product=sticky-share-buttons&source=platform" async="async"></script>
    -->
    <!-- Link to FontAwesome for icons -->
    <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/5.15.3/css/all.min.css">
    <link rel="icon" href="favicon.ico">
    <link rel="manifest" href="manifest.json">
    <meta name="theme-color" content="#060a16">
    <link rel="apple-touch-icon" href="{{LOGO}}">
    <meta name="apple-mobile-web-app-capable" content="yes">
    <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
    <meta name="apple-mobile-web-app-title" content="আলোময় সঙ্গীত">
    <script>
      if ("serviceWorker" in navigator) {
        window.addEventListener("load", function () {
          navigator.serviceWorker.register("sw.js").catch(function () {});
        });
      }
    </script>
    <style>
      :root {
        --bg: #060a16;
        --bg-2: #0b1224;
        --panel: rgba(255, 255, 255, 0.05);
        --panel-border: rgba(255, 255, 255, 0.09);
        --text: #eaf0ff;
        --text-dim: #9aa7c7;
        --accent-a: #35e6ff;
        --accent-b: #b06bff;
        --accent-c: #ff4fd8;
      }

      * { box-sizing: border-box; }

      body {
        margin: 0;
        min-height: 100vh;
        background: var(--bg);
        color: var(--text);
        font-family: 'Noto Sans Bengali', 'Noto Sans', 'Helvetica Neue', Arial, sans-serif;
        overflow-x: hidden;
      }

      .backdrop {
        position: fixed;
        inset: 0;
        z-index: 0;
        overflow: hidden;
        pointer-events: none;
      }

      .backdrop::before {
        content: "";
        position: absolute;
        inset: 0;
        background-image:
          linear-gradient(rgba(255, 255, 255, 0.035) 1px, transparent 1px),
          linear-gradient(90deg, rgba(255, 255, 255, 0.035) 1px, transparent 1px);
        background-size: 42px 42px;
        mask-image: radial-gradient(ellipse 80% 60% at 50% 0%, black 40%, transparent 100%);
      }

      .glow {
        position: absolute;
        border-radius: 50%;
        filter: blur(90px);
        opacity: 0.35;
      }

      .glow-1 { top: -10%; left: -8%; width: 46vw; height: 46vw; background: var(--accent-a); }
      .glow-2 { bottom: -14%; right: -10%; width: 52vw; height: 52vw; background: var(--accent-b); }
      .glow-3 { top: 35%; right: 20%; width: 30vw; height: 30vw; background: var(--accent-c); opacity: 0.22; }

      .wrap {
        position: relative;
        z-index: 1;
        width: 100%;
        max-width: 1200px;
        margin: 0 auto;
        padding: 100px 20px 80px;
      }

      @media screen and (max-width: 600px) {
        .wrap { padding-top: 70px; }
      }

      header.hero {
        text-align: center;
        padding: 20px 0 40px;
      }

      h1.tagline {
        font-size: clamp(1.6rem, 4vw, 2.6rem);
        line-height: 1.35;
        margin: 0 0 10px;
        font-weight: 700;
      }

      h1.tagline .accent {
        background: linear-gradient(90deg, var(--accent-a), var(--accent-c));
        -webkit-background-clip: text;
        background-clip: text;
        color: transparent;
      }

      p.sub {
        color: var(--text-dim);
        max-width: 560px;
        margin: 0 auto;
        font-size: 1rem;
      }

      .search-row {
        max-width: 480px;
        margin: 26px auto 0;
        position: relative;
      }

      .search-row input {
        width: 100%;
        padding: 14px 18px 14px 46px;
        border-radius: 14px;
        border: 1px solid var(--panel-border);
        background: var(--panel);
        color: var(--text);
        font-size: 0.95rem;
        outline: none;
        transition: border-color .2s, box-shadow .2s;
      }

      .search-row input:focus {
        border-color: var(--accent-a);
        box-shadow: 0 0 0 3px rgba(53, 230, 255, 0.15);
      }

      .search-row i {
        position: absolute;
        left: 18px;
        top: 50%;
        transform: translateY(-50%);
        color: var(--text-dim);
      }

      .grid {
        display: grid;
        grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
        gap: 16px;
        margin-top: 30px;
      }

      .card {
        display: flex;
        flex-direction: column;
        text-decoration: none;
        color: var(--text);
        background: var(--panel);
        border: 1px solid var(--panel-border);
        border-radius: 16px;
        padding: 16px 18px;
        backdrop-filter: blur(10px);
        transition: transform .22s ease, border-color .22s ease, box-shadow .22s ease;
      }

      .card:hover {
        transform: translateY(-4px);
        border-color: var(--accent-a);
        box-shadow: 0 14px 34px rgba(0, 0, 0, 0.45), 0 0 0 1px rgba(53, 230, 255, 0.25), 0 0 26px rgba(176, 107, 255, 0.25);
      }

      .card-index {
        font-size: 0.72rem;
        color: var(--accent-a);
        margin-bottom: 6px;
      }

      .card-title {
        font-size: 1rem;
        font-weight: 700;
        line-height: 1.3;
      }

      .no-results {
        text-align: center;
        color: var(--text-dim);
        padding: 60px 0;
        display: none;
      }

      .featured-albums {
        margin-top: 50px;
      }

      .featured-title {
        font-size: 1.3rem;
        font-weight: 700;
        margin: 0 0 16px;
        text-align: center;
      }

      .featured-slider-wrap {
        position: relative;
      }

      .fgrid {
        display: flex;
        overflow-x: auto;
        gap: 18px;
        padding: 4px 4px 14px;
        -webkit-overflow-scrolling: touch;
        scrollbar-width: thin;
        scrollbar-color: var(--accent-a) transparent;
      }

      .fgrid::-webkit-scrollbar {
        height: 6px;
      }

      .fgrid::-webkit-scrollbar-thumb {
        background: var(--panel-border);
        border-radius: 999px;
      }

      .fslider-arrow {
        display: flex;
        align-items: center;
        justify-content: center;
        position: absolute;
        top: 50%;
        transform: translateY(-50%);
        width: 40px;
        height: 40px;
        border-radius: 50%;
        border: 1px solid var(--panel-border);
        background: rgba(6, 10, 22, 0.75);
        backdrop-filter: blur(10px);
        color: var(--text);
        cursor: pointer;
        z-index: 2;
        transition: border-color .2s, background .2s;
      }

      .fslider-arrow:hover {
        border-color: var(--accent-a);
        background: rgba(53, 230, 255, 0.12);
      }

      .fslider-arrow.prev { left: -6px; }
      .fslider-arrow.next { right: -6px; }

      @media (max-width: 700px) {
        .fslider-arrow {
          width: 34px;
          height: 34px;
          font-size: 0.85rem;
        }
        .fslider-arrow.prev { left: 2px; }
        .fslider-arrow.next { right: 2px; }
      }

      .fcard {
        display: flex;
        flex: 0 0 190px;
        flex-direction: column;
        text-decoration: none;
        color: var(--text);
        background: var(--panel);
        border: 1px solid var(--panel-border);
        border-radius: 18px;
        padding: 14px;
        backdrop-filter: blur(10px);
        transition: transform .22s ease, border-color .22s ease, box-shadow .22s ease;
      }

      .fcard:hover {
        transform: translateY(-6px);
        border-color: var(--accent-a);
        box-shadow: 0 14px 34px rgba(0, 0, 0, 0.45), 0 0 0 1px rgba(53, 230, 255, 0.25), 0 0 26px rgba(176, 107, 255, 0.25);
      }

      .fcard-art {
        width: 100%;
        aspect-ratio: 1 / 1;
        border-radius: 12px;
        overflow: hidden;
        background: linear-gradient(135deg, rgba(53, 230, 255, 0.15), rgba(176, 107, 255, 0.15));
        margin-bottom: 12px;
      }

      .fcard-art img {
        width: 100%;
        height: 100%;
        object-fit: cover;
        display: block;
      }

      .fcard-art img.fallback {
        object-fit: contain;
        padding: 22%;
        opacity: 0.8;
      }

      .fcard-title {
        font-size: 0.92rem;
        font-weight: 700;
        line-height: 1.3;
        margin-bottom: 4px;
        display: -webkit-box;
        -webkit-line-clamp: 2;
        -webkit-box-orient: vertical;
        overflow: hidden;
      }

      .fcard-singer {
        font-size: 0.78rem;
        color: var(--text-dim);
        margin-bottom: 6px;
        display: -webkit-box;
        -webkit-line-clamp: 1;
        -webkit-box-orient: vertical;
        overflow: hidden;
      }

      .fcard-count {
        font-size: 0.72rem;
        color: var(--accent-a);
        margin-top: auto;
      }
    </style>
</head>

<body>
       <!-- ShareThis removed for now (see how-txt item 51): <div class="sharethis-sticky-share-buttons"></div> -->

{{NAV}}

<div class="backdrop">
  <div class="glow glow-1"></div>
  <div class="glow glow-2"></div>
  <div class="glow glow-3"></div>
</div>

<div class="wrap">
  <header class="hero">
    <h1 class="tagline"><i class="fa fa-compact-disc tagline-icon" aria-hidden="true"></i>সকল <span class="accent">অ্যালবাম</span></h1>
    <p class="sub" id="count-line">{{COUNT}}টি অ্যালবাম থেকে বেছে নিন</p>
    <div class="search-row">
      <i class="fa fa-search"></i>
      <input type="text" id="search-input" placeholder="অ্যালবাম বা শিল্পীর নাম লিখুন..." autocomplete="off">
    </div>
  </header>

  <section class="featured-albums">
    <h2 class="featured-title">অ্যালবাম ব্রাউজ করুন</h2>
    <div class="featured-slider-wrap" id="featured-slider-wrap">
      <button type="button" class="fslider-arrow prev" id="featured-slider-prev" aria-label="আগের অ্যালবাম"><i class="fa fa-chevron-left"></i></button>
      <div class="fgrid" id="featured-grid">
{{SLIDER_CARDS}}
      </div>
      <button type="button" class="fslider-arrow next" id="featured-slider-next" aria-label="পরের অ্যালবাম"><i class="fa fa-chevron-right"></i></button>
    </div>
  </section>

  <main>
    <div class="grid" id="album-grid">
{{CARDS}}
    </div>
    <div class="no-results" id="no-results">কোনো অ্যালবাম পাওয়া যায়নি।</div>
  </main>
</div>

    <script>
{{FILTER_SCRIPT}}
    </script>

    <script>
      const featuredGrid = document.getElementById('featured-grid');
      const featuredSliderWrap = document.getElementById('featured-slider-wrap');
      const featuredPrev = document.getElementById('featured-slider-prev');
      const featuredNext = document.getElementById('featured-slider-next');
      const featuredCards = Array.from(featuredGrid.children);

      // Show a different, randomly-ordered set of albums first on each
      // visit instead of always the same alphabetical run.
      for (const card of [...featuredCards].sort(() => Math.random() - 0.5)) {
        featuredGrid.appendChild(card);
      }

      const featuredScrollByCard = () => (featuredCards[0] ? featuredCards[0].getBoundingClientRect().width + 18 : 200) * 2;

      function animateFeaturedScrollBy(delta, duration) {
        const start = featuredGrid.scrollLeft;
        const startTime = performance.now();
        function step(now) {
          const t = Math.min(1, (now - startTime) / duration);
          const eased = t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;
          featuredGrid.scrollLeft = start + delta * eased;
          if (t < 1) requestAnimationFrame(step);
        }
        requestAnimationFrame(step);
      }

      featuredPrev.addEventListener('click', () => animateFeaturedScrollBy(-featuredScrollByCard(), 320));
      featuredNext.addEventListener('click', () => animateFeaturedScrollBy(featuredScrollByCard(), 320));

      let featuredAutoScrollPaused = false;
      featuredSliderWrap.addEventListener('mouseenter', () => { featuredAutoScrollPaused = true; });
      featuredSliderWrap.addEventListener('mouseleave', () => { featuredAutoScrollPaused = false; });
      featuredSliderWrap.addEventListener('touchstart', () => { featuredAutoScrollPaused = true; }, { passive: true });
      featuredSliderWrap.addEventListener('touchend', () => { featuredAutoScrollPaused = false; });

      setInterval(function () {
        if (!featuredAutoScrollPaused && featuredGrid.scrollWidth > featuredGrid.clientWidth) {
          if (featuredGrid.scrollLeft + featuredGrid.clientWidth >= featuredGrid.scrollWidth - 1) {
            featuredGrid.scrollLeft = 0;
          } else {
            featuredGrid.scrollLeft += 1;
          }
        }
      }, 16);
    </script>
</body>
</html>
'''.replace("{{LOGO}}", LOGO_PATH)


SINGERS_TEMPLATE = r'''<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>আলোময় সঙ্গীত: শিল্পী তালিকা</title>
    <link rel="stylesheet" href="css/header.css">
    <script src="js/header.js"></script>
        <!-- Google tag (gtag.js) -->
<script async src="https://www.googletagmanager.com/gtag/js?id=G-RN5RYTV144"></script>
<script>
  window.dataLayer = window.dataLayer || [];
  function gtag(){dataLayer.push(arguments);}
  gtag('js', new Date());

  gtag('config', 'G-RN5RYTV144');
</script>
    <!-- ShareThis removed for now (see how-txt item 51):
    <script type="text/javascript" src="https://platform-api.sharethis.com/js/sharethis.js#property=6760d0c4a0922d001f328006&product=sticky-share-buttons&source=platform" async="async"></script>
    -->
    <!-- Link to FontAwesome for icons -->
    <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/5.15.3/css/all.min.css">
    <link rel="icon" href="favicon.ico">
    <link rel="manifest" href="manifest.json">
    <meta name="theme-color" content="#060a16">
    <link rel="apple-touch-icon" href="{{LOGO}}">
    <meta name="apple-mobile-web-app-capable" content="yes">
    <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
    <meta name="apple-mobile-web-app-title" content="আলোময় সঙ্গীত">
    <script>
      if ("serviceWorker" in navigator) {
        window.addEventListener("load", function () {
          navigator.serviceWorker.register("sw.js").catch(function () {});
        });
      }
    </script>
    <style>
      :root {
        --bg: #060a16;
        --bg-2: #0b1224;
        --panel: rgba(255, 255, 255, 0.05);
        --panel-border: rgba(255, 255, 255, 0.09);
        --text: #eaf0ff;
        --text-dim: #9aa7c7;
        --accent-a: #35e6ff;
        --accent-b: #b06bff;
        --accent-c: #ff4fd8;
      }

      * { box-sizing: border-box; }

      body {
        margin: 0;
        min-height: 100vh;
        background: var(--bg);
        color: var(--text);
        font-family: 'Noto Sans Bengali', 'Noto Sans', 'Helvetica Neue', Arial, sans-serif;
        overflow-x: hidden;
      }

      .backdrop {
        position: fixed;
        inset: 0;
        z-index: 0;
        overflow: hidden;
        pointer-events: none;
      }

      .backdrop::before {
        content: "";
        position: absolute;
        inset: 0;
        background-image:
          linear-gradient(rgba(255, 255, 255, 0.035) 1px, transparent 1px),
          linear-gradient(90deg, rgba(255, 255, 255, 0.035) 1px, transparent 1px);
        background-size: 42px 42px;
        mask-image: radial-gradient(ellipse 80% 60% at 50% 0%, black 40%, transparent 100%);
      }

      .glow {
        position: absolute;
        border-radius: 50%;
        filter: blur(90px);
        opacity: 0.35;
      }

      .glow-1 { top: -10%; left: -8%; width: 46vw; height: 46vw; background: var(--accent-a); }
      .glow-2 { bottom: -14%; right: -10%; width: 52vw; height: 52vw; background: var(--accent-b); }
      .glow-3 { top: 35%; right: 20%; width: 30vw; height: 30vw; background: var(--accent-c); opacity: 0.22; }

      .wrap {
        position: relative;
        z-index: 1;
        width: 100%;
        max-width: 1000px;
        margin: 0 auto;
        padding: 100px 20px 80px;
      }

      @media screen and (max-width: 600px) {
        .wrap { padding-top: 70px; }
      }

      header.hero {
        text-align: center;
        padding: 20px 0 40px;
      }

      h1.tagline {
        font-size: clamp(1.6rem, 4vw, 2.6rem);
        line-height: 1.35;
        margin: 0 0 10px;
        font-weight: 700;
      }

      h1.tagline .accent {
        background: linear-gradient(90deg, var(--accent-a), var(--accent-c));
        -webkit-background-clip: text;
        background-clip: text;
        color: transparent;
      }

      p.sub {
        color: var(--text-dim);
        max-width: 560px;
        margin: 0 auto;
        font-size: 1rem;
      }

      .search-row {
        max-width: 480px;
        margin: 26px auto 0;
        position: relative;
      }

      .search-row input {
        width: 100%;
        padding: 14px 18px 14px 46px;
        border-radius: 14px;
        border: 1px solid var(--panel-border);
        background: var(--panel);
        color: var(--text);
        font-size: 0.95rem;
        outline: none;
        transition: border-color .2s, box-shadow .2s;
      }

      .search-row input:focus {
        border-color: var(--accent-a);
        box-shadow: 0 0 0 3px rgba(53, 230, 255, 0.15);
      }

      .search-row i {
        position: absolute;
        left: 18px;
        top: 50%;
        transform: translateY(-50%);
        color: var(--text-dim);
      }

      .sort-row {
        display: flex;
        align-items: center;
        justify-content: center;
        gap: 8px;
        margin-top: 14px;
        font-size: 0.85rem;
        color: var(--text-dim);
      }

      .sort-row select {
        padding: 6px 10px;
        border-radius: 10px;
        border: 1px solid var(--panel-border);
        background: var(--bg-2, #0b1224);
        color: var(--text);
        font-size: 0.85rem;
        font-family: inherit;
        cursor: pointer;
      }

      .sort-direction {
        display: flex;
        gap: 4px;
      }

      .sort-dir-btn {
        display: flex;
        align-items: center;
        justify-content: center;
        width: 30px;
        height: 30px;
        padding: 0;
        border-radius: 8px;
        border: 1px solid var(--panel-border);
        background: var(--bg-2, #0b1224);
        color: var(--text-dim);
        cursor: pointer;
        transition: border-color .2s, color .2s, background .2s;
      }

      .sort-dir-btn:hover {
        border-color: var(--accent-a);
        color: var(--text);
      }

      .sort-dir-btn.active {
        border-color: var(--accent-a);
        color: var(--accent-a);
        background: rgba(53, 230, 255, 0.12);
      }

      .singer-list {
        display: grid;
        grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
        gap: 16px;
        margin-top: 30px;
      }

      .singer-card {
        background: var(--panel);
        border: 1px solid var(--panel-border);
        border-radius: 16px;
        padding: 16px 20px;
        backdrop-filter: blur(10px);
        transition: border-color .22s ease, box-shadow .22s ease;
      }

      .singer-card:hover {
        border-color: var(--accent-a);
        box-shadow: 0 10px 26px rgba(0, 0, 0, 0.4), 0 0 0 1px rgba(53, 230, 255, 0.2);
      }

      .singer-name {
        font-size: 1.1rem;
        font-weight: 700;
        margin-bottom: 4px;
      }

      .singer-count {
        font-size: 0.78rem;
        color: var(--accent-a);
        margin-bottom: 12px;
      }

      .singer-albums {
        list-style: none;
        margin: 0;
        padding: 0;
        display: flex;
        flex-direction: column;
        gap: 6px;
      }

      .singer-albums li {
        font-size: 0.82rem;
        padding-left: 14px;
        position: relative;
      }

      .singer-albums li::before {
        content: "•";
        position: absolute;
        left: 0;
        color: var(--accent-a);
      }

      .singer-albums a {
        text-decoration: none;
        color: var(--text);
        transition: color .2s;
      }

      .singer-albums a:hover {
        color: var(--accent-a);
        text-decoration: underline;
      }

      .singer-albums li.singer-all {
        margin-top: 4px;
        font-weight: 700;
      }

      .singer-albums li.singer-all a {
        color: var(--accent-a);
      }

      .no-results {
        text-align: center;
        color: var(--text-dim);
        padding: 60px 0;
        display: none;
      }
    </style>
</head>

<body>
       <!-- ShareThis removed for now (see how-txt item 51): <div class="sharethis-sticky-share-buttons"></div> -->

{{NAV}}

<div class="backdrop">
  <div class="glow glow-1"></div>
  <div class="glow glow-2"></div>
  <div class="glow glow-3"></div>
</div>

<div class="wrap">
  <header class="hero">
    <h1 class="tagline"><i class="fa fa-microphone-alt tagline-icon" aria-hidden="true"></i><span class="accent">শিল্পী</span> তালিকা</h1>
    <p class="sub" id="count-line">মোট শিল্পী: {{COUNT}}</p>
    <div class="search-row">
      <i class="fa fa-search"></i>
      <input type="text" id="search-input" placeholder="শিল্পীর নাম লিখুন..." autocomplete="off">
    </div>
    <div class="sort-row">
      <label for="sort-select">সাজান:</label>
      <select id="sort-select">
        <option value="albums" selected>অ্যালবাম সংখ্যা</option>
        <option value="name">নাম</option>
        <option value="songs">গান সংখ্যা</option>
      </select>
      <div class="sort-direction">
        <button type="button" id="sort-asc" class="sort-dir-btn" title="ঊর্ধ্বক্রম" aria-label="Ascending">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="12" y1="19" x2="12" y2="5"></line><polyline points="5 12 12 5 19 12"></polyline></svg>
        </button>
        <button type="button" id="sort-desc" class="sort-dir-btn active" title="নিম্নক্রম" aria-label="Descending">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="12" y1="5" x2="12" y2="19"></line><polyline points="19 12 12 19 5 12"></polyline></svg>
        </button>
      </div>
    </div>
  </header>

  <main>
    <div class="singer-list" id="singer-list">
{{LIST}}
    </div>
    <div class="no-results" id="no-results">কোনো শিল্পী পাওয়া যায়নি।</div>
  </main>
</div>

    <script>
{{FILTER_SCRIPT}}
{{SORT_SCRIPT}}
    </script>
</body>
</html>
'''.replace("{{LOGO}}", LOGO_PATH)


ALL_SONGS_TEMPLATE = r'''<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <meta name="description" content="{{PAGE_DESCRIPTION}}">
    <meta name="robots" content="index, follow">
    <title>{{PAGE_TITLE}}</title>
    <!-- ShareThis removed for now (see how-txt item 51):
    <script type="text/javascript" src="https://platform-api.sharethis.com/js/sharethis.js#property=6760d0c4a0922d001f328006&product=sticky-share-buttons&source=platform" async="async"></script>
    -->
    <link rel="stylesheet" href="css/header.css">
    <link rel="stylesheet" href="players/style.css">
    <link rel="canonical" href="{{CANONICAL_URL}}">
    <!-- Open Graph Meta Tags -->
<meta property="og:title" content="{{PAGE_TITLE}}">
<meta property="og:description" content="{{PAGE_DESCRIPTION}}">
<meta property="og:type" content="website">
<meta property="og:url" content="{{CANONICAL_URL}}">
<meta property="og:image" content="https://alomoy.github.io/songit/images/bg/alomoy_banner.jpg">
<meta property="og:locale" content="bn_BD">
<meta property="og:site_name" content="আলোময় সঙ্গীত">

    <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.0.0-beta3/css/all.min.css">

<!-- PWA -->
<link rel="icon" href="favicon.ico">
<link rel="manifest" href="manifest.json">
<meta name="theme-color" content="#060a16">
<link rel="apple-touch-icon" href="{{LOGO}}">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<meta name="apple-mobile-web-app-title" content="আলোময় সঙ্গীত">
<script>
  if ("serviceWorker" in navigator) {
    window.addEventListener("load", function () {
      navigator.serviceWorker.register("sw.js").catch(function () {});
    });
  }
</script>

<!-- Google tag (gtag.js) -->
<script async src="https://www.googletagmanager.com/gtag/js?id=G-RN5RYTV144"></script>
<script>
  window.dataLayer = window.dataLayer || [];
  function gtag(){dataLayer.push(arguments);}
  gtag('js', new Date());

  gtag('config', 'G-RN5RYTV144');
</script>

<style>
    * { box-sizing: border-box; }

    /* header.css's body sets a fixed background image + flex centering meant
       for the old light pages; this page reuses the dark player theme
       instead, so override those specifically rather than editing the
       shared stylesheet. */
    body {
        background: var(--bg);
    }

    .search-hero {
        position: relative;
        z-index: 1;
        width: 100%;
        max-width: 700px;
        margin: 0 auto;
        padding: 90px 20px 10px;
        text-align: center;
    }

    .search-hero .tagline {
        font-size: clamp(1.4rem, 4vw, 2.2rem);
        margin: 0 0 18px;
        font-weight: 700;
    }

    .search-hero .tagline .accent {
        background: linear-gradient(90deg, var(--accent-a), var(--accent-c));
        -webkit-background-clip: text;
        background-clip: text;
        color: transparent;
    }

    .search-hero .search-row {
        position: relative;
        max-width: 480px;
        margin: 0 auto;
    }

    .search-hero .search-row input {
        width: 100%;
        padding: 14px 18px 14px 46px;
        border-radius: 14px;
        border: 1px solid var(--panel-border);
        background: var(--panel);
        color: var(--text);
        font-size: 0.95rem;
        outline: none;
        transition: border-color .2s, box-shadow .2s;
    }

    .search-hero .search-row input:focus {
        border-color: var(--accent-a);
        box-shadow: 0 0 0 3px rgba(53, 230, 255, 0.15);
    }

    .search-hero .search-row i {
        position: absolute;
        left: 18px;
        top: 50%;
        transform: translateY(-50%);
        color: var(--text-dim);
    }

    .filter-toggle {
        display: inline-flex;
        align-items: center;
        gap: 8px;
        margin-top: 14px;
        padding: 8px 16px;
        border-radius: 999px;
        border: 1px solid var(--panel-border);
        background: var(--panel);
        color: var(--text-dim);
        font-size: 0.85rem;
        cursor: pointer;
        transition: border-color .2s, color .2s;
    }

    .filter-toggle:hover,
    .filter-toggle.open {
        border-color: var(--accent-a);
        color: var(--text);
    }

    .filter-panel {
        max-width: 700px;
        margin: 14px auto 0;
        display: none;
        flex-wrap: wrap;
        justify-content: center;
        gap: 10px;
        background: var(--panel);
        border: 1px solid var(--panel-border);
        border-radius: 16px;
        padding: 16px;
        backdrop-filter: blur(10px);
    }

    .filter-panel.open {
        display: flex;
    }

    .filter-panel div {
        display: flex;
        flex-direction: column;
        gap: 4px;
        text-align: left;
        flex: 1 1 150px;
    }

    .filter-panel label {
        font-size: 0.72rem;
        color: var(--text-dim);
    }

    .filter-panel select {
        padding: 9px 10px;
        border-radius: 10px;
        border: 1px solid var(--panel-border);
        background: var(--bg-2, #0b1224);
        color: var(--text);
        font-size: 0.88rem;
        font-family: inherit;
        cursor: pointer;
    }

    .count-line {
        margin-top: 12px;
        color: var(--accent-a);
        font-size: 0.85rem;
        min-height: 1.2em;
    }

    .search-hero .sub {
        color: var(--text-dim);
        margin: 0 0 16px;
        font-size: 0.95rem;
    }

    .tagline-desc {
        display: flex;
        flex-direction: column;
        gap: 6px;
        margin: 4px 0 22px;
    }

    .tagline-desc-line {
        display: block;
        font-size: clamp(1.05rem, 2.6vw, 1.35rem);
        font-weight: 600;
        letter-spacing: 0.03em;
        line-height: 1.6;
        background: linear-gradient(90deg, var(--accent-a), var(--accent-b), var(--accent-c));
        -webkit-background-clip: text;
        background-clip: text;
        color: transparent;
        text-shadow: 0 0 22px rgba(53, 230, 255, 0.35);
    }

    .all-songs-link {
        display: inline-flex;
        align-items: center;
        gap: 8px;
        padding: 10px 22px;
        border-radius: 999px;
        border: 1px solid var(--panel-border);
        background: var(--panel);
        color: var(--accent-a);
        text-decoration: none;
        font-size: 0.9rem;
        transition: border-color .2s, color .2s;
    }

    .all-songs-link:hover {
        border-color: var(--accent-a);
        color: var(--accent-c);
    }

    /* Prev/next album navigation on player pages (how-txt item 16),
       sitting above the song list. */
    .album-nav {
        display: flex;
        justify-content: center;
        gap: 12px;
        max-width: 700px;
        margin: 0 auto 30px;
        padding: 0 20px;
    }

    .album-nav-link {
        display: flex;
        align-items: center;
        gap: 10px;
        flex: 1 1 0;
        min-width: 0;
        padding: 10px 16px;
        border-radius: 14px;
        border: 1px solid var(--panel-border);
        background: rgba(6, 10, 22, 0.55);
        backdrop-filter: blur(6px);
        color: var(--text-dim);
        text-decoration: none;
        font-size: 0.85rem;
        transition: border-color .15s, background .15s, color .15s;
    }

    .album-nav-link.next {
        flex-direction: row-reverse;
        text-align: right;
    }

    .album-nav-link:hover {
        border-color: var(--accent-a);
        background: rgba(53, 230, 255, 0.12);
        color: var(--accent-a);
    }

    .album-nav-link.disabled {
        opacity: 0.35;
        pointer-events: none;
    }

    .album-nav-label {
        display: flex;
        flex-direction: column;
        gap: 2px;
        min-width: 0;
        overflow: hidden;
    }

    .album-nav-caption {
        font-size: 0.72rem;
        color: var(--text-dim);
    }

    .album-nav-name {
        font-weight: 600;
        color: var(--text);
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
    }

    .album-nav-link:hover .album-nav-caption,
    .album-nav-link:hover .album-nav-name {
        color: inherit;
    }

    .mini-stats {
        display: flex;
        flex-wrap: wrap;
        justify-content: center;
        gap: 10px;
        max-width: 560px;
        margin: 22px auto 0;
    }

    .mini-stat {
        display: flex;
        align-items: center;
        gap: 8px;
        background: var(--panel);
        border: 1px solid var(--panel-border);
        border-radius: 12px;
        padding: 8px 14px;
        backdrop-filter: blur(10px);
    }

    .mini-stat i {
        font-size: 1rem;
        background: linear-gradient(135deg, var(--accent-a), var(--accent-b));
        -webkit-background-clip: text;
        background-clip: text;
        color: transparent;
    }

    .mini-stat-number {
        font-size: 1rem;
        font-weight: 700;
        color: var(--text);
    }

    .mini-stat-label {
        font-size: 0.75rem;
        color: var(--text-dim);
    }

    #player-root {
        position: fixed;
        left: 0;
        right: 0;
        bottom: 0;
        z-index: 15;
        height: auto;
        min-height: 0;
        width: 100%;
        margin: 0;
        padding: 5px 16px calc(5px + env(safe-area-inset-bottom, 0px));
        background: rgba(6, 10, 22, 0.92);
        backdrop-filter: blur(14px);
        border-top: 4px solid;
        border-image: linear-gradient(90deg, #ffd60a, #ff3b30) 1;
        box-shadow: 0 -6px 24px rgba(0, 0, 0, 0.45);
        justify-content: center;
        gap: 2px;
        /* Half the base icon scale from players/style.css so the buttons
           row (the tallest part of this bar) takes about half the height
           on desktop/tablet, where there's no "icons too small" problem
           and no need for the bar to span the full width. */
        --icon-unit: min(0.5px, 0.08vw);
    }

    /* On phones, prioritize icon size over bar height (there's plenty of
       vertical room on a tall phone screen): the buttons row spans ~96%
       of the viewport width here, same as players/*.html, even though
       that makes this fixed bottom bar taller than the desktop/tablet
       version above. */
    @media (max-width: 600px) {
        #player-root {
            --icon-unit: 0.2vw;
        }
    }

    #player-root .details {
        margin-top: 0;
        flex-direction: row;
        align-items: baseline;
        justify-content: center;
        column-gap: 6px;
        row-gap: 0;
        width: 100%;
    }

    #player-root .track-album {
        display: none;
    }

    #player-root .track-name {
        font-size: 1rem;
    }

    #player-root .track-artist {
        font-size: 0.8rem;
    }

    /* Continuous ticker for the name+artist, always running (see
       updateMarquee() in players/main.js) rather than only when it
       overflows -- .marquee-track holds the real name/artist plus an
       identical aria-hidden copy back to back; looping the scroll by
       exactly 50% of the track's own width (it's always exactly twice
       one item's width) lands it back on an identical-looking copy, so
       the repeat is seamless with no jump. */
    #player-root .marquee-wrap {
        overflow: hidden;
        width: 100%;
        max-width: 480px;
        -webkit-mask-image: linear-gradient(to right, transparent, black 24px, black calc(100% - 24px), transparent);
        mask-image: linear-gradient(to right, transparent, black 24px, black calc(100% - 24px), transparent);
    }

    #player-root .marquee-track {
        display: inline-flex;
        white-space: nowrap;
        width: max-content;
        animation: player-marquee-loop linear infinite;
        animation-duration: var(--marquee-duration, 12s);
    }

    #player-root .marquee-item {
        display: inline-flex;
        align-items: baseline;
        column-gap: 6px;
        padding-right: 48px;
    }

    @keyframes player-marquee-loop {
        from { transform: translateX(0); }
        to { transform: translateX(-50%); }
    }

    #player-root .now-playing {
        font-size: 0.78rem;
    }

    #player-root .slider_container {
        width: 100%;
        max-width: 480px;
    }

    #player-root .current-time,
    #player-root .total-duration {
        padding: 4px;
    }

    #player-root #download-link {
        display: flex;
        align-items: center;
        justify-content: center;
        padding: calc(15 * var(--icon-unit)) calc(20 * var(--icon-unit));
    }

    #player-root #download-link i {
        font-size: calc(32 * var(--icon-unit));
    }

    .song-list-wrap {
        position: relative;
        z-index: 1;
        max-width: 700px;
        margin: 0 auto;
        padding: 0 20px calc(210px + env(safe-area-inset-bottom, 0px));
    }

    /* The baked song list starts in build-time (alphabetical) order and is
       reordered by JS on load (see the shuffle below) -- without this, that
       reorder is briefly visible as a jarring jump right after paint. Stay
       hidden until the reorder (or the ?query= filter) is done, showing a
       spinner in its place. */
    .song-list-wrap.js-reveal {
        visibility: hidden;
    }

    .song-list-wrap.js-reveal.ready {
        visibility: visible;
    }

    .list-loading {
        display: flex;
        align-items: center;
        justify-content: center;
        gap: 10px;
        padding: 60px 0;
        color: var(--text-dim);
        font-size: 1.3rem;
    }

    .list-loading.hidden {
        display: none;
    }

    .all-songs-link-bottom {
        display: flex;
        justify-content: center;
        margin: 20px auto 0;
        width: fit-content;
    }

    .song-list {
        list-style: none;
        margin: 0;
        padding: 0;
        border: 1px solid var(--panel-border);
        border-radius: 16px;
        overflow: hidden;
        backdrop-filter: blur(10px);
    }

    .song-list li {
        display: flex;
        align-items: center;
        gap: 10px;
        padding: 12px 16px;
        cursor: pointer;
        color: var(--text-dim);
        font-size: 0.9rem;
        border-bottom: 1px solid var(--panel-border);
        transition: background .15s, color .15s;
    }

    .song-list li:last-child {
        border-bottom: none;
    }

    .song-list li.song-list-loading {
        cursor: default;
        justify-content: center;
        gap: 8px;
        color: var(--text-dim);
        background: none;
    }

    .song-list li.song-list-loading:hover {
        background: none;
        color: var(--text-dim);
    }

    .song-list li:nth-child(odd) {
        background: rgba(255, 255, 255, 0.02);
    }

    .song-list li:nth-child(even) {
        background: rgba(255, 255, 255, 0.045);
    }

    .song-list li:hover {
        background: rgba(53, 230, 255, 0.1);
        color: var(--text);
    }

    .song-list li.active {
        background: rgba(53, 230, 255, 0.16);
        color: var(--accent-a);
        font-weight: 700;
    }

    /* Info pills wrap on their own, capped at ~2 lines (rather than
       running the row under the play/download icons or growing past 2
       lines) -- the icons live in their own fixed-width column
       (.song-actions) that never wraps. */
    .song-list .song-info {
        position: relative;
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: 6px 0;
        flex: 1 1 auto;
        min-width: 0;
        max-height: 68px;
        overflow: hidden;
    }

    /* When the info pills wrap to a second line (see markWrappedRows()),
       an arc on the left edge ties the first pill of each line together,
       so the second line still reads as a continuation of the same
       chain rather than an unrelated new row. */
    .song-list .song-info.wrapped {
        padding-left: 14px;
    }

    .song-list .song-info.wrapped::before {
        content: '';
        position: absolute;
        left: 0;
        top: 15px;
        width: 14px;
        height: 42px;
        border: 2px solid transparent;
        border-left-color: var(--panel-border);
        border-bottom-color: var(--panel-border);
        border-bottom-left-radius: 14px;
        pointer-events: none;
        transition: border-color .15s;
    }

    .song-list li:hover .song-info.wrapped::before,
    .song-list li.active .song-info.wrapped::before {
        border-left-color: var(--accent-a);
        border-bottom-color: var(--accent-a);
    }

    .song-list .song-actions {
        display: flex;
        align-items: center;
        gap: 6px;
        flex-shrink: 0;
    }

    .song-list .song-name,
    .song-list .song-tag {
        display: inline-block;
        padding: 5px 14px;
        border-radius: 999px;
        border: 1px solid var(--panel-border);
        /* A darker, near-opaque "glass" backing (rather than a faint white
           tint) so the pill text stays readable against the animated
           backdrop glow behind it, whatever color that glow happens to be. */
        background: rgba(6, 10, 22, 0.55);
        backdrop-filter: blur(6px);
        text-decoration: none;
        white-space: nowrap;
        transition: border-color .15s, background .15s, color .15s;
    }

    .song-list .song-name:hover,
    .song-list .song-tag:hover {
        border-color: var(--accent-a);
        background: rgba(53, 230, 255, 0.18);
        color: var(--accent-a);
    }

    .song-list .song-name {
        color: var(--text);
        font-weight: 600;
    }

    .song-list li.active .song-name {
        color: var(--accent-a);
        border-color: var(--accent-a);
    }

    .song-list .song-tag {
        color: var(--text);
        font-size: 0.8rem;
        font-weight: 400;
    }

    /* The coupler between consecutive pills -- like linked train cars --
       shows the song name/group/singer/album pills belong to one song,
       instead of reading as unrelated floating chips. */
    .song-list .song-link {
        display: inline-block;
        width: 14px;
        height: 2px;
        margin: 0 -1px;
        border-radius: 2px;
        background: var(--panel-border);
        flex-shrink: 0;
        transition: background .15s;
    }

    .song-list li:hover .song-link {
        background: rgba(53, 230, 255, 0.4);
    }

    .song-list li.active .song-link {
        background: var(--accent-a);
    }

    /* A dedicated play affordance at the right edge of the row, since most
       of the row is now taken up by name/tag pills that navigate away
       instead of playing. A download button follows it, extending the
       same idea to fetching the file directly. */
    .song-list .song-play,
    .song-list .song-download {
        display: flex;
        align-items: center;
        justify-content: center;
        width: 30px;
        height: 30px;
        border-radius: 50%;
        border: 1px solid var(--panel-border);
        background: rgba(6, 10, 22, 0.55);
        backdrop-filter: blur(6px);
        color: var(--text);
        font-size: 0.72rem;
        flex-shrink: 0;
        transition: border-color .15s, background .15s, color .15s;
    }

    .song-list .song-download {
        text-decoration: none;
    }

    .song-list li:hover .song-play,
    .song-list .song-download:hover {
        border-color: var(--accent-a);
        background: rgba(53, 230, 255, 0.18);
        color: var(--accent-a);
    }

    .song-list li.active .song-play {
        border-color: var(--accent-a);
        background: var(--accent-a);
        color: var(--bg);
    }
</style>

    <!-- Schema Markup -->

    <script type="application/ld+json">
{
  "@context": "https://schema.org",
  "@type": "WebPage",
  "name": "আলোময় সঙ্গীত",
  "url": "{{CANONICAL_URL}}",
  "description": "অনালাইনে শুনুন ইসলামী সঙ্গীত।",
  "inLanguage": "bn",
  "about": {
    "@type": "MusicGroup",
    "name": "আলোময় সঙ্গীত",
    "genre": "বাংলা ইসলামী সঙ্গীত"
  },
  "breadcrumb": {
    "@type": "BreadcrumbList",
    "itemListElement": [
      {
        "@type": "ListItem",
        "position": 1,
        "name": "{{BREADCRUMB_NAME}}",
        "item": "{{CANONICAL_URL}}"
      }
    ]
  }
}
</script>

</head>
<body>
  <!-- ShareThis removed for now (see how-txt item 51): <div class="sharethis-sticky-share-buttons"></div> -->

{{NAV}}

<div class="search-hero">
  <h1 class="tagline"><i class="fa fa-music tagline-icon" aria-hidden="true"></i>সব <span class="accent">গান</span></h1>
  <div class="search-row">
    <i class="fa fa-search"></i>
    <input type="text" id="search-input" placeholder="গান, শিল্পী বা অ্যালবামের নাম লিখুন..." autocomplete="off">
  </div>
  <div class="count-line" id="count-line">{{TOTAL_COUNT_LINE}}</div>

  <button type="button" class="filter-toggle" id="filter-toggle" aria-expanded="false">
    <i class="fa fa-sliders-h"></i> ফিল্টার
  </button>

  <div class="filter-panel" id="filter-panel">
    <div>
      <label for="albumSelect">অ্যালবাম</label>
      <select id="albumSelect">{{ALBUM_OPTIONS}}</select>
    </div>
    <div>
      <label for="singerSelect">শিল্পী</label>
      <select id="singerSelect">{{SINGER_OPTIONS}}</select>
    </div>
    <div>
      <label for="groupSelect">শিল্পীগোষ্ঠী</label>
      <select id="groupSelect">{{GROUP_OPTIONS}}</select>
    </div>
    <div>
      <label for="genreSelect">বিভাগ</label>
      <select id="genreSelect">{{GENRE_OPTIONS}}</select>
    </div>
    <div>
      <label for="subgenreSelect">উপ-বিভাগ</label>
      <select id="subgenreSelect">{{SUBGENRE_OPTIONS}}</select>
    </div>
  </div>
</div>

<div class="list-loading" id="list-loading"><i class="fa fa-spinner fa-spin"></i></div>
<div class="song-list-wrap js-reveal" id="song-list-wrap">
  <ol class="song-list" id="song-list">
{{SONG_ITEMS}}
    <li class="song-list-loading" id="no-match-row" style="display:none">কোনো গান পাওয়া যায়নি।</li>
  </ol>
</div>

<div class="player" id="player-root">
  <div class="buttons">
    <div class="repeat-track" onclick="toggleRepeat()" title="Repeat: All">
      <i class="fa fa-redo fa-2x"></i><span class="repeat-badge">১</span>
    </div>
    <div class="fast-backward" onclick="fastBackward()"><i class="fa fa-backward fa-2x"></i></div>
    <div class="prev-track" onclick="prevTrack()"><i class="fa fa-step-backward fa-2x"></i></div>
    <div class="playpause-track" onclick="playpauseTrack()"><i class="fa fa-play-circle fa-5x"></i></div>
    <div class="next-track" onclick="nextTrack()"><i class="fa fa-step-forward fa-2x"></i></div>
    <div class="fast-forward" onclick="fastForward()"><i class="fa fa-forward fa-2x"></i></div>
    <div class="shuffle-track" onclick="toggleShuffle()" title="Shuffle: Off">
      <i class="fa fa-random fa-2x"></i>
    </div>
  </div>
  <div class="slider_container">
    <div class="current-time">০০:০০</div>
    <input type="range" min="1" max="100" value="0" class="seek_slider" onchange="seekTo()">
    <div class="total-duration">০০:০০</div>
    <div class="volume-track">
      <div class="volume-icon" onclick="toggleVolumeSlider(event)"><i class="fa fa-volume-up fa-2x"></i></div>
      <div class="volume_popup">
        <input type="range" min="0" max="100" value="99" class="volume_slider" onclick="event.stopPropagation()" onchange="setVolume()">
      </div>
    </div>
    <button type="button" id="player-fav" title="প্রিয় তালিকা" aria-label="প্রিয় তালিকা" aria-pressed="false"><i class="fa fa-heart fa-2x"></i></button>
    <a id="download-link" href="" download class="btn btn-primary btn-lg"><i class="fa fa-solid fa-download"></i></a>
  </div>
  <div class="details">
    <div class="track-album">Track Album</div>
    <div class="marquee-wrap" id="marquee-wrap">
      <div class="marquee-track" id="marquee-track">
        <span class="marquee-item">
          <span class="track-name">Track Name</span>
          <span class="track-artist">Track Artist</span>
        </span>
        <span class="marquee-item" aria-hidden="true">
          <span class="track-name track-name-dup"></span>
          <span class="track-artist track-artist-dup"></span>
        </span>
      </div>
    </div>
  </div>
  <div class="now-playing">Playing x OF of y</div>
</div>

    <script>
let mainJsLoaded = false;
let searchDebounce = null;
let currentList = [];

const allItems = Array.from(document.querySelectorAll('#song-list li[data-name]'));
const noMatchRow = document.getElementById('no-match-row');
const totalCount = allItems.length;

function convertToBanglaNumber(number) {
    const banglaDigits = ['০', '১', '২', '৩', '৪', '৫', '৬', '৭', '৮', '৯'];
    return String(number).split('').map(d => banglaDigits[d] ?? d).join('');
}

function updateCount(visible) {
    document.getElementById('count-line').textContent =
        `${convertToBanglaNumber(visible)} / ${convertToBanglaNumber(totalCount)}টি গান`;
}

function applyFilters() {
    const q = document.getElementById('search-input').value.trim().toLowerCase();
    const selectedAlbum = document.getElementById('albumSelect').value;
    const selectedSinger = document.getElementById('singerSelect').value;
    const selectedGroup = document.getElementById('groupSelect').value;
    const selectedGenre = document.getElementById('genreSelect').value;
    const selectedSubgenre = document.getElementById('subgenreSelect').value;

    const visible = [];
    allItems.forEach(li => {
        const match =
            (!selectedAlbum || li.dataset.album === selectedAlbum) &&
            (!selectedSinger || li.dataset.singer === selectedSinger) &&
            (!selectedGroup || li.dataset.group === selectedGroup) &&
            (!selectedGenre || li.dataset.genre === selectedGenre) &&
            (!selectedSubgenre || li.dataset.subgenre === selectedSubgenre) &&
            (!q || li.dataset.search.includes(q));
        li.style.display = match ? '' : 'none';
        if (match) visible.push(li);
    });

    currentList = visible;
    updateCount(visible.length);
    noMatchRow.style.display = visible.length === 0 ? '' : 'none';
    pageRows(visible);
}

// Mirrors the currently-active row's .song-play icon to the shared
// <audio> element's real play/paused state, whatever caused it to change
// (this row, the main player controls, a track ending, media keys, ...).
function syncPlayIcon() {
    document.querySelectorAll('#song-list li .song-play i').forEach(i => { i.className = 'fa fa-play'; });
    const activeLi = document.querySelector('#song-list li.active');
    if (activeLi && typeof curr_track !== 'undefined' && curr_track && !curr_track.paused) {
        const icon = activeLi.querySelector('.song-play i');
        if (icon) icon.className = 'fa fa-pause';
    }
}

// Flags each row's .song-info with .wrapped when its pills actually span
// two lines, so the CSS arc connecting the first pill of each line only
// shows up where there's a second line to connect to.
function markWrappedRows() {
    // Measure every row before changing any: alternating the two makes the
    // browser lay the whole list out again for each row.
    const infos = Array.from(document.querySelectorAll('#song-list .song-info'));
    const wrapped = infos.map(info => {
        const children = Array.from(info.children);
        return children.some(el => el.offsetHeight &&
            el.offsetTop >= children[0].offsetTop + children[0].offsetHeight);
    });
    infos.forEach((info, i) => info.classList.toggle('wrapped', wrapped[i]));
}

let markWrappedResizeTimer = null;
window.addEventListener('resize', () => {
    clearTimeout(markWrappedResizeTimer);
    markWrappedResizeTimer = setTimeout(markWrappedRows, 150);
});

function loadPlayer(list, index, autoplay) {
    if (list.length === 0) return;

    const newTrackList = list.map(li => ({
        id: li.dataset.id,
        name: li.dataset.name,
        artist: li.dataset.artist,
        album: li.dataset.album,
        image: li.dataset.image,
        path: li.dataset.path,
    }));

    allItems.forEach(li => li.classList.remove('active'));
    list[index].classList.add('active');

    if (!mainJsLoaded) {
        mainJsLoaded = true;
        window.track_list = newTrackList;
        const script = document.createElement('script');
        script.src = 'players/main.js';
        script.onload = () => {
            curr_track.addEventListener('play', syncPlayIcon);
            curr_track.addEventListener('pause', syncPlayIcon);
            curr_track.addEventListener('ended', syncPlayIcon);
            syncPlayIcon();
        };
        document.body.appendChild(script);
    } else {
        track_list = newTrackList;
        track_index = index;
        loadTrack(index);
        if (autoplay) playTrack();
    }
}

function playFromList(li) {
    const index = currentList.indexOf(li);
    if (index === -1) return;
    loadPlayer(currentList, index, true);
}

allItems.forEach(li => {
    li.addEventListener('click', () => playFromList(li));
});

const searchInput = document.getElementById('search-input');
searchInput.addEventListener('input', function () {
    clearTimeout(searchDebounce);
    searchDebounce = setTimeout(applyFilters, 250);
});

const filterToggle = document.getElementById('filter-toggle');
const filterPanel = document.getElementById('filter-panel');
filterToggle.addEventListener('click', () => {
    const open = filterPanel.classList.toggle('open');
    filterToggle.classList.toggle('open', open);
    filterToggle.setAttribute('aria-expanded', String(open));
});

['albumSelect', 'singerSelect', 'groupSelect', 'genreSelect', 'subgenreSelect'].forEach(id => {
    document.getElementById(id).addEventListener('change', applyFilters);
});

// A ?query= param (e.g. linked from a singer's "সব" card on singers.html)
// prefills and runs the search instead of the usual shuffle, so that link
// actually lands on a filtered list.
const initialQuery = new URLSearchParams(window.location.search).get('query') || '';
if (initialQuery) {
    searchInput.value = initialQuery;
    applyFilters();
    loadPlayer(currentList, 0, false);
} else {
    // Shuffle the visual order once on load so repeat visits don't always
    // see the same handful of songs first. Every song is still present in
    // the page source regardless of this order -- it's a display-only
    // reorder of already-rendered elements, not a re-render.
    const listEl = document.getElementById('song-list');
    const shuffled = [...allItems].sort(() => Math.random() - 0.5);
    shuffled.forEach(li => listEl.insertBefore(li, noMatchRow));
    currentList = shuffled;
    pageRows(shuffled);
    updateCount(totalCount);
    loadPlayer(shuffled, 0, false);
}

// The list was hidden (see .js-reveal) until the shuffle/filter above
// finished, so the reorder never flashes in front of the user.
document.getElementById('list-loading').classList.add('hidden');
document.getElementById('song-list-wrap').classList.add('ready');
markWrappedRows();

// Nav
function toggleMenu() {
  var menu = document.querySelector(".topnav .menu");
  menu.classList.toggle("show");
}
    </script>
</body>
</html>
'''.replace("{{LOGO}}", LOGO_PATH)


# ---------------------------------------------------------------------------
# sitemap.xml / robots.txt
# ---------------------------------------------------------------------------
# With ~90 URLs (the 4 main pages plus one per album) and no other page on
# the site linking to literally every player page, a sitemap is the only
# complete map of the site a crawler has -- otherwise discovery depends
# entirely on it following links transitively from index.html/albums.html.

def build_sitemap():
    player_slugs = sorted(
        f[:-5] for f in os.listdir(PLAYERS)
        if f.endswith(".html") and f != "template.html"
    )
    urls = ["", "albums.html", "singers.html", "all-songs.html", "stat.html",
            "popular.html", "recent.html", "privacy.html"]
    urls += [f"players/{slug}.html" for slug in player_slugs]

    entries = "\n".join(
        f"  <url><loc>{esc(f'{SITE_BASE_URL}/{path}' if path else f'{SITE_BASE_URL}/')}</loc></url>"
        for path in urls
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{entries}\n"
        "</urlset>\n"
    ), len(urls)


def build_robots_txt():
    return (
        "User-agent: *\n"
        "Allow: /\n"
        f"Sitemap: {SITE_BASE_URL}/sitemap.xml\n"
    )


def main():
    added = ensure_song_ids()
    if added:
        print(f"songs.csv: gave {added} songs a new id")
    rows = load_rows()

    sync_summary = sync_players(rows)
    print(
        f"players/: {len(sync_summary['deleted'])} deleted, "
        f"{len(sync_summary['created'])} created, "
        f"{len(sync_summary['updated'])} updated, "
        f"{len(sync_summary['unchanged'])} unchanged"
    )
    for slug in sync_summary["deleted"]:
        print(f"  - {slug}")
    for slug in sync_summary["created"]:
        print(f"  + {slug}")
    for slug in sync_summary["updated"]:
        print(f"  ~ {slug}")

    index_html, n_songs_idx = build_index_html(rows)
    with open(os.path.join(ROOT, "index.html"), "w", encoding="utf-8") as f:
        f.write(index_html)
    print(f"Wrote index.html with {n_songs_idx} songs")

    albums_html, n_albums = build_albums_html(rows)
    with open(os.path.join(ROOT, "albums.html"), "w", encoding="utf-8") as f:
        f.write(albums_html)
    print(f"Wrote albums.html with {n_albums} albums")

    singers_html, n_singers = build_singers_html(rows)
    with open(os.path.join(ROOT, "singers.html"), "w", encoding="utf-8") as f:
        f.write(singers_html)
    print(f"Wrote singers.html with {n_singers} singers")

    all_songs_html, n_songs = build_all_songs_html(rows)
    with open(os.path.join(ROOT, "all-songs.html"), "w", encoding="utf-8") as f:
        f.write(all_songs_html)
    print(f"Wrote all-songs.html with {n_songs} songs")

    with open(os.path.join(ROOT, "stat.html"), "w", encoding="utf-8") as f:
        f.write(build_stat_html())
    print("Wrote stat.html")

    with open(os.path.join(ROOT, "account.html"), "w", encoding="utf-8") as f:
        f.write(build_account_html(rows))
    print("Wrote account.html")

    for name, page in (
        ("popular.html", build_chart_html("popular", "শ্রোতাদের", "পছন্দ", rows)),
        ("recent.html", build_chart_html("recent", "সাম্প্রতিক", "শোনা", rows)),
        ("admin.html", build_admin_html()),
        ("privacy.html", build_privacy_html()),
    ):
        with open(os.path.join(ROOT, name), "w", encoding="utf-8") as f:
            f.write(page)
        print(f"Wrote {name}")

    sitemap_xml, n_urls = build_sitemap()
    with open(os.path.join(ROOT, "sitemap.xml"), "w", encoding="utf-8") as f:
        f.write(sitemap_xml)
    print(f"Wrote sitemap.xml with {n_urls} URLs")

    with open(os.path.join(ROOT, "robots.txt"), "w", encoding="utf-8") as f:
        f.write(build_robots_txt())
    print("Wrote robots.txt")


if __name__ == "__main__":
    main()
