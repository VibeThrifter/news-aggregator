"""Op X (Story 14.50), fase 0: wat staat op X (en Bluesky) over een nieuwsitem dat in geen artikel staat?

Zonder backend. Per nieuwsitem met een samenvatting:
1. Grok zoekt op X (`x_search`) en geeft links terug, of Google doet dat gratis (`--search google`:
   `site:x.com` in de Playwright-browser, `backend/app/services/x_web_search.py`); Bluesky
   wordt gratis doorzocht met zijn eigen zoekfunctie (`backend/app/services/bluesky_search.py`),
   Mastodon op hashtags (`backend/app/services/mastodon_search.py`; `--search geen`: niet op X).
2. Elk bericht wordt zelf opgehaald (tekst, schrijver, tijd); wat niet bestaat of buiten het venster valt, vervalt.
3. Haiku (Claude Code CLI) oordeelt per item: zelfde nieuws, en wat staat hier dat in geen artikel staat?

Antwoorden van Grok worden per item bewaard in `data/x-pilot/`, dus opnieuw draaien kost niets.

    PYTHONPATH=. .venv/bin/python scripts/measure_x_sources.py --events 11682,13036 --budget 1.0
    PYTHONPATH=. .venv/bin/python scripts/measure_x_sources.py --since 2026-12-05 --budget 3.5
    PYTHONPATH=. .venv/bin/python scripts/measure_x_sources.py --events 11682,13036 --search google
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import asyncio

import asyncpg
import requests
import yaml
from dotenv import load_dotenv

from backend.app.services.bluesky_search import BlueskySearchError, search_bluesky_posts
from backend.app.services.mastodon_search import MastodonSearchError, search_mastodon_posts
from backend.app.services.x_sources import OTHER_NEWS_SITES
from backend.app.services.x_web_search import SearchBlockedError, search_x_posts

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "x-pilot"
TICKS_PER_USD = 1e10
MAX_POSTS = 8
STATUS = re.compile(r"https://(?:x|twitter)\.com/([A-Za-z0-9_]+)/status/(\d+)")

SEARCH_PROMPT = """Je zoekt op X naar posts over één nieuwsfeit. Je levert kandidaten; een ander beoordeelt ze daarna.

Het nieuws: {title}
Eerste artikel: {first}
Outlets die erover schreven: {outlets}

Wat de artikelen samen melden:
{summary}

Zoek posts uit de dagen rond dit nieuws, in het Nederlands of van direct betrokkenen in een andere taal, met
inhoud: een betrokkene, ooggetuige, deskundige, politicus, organisatie of officiële instantie (politie,
gemeente, ministerie, OM, rechtbank) die er zelf iets over zegt, een document, beeld of cijfer, of iemand die
met onderbouwing iets tegenspreekt. Posts die iets brengen dat hierboven niet staat gaan voor.

Niet: accounts van kranten, omroepen en nieuwssites, posts die alleen een artikel doorsturen, retweets,
scheldpartijen en meningen van één regel.

Doe hoogstens drie zoekopdrachten op posts (x_keyword_search of x_semantic_search, elk hoogstens 10 posts).
Zoek geen accounts op (geen x_user_search).

Geef de {max_posts} beste posts die je vond; geef alleen niets als geen enkele post over dit nieuws gaat.
Per post één regel, precies zo:
https://x.com/<account>/status/<id> | <één zin: wat zegt of toont deze post>
Geen andere tekst."""

WIDE_PROMPT = """Je zoekt op X naar posts over één nieuwsfeit. Je kiest niet: een ander beoordeelt alles wat je vindt.

Het nieuws: {title}
Eerste artikel: {first}
Waar het over gaat: {summary}

Doe twee zoekopdrachten op posts (x_keyword_search of x_semantic_search, elk hoogstens 10 posts), met
verschillende woorden. Zoek geen accounts op (geen x_user_search).

Geef daarna ALLE posts die je vond en die over dit nieuws gaan, ook meningen, ook als je ze zwak vindt.
Laat alleen weg: accounts van kranten, omroepen en nieuwssites, en posts over iets anders.
Per post één regel, precies zo, en geen andere tekst:
https://x.com/<account>/status/<id>"""

