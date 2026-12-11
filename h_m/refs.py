"""Reference resolvers, link builders and the choice tables for /h-m/*.

ONE param per input: `product` accepts an article code OR any www2.hm.com
product link; `category` a category id from categories/list, a category
code OR a category link. Resolvers raise ValueError with a user-facing
message (RefField turns it into a 400).

Identifier shapes (www2.hm.com, 2026-12-10):
  * article   10 digits: the 7-digit product number and a 3-digit colour
              (1289801001 = product 1289801 in colour 001). It is the id of
              a product page (/en_us/productpage.1289801001.html), of a row
              in every listing and of the article call. The site knows no
              product by its 7 digits alone.
  * variant   13 digits: the article and a 3-digit size (1289801001009).
              The stock call lists variants; the review service is keyed by
              one (any variant of a product answers the product's reviews).
  * category  three forms name a product listing:
                a page id   /men/shop-by-product/hoodies-and-sweatshirts
                            (the path the site keeps the page under; the
                            `id` of a categories/list row)
                a link      /en_us/men/products/hoodies-sweatshirts.html
                            (what a visitor opens; mapped to the page id
                            through the market's category tree)
                a code      men_hoodiessweatshirts (a product's own
                            category code, `category.code` in a details
                            answer)

Markets: the site is one catalog per market, 49 locales in 41 markets
(MARKETS, read from the site's own locale list and checked on the search,
article and price calls on 2026-12-10). The locale goes into the path of
the search calls and of every page; the article call takes the market
code and the language instead, and the stock call the locale's last part.
The market code cannot be derived from the locale (en_asia3 is hm-asia3,
priced in TWD).
"""
import re
from urllib.parse import unquote, urlparse

SITE = "https://www2.hm.com"
HOSTS = ("hm.com",)

ARTICLE_RE = re.compile(r"^[0-9]{10}$")
VARIANT_RE = re.compile(r"^[0-9]{13}$")
_PRODUCT_PAGE_RE = re.compile(r"/productpage\.([0-9]{10})([0-9]{3})?\.html$")
CATEGORY_CODE_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,119}$")
_PAGE_ID_RE = re.compile(r"^(/[a-z0-9][a-z0-9_.-]*){1,12}$")
_LOCALE_RE = re.compile(r"^[a-z]{2}_[a-z0-9]{2,5}$")

MAX_BULK_PRODUCTS = 100     # the site's own cap: 101 ids answer HTTP 400 (2026-12-10)

_PRODUCT_HELP = ("Must be an H&M article code of 10 digits (1289801001) or a www2.hm.com product link "
                 "(https://www2.hm.com/en_us/productpage.1289801001.html).")
_CATEGORY_HELP = ("Must be a category id from categories/list (/men/shop-by-product/hoodies-and-sweatshirts), "
                  "a category code (men_hoodiessweatshirts) or a www2.hm.com category link "
                  "(https://www2.hm.com/en_us/men/products/hoodies-sweatshirts.html).")

