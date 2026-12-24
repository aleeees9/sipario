"""Un lettore per ogni fonte. Ognuno restituisce una lista di eventi grezzi."""
import datetime as dt, re, urllib.parse
from concurrent.futures import ThreadPoolExecutor
from .util import (EXCLUDE, by_name, classify, clean, expect, fetch, jsonld_events, km, next_date, nice, parse_range, sessions_from_text, to_text,
                   year_by_weekday)


def ev(title, start, end, venue, url, genre, place="", sessions=None, status="", official=False):
    genre = by_name(title) or genre
    return dict(title=nice(clean(title))[:160], start=start[:10], end=(end or start)[:10], venue=clean(venue)[:90], place=clean(place)[:60],
                url=url, genre=genre, sessions=sessions or [], status=status, official=official)


def _loc(o):
    loc = o.get("location") or {}
    loc = loc[0] if isinstance(loc, list) and loc else loc
    loc = loc if isinstance(loc, dict) else {"name": str(loc)}
    adr = loc.get("address") or {}
    return loc, (adr if isinstance(adr, dict) else {})


def _near(o, city):
    loc, _ = _loc(o)
    geo = loc.get("geo") or {}
    try:
        return km(city["lat"], city["lon"], float(geo["latitude"]), float(geo["longitude"])) <= city["radius_km"]
    except (KeyError, TypeError, ValueError):
        return False


# --- Cagliari -----------------------------------------------------------------
def lirico(src, city, ctx):
    """Teatro Lirico di Cagliari: elenco per categoria + pagina di ogni spettacolo per le singole recite."""
    found = {}
    for cat, genre in (("opera", "opera"), ("danza", "danza"), ("concerti", "classica"), ("dicembre-al-lirico", None)):
        page = expect(fetch(f"https://www.liricocagliari.it/categoria-evento/{cat}/"), "eventi-grid")
        for card in re.split(r'<div class="evento-card', page)[1:]:
            card = card[:4000]
            link = re.search(r'href="(https://www\.liricocagliari\.it/evento/[^"]+)"', card)
            title = re.search(r'class="evento-title">(.*?)</div>', card, re.S)
            when = re.search(r'class="evento-data-box">(.*?)</div>', card, re.S)
            if not (link and title and when):
                continue
            days = re.findall(r"(\d{1,2})/(\d{1,2})(?:/(\d{2}))?", clean(when[1]))
            if not days:
                continue
            ds = [dt.date(2000 + int(y), int(m), int(d)) if y else next_date(int(d), int(m), ctx.today) for d, m, y in days]
            if None in ds or ds[-1] < ds[0]:
                continue
            sub = re.search(r'evento-compositore">(.*?)</h3>', card, re.S)
            name, extra = clean(title[1]), clean(sub[1]) if sub else ""
            old = found.get(link[1])
            if old and old["genre"]:
                continue
            g = classify(name)
            g = "incontro" if g == "incontro" else genre or g or classify(extra) or "classica"
            full = f"{name} – {extra}" if extra and extra.lower() not in name.lower() else name
            found[link[1]] = ev(full, ds[0].isoformat(), ds[-1].isoformat(), "Teatro Lirico di Cagliari", link[1], g, "Cagliari", official=True)
    def read(item):
        url, e = item

        def parse(page, e=e):
            a, b = e["start"][5:], e["end"][5:]
            out = set()
            # La pagina contiene anche recite segnaposto: vale solo ciò che cade nei giorni dello spettacolo.
            for t, wd, d, m in re.findall(r"\bore \| (\d{1,2}[:.]\d{2}) \| (\w+) \| (\d{1,2})/(\d{1,2})\b", to_text(page)):
                md = f"{int(m):02d}-{int(d):02d}"
                if not (a <= md <= b if a <= b else md >= a or md <= b):
                    continue
                y = year_by_weekday(wd, int(d), int(m), ctx.today)
                if y:
                    out.add(f"{y}-{md}T{t.replace('.', ':').zfill(5)}")
            return sorted(out)
        e["sessions"] = ctx.detail(url, parse)
        if e["sessions"]:  # l'elenco non riporta l'anno: comandano le recite
            e["start"], e["end"] = e["sessions"][0][:10], e["sessions"][-1][:10]
    with ThreadPoolExecutor(3) as ex:
        list(ex.map(read, found.items()))
    return list(found.values())