VERDICT_PROMPT = """Je beoordeelt berichten van sociale media bij één nieuwsfeit. Het doel is een zo pluriform mogelijk beeld
van het nieuws: wat ontbreekt er in de artikelen dat dit bericht wel geeft?

Het nieuws: {title}

Wat de artikelen samen melden, met onder "Wie vindt wat?" de meningen die er al in staan:
{summary}

De berichten:
{posts}

Geef per bericht eerst in één zin wat het bericht zegt, dan het oordeel. Soorten:
- invalshoek: een kijk op dit nieuws die in de samenvatting bij niemand staat (een ander belang, een andere
  groep, een ander land, een andere uitleg of kritiek), met een argument of reden erbij. Dezelfde mening als
  iemand in de samenvatting, in andere woorden, is geen nieuwe invalshoek;
- stem: een betrokkene, ooggetuige, deskundige of organisatie die in de samenvatting niet aan het woord komt
  en zelf iets over het nieuws zegt;
- feit: een document, beeld, cijfer of detail van het verloop dat niet in de samenvatting staat;
- weerspreking: spreekt met onderbouwing iets tegen dat in de samenvatting als feit staat;
- officieel: een officiële instantie meldt zelf iets dat niet in de samenvatting staat;
- niets: ander nieuws, staat al in de samenvatting, een mening zonder argument, schelden, spot, een
  doorgestuurd artikel, een navertelling van wat iemand elders zei.

Altijd "niets":
- een account dat koppen of nieuws doorgeeft (een nieuwsbot, een nieuwssite, een verzamelaar);
- wat pas na dit nieuws gebeurde (een latere ontwikkeling, een uitslag, een vervolg): dat is ander nieuws;
- een navertelling van wat er gebeurde of van wat iemand elders zei, met alleen een oordeel erbij;
- een vermoeden of beschuldiging over een persoon zonder dat het bericht zegt waar het op steunt;
- een bericht dat je alleen kunt plaatsen door te raden over welk land, welke partij of welke persoon het gaat.

Raad niet wie de schrijver is. Je weet alleen de naam en het account: schrijf geen functie, partij of land
toe die er niet bij staat, ook niet als de naam je bekend voorkomt. Gaat het bericht over een ander land dan
Nederland, zeg dat dan in "voegt_toe".

Bij twijfel "niets". Een schrijver die in de samenvatting al aan het woord komt is "niets", behalve als het
bericht iets geeft dat de samenvatting van hem niet heeft.

"schrijver" is wat je uit naam en account kunt opmaken: "persoon" (een eigen naam), "organisatie",
"instantie" (overheid) of "anoniem" (een schuilnaam of een account zonder herkenbare naam).

Antwoord alleen met JSON, een lijst met voor elk bericht:
{{"nr": 1, "zegt": "...", "zelfde_nieuws": true, "soort": "invalshoek", "schrijver": "persoon", "voegt_toe": "één zin: wat dit toevoegt aan het beeld, of leeg"}}"""


async def load_events(ids: list[int] | None, since: str | None) -> tuple[list[dict], set[str]]:
    conn = await asyncpg.connect(os.environ["DATABASE_URL"].replace("+asyncpg", ""))
    try:
        rows = await conn.fetch(
            """
            select e.id, e.title, i.summary,
                   (select min(a.published_at) from event_articles ea join articles a on a.id = ea.article_id
                     where ea.event_id = e.id) as first,
                   (select array_agg(distinct a.source_name) from event_articles ea
                      join articles a on a.id = ea.article_id
                     where ea.event_id = e.id and not coalesce(a.is_international, false)) as outlets,
                   (select array_agg(distinct a.url) from event_articles ea
                      join articles a on a.id = ea.article_id where ea.event_id = e.id) as urls,
                   (select array_agg(distinct a.title) from event_articles ea
                      join articles a on a.id = ea.article_id
                     where ea.event_id = e.id and not coalesce(a.is_international, false)) as headlines
              from events e
              join lateral (select * from llm_insights where event_id = e.id
                             order by generated_at desc limit 1) i on true
             where ($1::int[] is not null and e.id = any($1::int[]))
                or ($1::int[] is null and i.generated_at >= $2::date)
             order by e.id
            """,
            ids,
            datetime.strptime(since or "2100-01-01", "%Y-%m-%d").date(),
        )
        feeds = await conn.fetch("select feed_url from news_sources where feed_url is not null")
        # Every site an article came from lately (also outlets without a feed, found by Google News)
        recent = await conn.fetch(
            "select distinct split_part(split_part(url, '://', 2), '/', 1) as host from articles"
            " where published_at > now() - interval '60 days'"
        )
    finally:
        await conn.close()
    events = [dict(row) for row in rows if row["summary"] and row["first"]]
    # A source of the reader before its first poll (NRC on 2026-12-08) has no row in news_sources yet
    profiles = yaml.safe_load((ROOT / "source_profiles.yaml").read_text()).get("sources") or {}
    news = {site(row["feed_url"]) for row in feeds}
    news |= {site(profile.get("feed_url") or "") for profile in profiles.values()}
    news |= {site(f"https://{row['host']}/") for row in recent if row["host"]}
    return events, news


