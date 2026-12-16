# ASSETS — নানা ধরনের ভিডিওর ছবি/আইকন/মকআপ নিয়ম

> Template একটাই, কিন্তু ভিডিও নানা রকম: tutorial, advertising, phone review,
> listicle, news। প্রতিটা scene-এ `asset` দিলেই ছবি/ফোন/চার্ট জীবন্ত হয়ে উঠবে —
> শুধু লেখা নয়। এই ফাইল + INSTRUCTION.md একসাথে ফলো বাধ্যতামূলক।

## 1. Scene-এ asset কীভাবে দেবে
```json
{"type":"point","title":"ক্যামেরা দিনের আলোতে দারুণ","seconds":4,
 "asset":{"type":"phone","source":"generated","entry":"glow",
          "screenText":"নতুন ফোন X","screenSub":"50MP • 5000mAh",
          "label":"ডিজাইন: পাতলা, হালকা",
          "alt":"ক্যামেরা পয়েন্টে ফোন দেখানো"}}
```
- `videoType` (উপরে): `tutorial | advertising | phone-review | listicle | news | other`
- Asset type শুধু ৫টা: `phone | icon | image | chart | logo`
- Entry animation: `spring` (লাফিয়ে ওঠে) | `slide` (পাশ থেকে) | `zoom` (বড় হয়ে) |
  `glow` (accent আলো জ্বলে) — পরপর দুই scene-এ একই entry নয়, বদলে দাও।
- প্রতি scene-এ সর্বোচ্চ ১টা asset। Asset থাকলে title ছোট হয়ে নিজে জায়গা নেয়।

## 2. কোন type কখন
| Type | কখন | কী লাগবে |
|---|---|---|
| `phone` | ফোন রিভিউ, অ্যাপ ডেমো, মোবাইল টিউটোরিয়াল | `screenText/screenSub`, অথবা `src` = নিজের screenshot (`public/`-এ) |
| `icon` | একটা পয়েন্ট জোর দিতে (ক্যামেরা/ব্যাটারি/দাম) | `icon` নাম (নিচের তালিকা) |
| `image` | প্রোডাক্ট/জায়গা/মানুষের আসল ছবি | `src` ফাইল `public/`-এ; না থাকলে placeholder দেখাবে |
| `chart` | সংখ্যা তুলনা (ব্যাটারি, দাম, স্পিড, স্পেক) | `bars:[{label,value 0–100}]`, সর্বোচ্চ ৫টা |
| `logo` | ব্র্যান্ড/টুলের লোগো (শুধু পরিচিতির জন্য) | `src` ফাইল; না থাকলে placeholder |

- **Phone mockup আঁকা হয় কোডে** — ছবি না থাকলেও জীবন্ত: ভাসে, হালকা দোলে,
  স্ক্রিনে আলোর ঝলক যায়। Screenshot দিলে সেটা স্ক্রিনের ভেতরে বসে।
- **Image-এ Ken Burns zoom** নিজে হয় (ধীরে বড়) — স্থির ছবিও জীবন্ত লাগে।
- **Chart bar নিজে বেড়ে ওঠে**, সংখ্যা গুনে ওঠে — মুখে বলার সাথে মিলিয়ে দাও।

## 3. Icon তালিকা (এর বাইরে নয়)
`play free check warn bell bolt gift clock phone camera battery chip star price
shield speed cart heart thumb`
- মানে মিলিয়ে বাছো: ক্যামেরা=`camera`, ব্যাটারি=`battery`, প্রসেসর=`chip`,
  দাম/অফার=`price`, নিরাপত্তা=`shield`, গতি=`speed`, অর্ডার=`cart`, রেটিং=`star`।
- এক ভিডিওতে একই icon বারবার নয় (CTA-র bell ছাড়া)।

## 4. Source ও License (কঠোর — Gate)
প্রতিটা asset-এ `source` বাধ্যতামূলক, তিনটার একটা:
1. **`own`** — নিজের তোলা ছবি/screenshot/নিজের প্রোডাক্ট। সবচেয়ে নিরাপদ।
2. **`generated`** — AI/কোডে বানানো (phone mockup, chart, icon, AI ছবি)।
   Photorealistic হলে platform নিয়মে disclose করো।
