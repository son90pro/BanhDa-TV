import json
import re
from datetime import datetime, timezone, timedelta

try:
    from curl_cffi import requests as http_client
    USE_CURL_CFFI = True
except ImportError:
    import requests as http_client
    USE_CURL_CFFI = False

VN_TZ = timezone(timedelta(hours=7))
BASE_URL = "https://banhdatv.live"
PLACEHOLDER_STREAM = "https://banhdatv.live/upcoming.m3u8"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:133.0) Gecko/20100101 Firefox/133.0",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8,en;q=0.7",
    "Referer": f"{BASE_URL}/",
    "Origin": BASE_URL,
}


def create_session():
    if USE_CURL_CFFI:
        return http_client.Session(impersonate="chrome124")
    s = http_client.Session()
    s.headers.update(HEADERS)
    return s


def fetch_get(session, url, accept_json=True):
    hdrs = dict(HEADERS)
    if not accept_json:
        hdrs["Accept"] = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
    if USE_CURL_CFFI:
        return session.get(url, headers=hdrs, timeout=25)
    return session.get(url, headers=hdrs, timeout=25)


def extract_json_blobs_from_html(html_text):
    blobs = []
    # Tìm script JSON hoặc biến gán JSON trong HTML
    for m in re.finditer(r'<script[^>]*type=["\']application/(?:json|ld\+json)["\'][^>]*>(.*?)</script>', html_text, re.S | re.I):
        raw = m.group(1).strip()
        if raw:
            try:
                blobs.append(json.loads(raw))
            except Exception:
                pass

    for m in re.finditer(r'\{[^{}]*"fixture_patches"\s*:\s*\[.*?\]\s*\}', html_text, re.S):
        try:
            blobs.append(json.loads(m.group(0)))
        except Exception:
            pass
    return blobs


def collect_match_objects(obj, out=None):
    if out is None:
        out = []
    if isinstance(obj, dict):
        has_teams = any(k in obj for k in ("home_label", "home_name", "away_label", "away_name"))
        has_match_meta = any(k in obj for k in ("planned_match_id", "match_id", "kickoff_utc", "media", "room_url"))
        if has_teams and has_match_meta:
            out.append(obj)
        for v in obj.values():
            if isinstance(v, (dict, list)):
                collect_match_objects(v, out)
    elif isinstance(obj, list):
        for item in obj:
            if isinstance(item, (dict, list)):
                collect_match_objects(item, out)
    return out


def parse_vn_datetime(kickoff_utc, date_vn):
    if kickoff_utc:
        try:
            dt = datetime.fromisoformat(str(kickoff_utc).replace("Z", "+00:00"))
            return dt.astimezone(VN_TZ)
        except Exception:
            pass
    if date_vn:
        try:
            return datetime.strptime(f"{str(date_vn)[:10]} 23:59", "%Y-%m-%d %H:%M").replace(tzinfo=VN_TZ)
        except Exception:
            pass
    return datetime.now(VN_TZ)


