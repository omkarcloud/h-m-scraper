"""Offline tests for h_m/parsers.py against the raw captures in fixtures/
(taken 2026-12-10, untrimmed).

    python -m pytest h_m/test_parsers.py -q
"""
import gzip
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from h_m import parsers, refs  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def load(name):
    with open(os.path.join(FIXTURES, name), encoding="utf-8") as f:
        return json.load(f)


def tree_page():
    with gzip.open(os.path.join(FIXTURES, "tree_page.html.gz"), "rt", encoding="utf-8") as f:
        return f.read()


def snake_keys(value, path=""):
    """Every key of a result that is not snake_case."""
    bad = []
    if isinstance(value, dict):
        for key, inner in value.items():
            if not isinstance(key, str) or key != key.lower() or " " in key or "-" in key:
                bad.append(f"{path}.{key}")
            bad += snake_keys(inner, f"{path}.{key}")
    elif isinstance(value, list):
        for inner in value[:5]:
            bad += snake_keys(inner, path + "[]")
    return bad


# ---- listings ------------------------------------------------------------------------

def test_search_page():
    page = parsers.parse_search(load("search_shirt.json"), "en_us", 1, 36)
    assert page["pagination"] == {"page": 1, "items_per_page": 36, "total_pages": 46, "total_count": 1644}
    assert len(page["products"]) == 36
    assert page["did_you_mean"] == [] and page["related_searches"] == []
    assert not snake_keys(page)
    row = page["products"][0]
    assert row["id"] == "1289801001" and row["product_id"] == "1289801"
    assert row["name"] == "Cotton Shirt" and row["brand"] == "H&M"
    assert row["link"] == "https://www2.hm.com/en_us/productpage.1289801001.html"
    assert row["color"] == {"name": "White", "hex": "#FFFFFF", "filter_value": "white_ffffff", "shades": []}
    assert row["price"] == {"current": 9.99, "original": 9.99, "currency": "USD", "formatted": "$9.99",
                            "discount_percent": None, "is_on_sale": False, "min": 9.99, "max": 9.99}
    assert row["is_in_stock"] is True and row["stock_state"] == "Available"
    assert row["is_coming_soon"] is False and row["is_new_arrival"] is False and row["is_multipack"] is False
    assert row["category_code"] == "kids_boys_clothing_tshirtsshirts_shirts_longsleeve"
    assert row["image"].startswith("https://image.hm.com/assets/hm/")
    assert row["images"][0]["type"] == "still_life"
    assert {i["type"] for r in page["products"] for i in r["images"]} == {"still_life", "detail", "lookbook"}
    assert row["sizes"][0] == {"code": "009", "name": "1½-2Y", "is_in_stock": True}
    assert len(row["sizes"]) == 9
    assert len(row["colors"]) == 5
    assert row["colors"][0] == {"id": "1289801001", "name": "White", "hex": "#FFFFFF",
                                "link": "https://www2.hm.com/en_us/productpage.1289801001.html",
                                "image": row["image"]}


def test_search_rows_on_sale_carry_both_prices_and_the_markdown():
    page = parsers.parse_search(load("search_shirt.json"), "en_us", 1, 36)
    on_sale = [r for r in page["products"] if r["price"]["is_on_sale"]]
    assert len(on_sale) == 5
    for row in on_sale:
        price = row["price"]
        assert price["current"] < price["original"]
        assert isinstance(price["discount_percent"], int) and 0 < price["discount_percent"] < 100
    regular = [r for r in page["products"] if not r["price"]["is_on_sale"]]
    assert all(r["price"]["discount_percent"] is None and r["price"]["current"] == r["price"]["original"]
               for r in regular)


def test_search_rows_carry_labels_shades_and_alt_texts():
    rows = parsers.parse_search(load("search_shirt.json"), "en_us", 1, 36)["products"]
    assert any(r["color"]["shades"] for r in rows)
    shaded = next(r for r in rows if r["color"]["shades"])
    assert all("|" not in shade for shade in shaded["color"]["shades"])
    assert any(image["alt"] for r in rows for image in r["images"])
    assert all(isinstance(r["labels"], list) for r in rows)


