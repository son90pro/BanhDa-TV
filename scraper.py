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
# Link chờ hiển thị trên app IPTV cho các trận sắp diễn ra chưa mở luồng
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


def fetch_get(session, url):
    if USE_CURL_CFFI:
        return session.get(url, headers=HEADERS, timeout=25)
    return session.get(url, timeout=25)


def get_generation(session):
    """Lấy mã generation hiện tại từ trang chủ banhdatv.live."""
    try:
        res = fetch_get(session, BASE_URL)
        print(f"Home status: {res.status_code}")
        m = re.search(r'"generation"\s*:\s*"([a-f0-9]{32,128})"', res.text)
        if m:
            return m.group(1)
    except Exception as e:
        print(f"Loi lay generation: {e}")
    return ""


def fetch_matches_by_date(session, date_str, generation=""):
    """Gọi API lịch thi đấu theo từng ngày (scope=YYYY-MM-DD)."""
    urls = [f"{BASE_URL}/api/calendar/v1/live?scope={date_str}"]
    if generation:
        urls.insert(0, f"{BASE_URL}/api/calendar/v1/live?scope={date_str}&generation={generation}")

    for url in urls:
        try:
            res = fetch_get(session, url)
            print(f"GET {url} -> {res.status_code} (len={len(res.text)})")
            if res.status_code == 200:
                data = res.json()
                fixtures = data.get("fixture_patches") or data.get("fixtures") or []
                if fixtures:
                    return fixtures
        except Exception as e:
            print(f"Loi goi {url}: {e}")
    return []


def parse_vn_datetime(kickoff_utc, date_vn):
    if kickoff_utc:
        try:
            dt = datetime.fromisoformat(kickoff_utc.replace("Z", "+00:00"))
            return dt.astimezone(VN_TZ)
        except Exception:
            pass
    if date_vn:
        try:
            return datetime.strptime(f"{date_vn} 23:59", "%Y-%m-%d %H:%M").replace(tzinfo=VN_TZ)
        except Exception:
            pass
    return datetime.now(VN_TZ)


def main():
    now_vn = datetime.now(VN_TZ)
    today_str = now_vn.strftime("%Y-%m-%d")
    tomorrow_str = (now_vn + timedelta(days=1)).strftime("%Y-%m-%d")

    m3u_lines = [
        "#EXTM3U",
        f"#EXTM3U-UPDATED: {now_vn.strftime('%Y-%m-%d %H:%M:%S')} (GMT+7)",
    ]

    session = create_session()
    generation = get_generation(session)
    print(f"Generation: {generation[:16]}..." if generation else "Khong tim thay generation")

    raw_matches = []
    seen_ids = set()

    for d_str in (today_str, tomorrow_str):
        items = fetch_matches_by_date(session, d_str, generation)
        print(f"Ngay {d_str}: nhan {len(items)} tran.")
        for it in items:
            mid = str(it.get("planned_match_id") or it.get("id") or "")
            if mid and mid not in seen_ids:
                seen_ids.add(mid)
                raw_matches.append(it)

    # Sắp xếp ưu tiên trận đang LIVE lên đầu, sau đó theo giờ đá tăng dần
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
        # Bỏ qua các trận đã kết thúc (finished)
        if status in ("finished", "ended", "ft", "cancelled", "postponed"):
            continue

        media = item.get("media") if isinstance(item.get("media"), dict) else {}
        playback_path = media.get("playback_path") or ""

        home = item.get("home_label") or item.get("home_name") or "Home"
        away = item.get("away_label") or item.get("away_name") or "Away"
        league = item.get("competition_name") or "Bóng đá trực tiếp"

        dt_vn = parse_vn_datetime(item.get("kickoff_utc"), item.get("date_vn"))
        time_label = dt_vn.strftime("%H:%M %d/%m")

        badge_path = item.get("home_badge_url") or ""
        logo = (
            badge_path
            if badge_path.startswith("http")
            else (f"{BASE_URL}{badge_path}" if badge_path else "")
        )

        if playback_path:
            stream_url = playback_path if playback_path.startswith("http") else f"{BASE_URL}{playback_path}"
            clock = (item.get("clock") or {}).get("display", "") if isinstance(item.get("clock"), dict) else ""
            score = item.get("score") if isinstance(item.get("score"), dict) else {}
            s_home = score.get("home", 0)
            s_away = score.get("away", 0)

            live_tag = f"LIVE {clock}".strip() if clock else "LIVE"
            channel_name = f"{time_label} 🔥 [{live_tag}] {home} {s_home}-{s_away} {away}"
            group_name = f"🔴 ĐANG DIỄN RA | {league}"
            live_count += 1
        else:
            # Trận sắp diễn ra trong hôm nay hoặc ngày mai
            stream_url = PLACEHOLDER_STREAM
            channel_name = f"{time_label} ⚽ {home} vs {away}"
            group_name = f"📅 SẮP DIỄN RA | {league}"
            upcoming_count += 1

        m3u_lines.append(f'#EXTINF:-1 tvg-logo="{logo}" group-title="{group_name}",{channel_name}')
        m3u_lines.append(stream_url)

    with open("banhdatv.m3u", "w", encoding="utf-8") as f:
        f.write("\n".join(m3u_lines))

    print(f"Hoan tat: {live_count} tran dang live + {upcoming_count} tran sap dien ra.")


if __name__ == "__main__":
    main()
    
