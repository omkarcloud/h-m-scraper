# 🚀 H&M Scraper

H&M Scraper is a **free and open-source** scraper that gets you **unlimited** detailed H&M data for free.

## ✨ What Can I Get?

- 👖 **Full details of 25,000+ products in the US store alone** — price, sale price, every colour, sizes in stock, materials, care, photos and the factories that made it
- ⭐ **Every review — 3,181 on one pair of jeans** — stars, text, date, fit answers and the rating breakdown
- 📍 **All 3,600+ H&M stores in 84 countries** — address, phone, coordinates, opening hours, holiday hours and departments
- 🌍 **41 countries, 25 languages, 1,251 categories** — each store's own prices and currency, the full category tree and every search filter

## 👖 Example: A Full H&M Product

```json
{
  "id": "1045459102",
  "name": "Harper High Rise Wide Leg Jeans",
  "link": "https://www2.hm.com/en_us/productpage.1045459102.html",
  "brand": "H&M",
  "description": "5-pocket jeans in cotton denim with gentle stretch for good comfort. Regular fit from waist to hip and wide cut from thigh to hem…",
  "color": { "name": "Denim blue" },
  "price": { "current": 34.99, "original": 34.99, "currency": "USD", "is_on_sale": false },
  "is_in_stock": true,
  "labels": ["New Arrival"],
  "category": { "name": "Wide", "code": "ladies_jeans_wide" },
  "images": [{ "link": "https://image.hm.com/assets/hm/91/13/9113090e56c0a3a0133bf5b64f4110d6f6ab57cf.jpg", "type": "still_life" }],
  "sizes": [
    { "sku": "1045459102002", "name": "2", "is_in_stock": true, "is_low_stock": false },
    { "sku": "1045459102005", "name": "8", "is_in_stock": true, "is_low_stock": false }
  ],
  "materials": [{ "part": "Shell", "components": [{ "name": "Cotton", "percent": 99 }, { "name": "Spandex", "percent": 1 }] }],
  "care_instructions": ["Only non-chlorine bleach when needed", "Line dry", "Medium iron"],
  "weight": { "value": 550, "unit": "g" },
  "country_of_production": "Pakistan",
  "colors": [
    { "id": "1045459034", "color": { "name": "Denim blue" }, "price": { "current": 15.99, "original": 34.99, "discount_percent": 54, "is_on_sale": true } }
  ]
}
```

*Trimmed for readability.*

## 🚀 Unlimited Free H&M Data — Get It in 60 Seconds

1️⃣ Clone and install:
```bash
git clone https://github.com/omkarcloud/h-m-scraper
cd h-m-scraper
python -m pip install -r requirements.txt
```

2️⃣ Start the API:
```bash
python run.py
```

No proxy needed: H&M answers your own connection, and every request is plain HTTP.

Running it on a cloud server? H&M's bot protection refuses many cloud addresses for reviews. Set `H_M_PROXY=http://user:pass@host:port` to a datacenter proxy and keep going.

3️⃣ Get your first data:
```bash
curl "http://localhost:8000/products/details?product=1045459102"
```

```json
{
  "id": "1045459102",
  "product_id": "1045459",
  "name": "Harper High Rise Wide Leg Jeans",
  "link": "https://www2.hm.com/en_us/productpage.1045459102.html",
  "country": "us",
  "currency": "USD",
  "brand": "H&M",
  "price": { "current": 34.99, "original": 34.99, "currency": "USD", "is_on_sale": false },
  "is_in_stock": true,
  "product_type": "Jeans",
  "customer_group": "Women",
  "category": { "name": "Wide", "code": "ladies_jeans_wide" },
  "sizes": [
    { "sku": "1045459102002", "code": "002", "name": "2", "is_in_stock": true }
  ],
  "fits": ["Regular fit"],
  "weight": { "value": 550, "unit": "g" },
  "country_of_production": "Pakistan"
}
```

All 12 endpoints are now live at `http://localhost:8000`.

## 📚 Endpoints