def test_search_departments_and_filters():
    page = parsers.parse_search(load("search_shirt.json"), "en_us", 1, 36)
    departments = {d["id"]: d for d in page["departments"]}
    assert list(departments) == ["all", "women", "men", "baby", "kids", "home", "sport", "sale"]
    assert departments["all"] == {"id": "all", "name": "All", "count": 1644, "is_selected": True}
    assert departments["men"]["count"] == 716 and departments["men"]["is_selected"] is False
    filters = {f["id"]: f for f in page["filters"]}
    assert len(filters) == 30
    price = filters["priceRange"]
    assert price["type"] == "range" and price["min"] == 3.99 and price["max"] == 419 and price["values"] == []
    colors = filters["colorWithNames"]["values"]
    assert len(colors) == 15
    assert colors[0] == {"id": "beige_f5f5dc", "name": "beige_f5f5dc", "group": None, "count": 193,
                         "is_selected": False}
    sizes = filters["sizes"]["values"]
    assert {v["group"] for v in sizes} == {"menswear", "womenswear", "kidswear"}
    assert {"id": "menswear;NO_FORMAT[SML];XS", "name": "XS", "group": "menswear", "count": 300,
            "is_selected": False} in sizes
    assert filters["brandNames"]["name"] == "Brand"
    assert [v["id"] for v in filters["brandNames"]["values"]] == ["H&M", "H&M Move"]
    assert all(f["selected_count"] == 0 for f in page["filters"])


def test_search_with_a_filter_flags_the_selected_value():
    page = parsers.parse_search(load("search_filtered.json"), "en_us", 1, 36)
    assert page["pagination"]["total_count"] == 139
    fits = next(f for f in page["filters"] if f["id"] == "fits")
    assert fits["selected_count"] == 1
    assert [v["id"] for v in fits["values"] if v["is_selected"]] == ["Oversized"]
    assert parsers.filter_values(page["filters"], "fits") == fits["values"]
    assert parsers.filter_values(page["filters"], "no-such-filter") == []


def test_search_page_past_the_end_is_an_empty_page():
    raw = load("search_past_end.json")
    page = parsers.parse_search(raw, "en_us", 47, 36)
    assert page["products"] == []
    assert page["pagination"] == {"page": 47, "items_per_page": 36, "total_pages": 46, "total_count": 1644}
    assert parsers.listing_total(raw) == 1644


def test_search_without_a_result():
    raw = load("search_no_result.json")
    page = parsers.parse_search(raw, "en_us", 1, 36)
    assert page["products"] == [] and page["filters"] == []
    assert page["pagination"] == {"page": 1, "items_per_page": 36, "total_pages": 0, "total_count": 0}
    assert parsers.listing_total(raw) == 0


def test_category_page():
    raw = load("listing_hoodies.json")
    page = parsers.parse_listing(raw, "en_us", 1, 36)
    assert page["pagination"] == {"page": 1, "items_per_page": 36, "total_pages": 7, "total_count": 238}
    assert len(page["products"]) == 36 and len(page["filters"]) == 29
    assert parsers.listing_total(raw) == 238
    assert not snake_keys(page)
    row = page["products"][0]
    assert row["id"] == "1353878009" and row["price"]["current"] == 39.99 and row["price"]["currency"] == "USD"
    assert all(r["link"].startswith("https://www2.hm.com/en_us/productpage.") for r in page["products"])


def test_category_the_site_does_not_know_lists_nothing():
    raw = load("listing_unknown.json")
    assert parsers.listing_total(raw) == 0
    page = parsers.parse_listing(raw, "en_us", 1, 72)
    assert page["products"] == [] and page["pagination"]["total_count"] == 0


def test_listing_row_takes_its_currency_from_the_market():
    raw_row = load("byids_two.json")["articles"]["productList"][0]
    assert parsers.parse_listing_row(raw_row, "en_gb")["price"]["currency"] == "GBP"
    assert parsers.parse_listing_row(raw_row, "en_gb")["link"] == "https://www2.hm.com/en_gb/productpage.1289801001.html"
    assert parsers.parse_listing_row(raw_row, "zh_asia3")["price"]["currency"] == "TWD"


