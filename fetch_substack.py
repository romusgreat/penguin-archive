import argparse
import html
import json
import os
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from curl_cffi import requests

SUBSTACK_URL = os.environ["SUBSTACK_URL"].strip().rstrip("/")
OUTPUT_FILE = "articles.json"

REGION_RULES = {
    "الشرق الأوسط": [
        "مصر", "غزه", "اسرائيل", "فلسطين", "لبنان", "سوريا", "ايران", "العراق",
        "السعوديه", "الامارات", "قطر", "اليمن", "الاردن", "تركيا", "السودان", "ليبيا",
        "نتنياهو", "حماس", "حزب الله", "الكنيست", "الحوثي", "القاهره", "طهران", "تل ابيب",
    ],
    "أوروبا الشرقية وروسيا": [
        "روسيا", "اوكرانيا", "بوتين", "زيلينسكي", "موسكو", "كييف", "القرم",
        "بيلاروس", "مولدوفا", "جورجيا", "السوفيت", "الناتو", "دونباس", "فاغنر",
    ],
    "أوروبا": [
        "فرنسا", "المانيا", "بريطانيا", "ايطاليا", "اسبانيا", "هولندا", "بولندا",
        "رومانيا", "المجر", "الاتحاد الاوروبي", "البرلمان الاوروبي", "ماكرون",
        "لوبان", "لندن", "باريس", "برلين", "مدريد", "بروكسل",
    ],
    "أمريكا الشمالية": [
        "امريكا", "الولايات المتحده", "واشنطن", "ترامب", "بايدن", "الكونجرس",
        "البيت الابيض", "كندا", "المكسيك", "الفيدرالي", "وول ستريت", "البنتاغون",
    ],
    "أمريكا اللاتينية": [
        "الارجنتين", "البرازيل", "فنزويلا", "كولومبيا", "تشيلي", "بيرو", "كوبا",
        "ميلي", "لولا", "مادورو", "بوينس ايرس", "بوليفيا", "الاكوادور",
    ],
    "آسيا والمحيط الهادئ": [
        "الصين", "تايوان", "اليابان", "كوريا", "الهند", "باكستان", "افغانستان",
        "استراليا", "بكين", "طوكيو", "سيول", "شي جين",
    ],
    "أفريقيا": [
        "اثيوبيا", "الصومال", "نيجيريا", "جنوب افريقيا", "الكونغو", "مالي",
        "النيجر", "بوركينا", "الساحل الافريقي", "الجزائر", "المغرب", "تونس",
    ],
}

TOPIC_RULES = {
    "انتخابات واستطلاعات": [
        "انتخابات", "استطلاع", "تصويت", "برلمان", "رئاسيه", "ناخب", "حزب",
        "ائتلاف", "مرشح", "مقاعد", "جوله اعاده", "استفتاء",
    ],
    "اقتصاد وأسواق": [
        "اقتصاد", "تضخم", "دولار", "فائده", "ديون", "بنك مركزي", "اسهم",
        "صندوق النقد", "تعريفات", "جمارك", "نفط", "غاز", "ميزانيه", "نمو",
        "بيتكوين", "ذهب", "عمله", "خصخصه", "سوق حر", "ضرائب",
    ],
    "حروب وعسكرية": [
        "حرب", "جيش", "صاروخ", "صواريخ", "مسيره", "مسيرات", "درون", "غاره",
        "قصف", "دبابه", "اسطول", "غواصه", "نووي", "معركه", "استخبارات",
        "موساد", "اغتيال", "سلاح", "دفاع جوي", "هجوم", "عمليه عسكريه",
    ],
    "تاريخ": [
        "تاريخ", "الحرب العالميه", "الحرب البارده", "الثوره", "القرن",
        "الامبراطوريه", "سنه 19", "عام 19", "الاتحاد السوفيتي", "النازيه",
    ],
}


def normalize_ar(text):
    if not text:
        return ""
    text = re.sub(r"[\u064B-\u065F\u0670]", "", text)
    text = re.sub(r"[إأآا]", "ا", text)
    text = text.replace("ى", "ي").replace("ة", "ه")
    return text.lower()


def classify_text(text):
    norm = normalize_ar(text)
    regions = [
        name for name, kws in REGION_RULES.items()
        if any(kw in norm for kw in kws)
    ]
    topics = [
        name for name, kws in TOPIC_RULES.items()
        if any(kw in norm for kw in kws)
    ]
    if not topics:
        topics = ["سياسة وجيوسياسة"]
    return regions, topics


def clean_html(raw):
    if not raw:
        return ""
    text = re.sub(r"<[^>]+>", " ", html.unescape(raw))
    return re.sub(r"\s+", " ", text).strip()


def request_with_retry(url, params=None, accept=None):
    headers = {"Accept-Language": "ar,en-US;q=0.9,en;q=0.8"}
    if accept:
        headers["Accept"] = accept

    for attempt in range(4):
        try:
            r = requests.get(
                url,
                params=params,
                headers=headers,
                impersonate="chrome",
                timeout=30,
            )
            if r.status_code == 200:
                return r
            if r.status_code in (429, 500, 502, 503, 504):
                wait = 5 * (attempt + 1)
                print(f"  [HTTP {r.status_code}] Retrying in {wait}s...", flush=True)
                time.sleep(wait)
                continue
            raise RuntimeError(f"HTTP {r.status_code} from {url}: {r.text[:200]}")
        except RuntimeError:
            raise
        except Exception as e:
            wait = 5 * (attempt + 1)
            print(f"  [NETWORK ERROR: {e}] Retrying in {wait}s...", flush=True)
            time.sleep(wait)
    raise RuntimeError(f"Failed after retries: {url}")


