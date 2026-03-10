"""
crunchyroll_tracker.py
----------------------
Pulls the top 5 currently airing shows on Crunchyroll, lists all their
episodes by season, and shows when the next episode is scheduled.

Data sources:
  - Crunchyroll popular page  → top show titles
  - Jikan API (jikan.moe)     → episode lists, air dates, schedule
    (Jikan is a free, public MyAnimeList wrapper — no API key needed)

Install dependencies:
    pip install requests beautifulsoup4
"""

import requests
from bs4 import BeautifulSoup
from datetime import datetime, timezone
import time
import sys

# ── Config ────────────────────────────────────────────────────────────────────
CRUNCHYROLL_URL = "https://www.crunchyroll.com/videos/popular"
JIKAN_BASE      = "https://api.jikan.moe/v4"
HEADERS         = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/122.0.0.0 Safari/537.36"
    )
}
TOP_N = 5


# ── Crunchyroll scraper ───────────────────────────────────────────────────────
def get_top_crunchyroll_shows(n: int = TOP_N) -> list[str]:
    """
    Scrapes Crunchyroll's popular page for show titles.
    Returns a list of up to n title strings.
    """
    print("📡 Fetching top shows from Crunchyroll...")
    try:
        resp = requests.get(CRUNCHYROLL_URL, headers=HEADERS, timeout=10)
        resp.raise_for_status()
    except requests.RequestException as e:
        print(f"  ⚠️  Could not reach Crunchyroll ({e}). Using fallback list.")
        return get_fallback_titles()

    soup = BeautifulSoup(resp.text, "html.parser")

    # Crunchyroll renders content client-side via React, so the raw HTML
    # often won't contain show cards. We try a few selector strategies.
    titles = []

    # Strategy 1: <h4> / <h3> inside list cards
    for tag in soup.find_all(["h4", "h3", "a"], limit=100):
        text = tag.get_text(strip=True)
        if text and len(text) > 2 and text not in titles:
            # Filter out nav labels, generic strings
            if not any(skip in text.lower() for skip in [
                "crunchyroll", "sign in", "log in", "browse", "news",
                "manga", "store", "premium", "account", "queue"
            ]):
                titles.append(text)
        if len(titles) >= n:
            break

    if len(titles) >= 3:
        print(f"  ✅ Found {len(titles[:n])} titles from Crunchyroll page.\n")
        return titles[:n]

    # Strategy 2: Crunchyroll blocked or JS-rendered — use fallback
    print("  ℹ️  Crunchyroll page is JS-rendered (no static content found).")
    print("     Using known current top titles as fallback.\n")
    return get_fallback_titles()


def get_fallback_titles() -> list[str]:
    """
    Hardcoded fallback of currently popular Crunchyroll simulcasts.
    Update this list seasonally if needed.
    """
    return [
        "Solo Leveling",
        "Frieren: Beyond Journey's End",
        "Demon Slayer: Kimetsu no Yaiba",
        "Jujutsu Kaisen",
        "One Piece",
    ]


# ── Jikan API helpers ─────────────────────────────────────────────────────────
def jikan_get(endpoint: str, params: dict = None) -> dict | None:
    """
    Makes a GET request to the Jikan API.
    Handles rate limiting (3 requests/sec, 60/min) with automatic retry.
    """
    url = f"{JIKAN_BASE}/{endpoint}"
    for attempt in range(3):
        try:
            resp = requests.get(url, params=params, timeout=10)
            if resp.status_code == 429:
                wait = 2 ** attempt
                print(f"    ⏳ Rate limited — waiting {wait}s...")
                time.sleep(wait)
                continue
            resp.raise_for_status()
            return resp.json()
        except requests.RequestException as e:
            print(f"    ⚠️  Jikan request failed: {e}")
            time.sleep(1)
    return None


def search_anime(title: str) -> dict | None:
    """Searches Jikan for an anime by title, returns best match."""
    data = jikan_get("anime", params={"q": title, "limit": 5})
    if not data or not data.get("data"):
        return None

    # Prefer exact or close match
    results = data["data"]
    title_lower = title.lower()
    for anime in results:
        if anime.get("title", "").lower() == title_lower:
            return anime
    # Fall back to first result
    return results[0]


def get_episodes_by_season(mal_id: int) -> dict[int, list[dict]]:
    """
    Fetches all episodes for a given MAL ID, grouped by season number.
    Returns: { season_number: [episode_dict, ...], ... }
    """
    seasons: dict[int, list[dict]] = {}
    page = 1

    while True:
        data = jikan_get(f"anime/{mal_id}/episodes", params={"page": page})
        if not data or not data.get("data"):
            break

        for ep in data["data"]:
            season = ep.get("mal_id")  # episode number used as fallback
            filler  = ep.get("filler", False)
            recap   = ep.get("recap", False)
            ep_info = {
                "episode":   ep.get("mal_id"),
                "title":     ep.get("title") or ep.get("title_romanji") or "TBA",
                "aired":     ep.get("aired"),
                "filler":    filler,
                "recap":     recap,
            }
            # Jikan doesn't separate seasons directly; we use the season
            # field if available, otherwise group into blocks of 12-13
            ep_season = ep.get("season") or _guess_season(ep.get("mal_id", 1))
            seasons.setdefault(ep_season, []).append(ep_info)

        # Check if there are more pages
        pagination = data.get("pagination", {})
        if not pagination.get("has_next_page", False):
            break
        page += 1
        time.sleep(0.4)  # respect rate limits

    return seasons


