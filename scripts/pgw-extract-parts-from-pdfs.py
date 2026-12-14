"""Wyciąga listy części i nazwy urządzeń z rysunków PDF (Google Drive) do danych strony.

Kroki:
  1. pobiera każdy rysunek z data/drawings.json (publiczny link Drive) do katalogu cache,
  2. czyta tabelę „Lista części zamiennych” (poz., NR SAP, NAME, NAZWA) i nazwę urządzenia ze strony tytułowej,
  3. zapisuje wynik do --out (JSON) z raportem jakości; nic nie nadpisuje w data/.

Użycie:
  python scripts/pgw-extract-parts-from-pdfs.py --cache D:/pgw-pdf-cache --out D:/pgw-extract.json [--limit 20]
Wymaga: pymupdf (pip install pymupdf).
"""
import argparse, collections, json, os, re, sys, time, urllib.request

import pymupdf  # noqa: E402
from concurrent.futures import ProcessPoolExecutor

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UA = {"User-Agent": "Mozilla/5.0 pgw-parts-extractor"}
SAP_RX = re.compile(r"^[A-Z]{1,3}-?[0-9][0-9A-Z\-./]{3,}$")
ZUN_RX = re.compile(r"^ZUN-?\d{3,}$")


def load(name):
    with open(os.path.join(ROOT, "data", name), encoding="utf-8") as f:
        x = json.load(f)
    return x if isinstance(x, list) else (x.get("items") or x.get(name.split(".")[0]) or [])


def fetch(file_id, path):
    if os.path.exists(path) and os.path.getsize(path) > 1000:
        return True
    url = f"https://drive.google.com/uc?export=download&id={file_id}"
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=90) as r:
                data = r.read()
            if data[:4] != b"%PDF":
                return False
            with open(path, "wb") as f:
                f.write(data)
            return True
        except Exception:
            time.sleep(3 * (attempt + 1))
    return False


def clean(s):
    return re.sub(r"\s+", " ", (s or "").replace("\u00ad", "")).strip()


def header_map(cells):
    """Zwraca indeksy kolumn: pos, sap, sapun, en, pl."""
    h = [clean(c).upper().replace(" ", "") for c in cells]
    m = {}
    for i, c in enumerate(h):
        if c in ("NO", "NO.", "LP", "LP.", "POZ", "POZ.", "NR", "POS", "POS.") and "pos" not in m:
            m["pos"] = i
        elif "SAP" in c and ("UN" in c or "UNI" in c):
            m["sapun"] = i
        elif "SAP" in c or c in ("INDEKS", "INDEX", "KOD"):
            m.setdefault("sap", i)
        elif c in ("NAME", "DESCRIPTION", "ENGLISH", "PARTNAME"):
            m["en"] = i
        elif c in ("NAZWA", "OPIS", "POLSKI", "NAZWACZĘŚCI"):
            m["pl"] = i
    return m if "sap" in m and ("pl" in m or "en" in m) else None


HEAD_KEYS = [
    ("sapun", re.compile(r"^(NR )?SAP ?UN\.?$|^UNI$|^INU$", re.I)),
    ("sap", re.compile(r"^(NR )?SAP$|^IN[DS]EKS$|^INDEX$|^ITEM NO\.?$|^KOD$|^NR CZ[EĘ][SŚ]CI$", re.I)),
    ("pos", re.compile(r"^(NO|LP|POZ|POS|NR)\.?$", re.I)),
    ("en", re.compile(r"^(PART NAME|NAME|IN ENGLISH|DESCRIPTION|ENGLISH|EN)$", re.I)),
    ("pl", re.compile(r"^(NAZWA|OPIS|NAZWA CZĘŚCI|PL)$", re.I)),
]
POS_SAP = re.compile(r"^(\d{1,3}[A-Z]?(?:[-,]\d{1,3})*)\s+([A-Z]{1,3}-?[0-9][0-9A-Z\-./]{3,})$")
# kolumny pamiętane między stronami: tabela ciągnie się na kolejnej stronie bez nagłówka
_last_cols = None


def head_key(t):
    for key, rx in HEAD_KEYS:
        if rx.match(t):
            return key
    return None


