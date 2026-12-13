#!/usr/bin/env python3
"""Check that every song's audio link in radio/songs.csv still works.

Asks for the first byte of each file only. (Header-only requests are no use:
Dropbox answers many of them with a web page although the file is fine.)
Prints the failures and writes them to the file given with --out.
"""
import argparse
import csv
import os
import re
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.abspath(__file__))


def check(url):
    """Return None if the link serves a file, otherwise why it does not."""
    request = urllib.request.Request(url, headers={"Range": "bytes=0-0", "User-Agent": "songit-link-check"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(request, timeout=40) as response:
                if not response.headers.get("Content-Type", "").startswith("text/html"):
                    return None
                # A removed file answers with a web page; its title says why.
                title = re.search(rb"<title>(.*?)</title>", response.read(200_000), re.S)
                reason = title.group(1).decode("utf-8", "replace").strip() if title else "web page, not a file"
                if "Invalid Link" in reason or "Deleted" in reason:
                    return reason
        except urllib.error.HTTPError as error:
            if error.code != 429 and error.code < 500:
                return f"HTTP {error.code}"
            reason = f"HTTP {error.code}"
        except Exception as error:  # DNS, TLS, timeouts, malformed URLs
            reason = f"{type(error).__name__}: {error}"
        time.sleep(5 * (attempt + 1))
    return reason


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", help="CSV file for the failures")
    args = parser.parse_args()
    with open(os.path.join(ROOT, "radio/songs.csv"), encoding="utf-8") as f:
        songs = [r for r in csv.DictReader(f) if r["Song"].strip() and r["src"].strip()]
    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(lambda r: check(r["src"].strip().replace("dl=0", "dl=1")), songs))
    bad = [(r, why) for r, why in zip(songs, results) if why]
    for row, why in bad:
        print(f"{why}\t{row['album_en']}\t{row['Song']}")
    print(f"{len(songs)} checked, {len(bad)} failed")
    if args.out:
        with open(args.out, "w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["problem", "album_en", "song", "id", "src"])
            writer.writerows([why, r["album_en"], r["Song"], r["id"], r["src"]] for r, why in bad)


if __name__ == "__main__":
    main()
