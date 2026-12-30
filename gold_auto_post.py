#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Gold auto-post: fetch GTA price -> if changed -> draw image -> post to Facebook Page
Usage:
  python gold_auto_post.py --sample          # test image+caption, no internet, no post
  python gold_auto_post.py --dry-run         # fetch real price, draw image, no post
  python gold_auto_post.py --post            # fetch, and post only if price changed
Env (only for --post): FB_PAGE_ID, FB_PAGE_TOKEN
Never put the token in chat. Keep it in environment variables on your own machine/VPS.
"""
import argparse, json, os, re, sys
from datetime import datetime

SOURCE_URL = "https://classic.goldtraders.or.th/default.aspx"
API_URL = "https://api.chnwt.dev/thai-gold-api/latest"
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) "
                   "Chrome/131.0.0.0 Safari/537.36"),
    "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
    "Accept-Language": "th-TH,th;q=0.9,en;q=0.8",
}
STATE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gold_state.json")
OUT_IMAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gold_latest.png")
LOGO_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gold_logo.jpg")
PAGE_NAME = "ราคาทองคำวันนี้ Gold Price Today"
PAGE_HANDLE = "@ThaiGoldPriceToday"

THAI_MONTHS = {"มกราคม":1,"กุมภาพันธ์":2,"มีนาคม":3,"เมษายน":4,"พฤษภาคม":5,
               "มิถุนายน":6,"กรกฎาคม":7,"สิงหาคม":8,"กันยายน":9,"ตุลาคม":10,
               "พฤศจิกายน":11,"ธันวาคม":12,
               "ม.ค.":1,"ก.พ.":2,"มี.ค.":3,"เม.ย.":4,"พ.ค.":5,"มิ.ย.":6,
               "ก.ค.":7,"ส.ค.":8,"ก.ย.":9,"ต.ค.":10,"พ.ย.":11,"ธ.ค.":12}

def parse_thai_date(text):
    """'29 ธันวาคม 2569' or '2026-12-29' -> '2026-12-29'. None if not found."""
    if not text:
        return None
    text = str(text)
    m = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", text)
    if m:
        y, mo, d = (int(x) for x in m.groups())
        if y > 2400:
            y -= 543
        return f"{y:04d}-{mo:02d}-{d:02d}"
    m = re.search(r"(\d{1,2})\s+(" + "|".join(re.escape(k) for k in THAI_MONTHS) +
                  r")\s+(\d{4})", text)
    if m:
        d, mo, y = int(m.group(1)), THAI_MONTHS[m.group(2)], int(m.group(3))
        if y > 2400:
            y -= 543
        return f"{y:04d}-{mo:02d}-{d:02d}"
    return None

def today_bangkok():
    return datetime.now(__import__("zoneinfo").ZoneInfo("Asia/Bangkok")).strftime("%Y-%m-%d")

def parse_gta(html):
    text = re.sub(r"<[^>]+>", " ", html)
    text = re.sub(r"\s+", " ", text)
    m_no = re.search(r"ครั้งที่\s*(\d+)", text)
    nums = re.findall(r"\d{2},\d{3}\.\d{2}", text)
    if not m_no or len(nums) < 4:
        raise ValueError("Parse failed: announcement no. or prices not found. Do not post.")
    # Order on classic GTA page: bar sell, bar buy, jewelry sell, jewelry tax-base
    bar_sell, bar_buy, jew_sell, jew_buy = [float(x.replace(",", "")) for x in nums[:4]]
    # Safety guards: if structure changes, stop instead of posting wrong numbers
    if not (100 <= bar_sell - bar_buy <= 400):
        raise ValueError(f"Suspicious bar spread {bar_sell-bar_buy}. Do not post.")
    if not (500 <= jew_sell - bar_sell <= 1200):
        raise ValueError(f"Suspicious jewelry gap {jew_sell-bar_sell}. Do not post.")
    m_time = re.search(r"เวลา\s*(\d{1,2}[:.]\d{2})", text)
    return {
        "date": parse_thai_date(text) or today_bangkok(),
        "announce_no": int(m_no.group(1)),
        "time": m_time.group(1).replace(".", ":") if m_time else datetime.now().strftime("%H:%M"),
        "bar_buy": bar_buy, "bar_sell": bar_sell,
        "jew_buy": jew_buy, "jew_sell": jew_sell,
    }

def _num(v):
    if v is None or str(v).strip() in ("", "-", "null"):
        raise ValueError("Empty price field")
    return float(str(v).replace(",", "").strip())

def _validate(p):
    if not (100 <= p["bar_sell"] - p["bar_buy"] <= 400):
        raise ValueError(f"Suspicious bar spread {p['bar_sell']-p['bar_buy']}. Do not post.")
    if not (500 <= p["jew_sell"] - p["bar_sell"] <= 1200):
        raise ValueError(f"Suspicious jewelry gap {p['jew_sell']-p['bar_sell']}. Do not post.")
    return p

def parse_api_payload(data):
    """api.chnwt.dev/thai-gold-api/latest JSON -> same dict as parse_gta.
    Defensive about key names and string/number values; fields can be
    empty before the day's first announcement, which raises -> fallback."""
    resp = data.get("response") or data
    price = resp.get("price") or {}
    def pick(d, keys):
        for k in keys:
            if isinstance(d.get(k), dict):
                return d[k]
        return {}
    bar = pick(price, ["gold_bar", "goldBar", "bar"])
    jew = pick(price, ["gold", "jewelry", "ornament", "gold_jewelry"])
    stamp = " ".join(str(resp.get(k, "")) for k in ("update_time", "updateTime", "time"))
    m_no = re.search(r"ครั้งที่\s*(\d+)", stamp)
    m_time = re.search(r"(\d{1,2})[:.](\d{2})", stamp)
    if not m_no or not m_time:
        raise ValueError(f"API stamp not understood: {stamp!r}")
    return _validate({
        "date": parse_thai_date(resp.get("date")) or today_bangkok(),
        "announce_no": int(m_no.group(1)),
        "time": f"{int(m_time.group(1))}:{m_time.group(2)}",
        "bar_buy": _num(bar.get("buy")), "bar_sell": _num(bar.get("sell")),
        "jew_buy": _num(jew.get("buy")), "jew_sell": _num(jew.get("sell")),
    })

