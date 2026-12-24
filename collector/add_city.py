"""Aggiunge una città a cities.json, trovando da sola le fonti disponibili. Uso: CITY="Bologna" COUNTRY=IT python -m collector.add_city"""
import json, os, pathlib, sys, urllib.parse
from .util import fetch, jsonld_events, norm

ROOT = pathlib.Path(__file__).resolve().parent.parent
COUNTRIES = {"IT": ("italy", "Europe/Rome", "eventbrite.it"), "GB": ("united-kingdom", "Europe/London", "eventbrite.co.uk"),
             "FR": ("france", "Europe/Paris", ""), "ES": ("spain", "Europe/Madrid", ""), "DE": ("germany", "Europe/Berlin", ""),
             "IE": ("ireland", "Europe/Dublin", ""), "PT": ("portugal", "Europe/Lisbon", ""), "NL": ("netherlands", "Europe/Amsterdam", "")}


def main():
    name, cc = os.environ.get("CITY", "").strip(), os.environ.get("COUNTRY", "IT").strip().upper()
    slug = norm(name).replace(" ", "-")
    if not slug or cc not in COUNTRIES:
        sys.exit("Serve una città e un paese tra: " + ", ".join(COUNTRIES))
    path = ROOT / "cities.json"
    cfg = json.loads(path.read_text("utf-8"))
    if any(c["id"] == slug for c in cfg["cities"]):
        sys.exit(f"{name} c'è già")
    q = urllib.parse.urlencode({"q": name, "countrycodes": cc.lower(), "format": "json", "limit": 1})
    hit = json.loads(fetch(f"https://nominatim.openstreetmap.org/search?{q}"))
    if not hit:
        sys.exit(f"Non trovo {name} in {cc}")
    country, tz, _ = COUNTRIES[cc]
    sources = [{"type": "eventbrite", "slug": f"{country}--{slug}"}]
    if cc == "IT":
        try:
            if jsonld_events(fetch(f"https://iltaccodibacco.it/{slug}/")):
                sources.insert(0, {"type": "taccodibacco", "slug": slug})
        except Exception as x:
            print("Il Tacco di Bacco non copre questa città:", x)
    city = {"id": slug, "name": name, "country": cc, "tz": tz, "lat": round(float(hit[0]["lat"]), 4), "lon": round(float(hit[0]["lon"]), 4),
            "radius_km": 25, "sources": sources}
    cfg["cities"].append(city)
    path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", "utf-8")
    print("Aggiunta", json.dumps(city, ensure_ascii=False))


if __name__ == "__main__":
    main()