def jsonld(src, city, ctx):
    """Sito di un teatro che pubblica dati schema.org."""
    out = []
    for o in jsonld_events(expect(fetch(src["url"]), r"startDate")):
        title, desc = clean(o.get("name")), clean(o.get("description"))
        if re.match(r"(LIBRI|PREMIO|INCONTR\w+)\b", title, re.I) or EXCLUDE.search(title):
            continue
        offers = o.get("offers") or {}
        offers = offers[0] if isinstance(offers, list) and offers else offers
        url = o.get("url") or (offers.get("url") if isinstance(offers, dict) else "") or src["url"]
        head = title.split("|")[0].lower() if "|" in title else ""
        g = {"prosa": "teatro", "musical": "musical", "danza": "danza", "musica": "musica", "mostra": "mostre"}.get(head.strip()) or classify(title, desc, "teatro")
        name = title.split("|", 1)[1].strip() if "|" in title and len(head) < 14 else title
        loc, _ = _loc(o)
        s, e_ = o["startDate"][:10], (o.get("endDate") or o["startDate"])[:10]
        out.append(ev(name, s, e_, loc.get("name") or src["name"], url, g, city["name"], sessions_from_text(desc, s, e_), official=True))
    return out


TB_CATS = [("danza", "danza"), ("cabaret", "comicita"), ("musical", "musical"), ("classica-lirica-sinfonica", "classica"),
           ("forkids", "famiglie"), ("spettacoli", "teatro"), ("jazz", "musica"), ("concerti", "musica"), ("mostre", "mostre")]


def taccodibacco(src, city, ctx):
    """iltaccodibacco.it: agenda per città, attiva in tutta Italia."""
    seen = {}
    for cat, genre in TB_CATS + [("", None)]:
        for o in jsonld_events(fetch(f"https://iltaccodibacco.it/{src['slug']}/{cat + '/' if cat else ''}")):
            url = o.get("url", "")
            if genre is None:
                stage = re.search(r"teatro|auditorium|theatre", clean(_loc(o)[0].get("name")), re.I)
                genre_ = classify(clean(o.get("name")), o.get("description"), "teatro") if stage else None
                if not genre_ or genre_ == "incontro":
                    continue
            else:
                genre_ = genre
            if url in seen or not url.startswith("https://iltaccodibacco.it/") or EXCLUDE.search(clean(o.get("name"))):
                continue
            s, e_ = o["startDate"][:10], (o.get("endDate") or o["startDate"])[:10]
            if (dt.date.fromisoformat(e_) - dt.date.fromisoformat(s)).days > (500 if genre == "mostre" else 120):
                continue
            title_g = classify(clean(o["name"]))
            g = genre_
            if genre == "classica" and (title_g == "opera" or classify("", o.get("description")) == "opera"):
                g = "opera"
            elif genre in ("teatro", "famiglie", "musica") and title_g in ("comicita", "danza", "musical"):
                g = title_g
            loc, adr = _loc(o)
            seen[url] = ev(o["name"], s, e_, loc.get("name"), url, g, adr.get("addressLocality"))
    def read(item):
        url, e = item
        if e["end"] < ctx.today.isoformat():
            return

        def parse(page, e=e):
            m = re.search(r"Quando:\s*</b>(.*?)(?:<b>|$)", page, re.S)
            body = clean(m[1])[:900] if m else ""
            if not body:  # senza la voce "Quando", leggi il testo della scheda a partire dal suo inizio
                desc = next((clean(o.get("description")) for o in jsonld_events(page)), "")[:40]
                text = clean(re.sub(r"<(script|style)\b.*?</\1>", " ", page.split("<body", 1)[-1], flags=re.S))
                at = text.find(desc) if desc else -1
                body = text[at:at + 2500] if at >= 0 else ""
            return sessions_from_text(body, e["start"], e["end"])
        e["sessions"] = ctx.detail(url, parse)
    with ThreadPoolExecutor(3) as ex:
        list(ex.map(read, seen.items()))
    return list(seen.values())


