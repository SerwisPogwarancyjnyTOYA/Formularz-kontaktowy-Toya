"""Wpina wynik pgw-extract-parts-from-pdfs.py do danych strony.

Zapisuje:
  data/parts-pdf-v85.json   – zwarte listy części: {drawingId: {d: deviceIndex, t: tytuł, r: [[poz, indeks, PL, EN, ZUN], ...]}}
  data/devices.json         – prawdziwe nazwy urządzeń z PDF zamiast „rysunek części … (PDF Drive)”, hasPartsList, catalogStatus
  data/drawings.json        – partCount, partsStatus, tytuł z PDF
  reports/pdf-parts-v85.md  – raport jakości (co weszło, co pominięto i dlaczego)

Użycie: python scripts/pgw-merge-pdf-parts.py --in extract.json
"""
import argparse, collections, json, os, re, sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOURCE = "pdf-extract-v85-drive"
GENERIC = re.compile(r"rysunek części|\(PDF Drive\)|^Czesci[_ ]zamienne", re.I)
BRANDS = {"LUND", "STHOR", "YATO", "VOREL", "FLO", "FALA", "TOYA"}


def jload(name):
    with open(os.path.join(ROOT, "data", name), encoding="utf-8") as f:
        return json.load(f)


def jsave(name, obj, compact=False):
    with open(os.path.join(ROOT, "data", name), "w", encoding="utf-8", newline="\n") as f:
        if compact:
            json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
        else:
            json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")


def is_generic(title, idx):
    t = (title or "").strip()
    return not t or GENERIC.search(t) is not None or t.upper() == (idx or "").upper()


def file_is_for(r, idx):
    """Plik nazwany indeksem urządzenia (Czesci_zamienne_<indeks>.pdf): literówka w tytule PDF, nie inne urządzenie."""
    fn = (r.get("fileName") or "").upper()
    return re.search(r"_" + re.escape(idx.upper()) + r"(\.PDF$|_)", fn) is not None


def digits(s):
    return re.sub(r"\D", "", s or "")


def parse_title(title, device_index):
    """'79106 - SZLIFIERKA KĄTOWA 710W 115MM /LUND/' -> ('SZLIFIERKA KĄTOWA 710W 115MM', 'LUND', zgodność indeksu)."""
    m = re.match(r"^\s*([A-Z]{0,3}-?\d{4,7}[A-Z]?)\s*[-–]\s*(.+)$", title or "")
    if not m:
        return "", "", False
    idx, rest = m.group(1), m.group(2).strip()
    brand = ""
    b = re.search(r"/\s*([A-ZĄĆĘŁŃÓŚŹŻ ]+?)\s*/\s*$", rest)
    if b:
        brand = b.group(1).strip()
        rest = rest[: b.start()].strip()
    rest = re.sub(r"\s+", " ", rest).strip(" -–,")
    same = digits(idx) == digits(device_index) or digits(device_index).endswith(digits(idx))
    return rest, brand, same


