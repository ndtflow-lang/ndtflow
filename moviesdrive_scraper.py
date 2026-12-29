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
MAX_PAGES_PER_RUN = 100       # एक बार में कितने पेज चेक होंगे (0 रखने पर अनलिमिटेड चलेगा)
TOTAL_PAGES_ESTIMATE = 640   # कुल पेज लिमिट / टाइमिंग अंदाज़ा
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


def is_valid_play_link(url):
    """चेक करें कि लिंक असली playdrive.vip/e/ एम्बेड लिंक है या नहीं"""
    return "playdrive.vip/e/" in str(url or "").strip().lower()


def get_next_page_url(current_url, soup):
    """Next बटन ढूँढें; न मिले तो अपने-आप /page/N/ बनाएं"""
    next_btn = soup.select_one("a.page-btn.next-btn")
    if next_btn and next_btn.has_attr("href"):
        return urljoin(current_url, next_btn["href"].strip())

    # ऑटो-फॉलबैक: /page/2/, /page/3/ ...
    match = re.search(r"/page/(\d+)/?", current_url)
    next_num = int(match.group(1)) + 1 if match else 2
    return urljoin(START_URL, f"page/{next_num}/")


def get_direct_play_link(session, post_url):
    """सिर्फ़ असली playdrive.vip/e/ एम्बेड/प्ले लिंक निकालें"""
    try:
        res = session.get(post_url, headers=headers, timeout=15)
        res.encoding = "utf-8"
        if res.status_code != 200:
            return ""

        soup = BeautifulSoup(res.text, "html.parser")

        for a in soup.find_all("a", href=True):
            href = urljoin(post_url, a["href"].strip())
            if is_valid_play_link(href):
                return href
    except Exception as e:
        print(f"    [Error] Play link failed ({post_url}): {e}")
    return ""


def rebuild_index_map(data):
    """लिस्ट से मूवी हटने या जुड़ने पर index_map को ताज़ा करें"""
    return {make_key(item.get("title")): idx for idx, item in enumerate(data)}


def main():
    start_time = time.time()

    state = load_json(STATE_FILE, {"next_url": START_URL, "initial_scan_done": False})
    initial_done = state.get("initial_scan_done", False)
    current_url = START_URL if initial_done else state.get("next_url", START_URL)

    data = load_json(OUTPUT_FILE, [])
    index_map = rebuild_index_map(data)

    pages_done = 0
    total_added = 0
    total_updated = 0
    total_removed = 0
    new_insert_pos = 0
    empty_streak = 0

    session = requests.Session()
    session.headers.update(headers)

    print(f"Mode: {'Auto-Update (Top Insert)' if initial_done else 'Initial Scan (Bottom Append)'}")
    print(f"Starting URL: {current_url}")

    while current_url:
        if MAX_PAGES_PER_RUN > 0 and pages_done >= MAX_PAGES_PER_RUN:
            print(f"\nBatch limit ({MAX_PAGES_PER_RUN} pages) reached. Saving state.")
            break

        # अगर 640 पेज की सीमा पूरी हो जाए
        m_page = re.search(r"/page/(\d+)/?", current_url)
        if m_page and int(m_page.group(1)) > TOTAL_PAGES_ESTIMATE and not initial_done:
            print(f"Reached {TOTAL_PAGES_ESTIMATE} pages limit! Marking initial scan done.")
            state["initial_scan_done"] = True
            state["next_url"] = START_URL
            save_json(STATE_FILE, state)
            break

        print(f"\n=== Scraping Page: {current_url} ===")
        try:
            res = session.get(current_url, timeout=15)
            res.encoding = "utf-8"
            if res.status_code != 200:
                print(f"Failed to load page (Status {res.status_code}) — stopping this run safely.")
                break
        except Exception as e:
            print(f"Page load error: {e} — stopping this run safely.")
            break

        soup = BeautifulSoup(res.text, "html.parser")
        cards = soup.select("div.poster-card")
        if not cards:
            empty_streak += 1
            print(f"No poster cards found on {current_url} (empty streak: {empty_streak}).")
            if empty_streak >= 3:
                print("3 empty pages in a row. Marking initial scan done.")
                state["initial_scan_done"] = True
                state["next_url"] = START_URL
                save_json(STATE_FILE, state)
                break
            current_url = get_next_page_url(current_url, soup)
            state["next_url"] = current_url
            save_json(STATE_FILE, state)
            pages_done += 1
            continue

        empty_streak = 0
        added_count = 0
        updated_count = 0
        removed_count = 0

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

            # अगर मूवी पहले से JSON में मौजूद है
            if key in index_map:
                existing_idx = index_map[key]
                existing_link = data[existing_idx].get("link", "")

                # 1) अगर पहले से सही प्ले लिंक है, तो स्किप कर दें
                if is_valid_play_link(existing_link):
                    continue

                # 2) अगर पुराना लिंक गलत/खाली है, तो वेबसाइट से दोबारा चेक करें
                print(f"  [Re-checking] {title}")
                play_link = get_direct_play_link(session, post_url)

                if play_link:
                    data[existing_idx]["link"] = play_link
                    if image:
                        data[existing_idx]["image"] = image
                    updated_count += 1
                    total_updated += 1
                    print(f"    [Updated] सही प्ले लिंक मिल गया: {title}")
                else:
                    # अगर वेबसाइट पर सही प्ले लिंक नहीं मिला तो JSON से हटा दें
                    data.pop(existing_idx)
                    index_map = rebuild_index_map(data)
                    if initial_done and existing_idx < new_insert_pos:
                        new_insert_pos = max(0, new_insert_pos - 1)
                    removed_count += 1
                    total_removed += 1
                    print(f"    [Removed] प्ले लिंक नहीं मिला, JSON से हटाया गया: {title}")

                time.sleep(0.5)
                continue

            # नई मूवी के लिए प्ले लिंक निकालें
            print(f"  Fetching play link: {title}")
            play_link = get_direct_play_link(session, post_url)

            if not play_link:
                print("    [Skipped] Valid playdrive.vip/e/ link not found.")
                continue

            item = {
                "title": title,
                "image": image,
                "link": play_link
            }

            if initial_done:
                data.insert(new_insert_pos, item)
                index_map = rebuild_index_map(data)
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

        # अगला पेज सेट करें और तुरंत state सेव करें
        current_url = get_next_page_url(current_url, soup)
        state["next_url"] = current_url
        state["initial_scan_done"] = initial_done
        save_json(STATE_FILE, state)
        print(
            f"  [Saved] Added: {added_count} | Updated: {updated_count} "
            f"| Removed: {removed_count} | Next: {current_url}"
        )

    elapsed = time.time() - start_time
    avg_per_page = elapsed / max(pages_done, 1)
    est_total_min = (avg_per_page * TOTAL_PAGES_ESTIMATE) / 60

    print("\n===== TIMING REPORT =====")
    print(f"Pages done this run: {pages_done}")
    print(f"New movies added: {total_added}")
    print(f"Old movies updated (fixed link): {total_updated}")
    print(f"Invalid movies removed from JSON: {total_removed}")
    print(f"Total items in {OUTPUT_FILE}: {len(data)}")
    print(f"Time taken: {elapsed:.1f} seconds ({elapsed/60:.2f} min)")
    print(f"Average per page: {avg_per_page:.1f} seconds")
    print(f"Estimated time for {TOTAL_PAGES_ESTIMATE} pages: ~{est_total_min:.1f} min")
    print("✅ Done!")


if __name__ == "__main__":
    main()