def test_listing_row_without_a_product_is_dropped():
    assert parsers.parse_listing_row({"id": "1289801001"}, "en_us") is None
    assert parsers.parse_listing_row({}, "en_us") is None
    assert parsers.parse_listing_row(None, "en_us") is None
    assert parsers.parse_rows([{"id": "1"}, None, "x"], "en_us") == []


def test_bulk_keeps_the_order_asked_and_names_what_is_missing():
    rows = load("byids_two.json")["articles"]["productList"]
    batch = parsers.parse_bulk(rows, ["1289801014", "9999999999", "1289801001"], "en_us")
    assert [p["id"] for p in batch["products"]] == ["1289801014", "1289801001"]
    assert batch["not_found"] == ["9999999999"]
    one = parsers.parse_bulk(load("byids_one_unknown.json")["articles"]["productList"],
                             ["1289801001", "9999999999"], "en_us")
    assert [p["id"] for p in one["products"]] == ["1289801001"] and one["not_found"] == ["9999999999"]
    assert parsers.parse_bulk([], ["9999999999"], "en_us") == {"products": [], "not_found": ["9999999999"]}


def test_similar_lists():
    lists = parsers.parse_similar(load("similar_1289801001.json"), "en_us")
    assert [(entry["id"], len(entry["products"])) for entry in lists] == [
        ("style_with", 4), ("alternatives", 12), ("upsell", 12)]
    row = lists[1]["products"][0]
    assert row["id"] and row["name"] and row["price"]["current"] is not None and row["price"]["currency"] == "USD"
    assert not snake_keys(lists)
    assert parsers.parse_similar(load("similar_unknown.json"), "en_us") == []


def test_suggestions():
    assert parsers.parse_suggestions(load("suggestions_shi.json")) == {
        "suggestions": ["shirt", "shirt women", "shirt men", "shoes", "shorts"],
        "content_suggestions": [], "popular_searches": [], "trending_searches": []}
    popular = parsers.parse_suggestions(load("suggestions_popular.json"))
    assert popular["suggestions"] == []
    assert popular["popular_searches"] == ["Christmas", "Gifts Under $25", "Holiday Party"]
    assert popular["trending_searches"] == ["sweatpants", "sweater", "sweatshirt", "socks", "jeans"]
    assert parsers.parse_suggestions(load("suggestions_none.json")) == {
        "suggestions": [], "content_suggestions": [], "popular_searches": [], "trending_searches": []}


# ---- products/details ----------------------------------------------------------------

def test_stock():
    stock = parsers.parse_stock(load("availability_1289801.json"))
    assert "1289801001009" in stock["in_stock"] and len(stock["in_stock"]) == 29
    assert stock["low_stock"] == {"1289801010017"}
    assert parsers.parse_stock(load("availability_unknown.json")) == {"in_stock": set(), "low_stock": set()}
    assert parsers.parse_stock({"statusCode": "400"}) is None
    assert parsers.parse_stock(None) is None


def test_product_in_the_colour_asked_for():
    stock = parsers.parse_stock(load("availability_1289801.json"))
    product = parsers.parse_product(load("article_1289801001.json"), "en_us", stock)
    assert not snake_keys(product)
    assert product["id"] == "1289801001" and product["product_id"] == "1289801"
    assert product["name"] == "Cotton Shirt" and product["brand"] == "H&M"
    assert product["link"] == "https://www2.hm.com/en_us/productpage.1289801001.html"
    assert product["description"].startswith("Shirt in airy, woven cotton.")
    assert product["color"] == {"name": "White", "code": "10", "hex": "#FFFFFF"}
    assert product["price"] == {"current": 9.99, "original": 9.99, "currency": "USD", "discount_percent": None,
                                "is_on_sale": False, "note": None}
    assert product["is_in_stock"] is True and product["is_coming_soon"] is False
    assert product["is_sold_in_stores"] is True and product["is_new_arrival"] is False
    assert product["product_type"] == "Shirt" and product["customer_group"] == "Boys"
    assert product["category"] == {"name": "Longsleeve", "code": "kids_boys_clothing_tshirtsshirts_shirts_longsleeve"}
    assert {"name": "Clothing", "code": "kids_boys_clothing"} in product["categories"]
    assert len({c["code"] for c in product["categories"]}) == len(product["categories"])
    assert product["images"] == [{
        "link": "https://image.hm.com/assets/hm/fd/e0/fde02aa898d1d7f95553b2ba2fc14cab940affa5.jpg",
        "type": "still_life"}]
    assert product["fits"] == ["Regular fit"]
    assert product["details"] == [{"name": "garment_length", "values": ["Regular length"]},
                                  {"name": "sleeve_length", "values": ["Long sleeve"]},
                                  {"name": "collar_style", "values": ["Classic Collar"]}]
    assert product["materials"] == [{"part": None, "components": [{"name": "Cotton", "percent": 100}]}]
    assert product["material_details"][0]["name"] == "Cotton"
    assert product["care_instructions"] == ["Only non-chlorine bleach when needed", "Line dry", "High iron",
                                            "No dry clean"]
    assert product["country_of_production"] == "Bangladesh"
    assert len(product["style_with"]) == 9
    assert product["style_with"][0] == {"id": "1168042047",
                                        "link": "https://www2.hm.com/en_us/productpage.1168042047.html"}
    attributes = {a["name"]: a["values"] for a in product["attributes"]}
    assert attributes["key_fibre_types"] == ["Cotton"] and attributes["construction"] == ["Woven"]
    assert attributes["pattern"] == ["Solid-color"]
    assert len(attributes) == len(product["attributes"])            # one row per name