def fetch_api():
    import requests
    r = requests.get(API_URL, timeout=20, headers=HEADERS)
    r.raise_for_status()
    return parse_api_payload(r.json())

def fetch_gta():
    import requests
    r = requests.get(SOURCE_URL, timeout=20, headers=HEADERS)
    r.raise_for_status()
    r.encoding = r.apparent_encoding or "utf-8"
    return parse_gta(r.text)

def fetch_price():
    # GTA site answers 403 to datacenter IPs (GitHub Actions), so the
    # JSON mirror goes first and the association page is the fallback.
    errors = []
    for name, fn in (("api", fetch_api), ("gta", fetch_gta)):
        try:
            p = fn()
            print(f"Price source: {name} {p['date']} #{p['announce_no']} {p['time']}")
            return p
        except Exception as e:
            errors.append(f"{name}: {e}")
            print(f"Fetch via {name} failed: {e}")
    raise RuntimeError("All price sources failed: " + " | ".join(errors))

def fmt(n):
    return f"{n:,.0f}" if float(n).is_integer() else f"{n:,.2f}"

def make_caption(p, diff):
    if diff > 0:
        head = f"🟢 ทองขึ้น {fmt(diff)} บาท"
    elif diff < 0:
        head = f"🔴 ทองลง {fmt(abs(diff))} บาท"
    else:
        head = "🟡 ทองคงที่"
    return (f"{head}\n"
            f"ประกาศครั้งที่ {p['announce_no']} เวลา {p['time']} น.\n"
            f"ทองรูปพรรณ ขายออก {fmt(p['jew_sell'])} บาท\n"
            f"ทองแท่ง รับซื้อ {fmt(p['bar_buy'])} บาท\n"
            f"ทองแท่ง ขายออก {fmt(p['bar_sell'])} บาท\n"
            f"ทองรูปพรรณ รับซื้อ {fmt(p['jew_buy'])} บาท\n"
            f"อ้างอิง สมาคมค้าทองคำ ราคาไม่รวมค่ากำเหน็จ\n"
            f"{PAGE_HANDLE}\n#ราคาทองวันนี้ #ราคาทอง #ทองคำ")

def _first_existing(candidates):
    import glob
    for c in candidates:
        if "*" in c:
            hits = sorted(glob.glob(c, recursive=True))
            if hits:
                return hits[0]
        elif os.path.exists(c):
            return c
    return None