def layout_rows(page):
    """Tabela bez linii siatki: wiersze od indeksu SAP, kolumny nazw z grupowania położeń tekstu."""
    global _last_cols
    lines = []
    for b in page.get_text("dict")["blocks"]:
        for l in b.get("lines", []):
            t = clean("".join(sp["text"] for sp in l["spans"]))
            if t:
                x0, y0, x1, y1 = l["bbox"]
                lines.append([t, x0, y0, None])
    sap_head = next((l for l in lines if head_key(l[0]) == "sap"), None)
    if sap_head:
        hy = sap_head[2]
        header = sorted([l for l in lines if abs(l[2] - hy) < 3], key=lambda l: l[1])
        keys = [head_key(l[0]) or "other" for l in header]
        sap_i = keys.index("sap")
        right = [k for k in keys[sap_i + 1:] if k != "sapun"]
        if not any(k in ("en", "pl") for k in right):
            return []
        _last_cols = right
        body = [l for l in lines if l[2] > hy + 2]
    elif _last_cols and page.number > 0:
        right = _last_cols
        body = lines
    else:
        return []
    # „1 ZY075601” w jednej linii: rozdziel pozycję i indeks
    for l in body:
        m = POS_SAP.match(l[0])
        if m:
            l[3] = m.group(1)
            l[0] = m.group(2)
    cand = [l for l in body if SAP_RX.match(l[0].replace(" ", "")) and not ZUN_RX.match(l[0].replace(" ", ""))]
    if not cand:
        return []
    mode = collections.Counter(round(l[1] / 4) for l in cand).most_common(1)[0][0] * 4
    anchors = sorted([l for l in cand if abs(l[1] - mode) <= 12], key=lambda l: l[2])
    sap_x = min(a[1] for a in anchors)
    sap_right = max(a[1] for a in anchors) + 10
    aset = {id(a) for a in anchors}
    rest = [l for l in body if id(l) not in aset and l[1] > sap_right and not ZUN_RX.match(l[0].replace(" ", ""))]
    # kolumna kodów fabrycznych bez nagłówka (np. R21020018, DT8181-830102): pomijamy
    code_rx = re.compile(r"^(?=.*\d)[A-Z0-9][A-Z0-9\-./]{5,}$")
    buckets = collections.defaultdict(list)
    for l in rest:
        buckets[round(l[1] / 8)].append(bool(code_rx.match(l[0])))
    code_b = {b for b, v in buckets.items() if len(v) >= 3 and sum(v) / len(v) > 0.7}
    skip = {id(l) for l in rest if round(l[1] / 8) in code_b}
    rest = [l for l in rest if id(l) not in skip]
    cnt = collections.Counter(round(l[1]) for l in rest)
    need = 2 if len(anchors) >= 4 else 1
    xs = sorted(x for x, c in cnt.items() if c >= need) or sorted(cnt)
    k = len(right)
    cuts = []
    if k > 1 and len(xs) > 1:
        gaps = sorted(((xs[n + 1] - xs[n], n) for n in range(len(xs) - 1)), reverse=True)[: k - 1]
        cuts = sorted(xs[n + 1] for _, n in gaps)
    def col(x0):
        return right[min(sum(1 for c in cuts if x0 >= c - 3), k - 1)]
    rows = []
    for i, a in enumerate(anchors):
        top = a[2] - 3
        bottom = anchors[i + 1][2] - 3 if i + 1 < len(anchors) else 1e9
        cell = {"pos": [a[3]] if a[3] else [], "sapun": [], "en": [], "pl": [], "other": []}
        for l in body:
            t, x0, y0 = l[0], l[1], l[2]
            if id(l) in aset or id(l) in skip or not (top <= y0 < bottom):
                continue
            if ZUN_RX.match(t.replace(" ", "")):
                cell["sapun"].append(t)
            elif x0 < sap_x - 2 and not a[3]:
                cell["pos"].append(t)
            elif x0 > sap_right:
                cell[col(x0)].append(t)
        rows.append({"position": " ".join(cell["pos"]), "partIndex": a[0].replace(" ", ""),
                     "sapUn": "".join(cell["sapun"]).replace(" ", ""),
                     "nameEn": clean(" ".join(cell["en"])), "namePl": clean(" ".join(cell["pl"])),
                     "_other": clean(" ".join(cell["other"]))})
    # kolumna z polskimi nazwami pod złym nagłówkiem (np. „MATERIAL”)
    if rows and "pl" not in right:
        oth = [r["_other"] for r in rows if r["_other"]]
        if len(oth) >= len(rows) * 0.5 and sum(bool(re.search("[ĄĆĘŁŃÓŚŹŻ]", o)) for o in oth) >= len(oth) * 0.2:
            for r in rows:
                r["namePl"] = r["_other"]
    for r in rows:
        r.pop("_other", None)
    return rows


