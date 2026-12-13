#!/usr/bin/env python3
"""बिहार (पंचायत आम निर्वाचन नामावली, Crystal PDF) → CSV। उपयोग: parser_br.py <pdf> <out.csv>
PDF के हिंदी अक्षर text-layer में बिगड़े होते हैं, पर अंक/EPIC/क्रमांक ठीक निकलते हैं। इसलिए:
  क्रमांक, EPIC, मकान, उम्र, लिंग, रिश्ते का प्रकार  → text-layer (bbox) से
  मतदाता और रिश्तेदार का नाम                        → उसी पंक्ति की तस्वीर पर tesseract (hin) OCR
हर पन्ने पर 3 कॉलम x 10 पंक्ति के कार्ड हैं। पूरी PDF एक वार्ड की होती है (प्रा० नि० क्षे० सं०)।"""
import csv, html, os, re, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor

GEN = {"मनहलच": "महिला", "पपरर": "पुरुष"}              # text-layer का बिगड़ा रूप → असली
REL = {"नपतच": "पिता", "पनत": "पति", "मचतच": "माता"}
FIELDS = ["serial", "house", "name", "relation_type", "relative_name", "voter_uid", "gender", "age", "polling_station_no", "polling_site_no",
          "polling_station_name", "polling_site_name", "ward_no", "related_wards", "source_page", "needs_review"]