def test_product_sizes_carry_the_stock_of_each_variant():
    stock = parsers.parse_stock(load("availability_1289801.json"))
    product = parsers.parse_product(load("article_1289801001.json"), "en_us", stock)
    assert len(product["sizes"]) == 9
    assert product["sizes"][0] == {"sku": "1289801001009", "code": "009", "name": "2T (1½-2Y)",
                                   "scale": "Childrens tops, single size", "is_in_stock": True, "is_low_stock": False}
    assert all(size["is_in_stock"] for size in product["sizes"])
    colors = {c["id"]: c for c in product["colors"]}
    low = next(s for s in colors["1289801010"]["sizes"] if s["sku"] == "1289801010017")
    assert low["is_in_stock"] is True and low["is_low_stock"] is True
    assert colors["1289801006"]["is_in_stock"] is False
    assert all(s["is_in_stock"] is False for s in colors["1289801006"]["sizes"])


def test_product_lists_every_colour_with_its_own_price():
    product = parsers.parse_product(load("article_1289801001.json"), "en_us")
    assert len(product["colors"]) == 12
    assert [c["id"] for c in product["colors"] if c["is_selected"]] == ["1289801001"]
    red = next(c for c in product["colors"] if c["id"] == "1289801006")
    assert red["color"] == {"name": "Red", "code": "45", "hex": "#8D2535"}
    assert red["price"] == {"current": 3.99, "original": 9.99, "currency": "USD", "discount_percent": 60,
                            "is_on_sale": True, "note": "Sale price in effect for 90+ days"}
    assert red["link"] == "https://www2.hm.com/en_us/productpage.1289801006.html"
    assert sum(1 for c in product["colors"] if c["price"]["is_on_sale"]) == 2
    assert [c["id"] for c in product["colors"] if c["labels"] == ["New Arrival"]] == [
        "1289801005", "1289801014", "1289801016"]


def test_product_without_the_stock_call_has_null_stock_fields():
    product = parsers.parse_product(load("article_1289801001.json"), "en_us", None)
    assert product["is_in_stock"] is None
    assert all(s["is_in_stock"] is None and s["is_low_stock"] is None for s in product["sizes"])
    assert all(c["is_in_stock"] is None for c in product["colors"])


def test_beauty_product():
    product = parsers.parse_product(load("article_beauty.json"), "en_us")
    assert product["id"] == "1352523001" and product["name"] == "3D Nail Stickers"
    assert product["price"]["is_on_sale"] is True and product["price"]["current"] == 3.99
    assert product["price"]["discount_percent"] == 43
    assert product["ingredients"] == "Water (Aqua), Acrylates Copolymer"
    assert product["pieces_count"] == 98
    assert product["labels"] == ["New Arrival"]
    assert [i["type"] for i in product["images"]] == ["still_life", "detail"]
    assert product["materials"] == [{"part": None, "components": [{"name": "Polypropylene", "percent": 70},
                                                                    {"name": "Polymethyl methacrylate", "percent": 30}]}]
    attributes = {a["name"]: a["values"] for a in product["attributes"]}
    assert attributes["title"] == ["Enchanted Tips"] and attributes["beauty_area"] == ["Nails"]
    assert attributes["concepts"] == ["H&M BEAUTY"]
    assert product["weight"] is None and product["warnings"] == [] and product["fits"] == []


