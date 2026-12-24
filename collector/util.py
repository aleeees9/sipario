"""Funzioni comuni: download, date, generi, confronto tra eventi."""
import datetime as dt, hashlib, html, json, math, pathlib, re, string, threading, time, unicodedata, urllib.parse, urllib.request

UA = "Sipario/1.0 (personal event calendar)"
_locks, _guard = {}, threading.Lock()
MAX_BYTES = 6_000_000


def fetch(url, delay=0.35, tries=2):
    """Scarica una pagina: al massimo 3 richieste insieme per sito, con una pausa."""
    host = urllib.parse.urlsplit(url).netloc
    with _guard:
        lock = _locks.setdefault(host, threading.Semaphore(3))
    with lock:
        for n in range(tries):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "it,en;q=0.8"})
                with urllib.request.urlopen(req, timeout=20) as r:
                    body = r.read(MAX_BYTES).decode("utf-8", "replace")
                time.sleep(delay)
                return body
            except Exception:
                if n == tries - 1:
                    raise
                time.sleep(2)


def expect(page, marker):
    """Alcuni siti rispondono ai server con una pagina vuota: è un errore, non 'zero spettacoli'."""
    if not re.search(marker, page):
        raise ValueError("Il sito ha risposto senza il programma")
    return page


def clean(s):
    s = html.unescape(html.unescape(str(s or "")))
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s)).strip()


def to_text(page):
    """HTML -> pezzi di testo visibile separati da |"""
    page = re.sub(r"<(script|style|svg|noscript)\b.*?</\1>", " ", page, flags=re.S | re.I)
    parts = [re.sub(r"\s+", " ", p).strip() for p in html.unescape(re.sub(r"<[^>]+>", "\x00", page)).split("\x00")]
    return " | ".join(p for p in parts if p)


def jsonld_events(page):
    out = []

    def walk(o):
        if isinstance(o, list):
            for v in o:
                walk(v)
        elif isinstance(o, dict):
            types = o.get("@type") or ""
            types = types if isinstance(types, list) else [types]
            if any(str(t).endswith("Event") for t in types) and o.get("startDate"):
                out.append(o)
            for v in o.values():
                walk(v)
    for block in re.findall(r"<script[^>]*ld\+json[^>]*>(.*?)</script>", page, re.S):
        try:
            walk(json.loads(block, strict=False))
        except ValueError:
            continue
    return out


MONTHS = {m: i + 1 for i, names in enumerate([
    ("gennaio", "january", "jan", "gen"), ("febbraio", "february", "feb"), ("marzo", "march", "mar"),
    ("aprile", "april", "apr"), ("maggio", "may", "mag"), ("giugno", "june", "jun", "giu"),
    ("luglio", "july", "jul", "lug"), ("agosto", "august", "aug", "ago"),
    ("settembre", "september", "sep", "sept", "set"), ("ottobre", "october", "oct", "ott"),
    ("novembre", "november", "nov"), ("dicembre", "december", "dec", "dic")]) for m in names}
_MON = "|".join(sorted(MONTHS, key=len, reverse=True))


def parse_range(text):
    """'19 Nov 2026 – 16 Jan 2027', '9 – 24 Dec 2026', '24 gennaio 2027' -> (inizio, fine) ISO, o None."""
    t = clean(text).lower()
    pts = re.findall(r"\b(\d{1,2})(?:st|nd|rd|th)?\b(?:\s+(" + _MON + r")\b)?(?:\s+(20\d\d))?", t)
    pts = [p for p in pts if 1 <= int(p[0]) <= 31]
    if not pts or not pts[-1][1] or not pts[-1][2]:
        return None
    d2, m2, y2 = int(pts[-1][0]), MONTHS[pts[-1][1]], int(pts[-1][2])
    d1, m1, y1 = pts[0]
    m1 = MONTHS[m1] if m1 else m2
    y1 = int(y1) if y1 else (y2 if (m1, int(d1)) <= (m2, d2) else y2 - 1)
    try:
        a, b = dt.date(y1, m1, int(d1)), dt.date(y2, m2, d2)
    except ValueError:
        return None
    return (a.isoformat(), b.isoformat()) if a <= b else None


def next_date(day, month, today):
    """Data senza anno -> prossima occorrenza (con un mese di tolleranza per ciò che è appena passato)."""
    for y in (today.year - 1, today.year, today.year + 1):
        try:
            d = dt.date(y, month, day)
        except ValueError:
            continue
        if d >= today - dt.timedelta(days=30):
            return d
    return None


WEEK = ("lun", "mar", "mer", "gio", "ven", "sab", "dom")


def year_by_weekday(weekday, day, month, today):
    """'gio 23/12' senza anno: il giorno della settimana dice quale anno è. None se non torna."""
    for y in (today.year, today.year + 1, today.year + 2, today.year - 1):
        try:
            d = dt.date(y, month, day)
        except ValueError:
            continue
        if WEEK[d.weekday()] == weekday.lower()[:3]:
            return y
    return None