def boxoffice(src, city, ctx):
    """Box Office Sardegna: biglietteria regionale."""
    out, seen = [], set()
    for path in ("home", "teatro"):
        page = expect(fetch(f"https://boxofficesardegna.it/it/{path}"), "entry event")
        for card in re.split(r'<div class="entry event', page)[1:]:
            t = re.search(r'<h2><a href="([^"]+)">(.*?)</a>', card, re.S)
            when = re.search(r"uil-schedule[^>]*></i>(.*?)</li>", card, re.S)
            where = re.search(r"uil-location-point[^>]*></i>(.*?)</li>", card, re.S)
            cat = re.search(r"category-([a-z-]+)", card)
            if not (t and when and where):
                continue
            place = clean(where[1])
            rng = parse_range(when[1])
            if not rng or t[1] in seen or not any(k in place.lower() for k in src["match"]):
                continue
            seen.add(t[1])
            buy = re.search(r'href="(https://www\.boxol\.it/[^"]+)"', card)
            info = urllib.parse.urljoin("https://boxofficesardegna.it/", t[1].split("?")[0])
            c = cat[1] if cat else ""
            if EXCLUDE.search(clean(t[2])) or "sport" in c:
                continue
            venue, _, town = place.rpartition(" - ")
            e = ev(t[2], *rng, venue or place, info, classify(clean(t[2]), "", "teatro" if "teatro" in c else "musica"), town)
            e["tickets"] = buy[1] if buy else ""
            out.append(e)
    return out


def musei_cagliari(src, city, ctx):
    """Musei Civici di Cagliari: Palazzo di Città, Galleria Comunale, Museo Siamese."""
    page, out = expect(fetch("https://sistemamuseale.museicivicicagliari.it/"), "et_pb_promo_description"), []
    for card in re.split(r'<div class="et_pb_promo_description">', page)[1:]:
        card = card.split("<!-- .et_pb_column")[0]
        t, s2 = re.search(r"<h4[^>]*>(.*?)</h4>", card, re.S), re.search(r"<h5[^>]*>(.*?)</h5>", card, re.S)
        u = re.search(r'href="(https://sistemamuseale\.museicivicicagliari\.it/(?!prenotazione)[^"]+)"', card)
        text = clean(card)
        when = re.search(r"\bdal\s+(\d.{0,30}?\bal(?:l['’])?\s*\d{1,2} \w+ 20\d\d)", text, re.I)
        rng = parse_range(when[1]) if when else None
        if not (t and u and rng):
            continue
        venue = "Palazzo di Città" if "palazzo-di-citta" in card else "Galleria Comunale d’Arte" if re.search("galleria", card, re.I) else "Musei Civici"
        out.append(ev(clean(t[1]) + (" – " + clean(s2[1]) if s2 and clean(s2[1]) else ""), *rng, venue, u[1], "mostre", "Cagliari", official=True))
    return out


def short(title):
    """I titoli di Sardegna Eventi 24 sono frasi intere: tieni la parte prima di 'c/o', taglia a parola intera."""
    t = re.split(r"\s+c/o\b", clean(title))[0]
    return t if len(t) <= 100 else t[:100].rsplit(" ", 1)[0].rstrip(" -–,") + "…"


