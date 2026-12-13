"""व्यूहरचना: उम्मीदवारों के जमा किए PDF को अपने आप मतदाता सूची में बदलने वाला कर्मचारी।
GitHub Actions इसे हर कुछ मिनट पर चलाता है।  SUPABASE_URL और SUPABASE_SERVICE_KEY सिर्फ़ GitHub Secrets में रहते हैं।

चलाने का क्रम:  नया (status=uploaded) अनुरोध उठाओ → PDF उतारो → पार्स → जाँच → डालो → ready / failed
जाँच में कुछ भी खटके तो गलत सूची नहीं डाली जाती; अनुरोध 'failed' हो जाता है और उम्मीदवार को हिंदी में कारण दिखता है।
"""
import csv, difflib, json, os, re, subprocess, sys, tempfile, urllib.parse as up, urllib.request as ur, urllib.error as ue

def _clean_url(u):
    u = u.strip().strip("\"'").rstrip("/")
    u = re.sub(r"/(rest|auth|storage)/v1.*$", "", u)
    if u and not u.startswith("http"): u = "https://" + u
    return u
URL = _clean_url(os.environ.get("SUPABASE_URL", ""))
KEY = os.environ.get("SUPABASE_SERVICE_KEY", "").strip().strip("\"'")
HERE = os.path.dirname(os.path.abspath(__file__))
STUCK_MIN = 60          # 'processing' इससे ज़्यादा अटकी रहे तो फिर से कोशिश
MIN_VOTERS = 30


class Transient(Exception):
    """नेटवर्क/सर्वर की अस्थायी दिक्कत: अनुरोध वैसा ही छोड़ो, अगली बार फिर कोशिश होगी"""


def api(method, path, body=None, headers=None, raw=False):
    h = {"apikey": KEY, "Authorization": "Bearer " + KEY}
    if body is not None and not raw: h["Content-Type"] = "application/json"
    h.update(headers or {})
    data = body if raw else (json.dumps(body).encode() if body is not None else None)
    req = ur.Request(URL + path, data=data, method=method, headers=h)
    try:
        with ur.urlopen(req, timeout=120) as r:
            b = r.read()
            return b if raw == "bin" else (json.loads(b) if b else None)
    except ue.HTTPError as e:
        msg = e.read().decode("utf-8", "ignore")[:300]
        if e.code >= 500 or e.code == 429: raise Transient("%s %s -> %s" % (method, path, e.code))
        raise RuntimeError("%s %s -> %s %s" % (method, path, e.code, msg))
    except (ue.URLError, TimeoutError, ConnectionError) as e:
        raise Transient(str(e))


def download(path):
    req = ur.Request(URL + "/storage/v1/object/list-pdfs/" + up.quote(path), headers={"apikey": KEY, "Authorization": "Bearer " + KEY})
    try:
        with ur.urlopen(req, timeout=180) as r: return r.read()
    except ue.HTTPError as e:
        if e.code >= 500: raise Transient("download %s" % e.code)
        raise FileNotFoundError(path)
    except (ue.URLError, TimeoutError, ConnectionError) as e:
        raise Transient(str(e))


