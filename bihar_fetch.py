"""बिहार राज्य निर्वाचन आयोग की साइट से एक पंचायत की वार्ड-वार मतदाता सूची (मूल सूची 'M') की PDF उतारना।
साइट ASP.NET WebForms है: जिला → प्रखंड → पंचायत चुनने पर पूरा पेज postback होता है, फिर वार्ड चुनकर 'Download PDF'।
कोई कैप्चा नहीं है। हम धीरे (हर अनुरोध के बीच देरी) और एक-एक पंचायत करके उतारते हैं।"""
import html, http.cookiejar, re, ssl, time, urllib.parse as up, urllib.request as ur, urllib.error as ue

import os
BASE = os.environ.get("BIHAR_BASE") or "https://sec2021.bihar.gov.in/claim-objection/download"
P = "ctl00$ContentPlaceHolder1$"
DELAY = 2.0
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"


def _ctx():
    """आयोग की साइट अपना बीच का प्रमाणपत्र नहीं भेजती; सही प्रमाणपत्र (Sectigo R36) जोड़ते हैं, जाँच बंद नहीं करते"""
    c = ssl.create_default_context()
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sectigo_r36.pem")
    if os.path.exists(p): c.load_verify_locations(p)
    return c


class SiteError(Exception): pass


class Transient(Exception): pass


def opts(page, name):
    m = re.search(r'<select[^>]*name="%s"[^>]*>(.*?)</select>' % re.escape(name), page, re.S)
    if not m: return []
    return [(v, html.unescape(re.sub(r"<[^>]+>", "", t)).strip()) for v, t in re.findall(r'<option[^>]*value="([^"]*)"[^>]*>(.*?)</option>', m.group(1), re.S)]


def hidden(page):
    return {n: html.unescape(v) for n, v in re.findall(r'<input[^>]*type="hidden"[^>]*name="([^"]+)"[^>]*value="([^"]*)"', page)}