def grok_search(event: dict, model: str, key: str, wide: bool = False) -> dict:
    """One x_search call; the raw answer is kept on disk so a rerun is free."""

    cache = OUT / f"grok-{'wide-' if wide else ''}{event['id']}.json"
    if cache.exists():
        return json.loads(cache.read_text())
    first = event["first"]
    if wide:
        prompt = WIDE_PROMPT.format(
            title=event["title"], first=first.strftime("%Y-%m-%d %H:%M"), summary=event["summary"][:700]
        )
    else:
        prompt = SEARCH_PROMPT.format(
            title=event["title"],
            first=first.strftime("%Y-%m-%d %H:%M"),
            outlets=", ".join(event["outlets"] or []),
            summary=event["summary"][:6000],
            max_posts=MAX_POSTS,
        )
    body = {
        "model": model,
        "input": [{"role": "user", "content": prompt}],
        "tools": [
            {
                "type": "x_search",
                "from_date": (first - timedelta(days=1)).strftime("%Y-%m-%d"),
                "to_date": (first + timedelta(days=3)).strftime("%Y-%m-%d"),
            }
        ],
    }
    response = requests.post(
        "https://api.x.ai/v1/responses",
        headers={"Authorization": f"Bearer {key}"},
        json=body,
        timeout=300,
    )
    response.raise_for_status()
    data = response.json()
    text = "".join(
        part.get("text", "")
        for item in data.get("output", [])
        if item.get("type") == "message"
        for part in item.get("content", [])
    )
    usage = data.get("usage", {})
    result = {
        "text": text,
        "usd": usage.get("cost_in_usd_ticks", 0) / TICKS_PER_USD,
        "tools": usage.get("server_side_tool_usage_details", {}),
        "tokens": [usage.get("input_tokens"), usage.get("output_tokens")],
        "calls": [
            item.get("name") for item in data.get("output", []) if item.get("type") == "custom_tool_call"
        ],
    }
    cache.write_text(json.dumps(result, ensure_ascii=False, indent=1))
    result["fresh"] = True
    return result


def google_search(event: dict) -> dict:
    """Free: the posts Google lists for this news; kept on disk like Grok's answer."""

    cache = OUT / f"google-{event['id']}.json"
    if cache.exists():
        return json.loads(cache.read_text())
    found = asyncio.run(
        search_x_posts(event["title"], event["first"], headlines=event.get("headlines") or ())
    )
    result = {
        "text": "\n".join(f"{post.url} | " for post in found),
        "usd": 0.0,
        "tools": {},
        "calls": sorted({post.query for post in found}),
    }
    cache.write_text(json.dumps(result, ensure_ascii=False, indent=1))
    return result


def read_tweet(tweet_id: str) -> dict | None:
    """The tweet as X's embed service gives it; None when it does not exist (or the service is down)."""

    try:
        response = requests.get(
            "https://cdn.syndication.twimg.com/tweet-result",
            params={"id": tweet_id, "token": "a"},
            timeout=20,
        )
        data = response.json() if response.status_code == 200 else None
    except (requests.RequestException, ValueError):
        return None
    if not data or data.get("__typename") != "Tweet":
        return None
    user = data.get("user", {})
    return {
        "platform": "X",
        "url": f"https://x.com/{user.get('screen_name')}/status/{tweet_id}",
        "handle": user.get("screen_name"),
        "name": user.get("name"),
        "at": datetime.fromisoformat(data["created_at"].replace("Z", "+00:00")),
        "text": data.get("text", ""),
        "reply_to": data.get("in_reply_to_screen_name"),
        "links": [u.get("expanded_url", "") for u in data.get("entities", {}).get("urls", [])],
        "likes": data.get("favorite_count"),
    }