def test_home_product():
    product = parsers.parse_product(load("article_home.json"), "en_us")
    assert product["id"] == "1080274001" and product["name"] == "Braided Book Storage Unit"
    assert product["weight"] == {"value": 1.25, "unit": "kg"}
    assert product["warnings"] == ["WARNING. CHOKING HAZARD. SMALL PARTS. NOT FOR CHILDREN UNDER 3 YEARS"]
    assert product["materials"] == [{"part": "Shell", "components": [{"name": "Iron", "percent": 100}]},
                                    {"part": "Shell", "components": [{"name": "Water hyacinth", "percent": 100}]}]
    assert len(product["images"]) == 7 and "lookbook" in {i["type"] for i in product["images"]}
    attributes = {a["name"]: a["values"] for a in product["attributes"]}
    assert attributes["room_category"] == ["Kids Room"] and attributes["key_material_types"] == ["Straw"]
    assert attributes["sales_mode"] == ["Single"]


def test_product_leaves_out_what_the_page_does_not_show():
    """Owner's decision (checkpoint 2026-12-10, 6): the site's bookkeeping stays out."""
    text = json.dumps(parsers.parse_product(load("article_1289801001.json"), "en_us"))
    for hidden in ("BERKLEY", "Z001", "0046", "1794783600000", "1748815200103", "_group_", "SP_US"):
        assert hidden not in text, hidden
    names = {a["name"] for a in parsers.parse_product(load("article_1289801001.json"), "en_us")["attributes"]}
    assert not names & {"year_of_production", "sap_product_name", "seller_id", "article_type"}


def test_product_brief():
    brief = parsers.product_brief(load("article_1289801001.json"), "en_us")
    assert brief == {"id": "1289801001", "product_id": "1289801", "name": "Cotton Shirt",
                     "link": "https://www2.hm.com/en_us/productpage.1289801001.html", "sku": "1289801001009"}
    assert parsers.product_brief({"product": {"code": "1289801001", "articlesList": []}}, "en_us")["sku"] is None


def test_article_not_found_answer_parses_to_an_empty_product():
    """fetch turns this answer into NotFound; the parser alone must not crash on it."""
    product = parsers.parse_product(load("article_not_found.json"), "en_us")
    assert product["id"] == "" and product["colors"] == [] and product["sizes"] == []


# ---- products/suppliers --------------------------------------------------------------

def test_suppliers():
    countries = parsers.parse_suppliers(load("suppliers_1289801001.json"))
    assert [c["name"] for c in countries] == ["Bangladesh", "Indonesia"]
    assert [len(c["suppliers"]) for c in countries] == [3, 1]
    assert countries[0]["suppliers"][0] == {
        "id": "135193", "name": "SILK ROUTE SOURCING LIMITED.",
        "factories": [{"id": "135473", "name": "REMI HOLDINGS LIMITED",
                       "address": "Plot-244,245,250&251, Adamjee EPZ, 1431, Narayanganj",
                       "workers": "2501-3000", "workers_min": 2501, "workers_max": 3000}]}
    assert not snake_keys(countries)
    assert parsers.parse_suppliers({"responseStatusCode": "NOT_FOUND"}) == []


def test_workers_range():
    assert parsers._workers("2501-3000") == (2501, 3000)
    assert parsers._workers("10000+") == (10000, None)
    assert parsers._workers(None) == (None, None)


# ---- products/reviews ----------------------------------------------------------------