class Site:
    def __init__(self, base=None, delay=DELAY):
        self.base, self.delay = base or BASE, delay
        self.op = ur.build_opener(ur.HTTPCookieProcessor(http.cookiejar.CookieJar()), ur.HTTPSHandler(context=_ctx()))
        self.op.addheaders = [("User-Agent", UA), ("Accept-Language", "hi,en;q=0.8")]
        self.sel = {"d": "", "b": "", "g": ""}
        self.page = ""; self.last = ""

    def _open(self, req):
        for k in range(3):
            try:
                with self.op.open(req, timeout=120) as r: return r.read(), r.headers.get("Content-Type", "")
            except ue.HTTPError as e:
                try: snip = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", e.read(4000).decode("utf-8", "ignore")))[:200]
                except Exception: snip = ""
                if e.code in (429, 502, 503, 504) and k < 2 or e.code == 500 and k < 1: time.sleep(5 * (k + 1)); continue
                raise Transient("साइट से %s (%s %s) %s" % (e.code, req.get_method(), req.full_url.split("/")[-1], snip))
            except (ue.URLError, TimeoutError, ConnectionError) as e:
                if k < 2: time.sleep(5 * (k + 1)); continue
                raise Transient(str(e))

    def get(self):
        b, _ = self._open(ur.Request(self.base)); self.page = b.decode("utf-8", "ignore")
        if "ddlDistrict" not in self.page: raise SiteError("साइट का ढाँचा बदला लगता है")

    def post(self, target, ward="0", download=False):
        f = hidden(self.page); f["__EVENTTARGET"] = "" if download else P + target; f["__EVENTARGUMENT"] = ""
        for key, name in (("d", "ddlDistrict"), ("b", "ddlBlock"), ("g", "ddlPanchayat")):
            have = [v for v, _ in opts(self.page, P + name)]
            f[P + name] = self.sel[key] if self.sel[key] in have else (have[0] if have else "")      # बाकी सूचियाँ वही जो पेज अभी दिखा रहा है
        hv = [v for v, _ in opts(self.page, P + "ddlWard")]
        f[P + "ddlWard"] = ward if ward in hv else (hv[0] if hv else ward)      # पेज की सूची में न हो तो ASP.NET 500 देता है
        f[P + "rdo"] = "M"
        if download: f[P + "btnDownload"] = "Download PDF"
        time.sleep(self.delay)
        body, ct = self._open(ur.Request(self.base, data=up.urlencode(f).encode(), headers={"Content-Type": "application/x-www-form-urlencoded", "Referer": self.base}))
        if download: return body, ct
        self.page = body.decode("utf-8", "ignore"); return None

    def choose(self, d, b, g):
        """जिला/प्रखंड/पंचायत की ID चुनकर वार्ड सूची लौटाता है"""
        self.get()
        for key, name, want, tgt in (("d", "ddlDistrict", str(d), "ddlDistrict"), ("b", "ddlBlock", str(b), "ddlBlock"), ("g", "ddlPanchayat", str(g), "ddlPanchayat")):
            have = [v for v, _ in opts(self.page, P + name)]
            if want not in have: raise SiteError("साइट की सूची में %s नहीं मिला (%s)" % (name[3:], want))
            self.sel[key] = want
            if key == "d": self.post("ddlDistrict")
            elif key == "b": self.post("ddlBlock")
            else: self.post("ddlPanchayat")
            # postback के बाद नीचे की सूचियाँ बदल जाती हैं; चुनाव फिर से जमाते हैं
        wards = [v for v, _ in opts(self.page, P + "ddlWard") if v not in ("", "0", "-1")]
        return wards

    def _what(self, body, ct):
        t = re.sub(r"\s+", " ", re.sub(r"<script.*?</script>|<style.*?</style>|<[^>]+>", " ", body[:200000].decode("utf-8", "ignore"), flags=re.S))
        m = re.findall(r"['\"]([^'\"<>\n]{0,120}(?:[Ss]elect|[Ee]rror|[Ii]nvalid|[Nn]ot [Ff]ound|नहीं|कृपया|त्रुटि)[^'\"<>\n]{0,120})['\"]", body[:200000].decode("utf-8", "ignore"))
        return "प्रकार=%s लंबाई=%d शुरुआत=%r संदेश=%r" % (ct, len(body), body[:60], (m[:3] or [t.strip()[:160]]))

    def _link(self, body):
        """असली साइट "Success" संदेश के बाद स्क्रिप्ट से PDF का लिंक खोलती है (नाम में समय जुड़ा होता है); वही लिंक निकालते हैं"""
        t = html.unescape(body[:2000000].decode("utf-8", "ignore")).replace("\\/", "/")
        m = re.findall(r"""(?:https?:)?//[^\s"'<>()\\]+?\.pdf|(?:\.\./|/)?admin/[^\s"'<>()\\]+?\.pdf""", t, re.I)
        return up.urljoin(self.base, m[-1]) if m else None

    def _fetch(self, body, ct):
        if body[:5] == b"%PDF-": return body
        link = self._link(body)
        if not link: return None
        for k in range(2):
            time.sleep(self.delay if k == 0 else 4)
            try: b, c = self._open(ur.Request(link, headers={"Referer": self.base}))
            except Transient as e: self.last = "लिंक %s: %s" % (link, e); continue
            if b[:5] == b"%PDF-": return b
            self.last = "लिंक %s से PDF नहीं मिली: %s" % (link, self._what(b, c))
        return None

    def download(self, ward):
        body, ct = self.post("", ward, True)
        pdf = self._fetch(body, ct)
        if pdf: return pdf
        if not self._link(body): self.last = self._what(body, ct)
        self.post("ddlPanchayat")                                   # स्थिति ताज़ा करके एक बार और
        body, ct = self.post("", ward, True)
        pdf = self._fetch(body, ct)
        if pdf: return pdf
        if not self._link(body): self.last = self._what(body, ct)
        return None


def fetch_gp(d, b, g, log=print, delay=DELAY):
    """[(वार्ड, pdf_bytes), ...]; जिन वार्डों की PDF नहीं मिली उनकी सूची भी: (गुम वार्ड)"""
    s = Site(delay=delay); wards = s.choose(d, b, g)
    if not wards: raise SiteError("इस पंचायत के वार्ड साइट पर नहीं दिखे")
    out, miss, bad = [], [], 0
    for w in wards:
        pdf = s.download(w)
        if pdf: out.append((w, pdf)); bad = 0; log("  वार्ड %s: PDF %d KB" % (w, len(pdf) // 1024))
        else:
            miss.append(w); bad += 1; log("  वार्ड %s: PDF नहीं मिली | %s" % (w, getattr(s, "last", "")))
            if bad >= 2 and not out: raise SiteError("PDF नहीं मिल रही; साइट ने यह लौटाया: %s" % getattr(s, "last", ""))
    return out, miss