def main():
    now_vn = datetime.now(VN_TZ)
    today_str = now_vn.strftime("%Y-%m-%d")
    tomorrow_str = (now_vn + timedelta(days=1)).strftime("%Y-%m-%d")
    allowed_dates = {today_str, tomorrow_str}

    m3u_lines = [
        "#EXTM3U",
        f"#EXTM3U-UPDATED: {now_vn.strftime('%Y-%m-%d %H:%M:%S')} (GMT+7)",
    ]

    session = create_session()
    generation = ""
    raw_matches = []
    seen_ids = set()

    # 1. Tải trang chủ lấy generation và kiểm tra JSON nhúng nếu có
    try:
        home_res = fetch_get(session, BASE_URL, accept_json=False)
        print(f"Home status: {home_res.status_code}")
        m_gen = re.search(r'"generation"\s*:\s*"([a-f0-9]{32,128})"', home_res.text)
        if m_gen:
            generation = m_gen.group(1)
            print(f"Generation: {generation[:16]}...")

        for blob in extract_json_blobs_from_html(home_res.text):
            for it in collect_match_objects(blob):
                mid = str(it.get("planned_match_id") or it.get("match_id") or it.get("id") or "")
                if mid and mid not in seen_ids:
                    seen_ids.add(mid)
                    raw_matches.append(it)
    except Exception as e:
        print(f"Loi trang chu: {e}")

    # 2. Thử các endpoint calendar khác của banhdatv.live
    candidate_paths = [
        "/api/calendar/v1/bootstrap",
        "/api/calendar/v1/bootstrap?scope=home",
        "/api/calendar/v1/state",
        "/api/calendar/v1/snapshot",
    ]
    if generation:
        candidate_paths.extend([
            f"/api/calendar/v1/bootstrap?generation={generation}",
            f"/api/calendar/v1/bootstrap?scope=home&generation={generation}",
            f"/api/calendar/v1/live?scope=home&generation={generation}&after=0",
        ])

    for path in candidate_paths:
        url = f"{BASE_URL}{path}"
        try:
            res = fetch_get(session, url, accept_json=True)
            print(f"GET {url} -> {res.status_code} (len={len(res.text)})")
            if res.status_code == 200:
                data = res.json()
                found = collect_match_objects(data)
                print(f"  Tim thay {len(found)} match object.")
                for it in found:
                    mid = str(it.get("planned_match_id") or it.get("match_id") or it.get("id") or "")
                    key = mid or json.dumps(it, sort_keys=True, ensure_ascii=False)[:160]
                    if key not in seen_ids:
                        seen_ids.add(key)
                        raw_matches.append(it)
            else:
                print(f"  Body ({res.status_code}): {res.text[:200]}")
        except Exception as e:
            print(f"  Loi {url}: {e}")

    def sort_key(item):
        status = str(item.get("status") or "").lower()
        is_live = 0 if status == "live" else 1
        dt = parse_vn_datetime(item.get("kickoff_utc"), item.get("date_vn"))
        return (is_live, dt.timestamp())

    raw_matches.sort(key=sort_key)

    live_count = 0
    upcoming_count = 0

    for item in raw_matches:
        status = str(item.get("status") or "").lower()
        if status in ("finished", "ended", "ft", "cancelled", "postponed"):
            continue

        dt_vn = parse_vn_datetime(item.get("kickoff_utc"), item.get("date_vn"))
        date_vn = str(item.get("date_vn") or dt_vn.strftime("%Y-%m-%d"))[:10]

        if status != "live" and date_vn not in allowed_dates:
            continue

        media = item.get("media") if isinstance(item.get("media"), dict) else {}
        playback_path = media.get("playback_path") or item.get("playback_path") or ""

        home = item.get("home_label") or item.get("home_name") or "Home"
        away = item.get("away_label") or item.get("away_name") or "Away"
        league = item.get("competition_name") or item.get("league_name") or "Bóng đá trực tiếp"
        time_label = dt_vn.strftime("%H:%M %d/%m")

        badge_path = item.get("home_badge_url") or ""
        logo = (
            badge_path
            if str(badge_path).startswith("http")
            else (f"{BASE_URL}{badge_path}" if badge_path else "")
        )

        if playback_path:
            stream_url = str(playback_path) if str(playback_path).startswith("http") else f"{BASE_URL}{playback_path}"
            clock = (item.get("clock") or {}).get("display", "") if isinstance(item.get("clock"), dict) else ""
            score = item.get("score") if isinstance(item.get("score"), dict) else {}
            s_home = score.get("home", 0)
            s_away = score.get("away", 0)

            live_tag = f"LIVE {clock}".strip() if clock else "LIVE"
            channel_name = f"{time_label} 🔥 [{live_tag}] {home} {s_home}-{s_away} {away}"
            group_name = f"🔴 ĐANG DIỄN RA | {league}"
            live_count += 1
        else:
            stream_url = PLACEHOLDER_STREAM
            channel_name = f"{time_label} ⚽ {home} vs {away}"
            group_name = f"📅 SẮP DIỄN RA | {league}"
            upcoming_count += 1

        m3u_lines.append(f'#EXTINF:-1 tvg-logo="{logo}" group-title="{group_name}",{channel_name}')
        m3u_lines.append(stream_url)

    with open("banhdatv.m3u", "w", encoding="utf-8") as f:
        f.write("\n".join(m3u_lines))

    print(f"Hoan tat: {live_count} tran dang live + {upcoming_count} tran sap dien ra (tong raw: {len(raw_matches)}).")


if __name__ == "__main__":
    main()
    
