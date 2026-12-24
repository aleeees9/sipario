# Sipario

Il cartellone degli spettacoli dal vivo nelle città che ti interessano: balletto, opera, concerti, teatro, musical, stand-up, mostre e feste.

- **Ogni mattina e ogni pomeriggio** GitHub Actions legge i siti dei teatri e delle biglietterie, unisce i doppioni e ripubblica la pagina.
- **Se c'è qualcosa di nuovo** apre una segnalazione che ti arriva per email. Il lunedì aggiunge gli spettacoli della settimana.
- **Calendari**: `feeds/<città>.ics`, `feeds/<città>-comicita.ics`, `feeds/<città>-mostre.ics`, da sottoscrivere sul telefono.

## Personalizzare

| Cosa | Dove |
| --- | --- |
| Aggiungere una città | Actions → *Aggiungi una città* → Run workflow |
| Artisti o titoli da segnalare per primi | `watch` in `cities.json` |
| Correggere il genere di un artista | `names.json` |

## In locale

    python3 -m collector.run
    python3 -m http.server 8765 -d site

Python 3.12, nessuna dipendenza. Di ogni spettacolo si pubblicano solo titolo, date, luogo e link alla fonte.
Se una fonte non risponde restano i suoi ultimi dati e la pagina lo segnala.