# (locale, country, language, market code, currency, country name). A
# market's first row is its default language.
_MARKET_ROWS = (
    ("en_us", "us", "en", "hm-us", "USD", "United States"),
    ("en_gb", "gb", "en", "hm-greatbritain", "GBP", "United Kingdom"),
    ("en_ca", "ca", "en", "hm-canada", "CAD", "Canada"),
    ("fr_ca", "ca", "fr", "hm-canada", "CAD", "Canada"),
    ("es_mx", "mx", "es", "hm-mexico", "MXN", "Mexico"),
    ("de_de", "de", "de", "hm-germany", "EUR", "Germany"),
    ("de_at", "at", "de", "hm-austria", "EUR", "Austria"),
    ("de_ch", "ch", "de", "hm-switzerland", "CHF", "Switzerland"),
    ("fr_ch", "ch", "fr", "hm-switzerland", "CHF", "Switzerland"),
    ("it_ch", "ch", "it", "hm-switzerland", "CHF", "Switzerland"),
    ("fr_fr", "fr", "fr", "hm-france", "EUR", "France"),
    ("nl_be", "be", "nl", "hm-belgium", "EUR", "Belgium"),
    ("fr_be", "be", "fr", "hm-belgium", "EUR", "Belgium"),
    ("nl_nl", "nl", "nl", "hm-netherlands", "EUR", "Netherlands"),
    ("it_it", "it", "it", "hm-italy", "EUR", "Italy"),
    ("es_es", "es", "es", "hm-spain", "EUR", "Spain"),
    ("pt_pt", "pt", "pt", "hm-portugal", "EUR", "Portugal"),
    ("en_ie", "ie", "en", "hm-ireland", "EUR", "Ireland"),
    ("da_dk", "dk", "da", "hm-denmark", "DKK", "Denmark"),
    ("sv_se", "se", "sv", "hm-sweden", "SEK", "Sweden"),
    ("no_no", "no", "no", "hm-norway", "NOK", "Norway"),
    ("fi_fi", "fi", "fi", "hm-finland", "EUR", "Finland"),
    ("sv_fi", "fi", "sv", "hm-finland", "EUR", "Finland"),
    ("pl_pl", "pl", "pl", "hm-poland", "PLN", "Poland"),
    ("cs_cz", "cz", "cs", "hm-czech", "CZK", "Czech Republic"),
    ("sk_sk", "sk", "sk", "hm-slovakia", "EUR", "Slovakia"),
    ("hu_hu", "hu", "hu", "hm-hungary", "HUF", "Hungary"),
    ("ro_ro", "ro", "ro", "hm-romania", "RON", "Romania"),
    ("bg_bg", "bg", "bg", "hm-bulgaria", "EUR", "Bulgaria"),
    ("el_gr", "gr", "el", "hm-greece", "EUR", "Greece"),
    ("sr_rs", "rs", "sr", "hm-serbia", "RSD", "Serbia"),
    ("tr_tr", "tr", "tr", "hm-turkey", "TRY", "Turkey"),
    ("uk_ua", "ua", "uk", "hm-ukraine", "UAH", "Ukraine"),
    # the site's "Europe" store: the EU countries without a store of their own
    ("en_eur", "eu", "en", "hm-europe", "EUR", "Europe"),
    # the site writes Hebrew as "hw"; the API takes the ISO code "he"
    ("hw_il", "il", "he", "hm-israel", "ILS", "Israel"),
    ("en_in", "in", "en", "hm-india", "INR", "India"),
    ("ja_jp", "jp", "ja", "hm-japan", "JPY", "Japan"),
    ("ko_kr", "kr", "ko", "hm-korea", "KRW", "South Korea"),
    ("en_hk", "hk", "en", "hm-hongkong", "HKD", "Hong Kong"),
    ("zh_hk", "hk", "zh", "hm-hongkong", "HKD", "Hong Kong"),
    # the site's "Asia 1" store is Macau (priced in HKD), "Asia 3" is Taiwan
    ("en_asia1", "mo", "en", "hm-asia1", "HKD", "Macau"),
    ("zh_asia1", "mo", "zh", "hm-asia1", "HKD", "Macau"),
    ("en_asia3", "tw", "en", "hm-asia3", "TWD", "Taiwan"),
    ("zh_asia3", "tw", "zh", "hm-asia3", "TWD", "Taiwan"),
    ("en_sg", "sg", "en", "hm-singapore", "SGD", "Singapore"),
    ("en_my", "my", "en", "hm-malaysia", "MYR", "Malaysia"),
    ("en_ph", "ph", "en", "hm-philippines", "PHP", "Philippines"),
    ("vi_vn", "vn", "vi", "hm-vietnam", "VND", "Vietnam"),
    ("en_au", "au", "en", "hm-australia", "AUD", "Australia"),
)

MARKETS = {row[0]: {"locale": row[0], "country": row[1], "language": row[2], "market": row[3],
                    "currency": row[4], "name": row[5]} for row in _MARKET_ROWS}
DEFAULT_LOCALE = "en_us"
COUNTRY_ALIASES = {"uk": "gb"}

# country -> its locales, the default language first
COUNTRY_LOCALES = {}
for _row in _MARKET_ROWS:
    COUNTRY_LOCALES.setdefault(_row[1], []).append(_row[0])
COUNTRIES = tuple(COUNTRY_LOCALES)
LANGUAGES = tuple(sorted({row[2] for row in _MARKET_ROWS}))

