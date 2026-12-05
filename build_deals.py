from datetime import datetime
import json
import re
from urllib.parse import urljoin
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
CURRENCY_PATTERN = r"(?:EGP|LE|ج\.م|جم|جنيه)"


def normalize_digits(text):
  return str(text or "").translate(ARABIC_DIGITS)


def parse_price(text):
  cleaned_str = normalize_digits(text)
  if not cleaned_str:
    return 0.0
  cleaned = re.sub(r"[^\d.]", "", cleaned_str.replace(",", ""))
  try:
    return float(cleaned)
  except ValueError:
    return 0.0


def detect_category(title, default_cat="عام"):
  t = (title or "").lower()
  if any(
      w in t
      for w in [
          "أطفال",
          "طفل",
          "أولاد",
          "بناتي",
          "بيبي",
          "kids",
          "boy",
          "boys",
          "girl",
          "girls",
          "baby",
      ]
  ):
    return "أطفال"
  if any(
      w in t for w in ["رجالي", "رجال", "للرجال", "men", "man", "mens"]
  ) and not any(w in t for w in ["women", "woman", "حريمي", "نسائي"]):
    return "رجالي"
  if any(
      w in t
      for w in [
          "نسائي",
          "نساء",
          "حريمي",
          "للنساء",
          "women",
          "woman",
          "womens",
          "فستان",
          "بلوزة",
          "تنورة",
          "كابري",
          "فيسكوز",
      ]
  ):
    return "حريمي"
  if any(
      w in t
      for w in [
          "حذاء",
          "سنيكرز",
          "كوتشي",
          "جزمة",
          "بوت",
          "صندل",
          "شنطة",
          "حقيبة",
          "shoes",
          "shoe",
          "bag",
          "bags",
          "sneakers",
          "boots",
      ]
  ):
    return "أحذية"
  return default_cat


def detect_piece(title):
  t = (title or "").lower()
  rules = [
      ("جينز", ["جينز", "denim", "jeans"]),
      (
          "بنطلون",
          [
              "بنطلون",
              "بنطال",
              "سروال",
              "trouser",
              "trousers",
              "pants",
              "pant",
              "كابري",
              "capri",
              "ليجن",
              "legging",
          ],
      ),
      ("فستان", ["فستان", "دريس", "dress"]),
      (
          "كوتشي / سنيكرز",
          ["كوتشي", "سنيكرز", "sneaker", "sneakers", "trainer", "trainers"],
      ),
      (
          "جزمة / حذاء",
          [
              "جزمة",
              "حذاء",
              "بوت",
              "صندل",
              "شوز",
              "shoe",
              "shoes",
              "boot",
              "boots",
              "sandal",
              "heel",
              "loafer",
          ],
      ),
      (
          "تيشيرت / بولو",
          [
              "تيشيرت",
              "تي شيرت",
              "توب",
              "بلوزة",
              "نص كم",
              "t-shirt",
              "tshirt",
              "tee",
              "polo",
              "top",
              "blouse",
          ],
      ),
      ("قميص", ["قميص", "shirt", "shirts"]),
      (
          "جاكيت / معطف",
          [
              "جاكيت",
              "معطف",
              "هودي",
              "سويت شيرت",
              "سويتر",
              "كارديجان",
              "بلوفر",
              "jacket",
              "coat",
              "hoodie",
              "sweatshirt",
              "sweater",
              "cardigan",
          ],
      ),
      (
          "شورت",
          ["شورت", "برمودا", "short", "shorts", "bermuda"],
      ),
      (
          "شنطة / إكسسوار",
          [
              "شنطة",
              "حقيبة",
              "محفظة",
              "كاب",
              "قبعة",
              "حزام",
              "جورب",
              "شراب",
              "socks",
              "sock",
              "bag",
              "backpack",
              "cap",
              "hat",
              "belt",
              "wallet",
          ],
      ),
      (
          "بيجامة / ملابس منزلية",
          ["بيجامة", "بيجاما", "pajama", "pyjama", "lounge"],
      ),
  ]
  for piece_name, keywords in rules:
    if any(kw in t for kw in keywords):
      return piece_name
  return "أخرى"