DPI = 300
WORD = re.compile(r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">(.*?)</word>', re.S)
REF = re.compile(r"^\d+/\d+/\d+$")


def words(pdf):
    t = subprocess.run(["pdftotext", "-bbox", pdf, "-"], capture_output=True, text=True, timeout=300).stdout
    out = []
    for p in t.split("<page ")[1:]:
        out.append([(float(a), float(b), float(c), float(d), html.unescape(e)) for a, b, c, d, e in WORD.findall(p)])
    return out


def lines(ws):
    ws = sorted(ws, key=lambda w: (round(w[1]), w[0])); out = []
    for w in ws:
        if out and abs(out[-1][0][1] - w[1]) <= 3: out[-1].append(w)
        else: out.append([w])
    return [sorted(l, key=lambda w: w[0]) for l in out]


def ocr(img):
    r = subprocess.run(["tesseract", img, "stdout", "-l", "hin", "--psm", "7"], capture_output=True, text=True, timeout=60)
    s = re.sub(r"\s+", " ", r.stdout).strip()
    return s.lstrip(":;|।- ").strip()


def clean_name(s):
    s = re.sub(r"[|_\[\]{}()<>/\\\d]", " ", s)
    return re.sub(r"\s+", " ", s).strip(" .:-")


def header(pdf, w1):
    """पहले पन्ने से वार्ड संख्या (अंक) और मतदान केंद्र (OCR)"""
    ward = ""
    top = sorted([w for w in w1 if w[0] > 440 and w[1] < 95], key=lambda w: (round(w[1]), w[0]))
    for i, w in enumerate(top):
        if w[4] == ":" and i + 1 < len(top) and re.fullmatch(r"\d{1,3}", top[i + 1][4]): ward = top[i + 1][4]
    d = tempfile.mkdtemp()
    subprocess.run(["pdftoppm", "-f", "1", "-l", "1", "-r", "200", "-gray", "-png", pdf, d + "/h"], check=True, timeout=120)
    img = [x for x in os.listdir(d) if x.endswith(".png")][0]
    from PIL import Image
    im = Image.open(d + "/" + img); w, h = im.size
    im.crop((0, int(h * 0.685), w, int(h * 0.755))).save(d + "/s.png")
    r = subprocess.run(["tesseract", d + "/s.png", "stdout", "-l", "hin", "--psm", "6"], capture_output=True, text=True, timeout=120)
    st = re.sub(r"\s+", " ", r.stdout).strip(); no = ""; nm = ""
    m = re.search(r"[:：][\s\-–—]*(\d{1,4})\s+(.+)$", st) or re.search(r"(\d{1,4})\s+(.+)$", st)
    if m: no, nm = m.group(1), m.group(2).strip()
    return ward, no, nm


FAST = os.environ.get("BR_FAST") == "1"      # तेज़ मोड: नामों का OCR नहीं (मकान संख्या, EPIC, बूथ के लिए काफ़ी)


def parse(pdf):
    W = words(pdf)
    if not W: raise ValueError("PDF खाली लगती है")
    ward, st_no, st_name = header(pdf, W[0])
    d = tempfile.mkdtemp()
    if not FAST: subprocess.run(["pdftoppm", "-r", str(DPI), "-gray", "-png", pdf, d + "/p"], check=True, timeout=900)
    pngs = sorted(x for x in os.listdir(d) if x.startswith("p") and x.endswith(".png"))
    if FAST: pngs = ["-"] * len(W)
    from PIL import Image
    sc = DPI / 72.0
    jobs, cards = [], []                                            # जॉब: (कार्ड, 'name'/'rel', तस्वीर की फ़ाइल)
    for pi, ws in enumerate(W):
        if pi >= len(pngs): break
        refs = [w for w in ws if REF.match(w[4])]
        if not refs: continue
        im = None if FAST else Image.open(d + "/" + pngs[pi])
        xs = sorted({round(r[0]) for r in refs})
        for r in refs:
            same = [w for w in ws if abs(w[1] - r[1]) < 6 and w[0] < r[0] and re.fullmatch(r"\d{1,5}", w[4])]
            epic = [w for w in ws if abs(w[1] - r[1]) < 6 and w[0] > r[2] and w[0] < r[2] + 60]
            if not same: continue
            serial = max(same, key=lambda w: w[0])[4]
            colL = r[0] - 36; colR = colL + 178
            box = [w for w in ws if colL - 2 <= w[0] < colR and r[1] + 8 < w[1] < r[1] + 62]
            ls = lines(box)
            c = {"serial": serial, "voter_uid": epic[0][4] if epic else "", "page": pi + 1, "house": "", "age": "", "gender": "", "relation_type": "", "name": "", "relative_name": "", "rev": False}
            if len(ls) < 4: c["rev"] = True
            for k, l in enumerate(ls[:4]):
                toks = [w[4] for w in l]
                col = next((w for w in l if w[4].startswith(":")), None)
                if k in (0, 1):
                    if k == 1: c["relation_type"] = REL.get(toks[0], "")
                    if not col: c["rev"] = True; continue
                    x0 = col[0] - 1.0; y0 = min(w[1] for w in l) - 2.5; y1 = max(w[3] for w in l) + 2.5
                    fn = "%s/c%d_%s_%d.png" % (d, pi, serial, k)
                    if not FAST: im.crop((int(x0 * sc), int(y0 * sc), int((colR - 2) * sc), int(y1 * sc))).save(fn)
                    if not FAST: jobs.append((c, "name" if k == 0 else "relative_name", fn))
                elif k == 2:
                    h = [t for t in toks if t.startswith(":")]
                    v = h[0][1:] if h else ""
                    if not v and col is None and len(toks) > 2: v = toks[-1]
                    if not re.fullmatch(r"[0-9A-Za-z/\-]+", v or ""): c["rev"] = True      # हिंदी/अजीब मकान संख्या
                    c["house"] = v
                elif k == 3:
                    for t in toks:
                        m = re.fullmatch(r":(\d{1,3})", t)
                        if m: c["age"] = m.group(1)
                    g = [t for t in toks if t.startswith(":") and not re.fullmatch(r":\d+", t)]
                    gt = g[-1][1:] if g else ""
                    c["gender"] = GEN.get(gt, "")
                    if not c["gender"]: c["rev"] = True
            if c["relation_type"] == "": c["rev"] = True
            cards.append(c)
    with ThreadPoolExecutor(max_workers=4) as ex:
        res = list(ex.map(lambda j: ocr(j[2]), jobs))
    for (c, f, _), s in zip(jobs, res):
        c[f] = clean_name(s)
        if not c[f]: c["rev"] = True
    rows = []
    for c in cards:
        rows.append({"serial": c["serial"], "house": c["house"], "name": c["name"], "relation_type": c["relation_type"], "relative_name": c["relative_name"],
                     "voter_uid": c["voter_uid"], "gender": c["gender"], "age": c["age"], "polling_station_no": st_no, "polling_site_no": st_no,
                     "polling_station_name": st_name, "polling_site_name": st_name, "ward_no": ward, "related_wards": "", "source_page": c["page"],
                     "needs_review": "Y" if c["rev"] else ""})
    rows.sort(key=lambda r: int(r["serial"]) if r["serial"].isdigit() else 0)
    return rows


def main():
    rows = parse(sys.argv[1])
    with open(sys.argv[2], "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS); w.writeheader(); w.writerows(rows)
    print("%d मतदाता" % len(rows))


if __name__ == "__main__":
    main()