# public sort name -> the site's token (search and category listings;
# DISCOUNT is not in the site's own menu but answers: the largest markdown first)
SORTS = {
    "relevance": "RELEVANCE",
    "newest": "NEWEST_FIRST",
    "price_asc": "PRICE_ASCENDING",
    "price_desc": "PRICE_DESCENDING",
    "discount": "DISCOUNT",
}

# public department name -> the site's department id (the tabs over a search result)
DEPARTMENTS = {
    "all": "all",
    "women": "ladies_all",
    "men": "men_all",
    "baby": "kids_newbornbaby_viewall",
    "kids": "kids_all",
    "home": "home_all",
    "sport": "sportswear",
    "sale": "sale",
}

# public review sort -> the review service's token
REVIEW_SORTS = {
    "relevant": "textLength:desc",
    "newest": "dateCreated:desc",
    "oldest": "dateCreated:asc",
    "rating_desc": "rating:desc",
    "rating_asc": "rating:asc",
}

COLOR_FACET = "colorWithNames"
SIZE_FACET = "sizes"
PRICE_FACET = "priceRange"
_COLOR_VALUE_RE = re.compile(r"_[0-9a-f]{6}$")


# ---- markets -------------------------------------------------------------------------

def market_locale(country=None, language=None):
    """The site locale of a market: ("ca", "fr") -> "fr_ca", ("ca", None)
    -> "en_ca" (the market's default language), (None, None) -> "en_us".
    ValueError names what the market does not have."""
    country = (country or "us").strip().lower()
    country = COUNTRY_ALIASES.get(country, country)
    locales = COUNTRY_LOCALES.get(country)
    if not locales:
        raise ValueError(f"H&M has no online store for '{country}'. Markets: {', '.join(COUNTRIES)}.")
    if not language:
        return locales[0]
    language = language.strip().lower()
    for locale in locales:
        if MARKETS[locale]["language"] == language:
            return locale
    offered = ", ".join(MARKETS[locale]["language"] for locale in locales)
    raise ValueError(f"The {MARKETS[locales[0]]['name']} store is not offered in '{language}'. Languages: {offered}.")


def link_locale(value):
    """The locale a www2.hm.com link names ("…/en_gb/productpage…" ->
    "en_gb"), written in full or as the site path alone ("/de_de/herren/…",
    which resolve_category takes too); None for anything else, an unknown
    locale included."""
    value = _soft_strip(value)
    path = _site_path(value, strict=False)
    if path is None and value.startswith("/"):
        path = value
    if not path:
        return None
    first = path.strip("/").split("/", 1)[0].lower()
    return first if first in MARKETS else None


def stock_country(locale):
    """What the stock call names a market by: the locale's last part (us, gb, eur, asia1)."""
    return locale.split("_", 1)[1]


def markets_list():
    """Every market, for countries/list: one row per country with its languages."""
    rows = []
    for country, locales in COUNTRY_LOCALES.items():
        first = MARKETS[locales[0]]
        rows.append({
            "country": country,
            "name": first["name"],
            "currency": first["currency"],
            "default_language": first["language"],
            "languages": [MARKETS[locale]["language"] for locale in locales],
            "link": f"{SITE}/{locales[0]}/index.html",
        })
    return rows


# ---- links ---------------------------------------------------------------------------

def product_link(article, locale):
    return f"{SITE}/{locale}/productpage.{article}.html"


def site_link(path):
    """A site path ("/en_us/men.html") as a full link; None for an empty one."""
    if not path or not isinstance(path, str):
        return None
    if path.startswith(("http://", "https://")):
        return path
    return SITE + (path if path.startswith("/") else "/" + path)


def _soft_strip(value):
    return (value or "").strip() if isinstance(value, str) else ""


def _site_path(value, strict=True):
    """The path of a www2.hm.com link (None when the value is not a link);
    a link to another site raises ValueError when `strict`."""
    if not value.startswith(("http://", "https://", "//", "www2.hm.com/", "hm.com/", "www.hm.com/")):
        return None
    url = value
    if url.startswith("//"):
        url = "https:" + url
    elif not url.startswith("http"):
        url = "https://" + url
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if not any(host == h or host.endswith("." + h) for h in HOSTS):
        if strict:
            raise ValueError("Not an hm.com link.")
        return None
    return unquote(parsed.path)


# ---- resolvers -----------------------------------------------------------------------

