import re
import requests
from datetime import datetime, timezone, timedelta

VN_TZ = timezone(timedelta(hours=7))
BASE_URL = "https://banhdatv.live"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:133.0) Gecko/20100101 Firefox/133.0",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8,en;q=0.7",
}

def get_calendar_data():
    """
    Lấy dữ liệu lịch thi đấu và link stream từ banhdatv.live.
    Tự động dò generation từ HTML trang chủ nếu API yêu cầu tham số generation.
    """
    session = requests.Session()
    session.headers.update(HEADERS)

    # Thử gọi trực tiếp API snapshot (không truyền after để lấy toàn bộ danh sách)
    api_url = f"{BASE_URL}/api/calendar/v1/live?scope=home"
    res = session.get(api_url, timeout=15)

    # Nếu API bắt buộc phải có tham số generation, lấy từ HTML trang chủ
    if res.status_code != 200 or "fixture_patches" not in res.text:
        home_html = session.get(BASE_URL, timeout=15).text
        gen_match = re.search(r'"generation"\s*:\s*"([a-f0-9]{64})"', home_html)
        if gen_match:
            generation = gen_match.group(1)
            api_url = f"{BASE_URL}/api/calendar/v1/live?scope=home&generation={generation}"
            res = session.get(api_url, timeout=15)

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
    try:
        data = get_calendar_data()
    except Exception as e:
        print(f"Lỗi khi tải dữ liệu từ banhdatv.live: {e}")
        return

    # Dữ liệu trận đấu có thể nằm ở 'fixture_patches' hoặc 'fixtures' tùy chế độ snapshot/patch
    fixtures = data.get("fixture_patches") or data.get("fixtures") or []

    m3u_lines = [
        "#EXTM3U",
        f"#EXTM3U-UPDATED: {datetime.now(VN_TZ).strftime('%Y-%m-%d %H:%M:%S')} (GMT+7)"
    ]

    count = 0
    for item in fixtures:
        media = item.get("media") or {}
        playback_path = media.get("playback_path")

        # Chỉ xuất các trận đã có link phát (.m3u8)
        if not playback_path:
            continue

        stream_url = playback_path if playback_path.startswith("http") else f"{BASE_URL}{playback_path}"

        home = item.get("home_label") or item.get("home_name") or "Home"
        away = item.get("away_label") or item.get("away_name") or "Away"
        league = item.get("competition_name") or "Bóng đá trực tiếp"
        status = item.get("status", "")
        clock = (item.get("clock") or {}).get("display", "")
        kickoff = format_kickoff(item.get("kickoff_utc"))

        # Logo đội nhà (nếu có)
        badge_path = item.get("home_badge_url") or ""
        logo = badge_path if badge_path.startswith("http") else (f"{BASE_URL}{badge_path}" if badge_path else "")

        # Hiển thị trạng thái LIVE + phút thi đấu hoặc giờ đá
        prefix = f"[LIVE {clock}]" if status == "live" and clock else (f"[LIVE]" if status == "live" else f"[{kickoff}]")
        channel_name = f"{prefix} {home} vs {away}".strip()

        m3u_lines.append(f'#EXTINF:-1 tvg-logo="{logo}" group-title="{league}",{channel_name}')
        m3u_lines.append(stream_url)
        count += 1

    with open("banhdatv.m3u", "w", encoding="utf-8") as f:
        f.write("\n".join(m3u_lines))

    print(f"Đã xuất {count} kênh trực tiếp vào file banhdatv.m3u")

if __name__ == "__main__":
    main()