3. **`free-license`** — ফ্রি লাইসেন্সের ছবি (CC0, Unsplash/Pexels License ইত্যাদি)।
   তখন `license` + `sourceUrl` **দুটোই বাধ্যতামূলক** — প্রমাণ ছাড়া চলবে না।

নিষেধ:
- Google Images / অন্যের ভিডিও / ওয়েবসাইট থেকে ছবি নামিয়ে ব্যবহার = **FAIL**।
- অন্য ব্র্যান্ডের লোগো এমনভাবে নয় যাতে মনে হয় তারা sponsor/অনুমোদন দিয়েছে।
  রিভিউ/তুলনায় নাম-লোগো পরিচিতির জন্য ঠিক আছে, মিথ্যা দাবি নয়।
- ফোনের অফিসিয়াল প্রেস ছবি: license পরিষ্কার না হলে ব্যবহার নয় —
  তার বদলে আঁকা `phone` mockup + নিজের screenshot ব্যবহার করো।
- Chart-এর সংখ্যা বানানো নয়: নিজে মাপা/যাচাই করা সংখ্যা, `label`-এ উৎস লিখো
  (যেমন "ব্যাটারি টেস্ট, নিজের মাপা")। অনুমান হলে "প্রায়" লিখো।

## 5. Placeholder নিয়ম
- `image/logo`-তে `src` না থাকলে ড্যাশ-বর্ডার placeholder আসে ("ছবি এখানে আসবে")।
- Placeholder সহ ভিডিও **publish করা যাবে না** — শুধু draft/দেখার জন্য।
  Publish gate-এ placeholder = NO = STOP, আসল ছবি বসিয়ে আবার চেক।
- ছবির ফাইল `public/` ফোল্ডারে রাখো, JSON-এ শুধু ফাইলের নাম (`"src":"phone.jpg"`)।

## 6. Visual relevance (প্রতিটা asset-এ `alt` বাধ্যতামূলক)
- `alt`-এ এক লাইনে লিখো এই ছবিটা এই লাইনের সাথে কেন মেলে।
- মুখে যা বলছো, স্ক্রিনে তাই: ক্যামেরার কথা বললে ক্যামেরা/ফোন, দামের কথা বললে
  দাম/chart। সম্পর্কহীন সুন্দর ছবি = FAIL (দর্শক বিভ্রান্ত হয়)।
- Hook scene-এর asset = thumbnail-এর বিষয় একই হবে।
- প্রতি 10–20 সেকেন্ডে visual বদল (নতুন asset/entry) — একই ছবি টেনে নয়।

## 7. ভিডিও-ধরন অনুযায়ী সাজানো
- **Phone review:** hook=`phone`(glow) → ক্যামেরা=`camera`/নিজের ছবি →
  ব্যাটারি/স্পেক=`chart` → দুর্বলতা=`warning`+`warn` → দাম=`price`/`chart` → CTA=`phone`।
  স্পেকের সংখ্যা যাচাই করা, দাম তারিখসহ ("আজকের দাম")।
- **Advertising:** hook=প্রোডাক্ট `image`(zoom)+অফার সংখ্যা → সুবিধা=`icon` গুলো →
  দাম তুলনা=`chart` → বিশ্বাস=`shield` → CTA=`cart`+বাটন। মিথ্যা ছাড়/ভুয়া urgency নয়,
  sponsored হলে disclose বাধ্যতামূলক।
- **Tutorial:** step scene-এ দরকার হলে `phone` (কোথায় click স্ক্রিনে দেখাও)।
- **Listicle:** প্রতিটা আইটেমে আলাদা `icon`/`image`, নম্বরসহ।
- **News:** তারিখ/উৎস `label`-এ, পুরনো ছবি নতুন বলে চালানো নয়।

## 8. উদাহরণ ফাইল
- `examples/phone-review.json` — ফোন রিভিউ (phone+icon+chart+warning+CTA)
- `examples/advertising.json` — বিজ্ঞাপন (image placeholder+shield+chart+cart)
- `examples/sample.json` — আগের tutorial উদাহরণ (asset ছাড়াও চলে)