def find_font(bold=False, thai=True):
    """Facebook-style system font stack: Segoe UI/Leelawadee UI on Windows,
    San Francisco/Thonburi on Apple, Roboto/Noto Sans Thai on Android/Linux cloud."""
    if thai:
        candidates = [
            "C:/Windows/Fonts/leeluisb.ttf" if bold else "C:/Windows/Fonts/leelawui.ttf",
            "C:/Windows/Fonts/leelawdb.ttf" if bold else "C:/Windows/Fonts/leelawad.ttf",
            "C:/Windows/Fonts/tahomabd.ttf" if bold else "C:/Windows/Fonts/tahoma.ttf",
            "/System/Library/Fonts/Thonburi.ttc",
            "/usr/share/fonts/**/NotoSansThai-Bold*.ttf" if bold else "/usr/share/fonts/**/NotoSansThai-Regular*.ttf",
            "/usr/share/fonts/**/NotoSansThai*.ttf",
            "/usr/share/fonts/google-droid-sans-fonts/DroidSansThai.ttf",
        ]
    else:
        candidates = [
            "C:/Windows/Fonts/segoeuib.ttf" if bold else "C:/Windows/Fonts/segoeui.ttf",
            "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
            "/System/Library/Fonts/HelveticaNeue.ttc",
            "/usr/share/fonts/**/Roboto-Bold*.ttf" if bold else "/usr/share/fonts/**/Roboto-Regular*.ttf",
            "/usr/share/fonts/urw-base35/NimbusSans-Bold.otf" if bold else "/usr/share/fonts/urw-base35/NimbusSans-Regular.otf",
            "/usr/share/fonts/liberation-sans/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/liberation-sans/LiberationSans-Regular.ttf",
            "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf",
        ]
    return _first_existing(candidates)


