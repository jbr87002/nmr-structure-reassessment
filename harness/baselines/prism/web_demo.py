"""Submit the cases to the PRISM web demo (prism.uni-muenster.de) and parse its pages.

The demo was used before the released checkpoint was run locally (run.py); it
is kept as a cross-check. Each case is posted once with the formula, solvent,
1H list as text, 13C list, beam size 10 and nominal frequencies of 400/101 MHz
(the case files give none). No ground-truth SMILES is sent. Pages are saved in
vendor/web_raw/ and the formula-aware ranking the page shows is written out in
the same layout as run.py's output.

  python web_demo.py submit case01 case03 ...   # post (skips cases already saved)
  python web_demo.py parse                       # pages -> ../data/prism/results/web_candidates.csv
"""
import csv, json, pathlib, re, sys, time, urllib.parse, urllib.request

HERE = pathlib.Path(__file__).resolve().parent
CASES = HERE.parents[2] / "data" / "cases"
PRISM_DATA = HERE.parents[2] / "data" / "prism"
RAW = HERE / "vendor" / "web_raw"
SOLVENT = {"C5D5N": "pyridine-d5"}


def proton_text(p):
    parts = [p.get("multiplicity") or "m"]
    js = p.get("j_hz") or []
    js = js if isinstance(js, list) else [js]
    if js:
        parts.append("J = " + ", ".join(str(j) for j in js) + " Hz")
    if p.get("integration"):
        parts.append(p["integration"])
    return f"{p['shift']:.2f} ({', '.join(parts)})"


def submit(case_ids):
    key = {k["case_id"]: k for k in json.load(open(CASES / "key.json"))}
    RAW.mkdir(parents=True, exist_ok=True)
    for cid in case_ids:
        if (RAW / f"{cid}.html").exists():
            continue
        data = json.load(open(CASES / "public" / f"{cid}.json"))
        form = {"molecular_formula": key[cid]["published_formula"], "ground_truth_smiles": "",
                "solvent": SOLVENT.get(data["solvent"], data["solvent"]),
                "frequency_h": "400", "frequency_c": "101",
                "h_peaks": ", ".join(proton_text(p) for p in data["h1"]),
                "c_peaks": ", ".join(f"{c['shift']:g}" for c in data["c13"]), "beam_size": "10"}
        request = urllib.request.Request("https://prism.uni-muenster.de/predict",
                                         data=urllib.parse.urlencode(form).encode(),
                                         headers={"User-Agent": "prism-baseline-script"})
        page = urllib.request.urlopen(request, timeout=600).read().decode()
        (RAW / f"{cid}.html").write_text(page)
        (RAW / f"{cid}.input.json").write_text(json.dumps(form, indent=1))
        print(cid, flush=True)
        time.sleep(3)


def candidates(section):
    text = re.sub(r"<[^>]+>", " ", section)
    return re.findall(r"#\d+\s+(\S+)\s+⧉", text)


def parse():
    out = []
    for page_path in sorted(RAW.glob("case*.html")):
        cid, page = page_path.stem, page_path.read_text()
        i = page.find("Formula-aware ranking")
        beam = candidates(page[:i])
        aware = candidates(page[i:page.find("Pairwise Tanimoto", i)])
        matched = re.findall(r"Atom counts\s*(=|≠)", re.sub(r"<[^>]+>", " ", page[i:page.find("Pairwise Tanimoto", i)]))
        for n, smiles in enumerate(aware, 1):
            out.append({"case_id": cid, "beam_rank": beam.index(smiles) + 1 if smiles in beam else "",
                        "rerank": n, "score": "", "smiles": smiles, "formula": "",
                        "formula_match": int(matched[n - 1] == "=") if n <= len(matched) else ""})
    path = PRISM_DATA / "results" / "web_candidates.csv"
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(out[0]))
        writer.writeheader()
        writer.writerows(out)
    print(f"wrote {path}: {len({r['case_id'] for r in out})} cases")


if __name__ == "__main__":
    {"submit": lambda: submit(sys.argv[2:]), "parse": parse}[sys.argv[1]]()