def norm(s):
    s = unicodedata.normalize("NFKD", clean(s)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


STOP = set("il lo la i gli le l un una uno di del della dello dei d a al alla in con e per da the of and with at live tour "
           "spettacolo show concerto teatro presenta musica prosa musical danza opera 2026 2027 2028".split())


def tokens(s):
    t = {w for w in norm(s).split() if w not in STOP and len(w) > 1}
    return t or set(norm(s).split())


def venue_key(s):
    return {w for w in norm(s).split() if w not in {"teatro", "theatre", "sala", "di", "del", "delle", "the", "cagliari", "sassari", "leeds", "m1", "m2", "foyer"}}


def head(title):
    """Titolo principale, prima di trattini e due punti: 'Tosca – Puccini' -> {tosca}"""
    return tokens(re.split(r"\s[–—|•-]\s|\s?:\s", clean(title))[0])


def same_event(a, b):
    """Stesso spettacolo visto da due fonti: date sovrapposte, titolo simile, luogo compatibile."""
    if a["city"] != b["city"] or a["start"] > b["end"] or b["start"] > a["end"]:
        return False
    ta, tb = tokens(a["title"]), tokens(b["title"])
    common = len(ta & tb)
    if not common:
        return False
    va, vb = venue_key(a["venue"]), venue_key(b["venue"])
    venue_ok = not va or not vb or bool(va & vb)
    contain, jac = common / min(len(ta), len(tb)), common / len(ta | tb)
    if venue_ok and head(a["title"]) == head(b["title"]):
        return True
    if venue_ok and contain >= 0.5 and a["start"] == b["start"] and a["end"] == b["end"] != a["start"]:
        return True  # stesse date di più giorni, titolo tradotto: Die Zauberflöte / Il flauto magico
    if venue_ok:
        return contain >= 0.75 and (common >= 2 or jac >= 0.3 or a["start"] == b["start"])
    return a["start"] == b["start"] and jac >= 0.8


GENRES = ["danza", "opera", "classica", "comicita", "musical", "teatro", "famiglie", "musica"]
RULES = [
    ("feste", r"mostra.?mercato|mercatin|christmas market|sagra d|\bfiera\b"),
    ("incontro", r"parliamo d.opera"),
    ("musica", r"\bdj\b"),
    ("comicita", r"stand.?up|comedy|comedian|comic[oai]\b|cabaret|comicit|satir"),
    ("danza", r"ballet|balletto|schiaccianoci|nutcracker|swan lake|lago dei cigni|copp[eé]lia|\bdanza\b|\bdance\b|flamenco|coreograf|choreograph"),
    ("musical", r"\bmusical\b"),
    ("opera", r"\bopera\b(?! north)|melodramma|la boh[eè]me|\btosca\b|traviata|rigoletto|falstaff|don carlos"),
    ("classica", r"orchestra|sinfoni|symphon|philharmon|filarmonic|classical|recital|quartett|string quartet|\bcoro\b|chamber"),
    ("famiglie", r"panto\b|pantomime|famigli|family|bambin|\bkids\b|children|circo|circus"),
    ("teatro", r"\bprosa\b|commedia|\bdrama\b|monolog|\bplay\b|theatre production|spettacolo teatrale"),
    ("musica", r"concert|gospel|\bjazz\b|\bband\b|tribute|tributo|acoustic|live music|cantautor"),
    ("mostre", r"\bmostr[ae]\b|\bexhibition\b|\besposizione\b"),
]
EXCLUDE = re.compile(r"\bcors[oi]\b|workshop|laborator|audizion|audition|escape room|\bclass(es)?\b|lezion|\byoga\b|\btour guidat|"
                     r"visita guidata|webinar|networking|masterclass|\bcourse\b|training|speed dating|wellbeing|insight day|launch day|globetrotters|motorhome|campervan|scavenger|bootcamp|summer school", re.I)


NAMES = json.loads((pathlib.Path(__file__).resolve().parent.parent / "names.json").read_text("utf-8"))


def by_name(title):
    """Artisti e titoli noti (names.json): battono la categoria della fonte."""
    t = f" {norm(title)} "
    return next((g for g, names in NAMES.items() if any(f" {n} " in t for n in names)), None)


def nice(title):
    """TITOLI URLATI -> Titoli Leggibili"""
    letters = [c for c in title if c.isalpha()]
    if len(letters) > 10 and sum(c.isupper() for c in letters) / len(letters) > 0.8:
        return string.capwords(title)
    return title


def classify(title, desc="", default=None):
    g = by_name(title)
    if g:
        return g
    for text in (title, desc):
        for g, rx in RULES:
            if text is desc and g in ("mostre", "feste"):
                continue  # citate in una descrizione non bastano
            if re.search(rx, clean(text), re.I):
                return g
    return default


def km(lat1, lon1, lat2, lon2):
    p = math.pi / 180
    a = math.sin((lat2 - lat1) * p / 2) ** 2 + math.cos(lat1 * p) * math.cos(lat2 * p) * math.sin((lon2 - lon1) * p / 2) ** 2
    return 12742 * math.asin(math.sqrt(a))


def make_id(ev):
    return hashlib.sha1(f'{ev["city"]}|{norm(ev["title"])}|{ev["start"]}'.encode()).hexdigest()[:12]


def times_in(text):
    out = []
    for h, m in re.findall(r"\bore\s+(\d{1,2})(?:[.:,](\d{2}))?", text, re.I):
        if int(h) < 24 and int(m or 0) < 60:
            t = f"{int(h):02d}:{m or '00'}"
            if t not in out:
                out.append(t)
    return out


def sessions_from_text(text, start, end):
    """Da 'martedì 22 dicembre alle ore 20; mercoledì 23 dicembre alle ore 15.30 e alle ore 20.30' alle singole repliche."""
    a, b = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
    hits = [m for m in re.finditer(r"\b(\d{1,2})\s+(" + _MON + r")\b", text, re.I)]
    out = []
    for i, m in enumerate(hits):
        chunk = text[m.end(): min(hits[i + 1].start() if i + 1 < len(hits) else len(text), m.end() + 90)]
        for y in {a.year, b.year}:
            try:
                d = dt.date(y, MONTHS[m[2].lower()], int(m[1]))
            except ValueError:
                continue
            if a <= d <= b:
                out += [f"{d.isoformat()}T{t}" for t in times_in(chunk)]
    if not out and start == end:
        out = [f"{start}T{t}" for t in times_in(text)[:1]]
    return sorted(set(out))