def sardegnaeventi24(src, city, ctx):
    """Sardegna Eventi 24: mostre, fiere e feste nei comuni indicati in cities.json."""
    out, seen = [], set()
    for cat, genre in (("arte", "mostre"), ("fiere-e-mercati", "feste"), ("eventi-natalizi", "feste")):
        for card in re.split(r"<article", expect(fetch(f"https://sardegnaeventi24.it/categoria-evento/{cat}/"), "</article>|bde-post-loop|oxy-"))[1:]:
            u = re.search(r'href="(https://sardegnaeventi24\.it/eventi/[^"]+)"', card)
            t = re.search(r"title-box[^>]*>(.*?)</div>", card, re.S)
            town = re.search(r"pin-box[^>]*>(.*?)</div>", card, re.S)
            days = re.findall(r"\b(\d\d)/(\d\d)/(20\d\d)\b", clean(card))
            if not (u and t and town and days) or u[1] in seen or not any(k in clean(town[1]).lower() for k in src["match"]):
                continue
            seen.add(u[1])
            iso = [f"{y}-{m}-{d}" for d, m, y in days[-2:]]
            if iso[0] <= iso[-1]:
                out.append(ev(short(t[1]), iso[0], iso[-1], clean(town[1]).title(), u[1], genre, clean(town[1]).title()))
    return out


# --- Leeds --------------------------------------------------------------------
def leeds_heritage(src, city, ctx):
    """Grand Theatre e City Varieties. Hyde Park Picture House è un cinema: escluso."""
    page = expect(fetch("https://leedsheritagetheatres.com/whats-on-highlights/"), "City Varieties")
    links = {clean(t).lower(): u for u, t in re.findall(r'<a[^>]+href="(https://leedsheritagetheatres\.com/whats-on/[^"?]+/)"[^>]*>(.*?)</a>', page, re.S) if clean(t)}
    heads = {}
    for block in re.split(r"<(?=article|li\b|div class=\"c-event)", page):
        u = re.search(r'href="(https://leedsheritagetheatres\.com/whats-on/[^"?]+/)"', block)
        h = re.search(r"<h[2-4][^>]*>(.*?)</h[2-4]>", block, re.S)
        if u and h:
            heads.setdefault(clean(h[1]).lower(), u[1])
    text, out = to_text(page), []
    rx = (r"\| ([^|]{3,150}) \| (?:Presented by ([^|]+) \| )?(\d{1,2}(?: \w{3})?(?: 20\d\d)?(?:\s*[–-]\s*\d{1,2} \w{3} 20\d\d| \w{3} 20\d\d|(?<=20\d\d))) \| "
          r"(Leeds Grand Theatre|City Varieties Music Hall)((?: \| [^|]{3,25}){0,4})")
    for title, by, when, venue, tail in re.findall(rx, text):
        rng = parse_range(when)
        if not rng:
            continue
        key = title.lower().strip()
        g = classify(title, by, "comicita" if re.search(r"off the kerb|live nation \(music\) uk|blue book|mick perrin|plosive|avalon", by, re.I) and venue.startswith("City") else "teatro")
        out.append(ev(title, *rng, venue, heads.get(key) or links.get(key) or "https://leedsheritagetheatres.com/whats-on/", g, "Leeds",
                      status="esaurito" if "Sold Out" in tail.split("Book Now")[0] else "", official=True))
    return out


def leeds_playhouse(src, city, ctx):
    page, out = expect(fetch("https://www.leedsplayhouse.org.uk/whats-on/"), "card-event"), []
    cats = {"comedy": "comicita", "dance": "danza", "musical": "musical", "music": "musica", "family": "famiglie", "drama": "teatro", "poetry": "teatro"}
    for card in re.split(r'<div\s+class="card-container\s+card-event', page)[1:]:
        u = re.search(r'href="(https://www\.leedsplayhouse\.org\.uk/event/[^"]+)"', card)
        t = re.search(r"<h3[^>]*>(.*?)</h3>", card, re.S)
        d = re.search(r'class="dates[^>]*>(.*?)</p>', card, re.S)
        c = (re.search(r'data-category="([^"]*)"', card) or ["", ""])[1].split(",")
        rng = parse_range(d[1]) if d else None
        if not (u and t and rng) or EXCLUDE.search(clean(t[1])):
            continue
        g = next((cats[k] for k in cats if k in c), None) or classify(clean(t[1]))
        if g:
            out.append(ev(t[1], *rng, "Leeds Playhouse", u[1], g, "Leeds", status="esaurito" if re.search(r">\s*sold out", card, re.I) else "", official=True))
    return out