def test_reviews_page():
    page = parsers.parse_reviews(load("reviews_1289801001009.json"), 1, 10)
    assert page["pagination"] == {"page": 1, "items_per_page": 10, "total_pages": 11, "total_count": 110}
    assert page["rating"] == {
        "average": 4.8, "count": 110, "with_text_count": 46,
        "breakdown": [{"stars": 5, "count": 95}, {"stars": 4, "count": 11}, {"stars": 3, "count": 4},
                      {"stars": 2, "count": 0}, {"stars": 1, "count": 0}]}
    assert page["fit"][0] == {"name": "True to Size", "answers": [
        {"answer": "Runs Small", "count": 1}, {"answer": "True to Size", "count": 61},
        {"answer": "Runs Large", "count": 2}]}
    assert [f["name"] for f in page["fit"]] == ["True to Size", "Length"]
    assert len(page["reviews"]) == 10
    review = page["reviews"][0]
    assert review["id"] == 3362305 and review["rating"] == 5
    assert review["text"].startswith("These button down shirt's are a staple")
    assert review["date"] == "2026-04-26T18:02:56Z"
    assert review["locale"] == "en-US" and review["is_incentivized"] is False
    assert review["fit"] == [{"name": "True to Size", "answer": "True to Size"},
                             {"name": "Length", "answer": "True to Size"}]
    assert not snake_keys(page)


def test_reviews_leave_out_what_the_page_does_not_show():
    """Owner's decision (checkpoint 2026-12-10, 6): order ids, purchase dates, votes and the syndication source stay out."""
    text = json.dumps(parsers.parse_reviews(load("reviews_1289801001009.json"), 1, 10))
    for hidden in ("65394861233", "2026-04-01", "H&M - Canada", "turnto.com", "1289801008014"):
        assert hidden not in text, hidden
    assert set(parsers.parse_reviews(load("reviews_1289801001009.json"), 1, 10)["reviews"][0]) == {
        "id", "rating", "text", "date", "locale", "is_incentivized", "fit"}


def test_product_without_reviews():
    page = parsers.parse_reviews(load("reviews_none.json"), 1, 100)
    assert page["reviews"] == [] and page["fit"] == []
    assert page["rating"] == {"average": None, "count": None, "with_text_count": None, "breakdown": []}
    assert page["pagination"] == {"page": 1, "items_per_page": 100, "total_pages": 0, "total_count": 0}


# ---- categories ----------------------------------------------------------------------

def test_category_tree():
    nodes = parsers.tree_nodes(tree_page())
    assert [n["title"] for n in nodes] == ["Women", "Men", "Kids", "Home", "Beauty"]
    tree = parsers.parse_tree(nodes, "en_us")
    assert [n["name"] for n in tree] == ["Women", "Men", "Kids", "Home", "Beauty"]
    assert not snake_keys(tree)
    women = tree[0]
    assert women["id"] is None and women["type"] == "department"
    assert women["link"] == "https://www2.hm.com/en_us/women.html"
    new_in = women["children"][0]
    assert new_in == {"id": "/ladies/new-arrivals/view-all", "name": "New in",
                      "link": "https://www2.hm.com/en_us/women/new-arrivals.html", "type": "listing",
                      "label": None, "children": []}
    assert parsers.count_tree(tree) > 1000

    def walk(items):
        for node in items:
            yield node
            yield from walk(node["children"])
    every = list(walk(tree))
    assert all(node["name"] or node["link"] for node in every)          # bare groupings gave their children up
    assert {n["type"] for n in every} >= {"department", "listing", "campaign"}
    assert all(n["id"] is None or n["id"].startswith("/") for n in every)
    assert any(n["label"] == "New" for n in every)


def test_category_tree_index_maps_a_visitors_link_to_the_page_id():
    nodes = parsers.tree_nodes(tree_page())
    by_path, page_ids = parsers.tree_index(nodes, "en_us")
    assert by_path["/en_us/men/products/hoodies-sweatshirts.html"] == "/men/shop-by-product/hoodies-and-sweatshirts"
    assert by_path["/en_us/men/shop-by-product/hoodies-and-sweatshirts.html"] == "/men/shop-by-product/hoodies-and-sweatshirts"
    assert by_path["/en_us/ladies/new-arrivals.html"] == "/ladies/new-arrivals/view-all"
    assert by_path["/en_us/women/new-arrivals.html"] == "/ladies/new-arrivals/view-all"         # the alias path
    assert "/men/shop-by-product/hoodies-and-sweatshirts" in page_ids and len(page_ids) > 1000
    tree = parsers.parse_tree(nodes, "en_us")
    found = parsers.find_in_tree(tree, "/men/shop-by-product/hoodies-and-sweatshirts")
    assert found["link"] == "https://www2.hm.com/en_us/men/products/hoodies-sweatshirts.html"
    assert found["type"] == "listing" and "children" not in found
    assert parsers.find_in_tree(tree, "/no/such/page") is None


