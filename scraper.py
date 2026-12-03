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
        return session.get(url, headers=HEADERS, timeout=20)
    return session.get(url, timeout=20)


def get_target_dates():
    now_vn = datetime.now(VN_TZ)
    today_str = now_vn.strftime("%Y-%m-%d")
    tomorrow_str = (now_vn + timedelta(days=1)).strftime("%Y-%m-%d")
    return {today_str, tomorrow_str}


def extract_fixtures_recursive(obj, found=None):
    """Dò tìm mọi danh sách trận đấu trong cấu trúc JSON bất kỳ."""
    if found is None:
        found = []

    if isinstance(obj, dict):
        for key in ("fixture_patches", "fixtures", "matches", "items", "list"):
            val = obj.get(key)
            if isinstance(val, list) and val and isinstance(val[0], dict):
                found.extend(val)
        for v in obj.values():
            if isinstance(v, (dict, list)):
                extract_fixtures_recursive(v, found)
    elif isinstance(obj, list):
        for item in obj:
            if isinstance(item, (dict, list)):
                extract_fixtures_recursive(item, found)

    return found


def extract_stream_url(item):
    """Tìm link stream (.m3u8 / .flv / http) trong object trận đấu."""
    media = item.get("media")
    if isinstance(media, dict):
        for k in ("playback_path", "stream_url", "hls_url", "m3u8_url", "url", "play_url"):
            val = media.get(k)
            if isinstance(val, str) and val.strip():
                return val.strip() if val.startswith("http") else f"{BASE_URL}{val.strip()}"

    for k in ("playback_path", "stream_url", "hls_url", "m3u8_url", "play_url"):
        val = item.get(k)
        if isinstance(val, str) and val.strip():
            return val.strip() if val.startswith("http") else f"{BASE_URL}{val.strip()}"

    return ""


def parse_vn_datetime(item):
    """Trả về datetime theo GMT+7 nếu có kickoff_utc hoặc match_time."""
    kickoff_utc = item.get("kickoff_utc") or item.get("start_time_utc") or item.get("kickoff")
    if isinstance(kickoff_utc, str) and kickoff_utc.strip():
        try:
            dt = datetime.fromisoformat(kickoff_utc.replace("Z", "+00:00"))
            return dt.astimezone(VN_TZ)
        except Exception:
            pass

    ts = item.get("match_time") or item.get("timestamp")
    if isinstance(ts, (int, float)) and ts > 0:
        try:
            return datetime.fromtimestamp(ts, VN_TZ)
        except Exception:
            pass

    return None


def is_today_or_tomorrow(item, target_dates, dt_vn):
    date_vn = item.get("date_vn") or item.get("match_date")
    if isinstance(date_vn, str) and date_vn[:10] in target_dates:
        return True
    if dt_vn and dt_vn.strftime("%Y-%m-%d") in target_dates:
        return True
    # Nếu trận đang live thì luôn giữ lại
    status = str(item.get("status") or "").lower()
    if status in ("live", "in_progress", "playing", "1st_half", "2nd_half"):
        return True
    return False


def fetch_all_candidate_fixtures(session):
    endpoints = [
        f"{BASE_URL}/api/calendar/v1/live?scope=home",
        f"{BASE_URL}/api/calendar/v1/bootstrap?scope=home",
        f"{BASE_URL}/api/calendar/v1/fixtures",
    ]

    # Thử lấy generation từ trang chủ để gọi thêm endpoint có generation
    try:
        home_res = fetch_get(session, BASE_URL)
        print(f"Home status: {home_res.status_code}")
        gen_match = re.search(r'"generation"\s*:\s*"([a-f0-9]{32,128})"', home_res.text)
        if gen_match:
            gen = gen_match.group(1)
            endpoints.append(f"{BASE_URL}/api/calendar/v1/live?scope=home&generation={gen}")
            endpoints.append(f"{BASE_URL}/api/calendar/v1/bootstrap?scope=home&generation={gen}")
    except Exception as e:
        print(f"Loi khi tai trang chu: {e}")

    all_fixtures = []
    seen_ids = set()

    for url in endpoints:
        try:
            res = fetch_get(session, url)
            print(f"GET {url} -> {res.status_code}")
            if res.status_code != 200:
                continue

            data = res.json()
            raw_list = extract_fixtures_recursive(data)
            print(f"  Tim thay {len(raw_list)} item tu endpoint nay.")

            for item in raw_list:
                uid = str(
                    item.get("planned_match_id")
                    or item.get("match_id")
                    or item.get("id")
                    or json.dumps(item, sort_keys=True, ensure_ascii=False)[:120]
                )
                if uid not in seen_ids:
                    seen_ids.add(uid)
                    all_fixtures.append(item)
        except Exception as e:
            print(f"  Loi endpoint {url}: {e}")

    return all_fixtures


def main():
    now_vn = datetime.now(VN_TZ)
    target_dates = get_target_dates()
    print(f"Ngay muc tieu (GMT+7): {sorted(target_dates)}")

    m3u_lines = [
        "#EXTM3U",
        f"#EXTM3U-UPDATED: {now_vn.strftime('%Y-%m-%d %H:%M:%S')} (GMT+7)",
    ]

    count = 0
    total_raw = 0
    matched_dates = 0

    try:
        session = create_session()
        fixtures = fetch_all_candidate_fixtures(session)
        total_raw = len(fixtures)

        # Sắp xếp theo thời gian đá nếu có
        def sort_key(x):
            dt = parse_vn_datetime(x)
            return dt.timestamp() if dt else float("inf")

        fixtures.sort(key=sort_key)

        for item in fixtures:
            dt_vn = parse_vn_datetime(item)
            if not is_today_or_tomorrow(item, target_dates, dt_vn):
                continue

            matched_dates += 1
            stream_url = extract_stream_url(item)
            if not stream_url:
                continue

            home = item.get("home_label") or item.get("home_name") or "Home"
            away = item.get("away_label") or item.get("away_name") or "Away"
            league = item.get("competition_name") or item.get("league_name") or "Bóng đá trực tiếp"

            status = str(item.get("status") or "").lower()
            clock = (item.get("clock") or {}).get("display", "") if isinstance(item.get("clock"), dict) else ""

            time_part = dt_vn.strftime("%H:%M %d/%m") if dt_vn else ""
            if status == "live":
                tag = f"LIVE {clock}".strip() if clock else "LIVE"
                title = f"{time_part} [{tag}] {home} vs {away}".strip()
            else:
                title = f"{time_part} {home} vs {away}".strip()

            badge_path = item.get("home_badge_url") or ""
            logo = (
                badge_path
                if badge_path.startswith("http")
                else (f"{BASE_URL}{badge_path}" if badge_path else "")
            )

            m3u_lines.append(f'#EXTINF:-1 tvg-logo="{logo}" group-title="{league}",{title}')
            m3u_lines.append(stream_url)
            count += 1

    except Exception as e:
        print(f"Loi tong khi chay scraper: {e}")

    with open("banhdatv.m3u", "w", encoding="utf-8") as f:
        f.write("\n".join(m3u_lines))

    print(f"Tong item quet duoc: {total_raw} | Dung ngay hom nay/ngay mai: {matched_dates} | Co link stream: {count}")


if __name__ == "__main__":
    main()
    
