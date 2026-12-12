import re, subprocess, sys, csv, html, os, io
from PIL import Image
"""उत्तर प्रदेश (आयोग की ग्राम पंचायत मतदाता सूची PDF) से मतदाता निकालना।
चलाना:  python3 pdf_voter_import_UP.py <सूची.pdf> <बनी हुई.csv>
ज़रूरी: pdftotext, pdftoppm, tesseract (hin भाषा), Pillow। सिर्फ़ अमेठी की एक सूची पर जाँचा हुआ है;
दूसरे जनपदों की PDF में ID की शुरुआत के अक्षर बदलते हैं (मान लिया: 3 अक्षर + M/F + 2 अक्षर + अंक) और बनावट थोड़ी अलग हो सकती है।"""
PDF=os.path.abspath(sys.argv[1]); OUT=os.path.abspath(sys.argv[2])
os.chdir(os.path.dirname(OUT) or ".")
DPI=300; S=DPI/72
ID_RE=re.compile(r'^[A-Z]{3}[MF][A-Z]{2}\d+$')
def run(cmd,inp=None):
    return subprocess.run(cmd,capture_output=True,text=True,input=inp).stdout
def words(page):
    t=run(["pdftotext","-f",str(page),"-l",str(page),"-bbox",PDF,"-"])
    out=[]
    for m in re.finditer(r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">(.*?)</word>',t):
        out.append((float(m[1]),float(m[2]),float(m[3]),float(m[4]),html.unescape(m[5])))
    return out
def ocr_tsv(img,psm=6):
    img.save("tmp_in.png")
    t=run(["tesseract","tmp_in.png","stdout","-l","hin","--psm",str(psm),"tsv"])
    res=[]
    for ln in t.splitlines()[1:]:
        p=ln.split("\t")
        if len(p)<12 or p[11].strip()=="" : continue
        try: c=float(p[10])
        except: continue
        if c<0: continue
        res.append((int(p[6]),int(p[7]),int(p[8]),int(p[9]),c,p[11]))
    return res
def ocr_line(img):
    img.save("tmp_c.png")
    t=run(["tesseract","tmp_c.png","stdout","-l","hin","--psm","7"]).strip()
    return re.sub(r'\s+',' ',t)
def hdr_names(im, htxt_lines):
    """पन्ने के ऊपर से मतदान केंद्र (भवन) और मतदान स्थल (बूथ) के पूरे नाम। अंक text-layer से, नाम OCR से"""
    w,h=im.size
    im.crop((0,int(h*0.025),w,int(h*0.115))).save("tmp_h.png")
    t=run(["tesseract","tmp_h.png","stdout","-l","hin","--psm","6"])
    t=re.sub(r'[ \t]+',' ',t)
    def grab(tag,nxt):
        m=re.search(tag+r'[^:\n]*:\s*\d*\s*[-–]\s*(.+?)\s+'+nxt,t)
        return m.group(1).strip() if m else ""
    stn=grab(r'4-\s*मतदान\s+के','5-'); site=grab(r'6-\s*मतदान\s+स्थ','7-')
    room=re.search(r'(\d+)\s+7-',"\n".join(l for l in htxt_lines if re.match(r'^\s*6-',l)))
    clean=lambda x: re.sub(r'\s+',' ',re.sub(r'[।॥|!]+\s*$','',x)).strip()
    if site and re.search(r'[।॥|!lI]\s*$',site) and room: site=clean(site)+' '+room[1]
    return clean(stn), clean(site)
names={}
rows=[]; log=[]
hdr_cache={}
NPAGES=int(re.search(r'Pages:\s+(\d+)',run(['pdfinfo',PDF])).group(1))
for page in range(1,NPAGES+1):
    W=words(page)
    ids=[w for w in W if ID_RE.match(w[4])]
    if not ids: continue
    png=f"pg{page}.png"
    subprocess.run(["pdftoppm","-f",str(page),"-l",str(page),"-r",str(DPI),"-gray","-png",PDF,f"pg{page}"],check=True)
    f=[x for x in os.listdir('.') if x.startswith(f"pg{page}-") and x.endswith('.png')][0]
    im=Image.open(f).convert("L")
    # header numbers from text layer
    htxt=run(["pdftotext","-f",str(page),"-l",str(page),"-layout",PDF,"-"]).splitlines()
    hdr=" | ".join(l for l in htxt[:8] if re.match(r'^\s*[4-7]-',l))
    nums=lambda tag: re.search(tag+r'[^0-9|]*?(\d+)',hdr)
    kendra=re.search(r'(?<!\d)4-[^|]*?:\s*(\d+)',hdr); sthal=re.search(r'(?<!\d)6-[^|]*?:\s*(\d+)',hdr); ward=re.search(r'(?<!\d)7-[^|]*?:\s*(\d+)',hdr); sam=re.search(r'(?<!\d)5-[^|]*?:\s*([\d, ]+)',hdr)   # (?<!\d): "47-" जैसे केंद्र/स्थल नंबर के अंत वाले 7- को हैडर की 7- न समझें
    kk=(kendra[1] if kendra else '', sthal[1] if sthal else '')
    if kk not in names:
        try: names[kk]=hdr_names(im,htxt)
        except Exception: names[kk]=('','')
    offs=sorted(set(round(w[0]-215.93) for w in ids))
    for off in sorted(set(int(round((w[0]-215.93)/10.0)*10) for w in ids)):
        col=[w for w in ids if abs(w[0]-215.93-off)<12]
        col.sort(key=lambda w:w[1])
        x0=off+76; x1=off+213
        y0=min(w[1] for w in col)-4; y1=max(w[3] for w in col)+4
        strip=im.crop((int(x0*S),int(y0*S),int(x1*S),int(y1*S)))
        o=ocr_tsv(strip,6)
        for w in col:
            yc=(w[1]+w[3])/2
            rowwords=[x for x in W if abs((x[1]+x[3])/2-yc)<3 and off-5<x[0]<off+300 and x[4]!=w[4]]
            # text layer numeric fields
            ser=[x for x in rowwords if abs(x[0]-7.4-off)<8 and x[4].isdigit()]
            age=[x for x in rowwords if abs(x[0]-282.6-off)<12 and x[4].isdigit()]
            hos=[x for x in rowwords if 30+off<x[0]<70+off]
            house="".join(x[4] for x in sorted(hos,key=lambda x:x[0]))
            # ocr words on this row
            ow=[t for t in o if abs(((t[1]+t[3]/2)/S+y0)-yc)<4.5]
            nm=" ".join(t[5] for t in sorted(ow,key=lambda t:t[0]) if (t[0]/S+x0)<off+137.5)
            fa=" ".join(t[5] for t in sorted(ow,key=lambda t:t[0]) if (t[0]/S+x0)>=off+137.5)
            confs=[t[4] for t in ow]
            low=(not nm) or (not fa) or (min(confs) if confs else 0)<60
            if low:
                ry0=int((w[1]-2)*S); ry1=int((w[3]+2)*S)
                c1=im.crop((int((off+76)*S),ry0,int((off+137.5)*S),ry1))
                c2=im.crop((int((off+137.5)*S),ry0,int((off+213)*S),ry1))
                nm2=ocr_line(c1); fa2=ocr_line(c2)
                if nm2: nm=nm2
                if fa2: fa=fa2
            uid=w[4]
            rows.append(dict(serial=ser[0][4] if ser else "",house=house,name=nm,relative_name=fa,
              voter_uid=uid,gender="महिला" if uid[3]=="F" else "पुरुष",age=age[0][4] if age else "",
              polling_station_no=kendra[1] if kendra else "",polling_site_no=sthal[1] if sthal else "",polling_station_name=names[kk][0],polling_site_name=names[kk][1],
              ward_no=ward[1] if ward else "",related_wards=(sam[1].strip() if sam else ""),
              source_page=page,needs_review="Y" if low else ""))
    print("page",page,len(rows),flush=True)
# जिन पन्नों के हैडर में वार्ड पढ़ा नहीं गया (text-layer बिगड़ी), उन्हें आसपास के पन्नों से भरना (वार्ड पन्नों में क्रम से आते हैं)
pw = {}
for r in rows:
    if r["ward_no"]: pw[(r["polling_site_no"], r["source_page"])] = r["ward_no"]
def _near(site, pg, step):
    for k in range(1, 6):
        v = pw.get((site, pg + step * k))
        if v: return v
    return ""
for r in rows:
    if r["ward_no"]: continue
    a, b = _near(r["polling_site_no"], r["source_page"], -1), _near(r["polling_site_no"], r["source_page"], 1)
    r["ward_no"] = a or b
    if a != b: r["needs_review"] = "Y"
if not rows: print('done 0'); open(OUT,'w').write(''); sys.exit(3)
with open(OUT,"w",newline="",encoding="utf-8-sig") as fh:
    wr=csv.DictWriter(fh,fieldnames=list(rows[0].keys())); wr.writeheader(); wr.writerows(rows)
print("done",len(rows))
if not rows: sys.exit(3)
