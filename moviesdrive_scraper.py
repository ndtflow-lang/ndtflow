import os
import re
import json
import time
from urllib.parse import urljoin
import requests
from bs4 import BeautifulSoup

# ==================== SETTINGS ====================
START_URL = "https://new7.moviesdrive.cyou/"
OUTPUT_FILE = "movies_play.json"
STATE_FILE = "moviesdrive_state.json"
MAX_PAGES_PER_RUN = 5       # एक बार में कितने पेज चेक होंगे (0 रखने पर अनलिमिटेड चलेगा)
TOTAL_PAGES_ESTIMATE = 640  # टाइमिंग का अंदाज़ा लगाने के लिए
# ==================================================

headers = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    )
}


def load_json(filepath, default_val):
    if os.path.exists(filepath):
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return default_val


def save_json(filepath, data):
    # सुरक्षित सेविंग ताकि फाइल करप्ट न हो
    temp_path = filepath + ".tmp"
    with open(temp_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(temp_path, filepath)


def make_key(title):
    """डुप्लीकेट रोकने के लिए टाइटल से एक साफ़ की बनाएं"""
    return re.sub(r"\s+", " ", str(title or "").strip().lower())


def get_direct_play_link(session, post_url):
    """पोस्टर के अंदर जाकर 'WATCH ONLINE' वाला डायरेक्ट प्ले लिंक निकालें"""
    try:
        res = session.get(post_url, headers=headers, timeout=15)
        res.encoding = "utf-8"
        if res.status_code != 200:
            return ""

        soup = BeautifulSoup(res.text, "html.parser")

        for a in soup.find_all("a", href=True):
            text = a.get_text(strip=True).upper()
            href = a["href"].strip()
            if "WATCH ONLINE" in text or "playdrive.vip" in href:
                return urljoin(post_url, href)
    except Exception as e:
        print(f"    [Error] Play link failed ({post_url}): {e}")
    return ""


def main():
    start_time = time.time()

    state = load_json(STATE_FILE, {"next_url": START_URL, "initial_scan_done": False})
    initial_done = state.get("initial_scan_done", False)
    current_url = START_URL if initial_done else state.get("next_url", START_URL)

    data = load_json(OUTPUT_FILE, [])
    index_map = {make_key(item.get("title")): idx for idx, item in enumerate(data)}

    pages_done = 0
    total_added = 0
    new_insert_pos = 0

    session = requests.Session()
    session.headers.update(headers)

    print(f"Mode: {'Auto-Update (Top Insert)' if initial_done else 'Initial Scan (Bottom Append)'}")
    print(f"Starting URL: {current_url}")

    while current_url:
        if MAX_PAGES_PER_RUN > 0 and pages_done >= MAX_PAGES_PER_RUN:
            print(f"\nBatch limit ({MAX_PAGES_PER_RUN} pages) reached. Saving state.")
            break

        print(f"\n=== Scraping Page: {current_url} ===")
        try:
            res = session.get(current_url, timeout=15)
            res.encoding = "utf-8"
            if res.status_code != 200:
                print(f"Failed to load page (Status {res.status_code})")
                break
        except Exception as e:
            print(f"Page load error: {e}")
            break

        soup = BeautifulSoup(res.text, "html.parser")
        cards = soup.select("div.poster-card")
        if not cards:
            print("No poster cards found. Reached end.")
            state["initial_scan_done"] = True
            state["next_url"] = START_URL
            save_json(STATE_FILE, state)
            break

        added_count = 0

        for card in cards:
            a_tag = card.find_parent("a", href=True)
            img_tag = card.select_one("img")
            title_tag = card.select_one("p.poster-title")

            if not a_tag or not title_tag:
                continue

            post_url = urljoin(current_url, a_tag["href"].strip())
            title = title_tag.get_text(strip=True)
            image = ""
            if img_tag and img_tag.has_attr("src"):
                image = urljoin(current_url, img_tag["src"].strip())

            key = make_key(title)

            if key in index_map:
                continue

            print(f"  Fetching play link: {title}")
            play_link = get_direct_play_link(session, post_url)

            if not play_link:
                print("    [Skipped] Play link not found.")
                continue

            item = {
                "title": title,
                "image": image,
                "link": play_link
            }

            if initial_done:
                data.insert(new_insert_pos, item)
                index_map = {
                    k: (v + 1 if v >= new_insert_pos else v)
                    for k, v in index_map.items()
                }
                index_map[key] = new_insert_pos
                new_insert_pos += 1
            else:
                data.append(item)
                index_map[key] = len(data) - 1

            added_count += 1
            total_added += 1
            print(f"    [Added] {title}")
            time.sleep(0.5)

        save_json(OUTPUT_FILE, data)
        pages_done += 1

        next_btn = soup.select_one("a.page-btn.next-btn")
        if next_btn and next_btn.has_attr("href"):
            current_url = urljoin(current_url, next_btn["href"].strip())
            state["next_url"] = current_url
            save_json(STATE_FILE, state)
            print(f"  [Saved] Added: {added_count} | Next: {current_url}")
        else:
            print("All pages completed!")
            state["initial_scan_done"] = True
            state["next_url"] = START_URL
            save_json(STATE_FILE, state)
            break

    elapsed = time.time() - start_time
    avg_per_page = elapsed / max(pages_done, 1)
    est_total_min = (avg_per_page * TOTAL_PAGES_ESTIMATE) / 60

    print("\n===== TIMING REPORT =====")
    print(f"Pages done this run: {pages_done}")
    print(f"New movies added: {total_added}")
    print(f"Total items in {OUTPUT_FILE}: {len(data)}")
    print(f"Time taken: {elapsed:.1f} seconds ({elapsed/60:.2f} min)")
    print(f"Average per page: {avg_per_page:.1f} seconds")
    print(f"Estimated time for {TOTAL_PAGES_ESTIMATE} pages: ~{est_total_min:.1f} min")
    print(f"✅ Done!")


if __name__ == "__main__":
    main()