def parse_api_post(p):
    post_date = p.get("post_date") or ""
    date_str = post_date[:10] if len(post_date) >= 10 else ""
    title = (p.get("title") or "").strip()
    subtitle = (p.get("subtitle") or p.get("description") or "").strip()
    snippet = clean_html(p.get("truncated_body_text") or "")[:320]
    url = p.get("canonical_url") or f"{SUBSTACK_URL}/p/{p.get('slug', '')}"

    authors = [
        b.get("name", "").strip()
        for b in (p.get("publishedBylines") or [])
        if isinstance(b, dict) and b.get("name")
    ]
    tags = [
        t.get("name", "").strip()
        for t in (p.get("postTags") or [])
        if isinstance(t, dict) and t.get("name")
    ]

    combined = f"{title} {subtitle} {' '.join(tags)} {snippet}"
    regions, topics = classify_text(combined)

    return {
        "id": str(p.get("id") or p.get("slug") or url),
        "title": title,
        "subtitle": subtitle,
        "url": url,
        "date": date_str,
        "year": date_str[:4] if len(date_str) >= 4 else "",
        "month_day": date_str[5:10] if len(date_str) >= 10 else "",
        "image": p.get("cover_image") or "",
        "authors": authors,
        "tags": tags,
        "regions": regions,
        "topics": topics,
        "wordcount": p.get("wordcount") or 0,
        "snippet": snippet,
    }


def fetch_via_api(full=False):
    articles = []
    offset = 0
    limit = 50

    while True:
        url = f"{SUBSTACK_URL}/api/v1/archive"
        params = {"sort": "new", "offset": offset, "limit": limit}
        resp = request_with_retry(
            url, params=params, accept="application/json, text/plain, */*"
        )
        batch = resp.json()

        if not isinstance(batch, list) or len(batch) == 0:
            break

        for item in batch:
            articles.append(parse_api_post(item))

        print(f"Fetched {len(articles)} articles (offset={offset})...", flush=True)

        if not full or len(batch) < limit:
            break

        offset += limit
        time.sleep(0.8)

    return articles


def fetch_via_rss():
    print("Falling back to RSS /feed...", flush=True)
    resp = request_with_retry(
        f"{SUBSTACK_URL}/feed", accept="application/rss+xml, application/xml, text/xml"
    )
    root = ET.fromstring(resp.content)
    dc_ns = "{http://purl.org/dc/elements/1.1/}"
    content_ns = "{http://purl.org/rss/1.0/modules/content/}"

    articles = []
    for item in root.findall("./channel/item"):
        title = (item.findtext("title") or "").strip()
        url = (item.findtext("link") or "").strip()
        desc = clean_html(item.findtext("description") or "")
        body_text = clean_html(item.findtext(f"{content_ns}encoded") or "")
        snippet = (body_text or desc)[:320]
        wordcount = len(body_text.split()) if body_text else 0

        pub = (item.findtext("pubDate") or "").strip()
        date_str = ""
        if pub:
            try:
                date_str = parsedate_to_datetime(pub).strftime("%Y-%m-%d")
            except Exception:
                pass

        creator = (item.findtext(f"{dc_ns}creator") or "").strip()
        authors = [creator] if creator else []

        enc = item.find("enclosure")
        image = enc.attrib.get("url", "") if enc is not None else ""

        regions, topics = classify_text(f"{title} {desc} {snippet}")
        articles.append({
            "id": url.rstrip("/").split("/")[-1],
            "title": title,
            "subtitle": desc[:200],
            "url": url,
            "date": date_str,
            "year": date_str[:4] if len(date_str) >= 4 else "",
            "month_day": date_str[5:10] if len(date_str) >= 10 else "",
            "image": image,
            "authors": authors,
            "tags": [],
            "regions": regions,
            "topics": topics,
            "wordcount": wordcount,
            "snippet": snippet,
        })
    print(f"Fetched {len(articles)} articles via RSS.", flush=True)
    return articles


def load_existing():
    if not os.path.exists(OUTPUT_FILE):
        return {}
    with open(OUTPUT_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)
    items = data.get("articles", []) if isinstance(data, dict) else data
    return {a["url"]: a for a in items if a.get("url")}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--full", action="store_true", help="Fetch entire archive")
    parser.add_argument("--sync", action="store_true", help="Fetch latest posts")
    args = parser.parse_args()

    full_mode = args.full or not os.path.exists(OUTPUT_FILE)
    print(f"Starting Substack fetch | mode={'FULL' if full_mode else 'SYNC'} | url={SUBSTACK_URL}")

    existing_map = load_existing()

    try:
        fetched = fetch_via_api(full=full_mode)
    except Exception as e:
        if full_mode:
            raise
        print(f"API sync failed ({e}), trying RSS...")
        fetched = fetch_via_rss()

    added = 0
    for art in fetched:
        url = art["url"]
        if url not in existing_map:
            existing_map[url] = art
            added += 1
        elif full_mode or (art.get("wordcount", 0) >= existing_map[url].get("wordcount", 0)):
            existing_map[url] = art

    all_articles = sorted(
        existing_map.values(),
        key=lambda x: (x.get("date") or "", x.get("id") or ""),
        reverse=True,
    )

    payload = {
        "source": SUBSTACK_URL,
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "total": len(all_articles),
        "articles": all_articles,
    }

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))

    size_kb = os.path.getsize(OUTPUT_FILE) / 1024
    print(f"\nDONE! Total: {len(all_articles):,} | New added: {added} | File size: {size_kb:.1f} KB")


if __name__ == "__main__":
    main()
