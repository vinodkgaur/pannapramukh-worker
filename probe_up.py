"""जाँच: क्या आयोग का UP मतदाता-खोज पेज क्लाउड सर्वर से खुलता है, और उसके फ़ॉर्म/कोड क्या हैं। कुछ भी बदलता या सेव नहीं करता; सिर्फ़ पढ़कर लॉग में छापता है।"""
import html, http.cookiejar, re, sys, time, urllib.parse as up, urllib.request as ur, urllib.error as ue

URL = "https://sec.up.nic.in/site/PRIVoterSearch.aspx"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
op = ur.build_opener(ur.HTTPCookieProcessor(http.cookiejar.CookieJar())); op.addheaders = [("User-Agent", UA), ("Accept-Language", "hi,en;q=0.8")]


def get(u, data=None):
    req = ur.Request(u, data=data, headers={"Content-Type": "application/x-www-form-urlencoded", "Referer": URL} if data else {})
    try:
        with op.open(req, timeout=60) as r: return r.status, dict(r.headers), r.read()
    except ue.HTTPError as e: return e.code, dict(e.headers), e.read()
    except Exception as e: return 0, {}, repr(e).encode()


def selects(page):
    out = {}
    for m in re.finditer(r'<select([^>]*)>(.*?)</select>', page, re.S):
        nm = re.search(r'name="([^"]+)"', m.group(1)); nm = nm.group(1) if nm else "?"
        oc = re.search(r'onchange="([^"]*)"', m.group(1))
        opts = [(v, html.unescape(re.sub(r"<[^>]+>", "", t)).strip()) for v, t in re.findall(r'<option[^>]*value="([^"]*)"[^>]*>(.*?)</option>', m.group(2), re.S)]
        out[nm] = (oc.group(1) if oc else "", opts)
    return out


def hidden(page):
    return {n: html.unescape(v) for n, v in re.findall(r'<input[^>]*type="hidden"[^>]*name="([^"]+)"[^>]*value="([^"]*)"', page)}


def show(page):
    s = selects(page)
    for n, (oc, o) in s.items(): print("  select", n, "| onchange:", oc[:80], "| विकल्प:", len(o), o[:6])
    print("  hidden:", [k for k in hidden(page)])
    print("  inputs:", sorted(set(re.findall(r'<input[^>]*name="([^"]+)"', page)))[:30])
    print("  captcha img:", re.findall(r'<img[^>]*src="([^"]*CImage[^"]*)"', page))
    return s


print("== 1. पेज खुलता है?")
st, hd, b = get(URL); print("  status:", st, "| आकार:", len(b), "| server:", hd.get("Server"), "| type:", hd.get("Content-Type"))
if st != 200:
    print("  शुरुआत:", b[:300].decode("utf-8", "ignore")); print("नतीजा: पेज नहीं खुला (क्लाउड सर्वर रोका जा रहा हो सकता है)"); sys.exit(0)
page = b.decode("utf-8", "ignore"); s = show(page)

print("== 2. जनपद चुनने पर विकास खण्ड की सूची बनती है?")
dn = next((n for n in s if re.search(r"dist", n, re.I)), None)
if dn:
    # पहला असली जनपद (जैसे आगरा)
    dv = next((v for v, t in s[dn][1] if v and "आगरा" in t), None) or next((v for v, t in s[dn][1] if v and v not in ("0", "-1")), None)
    print("  जनपद कोड चुना:", dv)
    f = hidden(page); f["__EVENTTARGET"] = dn; f["__EVENTARGUMENT"] = ""; f[dn] = dv
    time.sleep(2); st2, _, b2 = get(URL, up.urlencode(f).encode()); print("  status:", st2, "| आकार:", len(b2))
    p2 = b2.decode("utf-8", "ignore"); s2 = show(p2)
    bn = next((n for n in s2 if re.search(r"block|blk|vikas", n, re.I)), None)
    if bn and len(s2[bn][1]) > 1:
        bv = next((v for v, t in s2[bn][1] if v and "फतेहाबाद" in t), None) or s2[bn][1][1][0]
        print("  खण्ड कोड चुना:", bv)
        f = hidden(p2); f["__EVENTTARGET"] = bn; f["__EVENTARGUMENT"] = ""; f[dn] = dv; f[bn] = bv
        time.sleep(2); st3, _, b3 = get(URL, up.urlencode(f).encode()); print("  status:", st3)
        s3 = show(b3.decode("utf-8", "ignore"))
        gn = next((n for n in s3 if re.search(r"gp|panch|gram", n, re.I)), None)
        if gn: print("  ग्राम पंचायत के पहले विकल्प:", s3[gn][1][:8])

print("== 3. कैप्चा की तस्वीर आती है?")
m = re.search(r'<img[^>]*src="([^"]*CImage[^"]*)"', page)
if m:
    st4, h4, b4 = get(up.urljoin(URL, html.unescape(m.group(1)))); print("  status:", st4, "| type:", h4.get("Content-Type"), "| आकार:", len(b4), "| शुरुआत:", b4[:4])
print("== पूरा हुआ")