def draw_image(p, diff, out=OUT_IMAGE):
    from PIL import Image, ImageDraw, ImageFont
    W, H = 1080, 1350
    NAVY, GOLD, PALE, WHITE, MUTED = (10, 18, 38), (255, 215, 90), (240, 220, 160), (255, 255, 255), (170, 176, 192)
    img = Image.new("RGB", (W, H), (12, 14, 24))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([36, 36, W-36, H-36], radius=42, outline=(212, 175, 55), width=6)
    _cache = {}
    def font(size, bold=False, thai=True):
        key = (size, bold, thai)
        if key not in _cache:
            fp = find_font(bold, thai)
            _cache[key] = ImageFont.truetype(fp, size) if fp else ImageFont.load_default()
        return _cache[key]
    def segments(s):
        parts, cur, cur_thai = [], "", None
        for ch in s:
            is_thai = "\u0e00" <= ch <= "\u0e7f"
            if cur_thai is None or is_thai == cur_thai or ch == " ":
                cur += ch
                if ch != " ":
                    cur_thai = is_thai
            else:
                parts.append((cur, cur_thai)); cur, cur_thai = ch, is_thai
        if cur:
            parts.append((cur, bool(cur_thai)))
        return parts
    def stroke_for(size, bold, thai):
        return (2 if size >= 60 else 1) if (bold and thai) else 0
    def text_w(s, size, bold=False):
        return sum(font(size, bold, thai).getlength(t) + 2 * stroke_for(size, bold, thai)
                   for t, thai in segments(s))
    def draw_mixed(x, baseline, s, size, color, bold=False):
        for t, thai in segments(s):
            f = font(size, bold, thai); st = stroke_for(size, bold, thai)
            d.text((x, baseline), t, font=f, fill=color, anchor="ls",
                   stroke_width=st, stroke_fill=color)
            x += f.getlength(t) + 2 * st
        return x
    def center(baseline, s, size, color, bold=False):
        draw_mixed((W - text_w(s, size, bold)) / 2, baseline, s, size, color, bold)
    def right(x_right, baseline, s, size, color, bold=False):
        draw_mixed(x_right - text_w(s, size, bold), baseline, s, size, color, bold)
    # Header: logo + page name, one left edge x=324
    d.rounded_rectangle([36, 36, W-36, 286], radius=42, fill=NAVY)
    d.rectangle([36, 240, W-36, 286], fill=NAVY)
    if os.path.exists(LOGO_FILE):
        logo = Image.open(LOGO_FILE).convert("RGB")
        side = min(logo.size)
        logo = logo.crop(((logo.width-side)//2, (logo.height-side)//2,
                          (logo.width+side)//2, (logo.height+side)//2)).resize((216, 216))
        mask = Image.new("L", (216, 216), 0)
        ImageDraw.Draw(mask).ellipse([4, 4, 212, 212], fill=255)
        img.paste(logo, (72, 62), mask)
        d.ellipse([72, 62, 288, 278], outline=(212, 175, 55), width=5)
    draw_mixed(324, 148, "ราคาทองคำวันนี้", 76, GOLD, True)
    draw_mixed(324, 204, "GOLD PRICE TODAY", 44, PALE, True)
    draw_mixed(324, 260, f"ครั้งที่ {p['announce_no']}  |  เวลา {p['time']} น.", 42, WHITE, True)
    center(374, "ทองรูปพรรณ ขายออก", 56, PALE)
    center(572, fmt(p['jew_sell']), 215, GOLD, True)
    center(640, "บาท / บาททองคำ", 44, (200, 200, 210))
    if diff > 0:
        badge, bg, up = f"ขึ้น {fmt(diff)} บาท", (18, 120, 62), True
    elif diff < 0:
        badge, bg, up = f"ลง {fmt(abs(diff))} บาท", (170, 32, 32), False
    else:
        badge, bg, up = "คงที่", (120, 110, 30), None
    bw = text_w(badge, 52, True) + (64 if up is not None else 0) + 96
    bx0, by0, bx1, by1 = (W-bw)/2, 682, (W+bw)/2, 774
    d.rounded_rectangle([bx0, by0, bx1, by1], radius=46, fill=bg)
    tx = bx0 + 48
    if up is not None:
        cy = (by0 + by1) / 2
        pts = [(tx, cy+14), (tx+36, cy+14), (tx+18, cy-16)] if up else [(tx, cy-14), (tx+36, cy-14), (tx+18, cy+16)]
        d.polygon(pts, fill=WHITE); tx += 64
    draw_mixed(tx, 746, badge, 52, WHITE, True)
    rows = [("ทองแท่ง รับซื้อ", fmt(p['bar_buy'])),
            ("ทองแท่ง ขายออก", fmt(p['bar_sell'])),
            ("ทองรูปพรรณ รับซื้อ", fmt(p['jew_buy']))]
    y = 842
    for label, val in rows:
        d.rounded_rectangle([90, y, W-90, y+92], radius=24, fill=(28, 32, 48))
        draw_mixed(130, y+62, label, 44, (220, 220, 230))
        right(W-130, y+62, val, 52, WHITE, True)
        y += 110
    center(1252, "อ้างอิง สมาคมค้าทองคำ | ไม่รวมค่ากำเหน็จ", 36, MUTED)
    img.save(out)
    return out

def load_state():
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    return {}

def save_state(s):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=2)

def post_to_page(image_path, caption):
    import requests
    page_id = os.environ.get("FB_PAGE_ID")
    token = os.environ.get("FB_PAGE_TOKEN")
    if not page_id or not token:
        raise SystemExit("Set FB_PAGE_ID and FB_PAGE_TOKEN environment variables first.")
    with open(image_path, "rb") as fh:
        r = requests.post(
            f"https://graph.facebook.com/v24.0/{page_id}/photos",
            data={"caption": caption, "access_token": token},
            files={"source": fh}, timeout=60)
    print(r.status_code, r.text[:500])
    r.raise_for_status()
    return r.json()

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--post", action="store_true")
    args = ap.parse_args()

    if args.sample:
        p = {"date": "2026-12-29", "announce_no": 17, "time": "16:58",
             "bar_buy": 57850, "bar_sell": 58050, "jew_buy": 56698.40, "jew_sell": 58850}
        diff = -100  # vs previous close, sample only
        print(make_caption(p, diff))
        print("image:", draw_image(p, diff))
        return

    try:
        p = fetch_price()
    except Exception as e:
        # Transient source failure: exit clean, next scheduled run retries.
        print(f"FETCH FAILED: {e}. Do nothing, retry next run.")
        return
    # Guard: before today's first announcement sources still show
    # yesterday's last one. Never post that as new.
    from zoneinfo import ZoneInfo
    now = datetime.now(ZoneInfo("Asia/Bangkok"))
    if p["date"] != now.strftime("%Y-%m-%d"):
        print(f"Stale announcement date {p['date']} #{p['announce_no']} {p['time']} "
              f"(today {now:%Y-%m-%d} Bangkok). Do nothing.")
        return
    ah, am = [int(x) for x in p["time"].split(":")]
    if ah * 60 + am > now.hour * 60 + now.minute + 20:
        print(f"Stale announcement {p['time']} (now {now:%H:%M} Bangkok). Do nothing.")
        return
    state = load_state()
    last = state.get("last")
    if last and last["date"] == p["date"] and last["announce_no"] == p["announce_no"] and last["bar_sell"] == p["bar_sell"]:
        print("No change. Do nothing.")
        return
    if last and last["date"] == p["date"]:
        diff = p["bar_sell"] - last["bar_sell"]          # vs previous announcement today
    elif last:
        diff = p["bar_sell"] - last["bar_sell"]          # first announcement vs prev close
    else:
        diff = 0
    caption = make_caption(p, diff)
    image = draw_image(p, diff)
    print(caption)
    print("image:", image)
    if args.post:
        post_to_page(image, caption)
        state["last"] = p
        save_state(state)
        print("Posted and state saved.")
    else:
        print("Dry run: not posted, state not saved.")

if __name__ == "__main__":
    main()
