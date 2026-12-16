# Tahsan Master Agent (তোমার নিজের অ্যাপ)

সব ফ্রি AI এক জায়গায়: টপিক বিতর্ক → স্ক্রিপ্ট বিতর্ক → প্যাকেজিং। একটার লিমিট শেষ হলে অটোমেটিক পরেরটা। প্রতিদিন সকাল ৯টায় (Asia/Dhaka) নিজে থেকে রান। Final OK ছাড়া পোস্ট নয়।

## নিজের কম্পিউটারে চালানো
1. `.env.example` কপি করে `.env` বানাও, ফ্রি key গুলো বসাও (যেকোনো একটা হলেই চলবে, বেশি হলে ভালো)।
2. টার্মিনালে: `set -a; source .env; python3 app.py`
3. ব্রাউজারে খোলো: http://localhost:8000

## ফ্রি হোস্টিং (Render)
1. render.com-এ ফ্রি অ্যাকাউন্ট, এই ফোল্ডারটা GitHub-এ তুলে "New Web Service" দাও (render.yaml অটো ধরা পড়বে)।
2. Render-এর Environment settings-এ API key গুলো পেস্ট করো — কোডে কখনো key লিখবে না।
3. Deploy হলেই তোমার লিংক তৈরি। পরে চাইলে নিজের ডোমেইন জুড়বে।

## API key কোথায় পাবে (সব ফ্রি)
- Gemini: aistudio.google.com → Get API key
- Groq: console.groq.com → API Keys
- OpenRouter: openrouter.ai → Keys
- Cerebras: cloud.cerebras.ai → API Keys
- Mistral: console.mistral.ai → API Keys

প্রতিটা প্রোভাইডারের নিজের ফ্রি টিয়ারই ব্যবহার হয় — একই প্রোভাইডারের একাধিক অ্যাকাউন্ট দিয়ে লিমিট এড়ানো নয়।

## 📱 ফোনে অ্যাপ হিসেবে ইনস্টল (PWA)
এটা এখন PWA — Android ফোনে আসল অ্যাপের মতো ইনস্টল করা যায়:
1. হোস্টিংয়ে লাইভ হওয়ার পর Chrome-এ অ্যাপের লিংক খোলো।
2. Chrome মেনু (⋮) → **Install app** / **Add to Home screen** চাপো (বা পেজে "📱 ফোনে অ্যাপ ইনস্টল করো" বাটন এলে সেটা চাপো)।
3. হোম স্ক্রিনে আইকন আসবে, পুরো স্ক্রিনে অ্যাপের মতো খুলবে।

নোট: PWA ইনস্টল কাজ করে শুধু HTTPS হোস্টিংয়ে (Render-এ লাইভ হলে HTTPS পাওয়া যাবে); localhost-এ টেস্ট চলবে।
Play Store-এ দেওয়ার মতো আসল APK লাগলে হোস্টিং + HTTPS-এর পর Bubblewrap/TWA wrapper দিয়ে বানাতে হবে — সেটা পরের ধাপ।

## Owner lock + সময় বদলানো
- Render Environment-এ `OWNER_TOKEN` বসালে dashboard থেকে কাজ চালানো/সময় বদলাতে token লাগবে; লিংক জানা সাধারণ user শুধু দেখতে পারবে।
- অটো রানের সময় dashboard থেকেই বদলানো যায় (settings.json-এ সেভ হয়)। Render free-তে restart/redeploy হলে সেটা মুছে যেতে পারে — স্থায়ী করতে Render Environment-এ `SCHEDULE_TIME=09:00` (HH:MM, বাংলাদেশ সময়) বসাও।

## Integrated workstreams (local, deploy pending)
- `multi_ai.py`: trending topic sourcing (`GET /topics`, owner `POST /topics/refresh`),
  scoring gate, 4-role debate when >=2 providers keyed; else honest single-AI label.
- `voice_chain.py`: clone_hf (hook+CTA only) -> gemini_tts (key present only) ->
  azure_f0 -> google_free; `clone_used` honesty, SRT + generation sheet in project.
- `auth_google.py`: `/auth/login|callback|logout|me`, `/owner`, `authorize()` on POSTs;
  no `GOOGLE_CLIENT_ID` = login honest-disabled, owner-token fallback keeps working.
- `publish_youtube.py`: caption + thumbnail PNG in packaging, publish endpoint
  honest 409 until YT env vars set, Final OK gate enforced in code.