def extract_pdf(path):
    global _last_cols
    _last_cols = None
    doc = pymupdf.open(path)
    title = ""
    first = doc[0].get_text() if len(doc) else ""
    lines = [clean(x) for x in first.splitlines() if clean(x)]
    for i, line in enumerate(lines):
        if re.match(r"^[A-Z]{0,3}-?\d{4,7}\s*[-–]\s*\S", line):
            title = line
            # tytuł bywa złamany na 2-3 linie (np. „BĘBNOWA NA GWOŹDZIE 45-90MM”, „115MM /LUND/”)
            for nxt in lines[i + 1:i + 4]:
                if re.match(r"^(TOYA S\.?A|AKTUALIZACJA|W WYNIKU|_{5,}|RYSUNEK|LISTA|CZ[EĘ][SŚ]CI ZAMIENNE)", nxt, re.I):
                    break
                title += " " + nxt
            title = clean(title)
            break
    parts = []
    for page in doc:
        try:
            tabs = page.find_tables()
        except Exception:
            continue
        for t in tabs.tables:
            hm = None
            for row in t.rows:
                cells = []
                for c in row.cells:
                    cells.append(clean(page.get_textbox(pymupdf.Rect(c))) if c else "")
                if hm is None:
                    hm = header_map(cells)
                    continue
                g = lambda k: cells[hm[k]] if k in hm and hm[k] < len(cells) else ""
                sap = g("sap").replace(" ", "")
                if not SAP_RX.match(sap):
                    continue
                parts.append({
                    "position": g("pos"),
                    "partIndex": sap,
                    "sapUn": g("sapun").replace(" ", ""),
                    "nameEn": g("en"),
                    "namePl": g("pl"),
                })
    # drugi sposób (układ tekstu) i wybór lepszego wyniku: find_tables bywa myli kolumny
    alt = []
    for page in doc:
        alt.extend(layout_rows(page))
    def score(rows):
        return sum(2 * bool(r["namePl"]) + bool(r["nameEn"]) for r in rows) + len({r["partIndex"] for r in rows})
    if score(alt) > score(parts):
        parts = alt
    # duplikaty (ta sama pozycja i indeks na kilku stronach)
    seen, uniq = set(), []
    for p in parts:
        k = (p["position"], p["partIndex"])
        if k not in seen:
            seen.add(k)
            uniq.append(p)
    return title, uniq, len(doc)


def process_one(job):
    did, idx, fname, fid, cache = job
    base = {"drawingId": did, "deviceIndex": idx, "fileName": fname}
    path = os.path.join(cache, fid + ".pdf")
    if not fetch(fid, path):
        return {**base, "status": "no_download"}
    try:
        title, rows, pages = extract_pdf(path)
    except Exception as e:  # noqa
        return {**base, "status": f"error: {e}"}
    return {**base, "title": title, "pages": pages, "status": "ok" if rows else "no_table", "parts": rows}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--all", action="store_true", help="także urządzenia, które już mają listę części")
    a = ap.parse_args()
    os.makedirs(a.cache, exist_ok=True)

    parts = load("parts.json")
    have = {p["deviceIndex"] for p in parts}
    drawings = [d for d in load("drawings.json") if d.get("driveFileId")]
    todo = [d for d in drawings if a.all or d["deviceIndex"] not in have]
    if a.limit:
        todo = todo[: a.limit]

    results, stats = [], {"total": len(todo), "downloaded": 0, "no_download": 0, "with_parts": 0, "no_table": 0, "errors": 0, "parts": 0}
    jobs = [(d["id"], d["deviceIndex"], d.get("fileName"), d["driveFileId"], a.cache) for d in todo]
    with ProcessPoolExecutor(max_workers=a.workers) as pool:
        for i, res in enumerate(pool.map(process_one, jobs, chunksize=2), 1):
            st = res["status"]
            if st == "no_download":
                stats["no_download"] += 1
            else:
                stats["downloaded"] += 1
                if st == "ok":
                    stats["with_parts"] += 1
                    stats["parts"] += len(res["parts"])
                elif st == "no_table":
                    stats["no_table"] += 1
                else:
                    stats["errors"] += 1
            results.append(res)
            if i % 50 == 0:
                print(f"{i}/{len(todo)} {stats}", flush=True)
                with open(a.out, "w", encoding="utf-8") as f:
                    json.dump({"stats": stats, "results": results}, f, ensure_ascii=False)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump({"stats": stats, "results": results}, f, ensure_ascii=False)
    print("GOTOWE", stats)


if __name__ == "__main__":
    main()