def extract_prices_and_discount(card):
  raw_text = normalize_digits(card.get_text(" | ", strip=True))

  matches = re.findall(
      rf"(?:{CURRENCY_PATTERN}\s*(\d[\d,]*(?:\.\d+)?)|(\d[\d,]*(?:\.\d+)?)\s*{CURRENCY_PATTERN})",
      raw_text,
      flags=re.I,
  )
  nums = []
  for m1, m2 in matches:
    val = parse_price(m1 or m2)
    if 20 <= val <= 100000:
      nums.append(val)

  old_p, new_p = 0.0, 0.0
  if len(nums) >= 2:
    old_p, new_p = max(nums[0], nums[1]), min(nums[0], nums[1])
  elif len(nums) == 1:
    new_p = nums[0]
  else:
    price_el = card.select_one(
        ".price, .price-item, [class*='price'], [class*='Price']"
    )
    target_txt = normalize_digits(
        price_el.get_text(" ", strip=True) if price_el else raw_text
    )
    all_nums = re.findall(r"\d[\d,]*(?:\.\d+)?", target_txt)
    valid = [parse_price(n) for n in all_nums if 50 <= parse_price(n) <= 50000]
    if len(valid) >= 2:
      old_p, new_p = max(valid[0], valid[1]), min(valid[0], valid[1])
    elif len(valid) == 1:
      new_p = valid[0]

  discount = 0
  if old_p > 0 and 0 < new_p < old_p:
    discount = round(((old_p - new_p) / old_p) * 100)

  if discount == 0:
    disc_match = re.search(r"(\d{1,2})\s*%|%\s*(\d{1,2})", raw_text)
    if disc_match:
      val = int(disc_match.group(1) or disc_match.group(2))
      if 1 <= val <= 95:
        discount = val
        if old_p == 0 and new_p > 0 and val < 100:
          old_p = round(new_p / (1 - val / 100.0), 2)

  return old_p, new_p, discount


SOURCES = [
    {
        "name": "إل سي وايكيكي",
        "base_url": "https://www.lcwaikiki.eg",
        "url": "https://www.lcwaikiki.eg/outlet",
        "default_category": "عام",
        "card_selector": (
            ".product-card, [class*='product-card'], [class*='ProductCard']"
        ),
        "must_contain_path": "",
        "require_discount": True,
        "scrolls": 4,
    },
    {
        "name": "ديفاكتو",
        "base_url": "https://www.defacto.com.eg",
        "url": "https://www.defacto.com.eg/big-sale",
        "default_category": "عام",
        "card_selector": (
            ".product-card, [class*='product-card'], [class*='ProductCard'], [data-product-id]"
        ),
        "must_contain_path": "",
        "require_discount": True,
        "scrolls": 4,
    },
    {
        "name": "جوميا مصر",
        "base_url": "https://www.jumia.com.eg",
        "url": "https://www.jumia.com.eg/category-fashion-by-jumia/",
        "default_category": "عام",
        "card_selector": "article.prd, .prd",
        "must_contain_path": ".html",
        "require_discount": True,
        "scrolls": 3,
    },
    {
        "name": "متجر تري",
        "base_url": "https://tree-stores.com",
        "url": "https://tree-stores.com/ar",
        "default_category": "عام",
        "card_selector": (
            ".product-card, .grid-product__content, [class*='product-item'],"
            " [class*='product-card'], [data-product-id]"
        ),
        "must_contain_path": "/products/",
        "require_discount": False,
        "scrolls": 4,
    },
    {
        "name": "توميتو ستور",
        "base_url": "https://www.tomatostores.com",
        "url": "https://www.tomatostores.com/ar/collections/all",
        "default_category": "عام",
        "card_selector": (
            ".product-card, .grid-product__content, [class*='product-item'],"
            " [class*='product-card'], [data-product-id], a[href*='/products/']"
        ),
        "must_contain_path": "/products/",
        "require_discount": False,
        "scrolls": 4,
    },
    {
        "name": "تاون تيم",
        "base_url": "https://townteam.com",
        "url": "https://townteam.com/collections/all",
        "default_category": "رجالي",
        "card_selector": (
            ".product-card, .grid-product__content, [class*='product-item'],"
            " [class*='product-card'], [data-product-id], a[href*='/products/']"
        ),
        "must_contain_path": "/products/",
        "require_discount": True,
        "scrolls": 4,
    },
    {
        "name": "موباكو",
        "base_url": "https://mobaco.com",
        "url": "https://mobaco.com/ar/men",
        "default_category": "رجالي",
        "card_selector": (
            "li.product, .product, .product-card, [class*='product-item'],"
            " [class*='product-card'], [class*='product']"
        ),
        "must_contain_path": "",
        "require_discount": True,
        "scrolls": 4,
    },
    {
        "name": "موباكو",
        "base_url": "https://mobaco.com",
        "url": "https://mobaco.com/ar/women",
        "default_category": "حريمي",
        "card_selector": (
            "li.product, .product, .product-card, [class*='product-item'],"
            " [class*='product-card'], [class*='product']"
        ),
        "must_contain_path": "",
        "require_discount": True,
        "scrolls": 4,
    },
    {
        "name": "موباكو",
        "base_url": "https://mobaco.com",
        "url": "https://mobaco.com/ar/boys",
        "default_category": "أطفال",
        "card_selector": (
            "li.product, .product, .product-card, [class*='product-item'],"
            " [class*='product-card'], [class*='product']"
        ),
        "must_contain_path": "",
        "require_discount": True,
        "scrolls": 4,
    },
    {
        "name": "موباكو",
        "base_url": "https://mobaco.com",
        "url": "https://mobaco.com/ar/girls",
        "default_category": "أطفال",
        "card_selector": (
            "li.product, .product, .product-card, [class*='product-item'],"
            " [class*='product-card'], [class*='product']"
        ),
        "must_contain_path": "",
        "require_discount": True,
        "scrolls": 4,
    },
    {
        "name": "أكتيف",
        "base_url": "https://activ.eg",
        "url": "https://activ.eg/collections/sale",
        "default_category": "أحذية",
        "card_selector": (
            ".product-card, .grid-product__content, [class*='product-item'],"
            " [class*='product-card'], [data-product-id], a[href*='/products/']"
        ),
        "must_contain_path": "/products/",
        "require_discount": True,
        "scrolls": 4,
    },
]


