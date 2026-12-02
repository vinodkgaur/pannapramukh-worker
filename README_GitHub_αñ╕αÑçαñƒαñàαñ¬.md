# PDF अपने आप सूची में बदलने का सेटअप (एक बार, लगभग 10 मिनट)

इसके बाद उम्मीदवार ऐप में PDF डालेगा और 10-15 मिनट में उसकी सूची अपने आप तैयार हो जाएगी। आपको कुछ नहीं करना।

## 1. GitHub खाता और repository
1. github.com पर मुफ़्त खाता बनाएँ (या मौजूदा से लॉगिन करें)।
2. ऊपर दाएँ **+ → New repository**। नाम: `pannapramukh-worker`। **Public** चुनें (इसमें सिर्फ़ प्रोग्राम है, कोई डेटा या पासवर्ड नहीं; Public रखने से मुफ़्त समय की सीमा नहीं लगती)। **Create repository**।
3. नई खुली repository में **uploading an existing file** लिंक दबाएँ। इस फ़ोल्डर की सारी फ़ाइलें खींचकर डालें: `worker.py`, `parser_up.py`, और **`.github` फ़ोल्डर** (उसके अंदर `workflows/convert.yml`)।
   - अगर `.github` फ़ोल्डर खींचने पर नहीं जाता: **Add file → Create new file**, नाम में `.github/workflows/convert.yml` लिखें (स्लैश लिखते ही फ़ोल्डर बन जाते हैं) और `convert.yml` की सामग्री चिपका दें।
4. **Commit changes** दबाएँ।

## 2. दो गुप्त मान (Secrets)
Repository में **Settings → Secrets and variables → Actions → New repository secret**। दो बार:
- नाम `SUPABASE_URL` — मान: आपका Project URL (वही जो ऐप की config.js में है)।
- नाम `SUPABASE_SERVICE_KEY` — मान: Supabase → Project Settings → API → **service_role** key।

**सावधान:** service_role key सबसे गुप्त चाबी है। उसे सिर्फ़ यहाँ Secrets में डालें। मुझे, किसी चैट या config.js में कभी नहीं।

## 3. चालू करके देखें
**Actions** टैब → "PDF से मतदाता सूची" → **Run workflow**। हरा ✓ आए तो ठीक है। अगर "कोई PDF बाकी नहीं" दिखे तो भी ठीक है, यानी जुड़ाव सही है।
उसके बाद यह खुद हर 10 मिनट में देखता रहेगा।

## ध्यान रखने की बातें
- 60 दिन तक repository में कोई बदलाव न हो तो GitHub शेड्यूल बंद कर देता है। Actions टैब में "Enable workflow" दबा दें।
- ग़लत या अधूरी PDF होने पर सूची नहीं डलती। उम्मीदवार को ऐप में कारण दिखता है (जैसे "यह PDF इस ग्राम पंचायत की नहीं लगती")।
- नाम OCR से आते हैं, इसलिए कुछ नामों में गलती रहेगी। संदिग्ध नाम पर `review` निशान लगता है।