def _guess_season(episode_num: int, eps_per_season: int = 13) -> int:
    """Rough season estimation when the API doesn't provide season data."""
    return max(1, (episode_num - 1) // eps_per_season + 1)


def get_next_episode(mal_id: int) -> dict | None:
    """Fetches the next scheduled episode from Jikan if available."""
    data = jikan_get(f"anime/{mal_id}")
    if not data or not data.get("data"):
        return None

    anime = data["data"]
    broadcast = anime.get("broadcast", {})
    status    = anime.get("status", "")
    airing    = anime.get("airing", False)

    if not airing:
        return None

    # Jikan v4: broadcast contains day/time for weekly airings
    day   = broadcast.get("day")
    btime = broadcast.get("time")
    tz    = broadcast.get("timezone", "Asia/Tokyo")

    if day and btime:
        return {
            "day":      day,
            "time":     btime,
            "timezone": tz,
            "status":   status,
        }
    return {"status": status, "day": "Schedule TBA"}


# ── Display helpers ───────────────────────────────────────────────────────────
def format_date(date_str: str | None) -> str:
    if not date_str:
        return "TBA"
    try:
        dt = datetime.fromisoformat(date_str.replace("Z", "+00:00"))
        return dt.strftime("%b %d, %Y")
    except (ValueError, AttributeError):
        return date_str[:10] if date_str else "TBA"


def print_show(rank: int, title: str, anime: dict, seasons: dict, next_ep: dict | None):
    """Pretty-prints all info for one show."""
    mal_url   = f"https://myanimelist.net/anime/{anime.get('mal_id')}"
    score     = anime.get("score") or "N/A"
    status    = anime.get("status", "Unknown")
    ep_count  = anime.get("episodes") or "?"

    print("=" * 65)
    print(f"  #{rank}  {title.upper()}")
    print(f"       MAL Score: {score}  |  Status: {status}  |  Total Episodes: {ep_count}")
    print(f"       {mal_url}")
    print("=" * 65)

    if not seasons:
        print("  No episode data available.\n")
        return

    for season_num in sorted(seasons.keys()):
        eps = seasons[season_num]
        print(f"\n  📺 Season {season_num}  ({len(eps)} episode{'s' if len(eps) != 1 else ''})")
        print(f"  {'Ep':<5} {'Title':<42} {'Aired':<14} {'Note'}")
        print(f"  {'-'*4} {'-'*41} {'-'*13} {'-'*8}")

        for ep in eps:
            ep_num  = str(ep["episode"]).zfill(3)
            ep_title = ep["title"][:40] if ep["title"] else "TBA"
            aired   = format_date(ep["aired"])
            note    = ""
            if ep["filler"]:
                note = "FILLER"
            elif ep["recap"]:
                note = "RECAP"
            print(f"  {ep_num:<5} {ep_title:<42} {aired:<14} {note}")

    print()
    if next_ep:
        if next_ep.get("day") and next_ep["day"] != "Schedule TBA":
            print(f"  🗓️  Next Episode: Every {next_ep['day']} at {next_ep.get('time', '?')} ({next_ep.get('timezone', 'JST')})")
        else:
            print(f"  🗓️  Next Episode: {next_ep.get('day', 'TBA')}")
    else:
        print("  ✅  Series complete — no upcoming episodes.")
    print()


# ── Main ──────────────────────────────────────────────────────────────────────
def main():
    print("\n🎌 CRUNCHYROLL TOP SHOWS — Episode Tracker")
    print("   Data: Crunchyroll (titles) + Jikan/MyAnimeList (episodes)\n")

    titles = get_top_crunchyroll_shows(TOP_N)

    print(f"Top {TOP_N} shows found:")
    for i, t in enumerate(titles, 1):
        print(f"  {i}. {t}")
    print()

    for rank, title in enumerate(titles, 1):
        print(f"🔍 [{rank}/{TOP_N}] Searching for: {title}")

        anime = search_anime(title)
        if not anime:
            print(f"  ❌ Could not find '{title}' on MyAnimeList. Skipping.\n")
            continue

        mal_id     = anime["mal_id"]
        found_name = anime.get("title", title)
        print(f"  ✅ Found: {found_name} (MAL ID: {mal_id})")

        print(f"  📋 Fetching episodes...")
        seasons = get_episodes_by_season(mal_id)
        total   = sum(len(v) for v in seasons.values())
        print(f"  📋 {total} episode(s) across {len(seasons)} season(s) retrieved.")

        print(f"  📅 Checking next episode schedule...")
        next_ep = get_next_episode(mal_id)

        print_show(rank, found_name, anime, seasons, next_ep)

        # Jikan rate limit: be polite between shows
        if rank < len(titles):
            time.sleep(1)

    print("Done! ✨\n")


if __name__ == "__main__":
    main()