def good_row(r):
    name = (r.get("namePl") or r.get("nameEn") or "").strip()
    return bool(name) and len(name) <= 120 and not re.fullmatch(r"[\d\W]+", name)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="src", required=True)
    a = ap.parse_args()
    with open(a.src, encoding="utf-8") as f:
        ext = json.load(f)

    devices, drawings, parts = jload("devices.json"), jload("drawings.json"), jload("parts.json")
    have_drawing = {p["drawingId"] for p in parts}
    dev_by_idx = {d["deviceIndex"]: d for d in devices}
    drw_by_id = {d["id"]: d for d in drawings}

    out, stats, skipped, renamed, mismatch = {}, collections.Counter(), [], [], []
    # urządzenia, które już mają części w parts.json (np. scalone PDF-y v79-v81), też mają listę
    for idx in {p["deviceIndex"] for p in parts}:
        if idx in dev_by_idx and not dev_by_idx[idx].get("hasPartsList"):
            dev_by_idx[idx]["hasPartsList"] = True
            stats["flag_from_parts_json"] += 1
    for r in ext["results"]:
        did, idx = r["drawingId"], r["deviceIndex"]
        stats["pdf"] += 1
        if r["status"] != "ok":
            stats["skip_" + r["status"].split(":")[0]] += 1
            skipped.append((idx, r.get("fileName") or did, r["status"]))
            continue
        if did in have_drawing:
            stats["skip_already_has_parts"] += 1
            continue
        rows = [x for x in r["parts"] if good_row(x)]
        if len(rows) < 1:
            stats["skip_too_few_rows"] += 1
            skipped.append((idx, r.get("fileName") or did, f"tylko {len(rows)} poprawnych wierszy"))
            continue
        name, brand, same = parse_title(r.get("title", ""), idx)
        typo = bool(name) and not same and file_is_for(r, idx)
        same = same or typo
        if typo:
            mismatch.append((idx, r["title"]))
        out[did] = {"d": idx, "t": r.get("title", "") if same else "",
                    "r": [[x["position"], x["partIndex"], x["namePl"], x["nameEn"], x.get("sapUn", "")] for x in rows]}
        stats["drawings_with_parts"] += 1
        stats["parts"] += len(rows)

        dr = drw_by_id.get(did)
        if dr:
            dr["partCount"] = len(rows)
            dr["partsStatus"] = SOURCE
        dev = dev_by_idx.get(idx)
        if dev:
            dev["hasPartsList"] = True
            if dev.get("catalogStatus") == "pdf-only":
                dev["catalogStatus"] = "pdf-and-parts-list"
            if name and same:
                if is_generic(dev.get("title"), idx) or GENERIC.search(dev.get("deviceName") or ""):
                    renamed.append((idx, dev.get("title"), name))
                    dev["title"] = dev["deviceName"] = name
                    dev["displayTitle"] = f"{idx} — {name}"
                    dev["headerSource"] = SOURCE
                    dev["headerConfidence"] = "high"
                if brand in BRANDS and dev.get("brand") in (None, "", "INNE"):
                    dev["brand"] = brand
            if dr and name and same and is_generic(dr.get("title"), idx):
                dr["title"] = f"{idx} - {name}" + (f" /{brand}/" if brand else "")

    # nazwy urządzeń także z PDF-ów, które mają tytuł, ale nie tabelę
    for r in ext["results"]:
        if r["drawingId"] in out or not r.get("title"):
            continue
        idx = r["deviceIndex"]
        name, brand, same = parse_title(r["title"], idx)
        same = same or (bool(name) and file_is_for(r, idx))
        dev = dev_by_idx.get(idx)
        if dev and name and same and is_generic(dev.get("title"), idx):
            renamed.append((idx, dev.get("title"), name))
            dev["title"] = dev["deviceName"] = name
            dev["displayTitle"] = f"{idx} — {name}"
            dev["headerSource"] = SOURCE

    # części opisane tylko na zdjęciach w PDF (data/parts-photo-labels-v87.json)
    photo_path = os.path.join(ROOT, "data", "parts-photo-labels-v87.json")
    if os.path.exists(photo_path):
        with open(photo_path, encoding="utf-8") as f:
            photo = {k: v for k, v in json.load(f).items() if not k.startswith("_")}
        for idx, items in photo.items():
            drw = next((d for d in drawings if d["deviceIndex"] == idx and d.get("driveFileId") and d["id"] not in have_drawing), None)
            if not drw or drw["id"] in out:
                continue
            out[drw["id"]] = {"d": idx, "t": "", "r": [["", sap, pl, en, ""] for sap, pl, en in items]}
            drw["partCount"] = len(items)
            drw["partsStatus"] = "pdf-photo-labels-v87"
            if idx in dev_by_idx:
                dev_by_idx[idx]["hasPartsList"] = True
            stats["photo_label_devices"] += 1
            stats["parts"] += len(items)
    stats["devices_renamed"] = len(renamed)
    stats["title_index_mismatch"] = len(mismatch)
    jsave("parts-pdf-v85.json", out, compact=True)
    jsave("devices.json", devices)
    jsave("drawings.json", drawings)

    with_list = sum(1 for d in devices if d.get("hasPartsList"))
    generic_left = sum(1 for d in devices if is_generic(d.get("title"), d.get("deviceIndex")))
    os.makedirs(os.path.join(ROOT, "reports"), exist_ok=True)
    with open(os.path.join(ROOT, "reports", "pdf-parts-v85.md"), "w", encoding="utf-8", newline="\n") as f:
        f.write("# Listy części z rysunków PDF (v85)\n\n")
        f.write("Źródło: rysunki PDF z Google Drive (warstwa tekstowa, tabela „NO./LP | NR SAP | NAME | NAZWA”).\n\n")
        f.write(f"- przejrzane PDF-y: {stats['pdf']}\n- rysunki z nową listą części: {stats['drawings_with_parts']}\n")
        f.write(f"- nowe pozycje części: {stats['parts']}\n- urządzenia z listą części łącznie: {with_list} z {len(devices)}\n")
        f.write(f"- urządzenia z poprawioną nazwą: {len(renamed)}\n- urządzenia nadal z nazwą ogólną: {generic_left}\n")
        f.write(f"- tytuł PDF z literówką w indeksie (nazwa wzięta z pliku urządzenia): {len(mismatch)}\n\n")
        f.write("## Pominięte (do ręcznego sprawdzenia)\n\n| Urządzenie | Plik | Powód |\n|---|---|---|\n")
        for idx, fn, why in sorted(skipped):
            f.write(f"| {idx} | {fn} | {why} |\n")
        f.write("\n## Literówka w indeksie w tytule PDF (nazwa wzięta, bo plik jest nazwany indeksem urządzenia)\n\n| Urządzenie | Tytuł w PDF |\n|---|---|\n")
        for idx, t in sorted(mismatch):
            f.write(f"| {idx} | {t} |\n")
    print(dict(stats), "with_list", with_list, "generic_left", generic_left)


if __name__ == "__main__":
    main()