def test_page_without_a_tree():
    assert parsers.tree_nodes("<html><body>Access Denied</body></html>") is None
    assert parsers.tree_nodes('<script id="__NEXT_DATA__" type="application/json">{"props": {}}</script>') is None
    assert parsers.parse_tree(None, "en_us") == []


# ---- stores --------------------------------------------------------------------------

def test_stores_around_a_point():
    stores = parsers.parse_stores(load("stores_nyc.json")["stores"], (40.7128, -74.0060))
    assert len(stores) == 10
    assert not snake_keys(stores)
    distances = [s["distance_km"] for s in stores]
    assert distances == sorted(distances) and distances[0] < 2
    soho = next(s for s in stores if s["id"] == "US0715")
    assert list(soho)[:3] == ["id", "name", "distance_km"]
    assert soho["name"] == "H&M Soho" and soho["status"] == "open" and soho["is_open_for_business"] is True
    assert soho["phone"] == "+1-8554667467"
    assert soho["address"] == {"street": "591 Broadway", "street_2": None, "city": "New York City",
                               "postal_city": "New York", "state": "New York", "postal_code": "10012",
                               "country": "United States", "country_code": "US"}
    assert soho["latitude"] == 40.724965 and soho["longitude"] == -73.99726
    assert soho["opening_hours"][0] == {"day": "monday", "opens": "10:00", "closes": "21:00"}
    assert [h["day"] for h in soho["opening_hours"]][-1] == "sunday"
    assert soho["departments"][0]["name"] == "Ladies" and "H&M Denim" in soho["departments"][0]["concepts"]
    assert {"name": "Volvo", "departments": ["Ladies", "Men"]} in soho["campaigns"]


def test_stores_of_a_country_carry_no_distance():
    stores = parsers.parse_stores(load("stores_nyc.json")["stores"])
    assert "distance_km" not in stores[0] and stores[0]["id"]
    assert parsers.parse_stores(load("stores_none.json")["stores"]) == []


def test_store_leaves_out_what_the_page_does_not_show():
    """Owner's decision (checkpoint 2026-12-10, 6): the store class and the closing date stay out."""
    text = json.dumps(parsers.parse_stores(load("stores_nyc.json")["stores"]))
    assert "Flagship" not in text and "store_class" not in text and "closing_date" not in text


def test_opening_hour_exception():
    store = parsers.parse_store({"storeCode": "X1", "openingHourExceptions": [
        {"date": "2026-12-14", "closedAllDay": False, "opens": "09:00", "closes": "21:00"}]})
    assert store["opening_hour_exceptions"] == [
        {"date": "2026-12-14", "opens": "09:00", "closes": "21:00", "is_closed_all_day": False}]


# ---- value helpers -------------------------------------------------------------------

def test_value_helpers():
    assert parsers._percent("-60%") == 60 and parsers._percent("-12,5 %") == 12.5 and parsers._percent(None) is None
    assert parsers._hex("ffffff") == "#FFFFFF" and parsers._hex("#8D2535") == "#8D2535" and parsers._hex("red") is None
    assert parsers._image_type("DESCRIPTIVESTILLLIFE") == "still_life"
    assert parsers._image_type("DescriptiveDetail") == "detail" and parsers._image_type("Lookbook") == "lookbook"
    assert parsers._image_type("EnvironmentShot") == "environment_shot" and parsers._image_type(None) is None
    assert parsers._texts(["a", " a ", "", None, "b"]) == ["a", "b"] and parsers._texts("x") == ["x"]
    assert parsers._collection([{"code": "garmentLength", "value": ["Long"]}, {"code": "x", "value": []}]) == [
        {"name": "garment_length", "values": ["Long"]}]
    assert parsers._merged([{"name": "a", "values": ["1"]}], [{"name": "a", "values": ["1", "2"]}], None) == [
        {"name": "a", "values": ["1", "2"]}]
    assert refs.MARKETS["en_us"]["currency"] == "USD"