def bluesky_search(event: dict, news_sites: set[str]) -> list[dict]:
    """Free: Bluesky's own search, best first; a failed search is said, never read as no posts."""

    try:
        found = asyncio.run(
            search_bluesky_posts(event["title"], event["first"], news_sites=news_sites)
        )
    except BlueskySearchError as exc:
        print(f"{event['id']}: Bluesky faalde: {exc}")
        return []
    return [
        {
            "platform": "Bluesky",
            "url": post.url,
            "handle": post.handle,
            "name": post.name,
            "at": post.at,
            "text": post.text,
            "reply_to": None,
            "links": list(post.links),
            "likes": post.likes,
            "query": post.query,
        }
        for post in found
    ]


def mastodon_search(event: dict, news_sites: set[str]) -> list[dict]:
    """Free: hashtag timelines on Mastodon, best first; a failure is said, never read as no posts."""

    try:
        found = asyncio.run(
            search_mastodon_posts(event["title"], event["first"], news_sites=news_sites)
        )
    except MastodonSearchError as exc:
        print(f"{event['id']}: Mastodon faalde: {exc}")
        return []
    return [
        {
            "platform": "Mastodon",
            "url": post.url,
            "handle": post.handle,
            "name": post.name or post.handle,
            "at": post.at,
            "text": post.text,
            "reply_to": None,
            "links": list(post.links),
            "likes": post.likes,
            "query": post.query,
        }
        for post in found
    ]


def site(url: str) -> str:
    labels = (urlsplit(url).hostname or "").lower().split(".")
    # bbc.co.uk, abc.net.au: the site is three labels
    keep = 3 if len(labels) > 2 and labels[-2] in {"co", "com", "net", "org", "gov", "ac"} else 2
    return ".".join(labels[-keep:])


def drop_reason(post: dict, event: dict, news_sites: set[str]) -> str | None:
    first = event["first"]
    if first.tzinfo is None:
        first = first.replace(tzinfo=timezone.utc)
    if not (first - timedelta(days=1) <= post["at"] <= first + timedelta(days=4)):
        return "buiten het venster"
    if post["text"].startswith("RT @"):
        return "retweet"
    if any(site(link) in news_sites for link in post["links"]):
        return "stuurt een artikel door"
    return None


