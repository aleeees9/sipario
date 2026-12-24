"""Calendari .ics a cui abbonarsi e riepilogo per l'email."""
import datetime as dt, re

LABEL = dict(danza="Danza e balletto", opera="Opera", classica="Classica", comicita="Stand-up e comicità", musical="Musical",
             teatro="Teatro", famiglie="Famiglie", musica="Musica", incontro="Incontri", mostre="Mostre", feste="Feste e mercatini")
LONG = ("mostre", "feste")
TZ = {"Europe/Rome": ("+0100", "+0200", "CET", "CEST", 2), "Europe/London": ("+0000", "+0100", "GMT", "BST", 1)}


def _esc(s):
    return re.sub(r"\r?\n", r"\\n", s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,"))


def _fold(line):
    out, b = [], line.encode()
    while len(b) > 73:
        n = 73
        while b[n] & 0xC0 == 0x80:
            n -= 1
        out.append(b[:n].decode())
        b = b" " + b[n:]
    return "\r\n".join(out + [b.decode()])


def ics(name, tz, events):
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    L = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Sipario//IT", "CALSCALE:GREGORIAN", f"X-WR-CALNAME:{_esc(name)}", "REFRESH-INTERVAL;VALUE=DURATION:PT12H"]
    if tz in TZ:
        std, dst, a, b, h = TZ[tz]
        L += ["BEGIN:VTIMEZONE", f"TZID:{tz}",
              "BEGIN:DAYLIGHT", f"DTSTART:19700329T{h:02d}0000", "RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU", f"TZOFFSETFROM:{std}", f"TZOFFSETTO:{dst}", f"TZNAME:{b}", "END:DAYLIGHT",
              "BEGIN:STANDARD", f"DTSTART:19701025T{h + 1:02d}0000", "RRULE:FREQ=YEARLY;BYMONTH=10;BYDAY=-1SU", f"TZOFFSETFROM:{dst}", f"TZOFFSETTO:{std}", f"TZNAME:{a}", "END:STANDARD",
              "END:VTIMEZONE"]
    for e in events:
        where = ", ".join(x for x in (e["venue"], e["place"]) if x and x not in ("",))
        common = [f"SUMMARY:{_esc(e['title'])}", f"LOCATION:{_esc(where)}", f"DESCRIPTION:{_esc(LABEL.get(e['genre'], ''))} – {_esc(e['links'][0]['url'])}", f"URL:{e['links'][0]['url']}"]
        slots = [("T" + s[11:].replace(":", ""), s) for s in e["sessions"]]
        if slots:
            for _, s in slots:
                t = dt.datetime.fromisoformat(s)
                f = "%Y%m%dT%H%M%S"
                L += ["BEGIN:VEVENT", f"UID:{e['id']}-{t:%Y%m%d%H%M}@sipario", f"DTSTAMP:{now}", f"DTSTART;TZID={tz}:{t.strftime(f)}", f"DTEND;TZID={tz}:{(t + dt.timedelta(hours=2)).strftime(f)}", *common, "END:VEVENT"]
        else:
            a, b = dt.date.fromisoformat(e["start"]), dt.date.fromisoformat(e["end"]) + dt.timedelta(days=1)
            L += ["BEGIN:VEVENT", f"UID:{e['id']}@sipario", f"DTSTAMP:{now}", f"DTSTART;VALUE=DATE:{a:%Y%m%d}", f"DTEND;VALUE=DATE:{b:%Y%m%d}", "TRANSP:TRANSPARENT", *common, "END:VEVENT"]
    return "\r\n".join(_fold(x) for x in L + ["END:VCALENDAR"]) + "\r\n"


def write_feeds(folder, cities, events):
    folder.mkdir(parents=True, exist_ok=True)
    for c in cities:
        mine = [e for e in events if e["city"] == c["id"]]
        (folder / f"{c['id']}.ics").write_text(ics(f"Spettacoli a {c['name']}", c["tz"], [e for e in mine if e["genre"] not in LONG]), "utf-8", newline="")
        expo = [e for e in mine if e["genre"] in LONG]
        (folder / f"{c['id']}-mostre.ics").write_text(ics(f"Mostre e feste a {c['name']}", c["tz"], expo), "utf-8", newline="")
        com = [e for e in mine if e["genre"] == "comicita"]
        (folder / f"{c['id']}-comicita.ics").write_text(ics(f"Stand-up a {c['name']}", c["tz"], com), "utf-8", newline="")


def _md(s):
    # Titoli presi da siti esterni: niente markdown, HTML o @menzioni.
    return re.sub(r"([\\`*_\[\]<>#|~!])", r"\\\1", s).replace("@", "@\u200b")


def _when(e):
    f = lambda s: "{2}/{1}/{0}".format(*s.split("-"))
    return f(e["start"]) if e["start"] == e["end"] else f"{f(e['start'])} – {f(e['end'])}"


def _row(e):
    star = "⭐ " if e["watch"] else ""
    return f"- {star}**[{_md(e['title'])}]({e['links'][0]['url'].replace(')', '%29').replace(' ', '%20')})** · {_when(e)} · {_md(e['venue'])} · {LABEL.get(e['genre'], '')}"


def write_digest(path, cities, events, fresh, health, today, weekly=False):
    """Scrive il riepilogo se c'è qualcosa da dire: novità ogni giorno, la settimana in arrivo il lunedì."""
    parts = []
    if fresh:
        parts.append("## Appena annunciati")
        for c in cities:
            mine = sorted((e for e in fresh if e["city"] == c["id"]), key=lambda e: (not e["watch"], e["start"]))
            if mine:
                parts += [f"### {c['name']}", *map(_row, mine)]
    if weekly:
        lim = (today + dt.timedelta(days=6)).isoformat()
        week = [e for e in events if e["start"] <= lim and e["end"] >= today.isoformat()
                and (e["genre"] not in LONG or e["start"] >= today.isoformat() or e["end"] <= lim)]  # mostre: solo se aprono o chiudono
        if week:
            parts.append("## Questa settimana")
            for c in cities:
                mine = [e for e in week if e["city"] == c["id"]]
                if mine:
                    parts += [f"### {c['name']}", *map(_row, mine)]
        bad = [h for h in health if not h["ok"]]
        if bad:
            parts += ["## Fonti da controllare", *[f"- {h['id']}: {_md(h['error'])}" for h in bad]]
    if parts:
        path.write_text("\n\n".join(parts).replace("\n\n- ", "\n- ") + "\n", "utf-8")
    elif path.exists():
        path.unlink()