12 endpoints cover everything you need.

| Endpoint | Path | Returns |
|---|---|---|
| Product Details | `/products/details` | The whole product in one call: every colour, size and price |
| Search Suggestions | `/products/suggestions` | What shoppers type, plus popular and trending searches |
| Search Products | `/products/search` | Any search with prices, stock and every filter, 72 per page |
| Product Reviews | `/products/reviews` | Every review with stars and fit answers, 100 per page |
| Bulk Products | `/products/bulk` | Up to 100 products in a single call |
| Similar Products | `/products/similar` | Pieces to style it with, alternatives and upgrades |
| Product Suppliers | `/products/suppliers` | The suppliers and factories that make a product |
| Search Stores / Stores | `/stores/search`, `/stores/list` | Stores near a point or in a whole country, with hours |
| Categories / Category Products | `/categories/list`, `/categories/products` | The full category tree and every product in a category |
| Countries | `/countries/list` | Every country H&M sells online in |


## 🔍 Exploring Parameters

The same API is published on RapidAPI, and its playground is the easiest place to try parameters and see raw responses. Once a request looks right, run it locally for **unlimited free** data.

1. [Subscribe to the free plan](https://rapidapi.com/OmkarCloud/api/best-h-m-scraper-free-1000-calls/pricing) — 1,000 calls/month, no credit card.
2. [Try the endpoints in the playground](https://rapidapi.com/OmkarCloud/api/best-h-m-scraper-free-1000-calls/playground) — every param is pre-filled, so you see real data in one click.
3. Copy the generated code and replace `https://best-h-m-scraper-free-1000-calls.p.rapidapi.com` with `http://localhost:8000`. It will now run against your local API.

```python
import requests

# generated by the playground, host swapped for the local API
response = requests.get(
    "http://localhost:8000/products/details",
    params={"product": "1045459102"},
)
print(response.json())
```

## 💬 Have Questions? We Have Answers.

You're a developer — we know how hard completing a project can be. So we offer full support: just message us and we'll reply ✅ with a solution within 1 working day.

[![Message Us on WhatsApp about H&M Scraper](https://raw.githubusercontent.com/omkarcloud/assets/master/images/whatsapp-us.png)](https://www.omkar.cloud/l/h-m-scraper-github-whatsapp)

[![Ask Us by Email about H&M Scraper](https://raw.githubusercontent.com/omkarcloud/assets/master/images/ask-on-email.png)](mailto:happy.to.help@omkar.cloud?subject=Help%20with%20H%26M%20Scraper%20API&body=I%20need%20help%20using%20the%20H%26M%20Scraper%20API.)

## ⚡ Popular Scrapers by Omkar Cloud

- [**Google Maps Scraper (3,100+ GitHub Stars)**](https://github.com/omkarcloud/google-maps-scraper) — type "dentists in New York", get every business as a ready-to-call lead list: phones, emails, websites & reviews. Up to 100K free leads/month.
- [**G2 Scraper**](https://www.omkar.cloud/tools/g2-scraper) — G2 product details, ratings & AI-found contacts
- [**Website Email Contact Scraper**](https://www.omkar.cloud/tools/website-email-contact-scraper) — emails, phones & socials from any website
- [**AliExpress Scraper**](https://www.omkar.cloud/tools/aliexpress-scraper-api) — live product details, SKU variants, stock & shipping
- [**Booking Scraper**](https://www.omkar.cloud/tools/booking-scraper) — Booking.com hotels: prices, ratings, rooms & amenities
- [**Etsy Scraper**](https://www.omkar.cloud/tools/etsy-scraper) — Etsy products: prices, discounts, shops & variations

## ⭐ Love It? [Star It ⭐!](https://github.com/omkarcloud/h-m-scraper)

Star the repo ⭐ and become my star hero!

It's just 1 click, but it means the world to me.

[![Star us on GitHub](https://raw.githubusercontent.com/omkarcloud/google-maps-scraper/master/screenshots/star-us.png)](https://github.com/omkarcloud/h-m-scraper)