def haiku_verdict(event: dict, posts: list[dict]) -> list[dict]:
    listing = "\n\n".join(
        f"[{n}] {p['platform']}, {p['name']} (@{p['handle']}), {p['at']:%Y-%m-%d %H:%M}"
        + (f", antwoord aan @{p['reply_to']}" if p["reply_to"] else "")
        + f":\n{p['text']}"
        for n, p in enumerate(posts, 1)
    )
    prompt = VERDICT_PROMPT.format(title=event["title"], summary=event["summary"], posts=listing)
    with tempfile.TemporaryDirectory() as workdir:
        run = subprocess.run(
            ["claude", "-p", "--model", "haiku", "--effort", "medium"],
            input=prompt,
            capture_output=True,
            text=True,
            cwd=workdir,
            timeout=600,
        )
    match = re.search(r"\[.*\]", run.stdout, re.S)
    if not match:
        return []
    try:
        return json.loads(match.group(0))
    except ValueError:
        return []


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--events", help="event ids, comma separated")
    parser.add_argument("--since", help="events whose newest analysis is from this date on")
    parser.add_argument("--model", default="grok-4.3")
    parser.add_argument("--budget", type=float, default=1.0, help="stop asking Grok above this many dollars")
    parser.add_argument("--no-bluesky", action="store_true")
    parser.add_argument("--no-mastodon", action="store_true")
    parser.add_argument(
        "--search",
        choices=("grok", "google", "geen"),
        default="grok",
        help="google = gratis, via site:x.com; geen = niet op X zoeken (alleen Bluesky en Mastodon)",
    )
    parser.add_argument("--wide", action="store_true", help="Grok gives every post it found; fewer searches")
    args = parser.parse_args()

    load_dotenv(ROOT / ".env")
    free = args.search in ("google", "geen")
    key = "" if free else os.environ["XAI_API_KEY"]
    if args.search == "geen" and args.no_bluesky and args.no_mastodon:
        parser.error("--search geen met --no-bluesky en --no-mastodon zoekt nergens")
    OUT.mkdir(parents=True, exist_ok=True)
    ids = [int(x) for x in args.events.split(",")] if args.events else None
    events, news_sites = asyncio.run(load_events(ids, args.since))
    # Platforms where anyone writes: a link there is no forwarded news article
    news_sites -= {
        "x.com", "twitter.com", "youtube.com", "bsky.app", "google.com", "facebook.com",
        "instagram.com", "tiktok.com", "linkedin.com", "substack.com", "medium.com", "spotify.com",
        "apple.com", "omny.fm", "netflix.com", "max.com", "",
    }
    # News sites that are no source of the app (Joop)
    news_sites |= OTHER_NEWS_SITES

    spent = 0.0
    rows = []
    for event in events:
        cached = (OUT / f"grok-{'wide-' if args.wide else ''}{event['id']}.json").exists()
        if not free and not cached and spent >= args.budget:
            print(f"budget op ({spent:.2f}), {event['id']} overgeslagen")
            continue
        try:
            if args.search == "geen":
                grok = {"text": "", "usd": 0.0, "tools": {}, "calls": []}
            elif free:
                grok = google_search(event)
            else:
                grok = grok_search(event, args.model, key, args.wide)
        except requests.RequestException as exc:
            print(f"{event['id']}: Grok faalde: {exc}")
            continue
        except SearchBlockedError:
            print(f"{event['id']}: Google vraagt een captcha, gestopt")
            break
        if grok.get("fresh"):
            spent += grok["usd"]
        event["urls"] = event["urls"] or []
        news = news_sites | {site(u) for u in event["urls"]}

        candidates, dropped, missing = [], [], 0
        seen = set()
        for handle, tweet_id in STATUS.findall(grok["text"]):
            if tweet_id in seen:
                continue
            seen.add(tweet_id)
            post = read_tweet(tweet_id)
            if post is None:
                missing += 1
                continue
            line = next((ln for ln in grok["text"].splitlines() if tweet_id in ln), "")
            post["grok"] = line.split("|", 1)[-1].strip() if "|" in line else ""
            reason = drop_reason(post, event, news)
            (dropped if reason else candidates).append({**post, "dropped": reason})
        if not args.no_bluesky:
            for post in bluesky_search(event, news):
                reason = drop_reason(post, event, news)
                (dropped if reason else candidates).append({**post, "grok": "", "dropped": reason})
        if not args.no_mastodon:
            for post in mastodon_search(event, news):
                reason = drop_reason(post, event, news)
                (dropped if reason else candidates).append({**post, "grok": "", "dropped": reason})

        verdicts = haiku_verdict(event, candidates) if candidates else []
        by_nr = {v.get("nr"): v for v in verdicts if isinstance(v, dict)}
        for n, post in enumerate(candidates, 1):
            post["verdict"] = by_nr.get(n, {})
        kept = [
            p
            for p in candidates
            if p["verdict"].get("zelfde_nieuws") and p["verdict"].get("soort") not in (None, "niets")
        ]
        rows.append(
            {
                "event": event["id"],
                "search": args.search,
                "title": event["title"],
                "outlets": len(event["outlets"] or []),
                "usd": grok["usd"],
                "tools": grok["tools"],
                "calls": grok["calls"],
                "grok_links": len(seen),
                "missing": missing,
                "dropped": dropped,
                "candidates": candidates,
                "kept": len(kept),
            }
        )
        per = {name: sum(p["platform"] == name for p in kept) for name in ("X", "Bluesky", "Mastodon")}
        print(
            f"{event['id']} ({len(event['outlets'] or [])} outlets) ${grok['usd']:.3f} "
            f"links {len(seen)} bestaat-niet {missing} afgevallen {len(dropped)} behouden "
            + " ".join(f"{name} {count}" for name, count in per.items())
            + f" | {event['title'][:60]}",
            flush=True,
        )

    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    path = OUT / f"result-{stamp}.json"
    path.write_text(json.dumps(rows, ensure_ascii=False, indent=1, default=str))
    for row in rows:
        for post in row["candidates"]:
            verdict = post["verdict"]
            keep = verdict.get("zelfde_nieuws") and verdict.get("soort") not in (None, "niets")
            print(f"  {row['event']} {'+' if keep else '-'} {verdict.get('soort', '?'):12} {post['url']}")
            if keep:
                print(f"      {verdict.get('voegt_toe', '')}")
    print(f"\nGrok deze run: ${spent:.2f}. Uitkomst: {path}")


if __name__ == "__main__":
    main()
