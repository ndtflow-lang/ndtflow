import json
import os
import re
import time
from urllib.parse import urljoin
import requests
from bs4 import BeautifulSoup

# ===== SETTINGS (यहाँ से लिमिट और URL बदलें) =====
BASE_URL = "https://moviesdrives.bid/"
OUTPUT_FILE = "movies_play.json"
STATE_FILE = "scraper_state.json"

MAX_PAGES_PER_RUN = 5        # अभी टेस्ट के लिए 5 पेज (बाद में 10 या 20 कर सकते हैं)
TOTAL_PAGES_LIMIT = 640      # कुल पेज
DELAY_BETWEEN_PAGES = 1.5    # हर पेज के बीच का ब्रेक (सेकंड में)
REQUEST_TIMEOUT = 15

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/128.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}


def load_json(path, default):
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return default
    return default


def save_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def get_page_url(page_num):
    if page_num == 1:
        return BASE_URL
    return urljoin(BASE_URL, f"page/{page_num}/")


def extract_movies_from_page(html):
    soup = BeautifulSoup(html, "html.parser")
    items = []

    # MoviesDrive जैसे कार्ड लेआउट के लिए
    articles = soup.select("article, .post, .movie-item, .thumb")
    if not articles:
        articles = soup.find_all("a", href=True)

    seen_links = set()

    for node in articles:
        a_tag = node if node.name == "a" else node.find("a", href=True)
        if not a_tag:
            continue

        link = urljoin(BASE_URL, a_tag["href"].strip())
        if not link.startswith("http") or link in seen_links:
            continue

        # अनावश्यक लिंक हटाएं
        if any(x in link for x in ["/category/", "/tag/", "/page/", "#", "t.me/"]):
            continue

        img_tag = node.find("img")
        img_url = ""
        if img_tag:
            img_url = (
                img_tag.get("data-src")
                or img_tag.get("data-lazy-src")
                or img_tag.get("src")
                or ""
            ).strip()

        title = (
            a_tag.get("title")
            or (img_tag.get("alt") if img_tag else "")
            or a_tag.get_text(" ", strip=True)
        )
        title = re.sub(r"\s+", " ", title).strip()

        if len(title) < 3:
            continue

        seen_links.add(link)
        items.append({
            "title": title,
            "image": img_url,
            "link": link,
        })

    return items


def main():
    start_time = time.time()

    state = load_json(STATE_FILE, {"last_page": 0})
    existing_movies = load_json(OUTPUT_FILE, [])
    existing_keys = {m.get("link") or m.get("title") for m in existing_movies}

    start_page = state.get("last_page", 0) + 1
    if start_page > TOTAL_PAGES_LIMIT:
        print(f"सभी {TOTAL_PAGES_LIMIT} पेज पूरे हो चुके हैं! दोबारा शुरू करने के लिए {STATE_FILE} रीसेट करें।")
        return

    end_page = min(start_page + MAX_PAGES_PER_RUN - 1, TOTAL_PAGES_LIMIT)
    print(f"स्क्रैपिंग शुरू: पेज {start_page} से {end_page} तक (कुल {end_page - start_page + 1} पेज)")

    session = requests.Session()
    session.headers.update(HEADERS)

    added_count = 0
    pages_done = 0

    for page_num in range(start_page, end_page + 1):
        url = get_page_url(page_num)
        try:
            resp = session.get(url, timeout=REQUEST_TIMEOUT)
            if resp.status_code != 200:
                print(f"[पेज {page_num}] HTTP {resp.status_code} मिला — स्किप कर रहा हूँ।")
                continue

            found = extract_movies_from_page(resp.text)
            page_new = 0
            for movie in found:
                key = movie["link"]
                if key not in existing_keys:
                    existing_movies.append(movie)
                    existing_keys.add(key)
                    added_count += 1
                    page_new += 1

            pages_done += 1
            state["last_page"] = page_num
            save_json(STATE_FILE, state)
            print(f"[पेज {page_num}] मिले: {len(found)} | नए जुड़े: {page_new}")

        except Exception as e:
            print(f"[पेज {page_num}] एरर: {e}")

        if page_num < end_page:
            time.sleep(DELAY_BETWEEN_PAGES)

    save_json(OUTPUT_FILE, existing_movies)

    elapsed = time.time() - start_time
    avg_per_page = elapsed / max(pages_done, 1)
    est_640_min = (avg_per_page * TOTAL_PAGES_LIMIT) / 60

    print("\n===== रिपोर्ट =====")
    print(f"पूरे किए गए पेज: {pages_done} (अब तक last_page = {state['last_page']})")
    print(f"इस रन में नई मूवीज़: {added_count} | कुल सेव्ड मूवीज़: {len(existing_movies)}")
    print(f"लगा समय: {elapsed:.2f} सेकंड (औसत {avg_per_page:.2f} सेकंड/पेज)")
    print(f"640 पेज का अनुमानित समय: ~{est_640_min:.1f} मिनट")


if __name__ == "__main__":
    main()