# ---------------------------------------------------------------- पार्स और जाँच
def parse_pdf(pdf, out_csv, code="", fast=False):
    r = subprocess.run([sys.executable, os.path.join(HERE, "parser_br.py" if str(code).startswith("BR-") else "parser_up.py"), pdf, out_csv], capture_output=True, text=True, timeout=3300, env=dict(os.environ, BR_FAST="1" if fast else "0"))
    if r.returncode != 0 or not os.path.exists(out_csv) or os.path.getsize(out_csv) < 10:
        raise ValueError("इस PDF में मतदाताओं की सूची नहीं मिली। आयोग की साइट से ग्राम पंचायत की मतदाता सूची वाली PDF ही डालें।")
    with open(out_csv, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def header_text(pdf, region=(0.02, 0.12)):
    """पहले पन्ने के ऊपरी हिस्से से OCR (text-layer के हिंदी अक्षर बिगड़े होते हैं)"""
    d = tempfile.mkdtemp()
    subprocess.run(["pdftoppm", "-f", "1", "-l", "1", "-r", "200", "-gray", "-png", pdf, d + "/h"], check=True, timeout=120)
    img = [x for x in os.listdir(d) if x.endswith(".png")][0]
    from PIL import Image
    im = Image.open(d + "/" + img); w, h = im.size
    im.crop((0, int(h * region[0]), w, int(h * region[1]))).save(d + "/c.png")
    r = subprocess.run(["tesseract", d + "/c.png", "stdout", "-l", "hin", "--psm", "6"], capture_output=True, text=True, timeout=120)
    return r.stdout


def norm_dev(s):
    s = re.sub(r"[़‌‍]", "", s)
    return re.sub(r"[^ऀ-ॿ]", "", s)


def gp_name_matches(hdr, gp_name):
    """हेडर में ग्राम पंचायत का नाम (ढीला मिलान, OCR की छोटी गलतियाँ माफ़)"""
    t, n = norm_dev(hdr), norm_dev(gp_name)
    if len(n) < 2: return True
    sm = difflib.SequenceMatcher(None, t, n, autojunk=False)
    best = sm.find_longest_match(0, len(t), 0, len(n)).size
    if best >= max(2, round(len(n) * 0.6)): return True
    # खिसकी हुई खिड़कियों पर अनुपात
    for i in range(0, max(1, len(t) - len(n) + 1)):
        if difflib.SequenceMatcher(None, t[i:i + len(n) + 2], n).ratio() >= 0.6: return True
    return False


def check(rows, pdf, gp_name):
    """(कारण या None, चेतावनियाँ)। कारण मिला तो सूची नहीं डाली जाएगी।"""
    n = len(rows)
    if n < MIN_VOTERS: return "सिर्फ़ %d मतदाता मिले; PDF अधूरी या साफ़ नहीं लगती।" % n, []
    ids = [r["voter_uid"] for r in rows]
    if len(set(ids)) < n * 0.98: return "PDF में एक ही मतदाता ID कई बार निकली; सूची भरोसेमंद नहीं।", []
    ser = sorted({int(r["serial"]) for r in rows if str(r.get("serial", "")).isdigit()})
    if len(ser) < n * 0.9: return "मतदाता क्रमांक ठीक से नहीं पढ़े जा सके।", []
    missing = ser[-1] - len(ser)
    if missing > max(5, ser[-1] * 0.02):
        return "क्रमांक 1 से %d तक होने चाहिए पर %d मतदाता छूटे लगते हैं। पूरी PDF (सारे पन्ने) डालें।" % (ser[-1], missing), []
    noname = sum(1 for r in rows if not r["name"].strip())
    if noname > n * 0.05: return "बहुत से नाम पढ़े नहीं जा सके; PDF साफ़ नहीं है।", []
    rev = sum(1 for r in rows if r.get("needs_review") == "Y")
    if rev > n * 0.6: return "बहुत से नाम अस्पष्ट हैं; PDF साफ़ नहीं है।", []
    try: hdr = header_text(pdf)
    except Exception: hdr = ""
    if hdr.strip() and not gp_name_matches(hdr, gp_name):
        return "यह PDF ग्राम पंचायत \"%s\" की नहीं लगती। सही ग्राम पंचायत की PDF डालें।" % gp_name, []
    warn = []
    if rev: warn.append("%d नाम अस्पष्ट (review)" % rev)
    if missing: warn.append("%d क्रमांक छूटे" % missing)
    return None, warn


# ---------------------------------------------------------------- Supabase
def q(s): return up.quote(str(s), safe="")


def insert_list(gp_id, rows):
    lst = api("POST", "/rest/v1/voter_lists", {"gp_id": gp_id, "source": "pdf"}, {"Prefer": "return=representation"})
    lid = lst[0]["id"]
    try:
        out, seen = [], set()
        for i, r in enumerate(rows):
            serial = r.get("serial", ""); uid = r.get("voter_uid", "")
            vid = uid or ("S" + (serial or str(i + 1)))
            if vid in seen: vid += "#" + serial
            seen.add(vid)
            out.append({"list_id": lid, "id": vid, "serial": int(serial) if serial.isdigit() else None,
                        "page_no": int(r["source_page"]) if str(r.get("source_page", "")).isdigit() else None,
                        "uid": uid, "name": r.get("name", ""), "relation": r.get("relation_type", ""), "rel_name": r.get("relative_name", ""),
                        "house": r.get("house", ""), "age": r.get("age", ""), "gender": r.get("gender", ""),
                        "ward": r.get("ward_no") or "—", "street": r.get("street", ""), "booth_no": r.get("polling_site_no", ""), "booth_name": r.get("polling_site_name", ""), "station_no": r.get("polling_station_no", ""), "station_name": r.get("polling_station_name", ""),
                        "deleted": False, "review": r.get("needs_review") == "Y"})
        for i in range(0, len(out), 500):
            api("POST", "/rest/v1/voters", out[i:i + 500], {"Prefer": "resolution=ignore-duplicates,return=minimal"})
        return lid
    except BaseException:
        try: api("DELETE", "/rest/v1/voter_lists?id=eq.%s" % lid)      # आधी-अधूरी सूची न बचे (voters cascade से हटते हैं)
        except Exception: pass
        raise


def finish(rid, status, msg=None, list_id=None):
    api("PATCH", "/rest/v1/list_requests?id=eq.%s" % rid,
        {"status": status, "message": msg, "list_id": list_id, "finished_at": __import__("datetime").datetime.utcnow().isoformat() + "Z"})


def process(req):
    rid = req["id"]
    got = api("PATCH", "/rest/v1/list_requests?id=eq.%s&status=eq.uploaded" % rid, {"status": "processing"}, {"Prefer": "return=representation"})
    if not got: return "skip"                                       # किसी और ने उठा लिया
    gp = api("GET", "/rest/v1/areas?id=eq.%s&select=id,name,code" % req["gp_id"])[0]
    print("→", rid, gp["code"], gp["name"], flush=True)
    existing = api("GET", "/rest/v1/voter_lists?gp_id=eq.%s&select=id" % gp["id"])
    if existing:                                                     # इस बीच किसी और ने सूची बनवा दी
        finish(rid, "ready", None, existing[0]["id"]); return "ready"
    try:
        pdf_bytes = download(req["file_path"])
    except FileNotFoundError:
        finish(rid, "failed", "फ़ाइल नहीं मिली; PDF दोबारा डालें।"); return "failed"
    if not pdf_bytes.startswith(b"%PDF-"):
        finish(rid, "failed", "यह PDF फ़ाइल नहीं है; आयोग की साइट से उतारी PDF डालें।"); return "failed"
    d = tempfile.mkdtemp()
    pdf = d + "/in.pdf"; open(pdf, "wb").write(pdf_bytes)
    try:
        rows = parse_pdf(pdf, d + "/v.csv", gp["code"])
        bad, warn = check(rows, pdf, gp["name"])
    except ValueError as e:
        finish(rid, "failed", str(e)); return "failed"
    except subprocess.TimeoutExpired:
        finish(rid, "failed", "PDF बहुत भारी है या साफ़ नहीं; सहायता से संपर्क करें।"); return "failed"
    if bad:
        print("  ✗", bad); finish(rid, "failed", bad); return "failed"
    lid = insert_list(gp["id"], rows)
    # इसी ग्राम पंचायत के बाकी जमा अनुरोध भी पूरे
    for o in api("GET", "/rest/v1/list_requests?gp_id=eq.%s&status=in.(uploaded,processing,failed)&select=id" % gp["id"]):
        finish(o["id"], "ready", None, lid)
    print("  ✓ %d मतदाता %s" % (len(rows), ("(" + ", ".join(warn) + ")") if warn else ""), flush=True)
    return "ready"


# ---------------------------------------------------------------- बिहार: साइट से वार्ड-वार PDF उतारकर अपने-आप सूची
def check_br(rows, pdf, gp_name):
    """एक वार्ड की PDF की जाँच (वार्ड में मतदाता कम हो सकते हैं, इसलिए MIN_VOTERS नहीं)"""
    n = len(rows)
    if n < 1: return "कोई मतदाता नहीं मिला"
    ids = [r["voter_uid"] for r in rows]
    if len(set(ids)) < n * 0.98: return "एक ही मतदाता ID कई बार निकली"
    ser = sorted({int(r["serial"]) for r in rows if str(r.get("serial", "")).isdigit()})
    if ser and ser[-1] - len(ser) > max(3, ser[-1] * 0.03): return "क्रमांक छूटे हैं (%d में से %d मिले)" % (ser[-1], len(ser))
    if sum(1 for r in rows if not r["name"].strip()) > n * 0.05: return "बहुत से नाम पढ़े नहीं जा सके"
    try: hdr = header_text(pdf, (0.07, 0.125))
    except Exception: hdr = ""
    if hdr.strip() and not gp_name_matches(hdr, gp_name): return "PDF किसी और पंचायत की लगती है"
    return None


def process_br(req, gp):
    import bihar_fetch
    rid = req["id"]
    got = api("PATCH", "/rest/v1/list_requests?id=eq.%s&status=in.(wanted,uploaded)" % rid, {"status": "processing"}, {"Prefer": "return=representation"})
    if not got: return "skip"
    print("→ बिहार", rid, gp["code"], gp["name"], flush=True)
    existing = api("GET", "/rest/v1/voter_lists?gp_id=eq.%s&select=id" % gp["id"])
    if existing:
        finish(rid, "ready", None, existing[0]["id"]); return "ready"
    blk = api("GET", "/rest/v1/areas?id=eq.%s&select=code,parent_id" % gp["parent_id"])[0]
    m = re.match(r"BR-B(\d+)-(\d+)$", blk["code"] or ""); g = (gp["code"] or "")[4:]
    if not m or not g: finish(rid, "failed", "इस पंचायत का कोड ठीक नहीं; सहायता से संपर्क करें।"); return "failed"
    try:
        pdfs, miss = bihar_fetch.fetch_gp(m.group(1), m.group(2), g)
    except bihar_fetch.Transient as e:
        print("  साइट अभी नहीं खुल रही:", e); api("PATCH", "/rest/v1/list_requests?id=eq.%s&status=eq.processing" % rid, {"status": "wanted"}); return "retry"
    except bihar_fetch.SiteError as e:
        print("  ✗", e); finish(rid, "failed", "आयोग की साइट पर यह पंचायत नहीं मिली या साइट बदल गई है; सहायता से संपर्क करें।"); return "failed"
    rows, bads, warn = [], [], []
    d = tempfile.mkdtemp()
    for w, b in pdfs:
        pdf = "%s/w%s.pdf" % (d, w); open(pdf, "wb").write(b)
        try:
            r = parse_pdf(pdf, "%s/w%s.csv" % (d, w), gp["code"])
            bad = check_br(r, pdf, gp["name"])
        except ValueError as e: r, bad = [], str(e)
        if bad: bads.append("वार्ड %s: %s" % (w, bad)); continue
        for x in r:
            if not x.get("ward_no"): x["ward_no"] = w
        rows += r
    if not rows:
        msg = "; ".join(bads[:3]) or "आयोग की साइट पर इस पंचायत की सूची नहीं मिली"
        print("  ✗", msg); finish(rid, "failed", msg); return "failed"
    if bads or miss:
        warn.append("%d वार्ड अधूरे: %s" % (len(bads) + len(miss), ", ".join([b.split(":")[0] for b in bads] + ["वार्ड " + x for x in miss])))
    lid = insert_list(gp["id"], rows)
    for o in api("GET", "/rest/v1/list_requests?gp_id=eq.%s&status=in.(wanted,uploaded,processing,failed)&select=id" % gp["id"]):
        finish(o["id"], "ready", ("; ".join(warn) or None), lid)
    print("  ✓ %d मतदाता %s" % (len(rows), "(" + "; ".join(warn) + ")" if warn else ""), flush=True)
    return "ready"


def br_wanted():
    """'wanted' अनुरोधों में से बिहार की पंचायतों वाले (साइट से अपने-आप उतरते हैं)"""
    ws = api("GET", "/rest/v1/list_requests?status=eq.wanted&order=created_at&limit=10&select=id,gp_id,file_path")
    out = []
    for r in ws:
        a = api("GET", "/rest/v1/areas?id=eq.%s&select=id,name,code,parent_id" % r["gp_id"])
        if a and str(a[0]["code"]).startswith("BR-"): out.append((r, a[0]))
    return out


def norm_uid(s): return re.sub(r"\s+", "", str(s or "")).upper()


def enrich_wanted():
    """बिहार की सूचियाँ जिनमें मकान संख्या और बूथ जोड़ना बाकी है"""
    return api("GET", "/rest/v1/voter_lists?enrich=eq.pending&order=id&limit=5&select=id,gp_id")


def process_enrich(vl):
    """आयोग की खोज वाली सूची में वार्ड-वार PDF से मकान संख्या और बूथ EPIC के आधार पर जोड़ना"""
    import bihar_fetch
    lid = vl["id"]; now = lambda: __import__("datetime").datetime.utcnow().isoformat() + "Z"
    got = api("PATCH", "/rest/v1/voter_lists?id=eq.%s&enrich=eq.pending" % lid, {"enrich": "running", "enrich_at": now()}, {"Prefer": "return=representation"})
    if not got: return "skip"
    gp = api("GET", "/rest/v1/areas?id=eq.%s&select=id,name,code,parent_id" % vl["gp_id"])[0]
    print("→ मकान/बूथ जोड़ना", lid, gp["code"], gp["name"], flush=True)
    blk = api("GET", "/rest/v1/areas?id=eq.%s&select=code" % gp["parent_id"])[0]
    m = re.match(r"BR-B(\d+)-(\d+)$", blk["code"] or ""); g = (gp["code"] or "")[4:]
    def setst(st): api("PATCH", "/rest/v1/voter_lists?id=eq.%s" % lid, {"enrich": st, "enrich_at": now()})
    if not m or not g: setst("failed"); return "failed"
    try:
        pdfs, miss = bihar_fetch.fetch_gp(m.group(1), m.group(2), g)
    except bihar_fetch.Transient as e:
        print("  साइट अभी नहीं खुल रही:", e); setst("pending"); return "retry"
    except bihar_fetch.SiteError as e:
        print("  ✗", e); setst("failed"); return "failed"
    d = tempfile.mkdtemp(); out, done = [], 0
    for w, b in pdfs:
        pdf = "%s/w%s.pdf" % (d, w); open(pdf, "wb").write(b)
        try: rows = parse_pdf(pdf, "%s/w%s.csv" % (d, w), gp["code"], fast=True)
        except ValueError as e: print("  वार्ड %s छोड़ा: %s" % (w, e)); continue
        for r in rows:
            u = norm_uid(r.get("voter_uid"))
            if u: out.append({"uid": u, "house": r.get("house", ""), "booth_no": r.get("polling_site_no", ""), "booth_name": r.get("polling_site_name", "")})
    for i in range(0, len(out), 1000):
        done += int(api("POST", "/rest/v1/rpc/apply_enrich", {"p_list": lid, "p_rows": out[i:i + 1000]}) or 0)
    api("PATCH", "/rest/v1/voter_lists?id=eq.%s" % lid, {"enrich": "done", "enrich_at": now(), "updated_at": now()})
    print("  ✓ %d में मकान/बूथ जुड़े (PDF से %d, छूटे वार्ड %d)" % (done, len(out), len(miss)), flush=True)
    return "done"


def main():
    if not URL or not KEY: sys.exit("SUPABASE_URL / SUPABASE_SERVICE_KEY नहीं मिले")
    # अटकी 'processing' को वापस कतार में
    cut = (__import__("datetime").datetime.utcnow() - __import__("datetime").timedelta(minutes=STUCK_MIN)).isoformat() + "Z"
    try: api("PATCH", "/rest/v1/list_requests?status=eq.processing&created_at=lt.%s" % q(cut), {"status": "uploaded"})
    except Exception as e: print("stuck-reset:", e)
    try: api("PATCH", "/rest/v1/voter_lists?enrich=eq.running&enrich_at=lt.%s" % q(cut), {"enrich": "pending"})
    except Exception as e: print("enrich-reset:", e)
    reqs = api("GET", "/rest/v1/list_requests?status=eq.uploaded&order=created_at&limit=5&select=id,gp_id,file_path")
    brs = br_wanted()
    enr = enrich_wanted()
    for vl in enr[:2]:
        try: process_enrich(vl)
        except Exception as e:
            print("  त्रुटि:", repr(e))
            try: api("PATCH", "/rest/v1/voter_lists?id=eq.%s&enrich=eq.running" % vl["id"], {"enrich": "pending"})
            except Exception: pass
    for r, gp in brs[:2]:
        try: process_br(r, gp)
        except Exception as e:
            print("  त्रुटि:", repr(e))
            try: api("PATCH", "/rest/v1/list_requests?id=eq.%s&status=eq.processing" % r["id"], {"status": "wanted"})
            except Exception: pass
    if not reqs and not brs and not enr: print("कोई नया PDF नहीं"); return
    for r in reqs:
        try: process(r)
        except Transient as e:
            print("  अस्थायी दिक्कत, अगली बार फिर:", e)
            try: api("PATCH", "/rest/v1/list_requests?id=eq.%s&status=eq.processing" % r["id"], {"status": "uploaded"})
            except Exception: pass
        except Exception as e:
            print("  त्रुटि:", repr(e))
            try: finish(r["id"], "failed", "तकनीकी समस्या आई; कुछ देर बाद PDF दोबारा डालें।")
            except Exception: pass


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "pending":      # workflow का सस्ता जाँच-चरण: कुछ बाकी है?
        reqs = api("GET", "/rest/v1/list_requests?status=in.(uploaded,processing)&select=id&limit=1")
        print("yes" if (reqs or br_wanted() or enrich_wanted()) else "no")
    else:
        main()