def opera_north(src, city, ctx):
    page, out, seen = expect(fetch("https://www.operanorth.co.uk/whats-on/"), "c-event-card"), [], set()
    for card in re.split(r'<a class="c-event-card', page)[1:]:
        card = card.split("</a>")[0]
        g1 = lambda c: clean((re.search(rf'class="{c}[^"]*">(.*?)</', card, re.S) or ["", ""])[1])
        u, title, venue = re.search(r'href="([^"]+)"', card), g1("c-event-card__heading"), g1("c-event-card__location")
        rng = parse_range(g1("c-event-card__date"))
        if not (u and title and rng) or u[1] in seen or EXCLUDE.search(title):
            continue
        # Le produzioni vanno in tournée: tieni solo quello che è a Leeds.
        if not re.search(r"leeds|howard assembly", venue, re.I):
            continue
        seen.add(u[1])
        har = "howard" in venue.lower()
        out.append(ev(title, *rng, venue, u[1], classify(title, g1("c-event-card__excerpt"), "musica" if har else "opera"), "Leeds",
                      status="esaurito" if "Sold Out" in card else "", official=True))
    return out


def henry_moore(src, city, ctx):
    """Henry Moore Institute e Leeds Art Gallery."""
    url = "https://henry-moore.org/henry-moore-institute/whats-on-henry-moore-institute/"
    page, out, seen = fetch(url), [], set()
    links = {clean(t).lower(): u for u, t in re.findall(r'<a[^>]+href="(https://henry-moore\.org/[^"]+)"[^>]*>(.*?)</a>', page, re.S)}
    text = to_text(page).split("Previous exhibitions | ")
    text = max(text, key=len)
    for title, when, tail in re.findall(r"\| (?:Exhibition|Library display) \| ([^|]{4,160}) \| (\d{1,2} [^|]*?20\d\d)((?: \| [^|]{3,60}?(?= \|)){1,4})", text):
        rng = parse_range(when)
        if rng and title not in seen:
            seen.add(title)
            venue = re.search(r"Henry Moore Institute(?=, Leeds)|Leeds Art Gallery", tail)
            link = next((u for t, u in links.items() if title.lower() in t), url)
            out.append(ev(title, *rng, venue[0] if venue else "Henry Moore Institute", link, "mostre", "Leeds", official=True))
    return out


def hepworth(src, city, ctx):
    page, out, seen = expect(fetch("https://hepworthwakefield.org/whats-on/"), "c-block-item"), [], set()
    for card in re.split(r'<a class="c-block-item', page)[1:]:
        card = card.split("</a>")[0]
        u, t = re.search(r'href="([^"]+)"', card), re.search(r'c-block-item__heading">(.*?)</h3>', card, re.S)
        d = re.search(r'c-block-item__date">(.*?)</p>', card, re.S)
        label = clean((re.search(r'c-small-label">(.*?)</p>', card, re.S) or ["", ""])[1])
        rng = parse_range(re.match(r".*?20\d\d(?=\D*(?:,|$))|.*", clean(d[1]))[0]) if d else None
        if not (u and t and rng) or u[1] in seen or not u[1].startswith("https://hepworthwakefield.org/"):
            continue
        # Le mostre durano settimane; laboratori e incontri un giorno.
        long = (dt.date.fromisoformat(rng[1]) - dt.date.fromisoformat(rng[0])).days >= 21
        if long and not re.search(r"course|workshop|talk|tour", label + clean(t[1]), re.I):
            seen.add(u[1])
            out.append(ev(t[1], *rng, "The Hepworth Wakefield", u[1], "mostre", "Wakefield", official=True))
    return out


