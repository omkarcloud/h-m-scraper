"""Offline tests for the /h-m/* endpoint functions: how a category is
found, how a colour or a size given by name becomes the site's filter
value, what is a 404 and what an empty page. Fake upstream (the fixtures),
no network, no cache.

    python -m pytest h_m/test_api.py -q
"""
import gzip
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cache import DontCache  # noqa: E402
from h_m import api, fetch  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
PAGE_ID = "/men/shop-by-product/hoodies-and-sweatshirts"
LISTING = {"page": 1, "sort": "RELEVANCE", "min_price": None, "max_price": None, "color": None, "size": None,
           "filters": None, "locale": "en_us"}


def load(name):
    with open(os.path.join(FIXTURES, name), encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture
def site(monkeypatch):
    """The fixtures as the upstream; `site.calls` lists what was asked,
    `site.cached` says whether the last answer would be kept in the cache."""
    class Site:
        calls = []
        cached = None
        listing = "listing_hoodies.json"
        search = "search_shirt.json"
        article = "article_1289801001.json"
        stock = "availability_1289801.json"

    def record(name, payload):
        def call(*args, **kwargs):
            Site.calls.append((name, args, kwargs))
            value = payload() if callable(payload) else payload
            if isinstance(value, Exception):
                raise value
            return value
        return call

    def tree_page(locale):
        Site.calls.append(("tree", (locale,), {}))
        with gzip.open(os.path.join(FIXTURES, "tree_page.html.gz"), "rt", encoding="utf-8") as f:
            return f.read()

    def uncached(namespace, data, fn, ttl):
        result = fn(**data)
        Site.cached = not isinstance(result, DontCache)
        return result.data if isinstance(result, DontCache) else result

    Site.calls = []
    monkeypatch.setattr(api, "cached_call", uncached)
    monkeypatch.setattr(api, "fetch_tree_page", tree_page)
    monkeypatch.setattr(api, "fetch_listing", record("listing", lambda: load(Site.listing)))
    monkeypatch.setattr(api, "fetch_search", record("search", lambda: load(Site.search)))
    monkeypatch.setattr(api, "fetch_article", record("article", lambda: load(Site.article)
                                                     if isinstance(Site.article, str) else Site.article))
    monkeypatch.setattr(api, "fetch_availability", record("stock", lambda: load(Site.stock)
                                                          if isinstance(Site.stock, str) else Site.stock))
    monkeypatch.setattr(api, "fetch_by_ids", record("byids", lambda: load("byids_two.json")["articles"]["productList"]))
    monkeypatch.setattr(api, "fetch_recommendations", record("similar", lambda: load("similar_1289801001.json")))
    monkeypatch.setattr(api, "fetch_reviews", record("reviews", lambda: load("reviews_1289801001009.json")))
    monkeypatch.setattr(api, "fetch_suggestions", record("suggestions", lambda: load("suggestions_shi.json")))
    monkeypatch.setattr(api, "fetch_suppliers", record("suppliers", lambda: load("suppliers_1289801001.json")))
    monkeypatch.setattr(api, "fetch_stores", record("stores", lambda: load("stores_nyc.json")["stores"]))
    monkeypatch.setattr(api, "fetch_stores_near", record("stores_near", lambda: load("stores_nyc.json")["stores"]))
    return Site


def asked(site, name):
    return [(args, kwargs) for called, args, kwargs in site.calls if called == name]


# ---- products/search -----------------------------------------------------------------

def test_search_answer(site):
    answer = api.products_search(query="shirt", department="men_all", **{**LISTING, "sort": "NEWEST_FIRST"})
    assert list(answer)[:12] == ["query", "country", "language", "currency", "department", "sort", "min_price",
                                 "max_price", "color", "size", "applied_filters", "did_you_mean"]
    assert answer["query"] == "shirt" and answer["country"] == "us" and answer["currency"] == "USD"
    assert answer["department"] == "men" and answer["sort"] == "newest" and answer["applied_filters"] == []
    assert len(answer["products"]) == 36 and answer["pagination"]["total_count"] == 1644
    assert answer["pagination"]["items_per_page"] == 72
    (args, kwargs), = asked(site, "search")
    assert args == ("en_us", "shirt")
    assert kwargs == {"page": 1, "page_size": 72, "sort": "NEWEST_FIRST", "facets": None, "price_range": None,
                      "department": "men_all"}


def test_filter_values_given_by_id_cost_no_lookup(site):
    api.products_search(query="shirt", department="all", **{
        **LISTING, "color": "beige_f5f5dc", "size": "menswear;NO_FORMAT[SML];XL",
        "filters": [("fits", "Oversized"), ("patterns", "Checked")], "min_price": 10.0, "max_price": 20.0})
    (args, kwargs), = asked(site, "search")
    assert kwargs["facets"] == ("colorWithNames:beige_f5f5dc||sizes:menswear;NO_FORMAT[SML];XL||"
                                "fits:Oversized||patterns:Checked")
    assert kwargs["price_range"] == "priceRange:10|20"


def test_a_colour_and_a_size_by_name_are_looked_up_in_the_listing(site):
    answer = api.products_search(query="shirt", department="all", **{**LISTING, "color": "Black", "size": "xs"})
    lookup, real = asked(site, "search")
    assert lookup[1] == {"page": 1, "page_size": 1, "department": "all"}        # the unfiltered listing, once
    assert real[1]["facets"] == ("colorWithNames:black_000000||"
                                 "sizes:menswear;NO_FORMAT[SML];XS|womenswear;NO_FORMAT[SML];XS")
    assert answer["color"] == "Black" and answer["size"] == "xs"


def test_a_colour_the_listing_does_not_offer_is_a_bad_request(site):
    with pytest.raises(ValueError) as e:
        api.products_search(query="shirt", department="all", **{**LISTING, "color": "zzcolor"})
    assert str(e.value).startswith("color: 'zzcolor' is not a color of this listing. It offers: beige, black, blue")
    with pytest.raises(ValueError) as e:
        api.products_search(query="shirt", department="all", **{**LISTING, "size": "zzsize"})
    assert "size: 'zzsize' is not a size of this listing" in str(e.value) and "XS" in str(e.value)


def test_a_filter_the_site_does_not_know_is_a_bad_request(site, monkeypatch):
    def refuse(*args, **kwargs):
        raise fetch.HMBadRequest("Bad Request")
    monkeypatch.setattr(api, "fetch_search", refuse)
    with pytest.raises(ValueError) as e:
        api.products_search(query="shirt", department="all", **{**LISTING, "filters": [("nosuch", "x")]})
    assert str(e.value).startswith("filters: the site knows no such filter")
    with pytest.raises(fetch.HMBadRequest):                 # without filters the site's refusal stands as it is
        api.products_search(query="shirt", department="all", **LISTING)


def test_a_name_asked_of_a_search_without_a_result_is_an_empty_page(site):
    site.search = "search_no_result.json"
    answer = api.products_search(query="zzqqxxjjkk", department="all", **{**LISTING, "color": "black", "size": "M"})
    assert answer["products"] == [] and answer["pagination"]["total_count"] == 0
    assert answer["color"] == "black" and answer["size"] == "M"
    assert len(asked(site, "search")) == 1                  # the unfiltered listing: nothing to read a name in


# ---- categories ----------------------------------------------------------------------

def test_categories_list(site):
    answer = api.categories_list(locale="en_us")
    assert answer["country"] == "us" and answer["count"] > 1000
    assert [c["name"] for c in answer["categories"]] == ["Women", "Men", "Kids", "Home", "Beauty"]


def test_category_by_page_id(site):
    answer = api.categories_products(category="page:" + PAGE_ID, **LISTING)
    assert answer["category"] == {"id": PAGE_ID, "code": None, "name": "Hoodies & Sweatshirts",
                                  "link": "https://www2.hm.com/en_us/men/products/hoodies-sweatshirts.html"}
    assert answer["pagination"] == {"page": 1, "items_per_page": 72, "total_pages": 7, "total_count": 238}
    (args, kwargs), = asked(site, "listing")
    assert args == ("en_us",) and kwargs["page_id"] == PAGE_ID and kwargs["category_code"] is None
    assert kwargs["sort"] == "RELEVANCE" and kwargs["page_size"] == 72


def test_category_by_link_is_mapped_through_the_tree(site):
    link = "link:/en_us/men/products/hoodies-sweatshirts.html"
    answer = api.categories_products(category=link, **LISTING)
    assert answer["category"]["id"] == PAGE_ID
    assert asked(site, "listing")[0][1]["page_id"] == PAGE_ID
    # another market's link, asked for this market: the path is looked up in this market's tree
    api.categories_products(category="link:/en_gb/men/products/hoodies-sweatshirts.html", **LISTING)
    assert asked(site, "listing")[1][1]["page_id"] == PAGE_ID


def test_category_by_link_is_named_as_the_menu_entry_at_that_link(site):
    """The menu lists /ladies/occasion/party twice, under two names."""
    party = api.categories_products(category="link:/en_us/women/products/party.html", **LISTING)["category"]
    assert party == {"id": "/ladies/occasion/party", "code": None, "name": "Party Looks",
                     "link": "https://www2.hm.com/en_us/women/products/party.html"}
    promoted = api.categories_products(category="link:/en_us/women/global-node-1.html", **LISTING)["category"]
    assert promoted["id"] == "/ladies/occasion/party" and promoted["name"] == "HOLIDAY PARTYWEAR"
    by_id = api.categories_products(category="page:/ladies/occasion/party", **LISTING)["category"]
    assert by_id["name"] == "HOLIDAY PARTYWEAR"             # by its id: the first entry


def test_category_link_the_tree_does_not_have_is_not_found(site):
    with pytest.raises(fetch.HMNotFound) as e:
        api.categories_products(category="link:/en_us/men/products/no-such-thing.html", **LISTING)
    assert "not in the United States store's category tree" in str(e.value)
    assert asked(site, "listing") == []


def test_category_by_code(site):
    answer = api.categories_products(category="code:men_hoodiessweatshirts", **LISTING)
    assert answer["category"] == {"id": None, "code": "men_hoodiessweatshirts", "name": None, "link": None}
    (args, kwargs), = asked(site, "listing")
    assert kwargs["page_id"] is None and kwargs["category_code"] == "men_hoodiessweatshirts"
    assert asked(site, "tree") == []                        # a code needs no tree


def test_category_the_site_lists_nothing_for_is_not_found(site):
    site.listing = "listing_unknown.json"
    with pytest.raises(fetch.HMNotFound) as e:
        api.categories_products(category="page:/men/no-such-category", **LISTING)
    assert "category /men/no-such-category not found" in str(e.value)
    assert len(asked(site, "listing")) == 1
    for refinement in ({"color": "black"}, {"size": "M"}):  # a name cannot be read in a listing that is not there
        with pytest.raises(fetch.HMNotFound):
            api.categories_products(category="page:/men/no-such-category", **{**LISTING, **refinement})


def test_refinements_that_match_nothing_are_an_empty_page_not_a_404(site, monkeypatch):
    def listing(locale, **kwargs):
        site.calls.append(("listing", (locale,), kwargs))
        return load("listing_unknown.json") if kwargs.get("price_range") else load("listing_hoodies.json")
    monkeypatch.setattr(api, "fetch_listing", listing)
    answer = api.categories_products(category="page:" + PAGE_ID, **{**LISTING, "min_price": 9000.0})
    assert answer["products"] == [] and answer["pagination"]["total_count"] == 0
    assert len(asked(site, "listing")) == 2                 # the page, then the category without refinements


def test_a_filter_value_the_listing_does_not_offer_is_a_bad_request(site, monkeypatch):
    def listing(locale, **kwargs):
        site.calls.append(("listing", (locale,), kwargs))
        return load("listing_unknown.json") if kwargs.get("facets") else load("listing_hoodies.json")
    monkeypatch.setattr(api, "fetch_listing", listing)
    with pytest.raises(ValueError) as e:
        api.categories_products(category="page:" + PAGE_ID, **{**LISTING, "filters": [("productTypes", "Hoodie")]})
    assert str(e.value) == ("filters: 'Hoodie' is not a value of the productTypes filter in this listing. "
                            "It offers: Pants, Shirt.")
    with pytest.raises(ValueError) as e:
        api.categories_products(category="page:" + PAGE_ID, **{**LISTING, "filters": [("occasion", "Party")]})
    assert str(e.value).startswith("filters: this listing has no filter 'occasion'. It offers: priceRange, colorWithNames")
    with pytest.raises(ValueError) as e:
        api.categories_products(category="page:" + PAGE_ID, **{**LISTING, "color": "zzzzzz_ffffff"})
    assert str(e.value).startswith("color: 'zzzzzz_ffffff' is not a value of the colorWithNames filter")
    # values the listing does offer, that match nothing together: an empty page
    answer = api.categories_products(category="page:" + PAGE_ID, **{
        **LISTING, "filters": [("productTypes", "Pants"), ("clothingStyles", "Hoodie")]})
    assert answer["products"] == [] and answer["pagination"]["total_count"] == 0


def test_category_is_answered_without_its_name_when_the_tree_fails(site, monkeypatch):
    def no_tree(locale):
        raise fetch.HMBlocked("refused")
    monkeypatch.setattr(api, "fetch_tree_page", no_tree)
    answer = api.categories_products(category="page:" + PAGE_ID, **LISTING)
    assert answer["category"] == {"id": PAGE_ID, "code": None, "name": None, "link": None}
    assert len(answer["products"]) == 36
    assert site.cached is False                             # the next ask reads the tree again
    with pytest.raises(fetch.HMBlocked):                    # a link cannot be mapped without the tree
        api.categories_products(category="link:/en_us/men/products/hoodies-sweatshirts.html", **LISTING)


# ---- products ------------------------------------------------------------------------

def test_details(site):
    answer = api.products_details(product="1289801001", locale="en_gb")
    assert list(answer)[:7] == ["id", "product_id", "name", "link", "country", "language", "currency"]
    assert answer["country"] == "gb" and answer["currency"] == "GBP"
    assert answer["link"] == "https://www2.hm.com/en_gb/productpage.1289801001.html"
    assert answer["is_in_stock"] is True and len(answer["colors"]) == 12
    assert asked(site, "article") == [(("hm-greatbritain", "en", "1289801001"), {})]
    assert asked(site, "stock") == [(("gb", "1289801"), {})]
    assert site.cached is True


def test_details_take_the_market_code_and_the_sites_language(site):
    api.products_details(product="1289801001", locale="zh_asia3")
    api.products_details(product="1289801001", locale="hw_il")
    assert [args for args, _ in asked(site, "article")] == [("hm-asia3", "zh", "1289801001"),
                                                            ("hm-israel", "hw", "1289801001")]
    assert [args for args, _ in asked(site, "stock")] == [("asia3", "1289801"), ("il", "1289801")]


def test_details_survive_a_failing_stock_call(site):
    site.stock = fetch.HMUpstreamError("HTTP 503 for stock")
    answer = api.products_details(product="1289801001", locale="en_us")
    assert answer["name"] == "Cotton Shirt" and answer["is_in_stock"] is None
    assert all(size["is_in_stock"] is None for size in answer["sizes"])
    assert site.cached is False                             # the next ask tries the stock call again


def test_unknown_product_is_not_found_everywhere(site):
    site.article = fetch.HMNotFound("article 9999999999 not found")
    for call in (lambda: api.products_details(product="9999999999", locale="en_us"),
                 lambda: api.products_similar(product="9999999999", locale="en_us"),
                 lambda: api.products_reviews(product="9999999999", locale="en_us", page=1,
                                              sort="textLength:desc", rating=None)):
        with pytest.raises(fetch.HMNotFound):
            call()
    assert asked(site, "reviews") == [] and asked(site, "similar") == []


def test_bulk(site):
    answer = api.products_bulk(products=["1289801014", "9999999999", "1289801001"], locale="en_us")
    assert answer["requested_count"] == 3 and answer["found_count"] == 2 and answer["not_found"] == ["9999999999"]
    assert [p["id"] for p in answer["products"]] == ["1289801014", "1289801001"]
    assert asked(site, "byids") == [(("en_us", ["1289801014", "9999999999", "1289801001"]), {})]


def test_reviews_are_asked_by_a_variant_of_the_article(site):
    answer = api.products_reviews(product="1289801001", locale="en_us", page=3, sort="dateCreated:desc", rating=4)
    assert answer["product"] == {"id": "1289801001", "product_id": "1289801", "name": "Cotton Shirt",
                                 "link": "https://www2.hm.com/en_us/productpage.1289801001.html"}
    assert answer["sort"] == "newest" and answer["rating_filter"] == 4
    assert answer["rating"]["average"] == 4.8 and len(answer["reviews"]) == 10
    assert answer["pagination"] == {"page": 3, "items_per_page": 100, "total_pages": 2, "total_count": 110}
    (args, kwargs), = asked(site, "reviews")
    assert args == ("en_us", "1289801001009", 100, 200, "dateCreated:desc", 4) and kwargs == {"article": "1289801001"}


def test_an_article_without_a_variant_has_no_reviews(site):
    site.article = {"responseStatusCode": "ok", "product": {"code": "1289801001", "name": "X", "articlesList": []}}
    answer = api.products_reviews(product="1289801001", locale="en_us", page=1, sort="textLength:desc", rating=None)
    assert answer["reviews"] == [] and answer["pagination"]["total_count"] == 0
    assert asked(site, "reviews") == []


def test_similar(site):
    answer = api.products_similar(product="1289801001", locale="en_us")
    assert answer["product"]["name"] == "Cotton Shirt" and answer["count"] == 28
    assert [entry["id"] for entry in answer["lists"]] == ["style_with", "alternatives", "upsell"]


def test_suggestions(site):
    answer = api.products_suggestions(query="shi", locale="de_de")
    assert answer["query"] == "shi" and answer["country"] == "de" and answer["suggestions"][0] == "shirt"
    assert asked(site, "suggestions") == [(("de_de", "shi"), {})]


def test_suppliers(site):
    answer = api.products_suppliers(product="1289801001")
    assert {k: answer[k] for k in ("id", "product_id", "countries_count", "suppliers_count", "factories_count")} == {
        "id": "1289801001", "product_id": "1289801", "countries_count": 2, "suppliers_count": 4, "factories_count": 4}


# ---- stores and countries ------------------------------------------------------------

def test_stores(site):
    answer = api.stores_list(country="US")
    assert answer["country"] == "us" and answer["count"] == 10 and "distance_km" not in answer["stores"][0]
    near = api.stores_search(location={"lat": 40.7128, "lng": -74.006}, radius_km=5, limit=3)
    assert near["location"] == {"latitude": 40.7128, "longitude": -74.006} and near["radius_km"] == 5
    assert near["count"] == 3 and near["stores"][0]["distance_km"] <= near["stores"][2]["distance_km"]
    assert asked(site, "stores_near") == [((40.7128, -74.006, 5000, 3), {})]


def test_countries():
    answer = api.countries_list()
    assert answer["count"] == 41 and answer["countries"][0]["country"] == "us"
