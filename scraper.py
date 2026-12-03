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


def get_calendar_data(session):
    api_url = f"{BASE_URL}/api/calendar/v1/live?scope=home"
    res = fetch_get(session, api_url)
    print(f"API status: {res.status_code}")

    if res.status_code != 200 or "fixture_patches" not in res.text:
        home_res = fetch_get(session, BASE_URL)
        print(f"Home status: {home_res.status_code}")
        gen_match = re.search(r'"generation"\s*:\s*"([a-f0-9]{64})"', home_res.text)
        if gen_match:
            generation = gen_match.group(1)
            api_url = f"{BASE_URL}/api/calendar/v1/live?scope=home&generation={generation}"
            res = fetch_get(session, api_url)
            print(f"Retry with generation status: {res.status_code}")

    res.raise_for_status()
    return res.json()


def format_kickoff(kickoff_utc):
    if not kickoff_utc:
        return ""
    try:
        dt = datetime.fromisoformat(kickoff_utc.replace("Z", "+00:00"))
        return dt.astimezone(VN_TZ).strftime("%H:%M")
    except Exception:
        return ""


def main():
    m3u_lines = [
        "#EXTM3U",
        f"#EXTM3U-UPDATED: {datetime.now(VN_TZ).strftime('%Y-%m-%d %H:%M:%S')} (GMT+7)",
    ]
    count = 0

    try:
        session = create_session()
        data = get_calendar_data(session)
        fixtures = data.get("fixture_patches") or data.get("fixtures") or []
        print(f"Tong so fixture nhan duoc: {len(fixtures)}")

        for item in fixtures:
            media = item.get("media") or {}
            playback_path = media.get("playback_path")
            if not playback_path:
                continue

            stream_url = playback_path if playback_path.startswith("http") else f"{BASE_URL}{playback_path}"
            home = item.get("home_label") or item.get("home_name") or "Home"
            away = item.get("away_label") or item.get("away_name") or "Away"
            league = item.get("competition_name") or "Bóng đá trực tiếp"
            status = item.get("status", "")
            clock = (item.get("clock") or {}).get("display", "")
            kickoff = format_kickoff(item.get("kickoff_utc"))

            badge_path = item.get("home_badge_url") or ""
            logo = badge_path if badge_path.startswith("http") else (f"{BASE_URL}{badge_path}" if badge_path else "")

            if status == "live" and clock:
                prefix = f"[LIVE {clock}]"
            elif status == "live":
                prefix = "[LIVE]"
            else:
                prefix = f"[{kickoff}]"

            channel_name = f"{prefix} {home} vs {away}".strip()
            extinf = f'#EXTINF:-1 tvg-logo="{logo}" group-title="{league}",{channel_name}'
            m3u_lines.append(extinf)
            m3u_lines.append(stream_url)
            count += 1
    except Exception as e:
        print(f"Loi khi cao du lieu: {e}")

    with open("banhdatv.m3u", "w", encoding="utf-8") as f:
        f.write("\n".join(m3u_lines))

    print(f"Da ghi banhdatv.m3u voi {count} kenh.")


if __name__ == "__main__":
    main()
    