def resolve_product(value):
    """Article code, variant code or product link -> the 10-digit article code."""
    value = _soft_strip(value)
    try:
        path = _site_path(value)
    except ValueError:
        raise ValueError(_PRODUCT_HELP)
    if path is not None:
        match = _PRODUCT_PAGE_RE.search(path)
        if not match:
            raise ValueError(_PRODUCT_HELP)
        return match.group(1)
    if ARTICLE_RE.match(value):
        return value
    if VARIANT_RE.match(value):
        return value[:10]
    raise ValueError(_PRODUCT_HELP)


def resolve_products(value):
    """'1289801001, 1289801014, <link>' -> the article codes in the order
    given, repeats dropped. At most MAX_BULK_PRODUCTS (the site's own cap)."""
    codes = []
    for raw in str(value or "").split(","):
        item = raw.strip()
        if not item:
            continue
        code = resolve_product(item)
        if code not in codes:
            codes.append(code)
    if not codes:
        raise ValueError(_PRODUCT_HELP)
    if len(codes) > MAX_BULK_PRODUCTS:
        raise ValueError(f"At most {MAX_BULK_PRODUCTS} products per call.")
    return codes


def resolve_category(value):
    """A category in one of its three forms -> "page:<page id>",
    "link:<site path>" (a visitor's link, mapped through the category tree
    later) or "code:<category code>"."""
    value = _soft_strip(value)
    try:
        path = _site_path(value)
    except ValueError:
        raise ValueError(_CATEGORY_HELP)
    if path is None and value.startswith("/"):
        path = unquote(value.split("?", 1)[0].split("#", 1)[0])
    if path is not None:
        path = path.rstrip("/").lower()
        if path.endswith(".html"):
            parts = path.strip("/").split("/")
            if len(parts) < 2 or not _LOCALE_RE.match(parts[0]) or "productpage." in parts[-1]:
                raise ValueError(_CATEGORY_HELP)
            return "link:" + path
        if not _PAGE_ID_RE.match(path):
            raise ValueError(_CATEGORY_HELP)
        parts = path.strip("/").split("/")
        if parts[0] in MARKETS:            # a page id written with its locale in front
            path = "/" + "/".join(parts[1:])
            if path == "/":
                raise ValueError(_CATEGORY_HELP)
        return "page:" + path
    code = value.lower()
    if CATEGORY_CODE_RE.match(code):
        return "code:" + code
    raise ValueError(_CATEGORY_HELP)


def page_id_of(target_path, locale):
    """A tree node's page id: its `targetPath` without the site's content
    root ("/content/hmonline/en_us/men/sale/view-all" -> "/men/sale/view-all").
    None for a node without a page."""
    if not target_path or not isinstance(target_path, str):
        return None
    prefix = f"/content/hmonline/{locale}"
    if not target_path.startswith(prefix + "/"):
        return None
    return target_path[len(prefix):]


# ---- listing filters -----------------------------------------------------------------

def is_color_value(value):
    """True for a colour as the site's filter writes it ("beige_f5f5dc")."""
    return bool(_COLOR_VALUE_RE.search(value or ""))


def is_size_value(value):
    """True for a size as the site's filter writes it ("menswear;NO_FORMAT[SML];XL")."""
    return (value or "").count(";") >= 2


def facets_param(pairs):
    """[(facet, value)] -> the site's `facets` value: values of one facet
    joined by "|", facets by "||" ("fits:Oversized|Loose fit||patterns:Checked")."""
    grouped = {}
    for name, value in pairs:
        grouped.setdefault(name, [])
        if value not in grouped[name]:
            grouped[name].append(value)
    return "||".join(f"{name}:{'|'.join(values)}" for name, values in grouped.items())


def price_range_param(low, high, ceiling=100000000):
    """(low, high) -> the site's `rFacets` value ("priceRange:10|20"); None
    when neither is given. An open end takes 0 or a ceiling no price reaches
    (the Vietnamese store prices in VND: the US listing's $419 is past 10
    million there)."""
    if low is None and high is None:
        return None
    low = 0 if low is None else low
    high = ceiling if high is None else high
    return f"{PRICE_FACET}:{_plain_number(low)}|{_plain_number(high)}"


def _plain_number(value):
    number = float(value)
    return str(int(number)) if number == int(number) else f"{number:.2f}"