def ysp(src, city, ctx):
    """Yorkshire Sculpture Park. Le installazioni permanenti non hanno date e restano fuori."""
    out = []
    for card in re.split(r'<li class="o-grid__item', fetch("https://ysp.org.uk/whats-on/exhibitions"))[1:]:
        u, t = re.search(r'href="(https://ysp\.org\.uk/whats-on/[^"]+)"', card), re.search(r"c-media__title[^>]*>(.*?)</h3>", card, re.S)
        a, b = (re.search(rf'datetime="(\d{{4}}-\d\d-\d\d)[^"]*" itemprop="{k}"', card) for k in ("startDate", "endDate"))
        if u and t and a and b:
            out.append(ev(t[1], a[1], b[1], "Yorkshire Sculpture Park", u[1], "mostre", "West Bretton", official=True))
    return out


# --- Aggregatori validi per molte città ----------------------------------------
def _generic(o, city, default=None):
    title, desc = clean(o.get("name")), clean(o.get("description"))
    if not title or EXCLUDE.search(title) or not _near(o, city):
        return None
    g = classify(title, desc, default)
    if not g or g == "incontro":
        return None
    loc, adr = _loc(o)
    s, e_ = o["startDate"], o.get("endDate") or o["startDate"]
    days = (dt.date.fromisoformat(e_[:10]) - dt.date.fromisoformat(s[:10])).days
    if days < 0 or days > (500 if g == "mostre" else 60):
        return None
    if days == 1:  # finisce dopo mezzanotte
        e_ = s
    t = re.match(r"\d{4}-\d\d-\d\dT(\d\d:\d\d)", s)
    return ev(title, s, e_, loc.get("name"), o.get("url", ""), g, adr.get("addressLocality"),
              [f"{s[:10]}T{t[1]}"] if t and t[1] != "00:00" else [])


def eventbrite(src, city, ctx):
    dom, out, seen = ("www.eventbrite.co.uk" if city["country"] == "GB" else "www.eventbrite.it"), [], set()
    for kind, default in (("comedy", "comicita"), ("theatre", None), ("ballet", None), ("exhibition" if city["country"] != "IT" else "mostra", None)):
        for o in jsonld_events(fetch(f"https://{dom}/d/{src['slug']}/{kind}/")):
            e = _generic(o, city, default)
            if e and e["url"] not in seen:
                seen.add(e["url"])
                out.append(e)
    return out


READERS = {f.__name__: f for f in (lirico, jsonld, taccodibacco, boxoffice, leeds_heritage, leeds_playhouse, opera_north, eventbrite,
                                      musei_cagliari, sardegnaeventi24, henry_moore, hepworth, ysp)}
INFO = {
    "musei_cagliari": ("Musei Civici di Cagliari", "https://sistemamuseale.museicivicicagliari.it/"),
    "sardegnaeventi24": ("Sardegna Eventi 24", "https://sardegnaeventi24.it/"),
    "henry_moore": ("Henry Moore Institute e Leeds Art Gallery", "https://henry-moore.org/henry-moore-institute/whats-on-henry-moore-institute/"),
    "hepworth": ("The Hepworth Wakefield", "https://hepworthwakefield.org/whats-on/"),
    "ysp": ("Yorkshire Sculpture Park", "https://ysp.org.uk/whats-on/exhibitions"),
    "lirico": ("Teatro Lirico di Cagliari", "https://www.liricocagliari.it/"),
    "taccodibacco": ("Il Tacco di Bacco", "https://iltaccodibacco.it/"),
    "boxoffice": ("Box Office Sardegna", "https://boxofficesardegna.it/"),
    "leeds_heritage": ("Leeds Heritage Theatres", "https://leedsheritagetheatres.com/whats-on/"),
    "leeds_playhouse": ("Leeds Playhouse", "https://www.leedsplayhouse.org.uk/whats-on/"),
    "opera_north": ("Opera North", "https://www.operanorth.co.uk/whats-on/"),
    "eventbrite": ("Eventbrite", "https://www.eventbrite.it/"),
}
