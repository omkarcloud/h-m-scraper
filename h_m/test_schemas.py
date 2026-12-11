"""Offline tests for the /h-m/* request schemas and the reference resolvers.

    python -m pytest h_m/test_schemas.py -q
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from h_m import refs, schemas  # noqa: E402
from schema_fields import load_query  # noqa: E402

PRODUCT_LINK = "https://www2.hm.com/en_us/productpage.1289801001.html"
CATEGORY_LINK = "https://www2.hm.com/en_us/men/products/hoodies-sweatshirts.html"
PAGE_ID = "/men/shop-by-product/hoodies-and-sweatshirts"


def ok(schema, query):
    data, error = load_query(schema, query)
    assert error is None, error
    return data


def bad(schema, query):
    data, error = load_query(schema, query)
    assert data is None
    return error


# ---- refs --------------------------------------------------------------------------

@pytest.mark.parametrize("value, expected", [
    ("1289801001", "1289801001"),
    (" 1289801001 ", "1289801001"),
    ("0941666081", "0941666081"),                       # a leading zero stays
    ("1289801001009", "1289801001"),                    # a variant names its article
    (PRODUCT_LINK, "1289801001"),
    (PRODUCT_LINK + "?foo=bar#reviews", "1289801001"),
    ("https://www2.hm.com/de_de/productpage.1045459107.html", "1045459107"),
    ("www2.hm.com/en_gb/productpage.1289801001.html", "1289801001"),
    ("//www2.hm.com/en_gb/productpage.1289801001.html", "1289801001"),
    ("https://www2.hm.com/en_us/productpage.1289801001009.html", "1289801001"),
])
def test_resolve_product(value, expected):
    assert refs.resolve_product(value) == expected


@pytest.mark.parametrize("value", [
    "", "12345", "1289801", "12898010011", "abc", "1289801001,1", "128980100a",
    "https://www.zara.com/us/en/productpage.1289801001.html", "https://www2.hm.com/en_us/men.html",
    "https://www2.hm.com/en_us/productpage.12898.html", "https://example.com/productpage.1289801001.html",
])
def test_resolve_product_rejects(value):
    with pytest.raises(ValueError) as e:
        refs.resolve_product(value)
    assert "10 digits" in str(e.value)


def test_resolve_products():
    assert refs.resolve_products("1289801001, 1289801014 ,1289801001") == ["1289801001", "1289801014"]
    assert refs.resolve_products(f"{PRODUCT_LINK},1352523001") == ["1289801001", "1352523001"]
    hundred = ",".join(str(1289801001 + i) for i in range(100))
    assert len(refs.resolve_products(hundred)) == 100
    with pytest.raises(ValueError) as e:
        refs.resolve_products(hundred + ",1000000000")
    assert "At most 100" in str(e.value)
    for value in ("", " , ", "1289801001,abc"):
        with pytest.raises(ValueError):
            refs.resolve_products(value)


@pytest.mark.parametrize("value, expected", [
    (PAGE_ID, "page:" + PAGE_ID),
    (PAGE_ID + "/", "page:" + PAGE_ID),
    ("/en_us" + PAGE_ID, "page:" + PAGE_ID),                # a page id written with its locale
    ("/men/sale/view-all", "page:/men/sale/view-all"),
    (CATEGORY_LINK, "link:/en_us/men/products/hoodies-sweatshirts.html"),
    (CATEGORY_LINK + "?sort=newProduct", "link:/en_us/men/products/hoodies-sweatshirts.html"),
    ("www2.hm.com/de_de/herren/produkte/hoodies-sweatshirts.html", "link:/de_de/herren/produkte/hoodies-sweatshirts.html"),
    ("/en_us/men/products/hoodies-sweatshirts.html", "link:/en_us/men/products/hoodies-sweatshirts.html"),
    ("men_hoodiessweatshirts", "code:men_hoodiessweatshirts"),
    ("Ladies_Dresses", "code:ladies_dresses"),
    ("kids_boys_clothing_tshirtsshirts_shirts_longsleeve", "code:kids_boys_clothing_tshirtsshirts_shirts_longsleeve"),
])
def test_resolve_category(value, expected):
    assert refs.resolve_category(value) == expected


@pytest.mark.parametrize("value", [
    "", "/", "/en_us", "a", "men hoodies", "https://www.zara.com/us/en/man-hoodies-l732.html", PRODUCT_LINK,
    "/men/<script>", "https://www2.hm.com/men.html", "men|ladies",
])
def test_resolve_category_rejects(value):
    with pytest.raises(ValueError) as e:
        refs.resolve_category(value)
    assert "category id" in str(e.value)


def test_markets_table():
    assert len(refs.MARKETS) == 49 and len(refs.COUNTRIES) == 41
    assert refs.market_locale() == "en_us" and refs.market_locale("US") == "en_us"
    assert refs.market_locale("ca") == "en_ca" and refs.market_locale("ca", "fr") == "fr_ca"
    assert refs.market_locale("ch") == "de_ch" and refs.market_locale("ch", "IT") == "it_ch"
    assert refs.market_locale("uk") == "en_gb" and refs.market_locale("gb") == "en_gb"
    assert refs.market_locale("il", "he") == "hw_il"            # the site's own code for Hebrew
    assert refs.market_locale("tw") == "en_asia3" and refs.market_locale("tw", "zh") == "zh_asia3"
    assert refs.market_locale("mo") == "en_asia1" and refs.market_locale("eu") == "en_eur"
    assert refs.MARKETS["en_asia3"]["market"] == "hm-asia3" and refs.MARKETS["en_asia3"]["currency"] == "TWD"
    assert refs.MARKETS["en_gb"]["market"] == "hm-greatbritain"
    with pytest.raises(ValueError) as e:
        refs.market_locale("zz")
    assert "no online store" in str(e.value)
    with pytest.raises(ValueError) as e:
        refs.market_locale("de", "fr")
    assert "not offered in 'fr'" in str(e.value) and "Languages: de" in str(e.value)


def test_stock_country_and_link_locale():
    assert refs.stock_country("en_us") == "us" and refs.stock_country("en_eur") == "eur"
    assert refs.stock_country("zh_asia3") == "asia3"
    assert refs.link_locale("https://www2.hm.com/en_gb/productpage.1289801001.html") == "en_gb"
    assert refs.link_locale("https://www2.hm.com/xx_yy/productpage.1289801001.html") is None
    assert refs.link_locale("1289801001") is None and refs.link_locale("https://example.com/en_gb/x") is None
    assert refs.link_locale("/de_de/herren/produkte/hoodies-sweatshirts.html") == "de_de"      # the site path alone
    assert refs.link_locale("/men/shop-by-product/hoodies-and-sweatshirts") is None


def test_markets_list():
    rows = refs.markets_list()
    assert len(rows) == 41
    assert rows[0] == {"country": "us", "name": "United States", "currency": "USD", "default_language": "en",
                       "languages": ["en"], "link": "https://www2.hm.com/en_us/index.html"}
    swiss = next(r for r in rows if r["country"] == "ch")
    assert swiss["languages"] == ["de", "fr", "it"] and swiss["currency"] == "CHF"


def test_filter_values_of_the_site():
    assert refs.facets_param([("fits", "Oversized"), ("fits", "Loose fit"), ("patterns", "Checked")]) == (
        "fits:Oversized|Loose fit||patterns:Checked")
    assert refs.facets_param([("fits", "Oversized"), ("fits", "Oversized")]) == "fits:Oversized"
    assert refs.facets_param([]) == ""
    assert refs.price_range_param(10, 20) == "priceRange:10|20"
    assert refs.price_range_param(9.5, None) == "priceRange:9.50|100000000"
    # an open end is past every price of every market: a coat is millions of dong in the Vietnamese store
    assert refs.price_range_param(2500000, None) == "priceRange:2500000|100000000"
    assert refs.price_range_param(None, 30) == "priceRange:0|30"
    assert refs.price_range_param(None, None) is None
    assert refs.is_color_value("beige_f5f5dc") and not refs.is_color_value("beige")
    assert refs.is_size_value("menswear;NO_FORMAT[SML];XL") and not refs.is_size_value("XL")
    assert refs.page_id_of("/content/hmonline/en_us/men/sale/view-all", "en_us") == "/men/sale/view-all"
    assert refs.page_id_of("/content/hmonline/en_us", "en_us") is None
    assert refs.page_id_of("/content/hmonline/en_gb/men", "en_us") is None and refs.page_id_of(None, "en_us") is None


# ---- products/search -----------------------------------------------------------------

def test_search_defaults():
    assert ok(schemas.ProductsSearchSchema, {"query": " linen  shirt "}) == {
        "query": "linen shirt", "department": "all", "page": 1, "sort": "RELEVANCE", "min_price": None,
        "max_price": None, "color": None, "size": None, "filters": None, "locale": "en_us"}


def test_search_takes_every_refinement():
    data = ok(schemas.ProductsSearchSchema, {
        "query": "shirt", "country": "CA", "language": "FR", "page": "3", "sort": "Price_Asc", "department": "Men",
        "min_price": "10", "max_price": "49.5", "color": "noir", "size": "XL",
        "filters": "fits:Oversized, patterns:Checked ,fits:Oversized"})
    assert data["locale"] == "fr_ca" and data["page"] == 3 and data["sort"] == "PRICE_ASCENDING"
    assert data["department"] == "men_all" and data["min_price"] == 10 and data["max_price"] == 49.5
    assert data["color"] == "noir" and data["size"] == "XL"
    assert data["filters"] == [("fits", "Oversized"), ("patterns", "Checked")]
    assert "country" not in data and "language" not in data


@pytest.mark.parametrize("name, token", list(refs.SORTS.items()))
def test_search_sorts(name, token):
    assert ok(schemas.ProductsSearchSchema, {"query": "shirt", "sort": name})["sort"] == token


@pytest.mark.parametrize("name, token", list(refs.DEPARTMENTS.items()))
def test_search_departments(name, token):
    assert ok(schemas.ProductsSearchSchema, {"query": "shirt", "department": name})["department"] == token


def test_search_empty_choices_mean_their_defaults():
    data = ok(schemas.ProductsSearchSchema, {"query": "shirt", "sort": "", "department": "", "country": "",
                                             "color": "", "filters": " "})
    assert data["sort"] == "RELEVANCE" and data["department"] == "all" and data["locale"] == "en_us"
    assert data["color"] is None and data["filters"] is None


@pytest.mark.parametrize("query, field, message", [
    ({}, "query", "Missing data"),
    ({"query": " "}, "query", "Must not be empty"),
    ({"query": "shirt", "sort": "cheapest"}, "sort", "Must be one of: relevance, newest, price_asc"),
    ({"query": "shirt", "department": "pets"}, "department", "Must be one of: all, women, men"),
    ({"query": "shirt", "country": "zz"}, "country", "Must be one of"),
    ({"query": "shirt", "language": "xx"}, "language", "Must be one of"),
    ({"query": "shirt", "country": "de", "language": "fr"}, "language", "not offered in 'fr'"),
    ({"query": "shirt", "page": "0"}, "page", ""),
    ({"query": "shirt", "page": "1001"}, "page", ""),
    ({"query": "shirt", "min_price": "-1"}, "min_price", ""),
    ({"query": "shirt", "min_price": "30", "max_price": "10"}, "max_price", "Must not be lower than min_price"),
    ({"query": "shirt", "filters": "Oversized"}, "filters", "must be filter:value"),
    ({"query": "shirt", "filters": "fits:"}, "filters", "must be filter:value"),
    ({"query": "shirt", "filters": "fits:a|b"}, "filters", "cannot contain"),
    ({"query": "shirt", "filters": "priceRange:10"}, "filters", "min_price and max_price"),
    ({"query": "shirt", "filters": ",".join(f"f{i}:v" for i in range(11))}, "filters", "At most 10 filters"),
    ({"query": "shirt", "color": "x" * 61}, "color", "Longer than maximum length 60"),
    ({"query": "shirt", "limit": "10"}, "limit", "Unknown"),
])
def test_search_rejects(query, field, message):
    error = bad(schemas.ProductsSearchSchema, query)
    assert field in error["errors"], error
    assert message in " ".join(error["errors"][field])
    assert error["error"].startswith("Invalid parameters: ")


# ---- product routes ------------------------------------------------------------------

def test_details_by_code_and_by_link():
    assert ok(schemas.ProductsDetailsSchema, {"product": "1289801001"}) == {"product": "1289801001", "locale": "en_us"}
    assert ok(schemas.ProductsDetailsSchema, {"product": PRODUCT_LINK}) == {"product": "1289801001", "locale": "en_us"}
    assert ok(schemas.ProductsDetailsSchema, {"product": "1289801001", "country": "gb"})["locale"] == "en_gb"


def test_a_link_names_its_own_market_unless_one_is_given():
    german = "https://www2.hm.com/de_de/productpage.1045459107.html"
    assert ok(schemas.ProductsDetailsSchema, {"product": german}) == {"product": "1045459107", "locale": "de_de"}
    assert ok(schemas.ProductsDetailsSchema, {"product": german, "country": "at"})["locale"] == "de_at"
    assert ok(schemas.ProductsDetailsSchema, {"product": "https://www2.hm.com/fr_ca/productpage.1045459107.html"})[
        "locale"] == "fr_ca"
    assert ok(schemas.ProductsReviewsSchema, {"product": german})["locale"] == "de_de"
    assert ok(schemas.ProductsSimilarSchema, {"product": german})["locale"] == "de_de"
    assert ok(schemas.ProductsBulkSchema, {"products": f"{german},1289801001"})["locale"] == "de_de"
    assert ok(schemas.CategoriesProductsSchema,
              {"category": "https://www2.hm.com/de_de/herren/produkte/hoodies-sweatshirts.html"})["locale"] == "de_de"
    # the same link written as its site path, and a page id written with its locale in front
    assert ok(schemas.CategoriesProductsSchema,
              {"category": "/de_de/herren/produkte/hoodies-sweatshirts.html"})["locale"] == "de_de"
    assert ok(schemas.CategoriesProductsSchema, {"category": "/en_gb" + PAGE_ID}) == {
        **ok(schemas.CategoriesProductsSchema, {"category": PAGE_ID}), "locale": "en_gb"}
    assert ok(schemas.CategoriesProductsSchema,
              {"category": "/de_de/herren/produkte/hoodies-sweatshirts.html", "country": "at"})["locale"] == "de_at"


@pytest.mark.parametrize("schema", [schemas.ProductsDetailsSchema, schemas.ProductsReviewsSchema,
                                    schemas.ProductsSimilarSchema, schemas.ProductsSuppliersSchema])
def test_product_param_is_required_and_checked(schema):
    assert "product" in bad(schema, {})["errors"]
    error = bad(schema, {"product": "12345"})
    assert "10 digits" in " ".join(error["errors"]["product"])
    assert "product" in bad(schema, {"product": "https://www.zara.com/us/en/shirt-p01234567.html"})["errors"]
    assert "url" in bad(schema, {"product": "1289801001", "url": PRODUCT_LINK})["errors"]


def test_bulk():
    assert ok(schemas.ProductsBulkSchema, {"products": "1289801001, 1289801014"}) == {
        "products": ["1289801001", "1289801014"], "locale": "en_us"}
    assert "products" in bad(schemas.ProductsBulkSchema, {})["errors"]
    assert "products" in bad(schemas.ProductsBulkSchema, {"products": "abc"})["errors"]
    many = ",".join(str(1289801001 + i) for i in range(101))
    assert "At most 100" in " ".join(bad(schemas.ProductsBulkSchema, {"products": many})["errors"]["products"])


def test_reviews():
    assert ok(schemas.ProductsReviewsSchema, {"product": "1289801001"}) == {
        "product": "1289801001", "page": 1, "sort": "textLength:desc", "rating": None, "locale": "en_us"}
    data = ok(schemas.ProductsReviewsSchema, {"product": "1289801001", "page": "3", "sort": "Newest", "rating": "4"})
    assert data["page"] == 3 and data["sort"] == "dateCreated:desc" and data["rating"] == 4
    for name, token in refs.REVIEW_SORTS.items():
        assert ok(schemas.ProductsReviewsSchema, {"product": "1289801001", "sort": name})["sort"] == token
    assert "Must be one of: relevant, newest" in " ".join(
        bad(schemas.ProductsReviewsSchema, {"product": "1289801001", "sort": "best"})["errors"]["sort"])
    for rating in ("0", "6", "x"):
        assert "rating" in bad(schemas.ProductsReviewsSchema, {"product": "1289801001", "rating": rating})["errors"]
    assert "page" in bad(schemas.ProductsReviewsSchema, {"product": "1289801001", "page": "0"})["errors"]


def test_suggestions():
    assert ok(schemas.ProductsSuggestionsSchema, {}) == {"query": None, "locale": "en_us"}
    assert ok(schemas.ProductsSuggestionsSchema, {"query": " shi ", "country": "de"}) == {"query": "shi", "locale": "de_de"}
    assert "query" in bad(schemas.ProductsSuggestionsSchema, {"query": "x" * 101})["errors"]
    assert "country" in bad(schemas.ProductsSuggestionsSchema, {"country": "zz"})["errors"]


def test_suppliers_takes_no_market():
    assert ok(schemas.ProductsSuppliersSchema, {"product": PRODUCT_LINK}) == {"product": "1289801001"}
    assert "country" in bad(schemas.ProductsSuppliersSchema, {"product": "1289801001", "country": "us"})["errors"]


# ---- categories ----------------------------------------------------------------------

def test_categories_list():
    assert ok(schemas.CategoriesListSchema, {}) == {"locale": "en_us"}
    assert ok(schemas.CategoriesListSchema, {"country": "be", "language": "fr"}) == {"locale": "fr_be"}
    assert "country" in bad(schemas.CategoriesListSchema, {"country": "zz"})["errors"]


def test_category_products():
    data = ok(schemas.CategoriesProductsSchema, {"category": PAGE_ID})
    assert data == {"category": "page:" + PAGE_ID, "page": 1, "sort": "RELEVANCE", "min_price": None,
                    "max_price": None, "color": None, "size": None, "filters": None, "locale": "en_us"}
    assert ok(schemas.CategoriesProductsSchema, {"category": CATEGORY_LINK})["category"] == (
        "link:/en_us/men/products/hoodies-sweatshirts.html")
    data = ok(schemas.CategoriesProductsSchema, {"category": "men_hoodiessweatshirts", "country": "uk", "page": "2",
                                                 "sort": "discount", "size": "M", "filters": "productTypes:Hoodie"})
    assert data["category"] == "code:men_hoodiessweatshirts" and data["locale"] == "en_gb" and data["page"] == 2
    assert data["sort"] == "DISCOUNT" and data["size"] == "M" and data["filters"] == [("productTypes", "Hoodie")]


@pytest.mark.parametrize("query, field", [
    ({}, "category"),
    ({"category": "https://www.zara.com/us/en/man-hoodies-l732.html"}, "category"),
    ({"category": PRODUCT_LINK}, "category"),
    ({"category": PAGE_ID, "sort": "cheapest"}, "sort"),
    ({"category": PAGE_ID, "department": "men"}, "department"),          # a search-only param
    ({"category": PAGE_ID, "min_price": "5", "max_price": "1"}, "max_price"),
])
def test_category_products_rejects(query, field):
    assert field in bad(schemas.CategoriesProductsSchema, query)["errors"]


# ---- stores and countries ------------------------------------------------------------

def test_stores_list():
    assert ok(schemas.StoresListSchema, {}) == {"country": "US"}
    assert ok(schemas.StoresListSchema, {"country": "gb"}) == {"country": "GB"}
    assert ok(schemas.StoresListSchema, {"country": ""}) == {"country": "US"}       # empty means the default
    assert "country" in bad(schemas.StoresListSchema, {"country": "XX"})["errors"]
    assert "country" in bad(schemas.StoresListSchema, {"country": "usa"})["errors"]


def test_stores_search():
    assert ok(schemas.StoresSearchSchema, {"location": "40.7128, -74.0060"}) == {
        "location": {"lat": 40.7128, "lng": -74.006}, "radius_km": 50, "limit": 100}
    data = ok(schemas.StoresSearchSchema, {"location": "51.5,-0.12", "radius_km": "5", "limit": "3"})
    assert data["radius_km"] == 5 and data["limit"] == 3


@pytest.mark.parametrize("query, field, message", [
    ({}, "location", "Missing data"),
    ({"location": "new york"}, "location", "latitude and a longitude"),
    ({"location": "40.7"}, "location", "latitude and a longitude"),
    ({"location": "95,10"}, "location", "Latitude must be -90..90"),
    ({"location": "40,-190"}, "location", "longitude -180..180"),
    ({"location": "40.7,-74", "radius_km": "0"}, "radius_km", ""),
    ({"location": "40.7,-74", "radius_km": "5001"}, "radius_km", ""),
    ({"location": "40.7,-74", "limit": "101"}, "limit", ""),
])
def test_stores_search_rejects(query, field, message):
    error = bad(schemas.StoresSearchSchema, query)
    assert field in error["errors"], error
    assert message in " ".join(error["errors"][field])


def test_countries_list_takes_nothing():
    assert ok(schemas.CountriesListSchema, {}) == {}
    assert "country" in bad(schemas.CountriesListSchema, {"country": "us"})["errors"]


def test_every_field_has_a_description():
    for name in dir(schemas):
        schema = getattr(schemas, name)
        if isinstance(schema, type) and issubclass(schema, schemas.BaseSchema) and name.endswith("Schema"):
            for field_name, field in schema().fields.items():
                assert field.metadata.get("description"), f"{name}.{field_name}"