def find_product_container(card, link_el):
  if card.name != "a":
    return card
  curr = link_el
  best = link_el
  for _ in range(4):
    parent = curr.find_parent(["div", "li", "article"])
    if not parent:
      break
    curr = parent
    best = parent
    txt = parent.get_text(" ", strip=True)
    if len(txt) > 25 and re.search(r"\d{2,5}", normalize_digits(txt)):
      break
  return best


def scrape_source(page, source):
  deals = []
  print(f"جاري سحب [{source['name']}] من: {source['url']} ...")
  try:
    page.goto(source["url"], wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(4500)

    for _ in range(source.get("scrolls", 3)):
      page.mouse.wheel(0, 2500)
      page.wait_for_timeout(1500)

    soup = BeautifulSoup(page.content(), "html.parser")
    cards = soup.select(source["card_selector"])
    print(f"[{source['name']}] تم العثور على {len(cards)} عنصر مبدئي.")

    req_path = source.get("must_contain_path", "")
    req_disc = source.get("require_discount", False)

    for card in cards:
      link_el = (
          card
          if card.name == "a" and card.has_attr("href")
          else card.select_one("a[href]")
      )
      if not link_el:
        continue

      raw_href = (link_el.get("href") or "").strip()
      if req_path and req_path not in raw_href:
        continue

      href = urljoin(source["base_url"], raw_href)
      if not href or href.rstrip("/") == source["base_url"].rstrip("/"):
        continue

      container = find_product_container(card, link_el)
      img_el = container.select_one("img") or card.select_one("img")
      if not img_el:
        continue

      img_url = (
          img_el.get("data-src")
          or img_el.get("src")
          or img_el.get("data-original")
          or ""
      ).strip()
      if img_url.startswith("//"):
        img_url = "https:" + img_url
      if not img_url or img_url.startswith("data:"):
        continue

      title_el = container.select_one(
          "h3.name, .name, .product-card__title, .grid-product__title, [class*='title']"
      )
      title = title_el.get_text(" ", strip=True) if title_el else ""

      if not title:
        raw_text = normalize_digits(container.get_text(" | ", strip=True))
        parts = [pt.strip() for pt in raw_text.split("|") if pt.strip()]
        title_parts = []
        ignore_tokens = {
            "أضف إلى قائمة الرغبات",
            "نظرة سريعة",
            "أضف إلى السلة",
            "no reviews",
            "السعر العادي",
        }
        for pt in parts:
          if pt.lower() in ignore_tokens:
            continue
          if (
              re.search(rf"\b{CURRENCY_PATTERN}\b", pt, flags=re.I)
              or "%" in pt
              or re.match(r"^\+?\d[\d,.]*$", pt)
              or re.match(r"^\(\d+\)$", pt)
          ):
            break
          title_parts.append(pt)
        title = (
            " - ".join(title_parts)
            if title_parts
            else (link_el.get("title") or img_el.get("alt") or "").strip()
        )

      if not title:
        continue

      old_p, new_p, discount = extract_prices_and_discount(container)
      if new_p > 0 and (not req_disc or discount > 0):
        deals.append({
            "title": title,
            "store": source["name"],
            "category": detect_category(title, source["default_category"]),
            "piece": detect_piece(title),
            "old_price": old_p,
            "new_price": new_p,
            "discount": discount,
            "image": img_url,
            "url": href,
        })
  except Exception as exc:
    print(f"تنبيه أثناء سحب [{source['name']}]: {exc}")

  print(f"[{source['name']}] تم استخراج {len(deals)} منتج.")
  return deals


def main():
  all_deals = []
  with sync_playwright() as p:
    browser = p.chromium.launch(
        headless=True,
        args=["--disable-blink-features=AutomationControlled"],
    )
    context = browser.new_context(
        user_agent=(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/126.0.0.0 Safari/537.36"
        ),
        locale="ar-EG",
    )
    page = context.new_page()
    page.add_init_script(
        "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
    )

    for source in SOURCES:
      all_deals.extend(scrape_source(page, source))

    browser.close()

  seen_urls = set()
  unique = []
  for idx, d in enumerate(all_deals, start=1):
    if d["url"] not in seen_urls:
      seen_urls.add(d["url"])
      d["id"] = str(idx)
      unique.append(d)

  unique.sort(key=lambda x: x["discount"], reverse=True)

  payload = {
      "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
      "count": len(unique),
      "deals": unique,
  }

  with open("deals.json", "w", encoding="utf-8") as f:
    json.dump(payload, f, ensure_ascii=False, indent=2)

  print(f"تم حفظ {len(unique)} عرض إجمالي من المتاجر في deals.json.")


if __name__ == "__main__":
  main()
