# Crunchyroll-Tracker
A Python command-line tool that fetches the top 5 currently popular shows on Crunchyroll, lists every episode organized by season, and displays the next scheduled air date for any currently airing series.

Features

Scrapes Crunchyroll's popular page for the current top 5 shows
Falls back to a curated list of known top simulcasts if Crunchyroll's JS-rendered page can't be parsed
Fetches full episode lists via the Jikan API (a free public MyAnimeList wrapper — no API key required)
Groups episodes by season with titles and air dates
Flags filler and recap episodes
Displays weekly broadcast schedule for currently airing shows

