"""Raccoglie gli spettacoli, unisce i doppioni, segnala le novità. Uso: python -m collector.run"""
import concurrent.futures as cf, datetime as dt, json, os, pathlib, sys, zoneinfo
from .sources import INFO, READERS
from .util import fetch, make_id, norm, same_event
from .outputs import write_digest, write_feeds

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA = ROOT / "site/data/events.json"
CACHE = ROOT / "cache.json"
RAW = ROOT / "raw.json"  # ultimi dati buoni di ogni fonte, usati quando una fonte non risponde


def load(p, default):
    try:
        return json.loads(p.read_text("utf-8"))
    except FileNotFoundError:
        return default


class Ctx:
    """Data odierna + memoria delle pagine di dettaglio, rilette al massimo ogni 4 giorni."""

    def __init__(self, today, cache):
        self.today, self.cache = today, cache

    def detail(self, url, parse):
        c = self.cache.get(url)
        if c and (self.today - dt.date.fromisoformat(c["d"])).days < 4:
            return c["s"]
        try:
            s = parse(fetch(url))
        except Exception:
            return c["s"] if c else []
        self.cache[url] = {"d": self.today.isoformat(), "s": s}
        return s


def merge(events):
    """Unisce lo stesso spettacolo trovato su più fonti; vince il sito ufficiale."""
    out = []
    for e in sorted(events, key=lambda e: (not e["official"], e["start"], e["title"])):
        link = {"name": e["source_name"], "url": e["url"], "sid": e["sid"]}
        hit = next((o for o in out if same_event(o, e)), None)
        if not hit:
            out.append({**e, "links": [link]})
            continue
        if all(l["url"] != link["url"] for l in hit["links"]):
            hit["links"].append(link)
        if not hit["official"] or hit["sid"] == e["sid"]:
            hit["start"], hit["end"] = min(hit["start"], e["start"]), max(hit["end"], e["end"])
        if hit["sid"] == e["sid"] or not hit["sessions"]:
            extra = [s for s in e["sessions"] if hit["start"] <= s[:10] <= hit["end"]]
            hit["sessions"] = sorted(set(hit["sessions"] + extra))
        hit["tickets"] = hit.get("tickets") or e.get("tickets", "")
        hit["status"] = hit["status"] or e["status"]
        hit["place"] = hit["place"] or e["place"]
        if hit["genre"] in ("teatro", "musica") and e["genre"] in ("comicita", "danza", "musical", "opera"):
            hit["genre"] = e["genre"]
    return out


def main():
    cfg = load(ROOT / "cities.json", None)
    prev = load(DATA, {"events": [], "sources": [], "cities": []})
    last = load(RAW, {})
    now = dt.datetime.now(dt.timezone.utc)
    today = now.astimezone(zoneinfo.ZoneInfo("Europe/Rome")).date()
    ctx = Ctx(today, load(CACHE, {}))
    jobs = [(c, s) for c in cfg["cities"] for s in c["sources"]]

    def one(job):
        city, src = job
        evs = READERS[src["type"]](src, city, ctx)
        return [e for e in evs if e["url"].startswith("https://")]

    raw, health = [], []
    old_health = {h["id"]: h for h in prev["sources"]}
    with cf.ThreadPoolExecutor(8) as ex:
        futs = [(j, ex.submit(one, j)) for j in jobs]
        for (city, src), f in futs:
            sid = f'{city["id"]}/{src.get("id") or src["type"]}'
            name, link = INFO.get(src["type"]) or (src["name"], src["url"])
            h = {"id": sid, "city": city["id"], "name": name, "url": link}
            before = old_health.get(sid, {})
            try:
                evs, err = f.result(), ""
            except Exception as x:
                evs, err = [], f"{type(x).__name__}: {x}"[:140]
            if not evs and not err and before.get("count", 0) >= 5:
                err = "Pagina letta, ma nessuno spettacolo riconosciuto"
            if err:  # fonte in errore: conserva quello che si sapeva, senza farlo sparire
                kept = [{**r} for r in last.get(sid, [])]
                raw += kept
                last[sid] = kept
                h.update(ok=False, error=err, count=len(kept), last_ok=before.get("last_ok"))
            else:
                for e in evs:
                    e.update(city=city["id"], source_name=name, sid=sid)
                evs = [e for e in evs if e["end"] >= today.isoformat()]
                raw += evs
                last[sid] = [{**e} for e in evs]
                h.update(ok=True, error="", count=len(evs), last_ok=now.isoformat(timespec="seconds"))
            health.append(h)
            print(f'{"ok " if h["ok"] else "ERR"} {sid:28} {h["count"]:4} {h["error"]}')

    events = [e for e in merge([{**e} for e in raw]) if e["end"] >= today.isoformat()]
    # Memoria di tutto ciò che è già stato visto: uno spettacolo che sparisce e ricompare non è una novità.
    old = [o for o in last.get("_seen", prev["events"]) if o["end"] >= today.isoformat()]
    # Una città o una fonte appena aggiunta è la base di partenza, non un elenco di novità.
    known = {c["id"] for c in prev["cities"]}
    used, fresh = set(), []
    for e in events:
        m = next((o for o in old if o["id"] not in used and same_event(o, e)), None)
        if m:
            used.add(m["id"])
            e["id"], e["added"] = m["id"], m["added"]
        else:
            e["id"], e["added"] = make_id(e), today.isoformat() if e["city"] in known and e["sid"] in old_health else ""
            if e["added"]:
                fresh.append(e)
        e["watch"] = any(norm(w) in norm(e["title"]) for w in cfg.get("watch", []))
        for k in ("official", "sid", "source_name", "url"):
            e.pop(k, None)
        e["links"] = [{"name": l["name"], "url": l["url"]} for l in e["links"]]
    events.sort(key=lambda e: (e["start"], e["title"]))
    cities = [{k: c[k] for k in ("id", "name", "country", "tz")} for c in cfg["cities"]]
    payload = dict(updated=now.isoformat(timespec="seconds"), cities=cities, sources=health, events=events)

    DATA.parent.mkdir(parents=True, exist_ok=True)
    DATA.write_text(json.dumps(payload, ensure_ascii=False, indent=0), "utf-8")
    ids = {h["id"] for h in health} | {"_seen"}
    keep = ("id", "added", "title", "start", "end", "venue", "city")
    last["_seen"] = [{k: e[k] for k in keep} for e in events + [o for o in old if o["id"] not in used]]
    RAW.write_text(json.dumps({k: v for k, v in last.items() if k in ids}, ensure_ascii=False, indent=0), "utf-8")
    live = {l["url"] for e in events for l in e["links"]}
    CACHE.write_text(json.dumps({u: v for u, v in ctx.cache.items() if u in live}, ensure_ascii=False, indent=0), "utf-8")
    write_feeds(ROOT / "site/feeds", cities, events)
    write_digest(ROOT / "digest.md", cities, events, fresh, health, today, weekly=os.environ.get("WEEKLY") == "true" or (today.weekday() == 0 and os.environ.get("AFTERNOON") != "true"))
    print(f"{len(events)} spettacoli, {len(fresh)} nuovi")
    if not any(h["ok"] for h in health):
        sys.exit("Nessuna fonte raggiungibile")


if __name__ == "__main__":
    main()
