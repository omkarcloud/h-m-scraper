"""The /h-m/* endpoint functions (route_glue's route_table calls them with
the schema's loaded kwargs: `locale` is the site's own name for the
market, made of the request's country and language).

Caching (cache.cached_call) sits here, on the shared upstream pieces as
well as on the answers:

  h_m.article_brief   an article's name, link and one variant code:
                      products/reviews (the review service is keyed by a
                      variant) and products/similar read it
  h_m.tree            a market's category tree: categories/list returns
                      it, categories/products maps a visitor's category
                      link to the page id through it and names the category

Which upstream serves what (h_m/fetch.py): everything but the reviews and
the category tree is a JSON call on the server's own exit. The reviews are
a call on www2.hm.com itself, through an exit its bot check lets in.

An answer that went out without a piece because that piece's call failed (a
product without its stock, a category without its name) is not cached
(DontCache): the next ask tries the call again.
"""
from cache import DontCache, cached_call
from h_m import cache_config as ttl
from h_m import parsers
from h_m import refs
from h_m.fetch import (HMBadRequest, HMNotFound, HMUpstreamError, MAX_PAGE_SIZE, MAX_REVIEWS_LIMIT,
                       fetch_article, fetch_availability, fetch_by_ids, fetch_listing, fetch_recommendations,
                       fetch_reviews, fetch_search, fetch_stores, fetch_stores_near, fetch_suggestions,
                       fetch_suppliers, fetch_tree_page)

_SORT_NAMES = {code: name for name, code in refs.SORTS.items()}
_DEPARTMENT_NAMES = {code: name for name, code in refs.DEPARTMENTS.items()}
_REVIEW_SORT_NAMES = {code: name for name, code in refs.REVIEW_SORTS.items()}
_NAMES_SHOWN = 40       # values listed in a "not a colour / size of this listing" message


def _market(locale):
    market = refs.MARKETS[locale]
    return {"country": market["country"], "language": market["language"], "currency": market["currency"]}


# ---- listings ------------------------------------------------------------------------

def _named(values, wanted):
    """The filter values whose name is `wanted` (case-insensitive): a
    colour id is "<name>_<hex>", a size value carries its name."""
    wanted = wanted.casefold()
    found = []
    for value in values:
        names = {(value["name"] or "").casefold(), value["id"].rsplit("_", 1)[0].casefold(), value["id"].casefold()}
        if wanted in names and value["id"] not in found:
            found.append(value["id"])
    return found


def _offered(values):
    names = []
    for value in values:
        name = value["id"].rsplit("_", 1)[0] if refs.is_color_value(value["id"]) else value["name"]
        if name and name not in names:
            names.append(name)
    return ", ".join(names[:_NAMES_SHOWN]) + (" ..." if len(names) > _NAMES_SHOWN else "")


def _facet_pairs(data, offered):
    """The request's colour, size and filters -> [(param, filter id, value
    id)]. A colour or size given by name is looked up among the values the
    unfiltered listing offers (`offered()` fetches them, only then)."""
    pairs = []
    for param, facet, is_value in (("color", refs.COLOR_FACET, refs.is_color_value),
                                   ("size", refs.SIZE_FACET, refs.is_size_value)):
        wanted = data.get(param)
        if not wanted:
            continue
        if is_value(wanted):
            pairs.append((param, facet, wanted))
            continue
        values = parsers.filter_values(offered(), facet)
        ids = _named(values, wanted)
        if not ids:
            raise ValueError(f"{param}: '{wanted}' is not a {param} of this listing. "
                             f"It offers: {_offered(values) or 'none'}.")
        pairs += [(param, facet, value) for value in ids]
    pairs += [("filters", name, value) for name, value in data.get("filters") or []]
    return pairs


def _check_values(pairs, filters):
    """A listing that came back empty: is every value asked for one the
    unfiltered listing offers? The site answers an unknown value with no
    products, which reads like "nothing matches"; say what is wrong instead."""
    for param, facet, value in pairs:
        values = parsers.filter_values(filters, facet)
        if not any(f["id"] == facet for f in filters):
            raise ValueError(f"{param}: this listing has no filter '{facet}'. "
                             f"It offers: {', '.join(f['id'] for f in filters)}.")
        if value not in {v["id"] for v in values}:
            raise ValueError(f"{param}: '{value}' is not a value of the {facet} filter in this listing. "
                             f"It offers: {_offered(values) or 'none'}.")


def _refined(fetch, data, **base):
    """One listing page with the request's refinements -> (the page, the
    unfiltered listing or None). fetch(page=, page_size=, sort=, facets=,
    price_range=, **base) is the listing call. The unfiltered listing is
    asked for only when it is needed: to read a colour or size given by
    name, and when the refined page lists nothing (was a value wrong, or
    does the listing itself not exist?)."""
    state = {}

    def unfiltered():
        if "payload" not in state:
            state["payload"] = fetch(page=1, page_size=1, **base)
        return state["payload"]

    def offered():
        whole = unfiltered()
        hits = whole.get("searchHits") or whole.get("plpList") or {}
        return parsers.parse_filters(hits.get("facets"))

    try:
        pairs = _facet_pairs(data, offered)
    except ValueError:
        # a listing without a product offers no colour or size to read the
        # name in: it is answered as what it is (an empty search, an unknown
        # category), not as a wrong colour
        if "payload" in state and not parsers.listing_total(state["payload"]):
            return state["payload"], state["payload"]
        raise
    facets = refs.facets_param([(facet, value) for _, facet, value in pairs]) or None
    price_range = refs.price_range_param(data.get("min_price"), data.get("max_price"))
    try:
        payload = fetch(page=data["page"], page_size=MAX_PAGE_SIZE, sort=data.get("sort"), facets=facets,
                        price_range=price_range, **base)
    except HMBadRequest as e:
        if data.get("filters"):
            raise ValueError(f"filters: the site knows no such filter ({e}). Use the `id` of a filter "
                             "the result page returns.")
        raise
    if parsers.listing_total(payload) or not _is_refined(data):
        return payload, state.get("payload")
    if parsers.listing_total(unfiltered()):
        _check_values(pairs, offered())
    return payload, unfiltered()


def _is_refined(data):
    return any(data.get(k) is not None for k in ("color", "size", "filters", "min_price", "max_price"))


def _listing_echo(data):
    return {
        "sort": _SORT_NAMES.get(data.get("sort"), "relevance"),
        "min_price": data.get("min_price"),
        "max_price": data.get("max_price"),
        "color": data.get("color"),
        "size": data.get("size"),
        "applied_filters": [{"id": name, "value": value} for name, value in data.get("filters") or []],
    }


def _products_search(**data):
    locale = data["locale"]
    department = data.get("department") or refs.DEPARTMENTS["all"]
    payload, _ = _refined(lambda **kw: fetch_search(locale, data["query"], **kw), data, department=department)
    return {
        "query": data["query"],
        **_market(locale),
        "department": _DEPARTMENT_NAMES.get(department, department),
        **_listing_echo(data),
        **parsers.parse_search(payload, locale, data["page"], MAX_PAGE_SIZE),
    }


def products_search(**data):
    return cached_call("h_m.search", data, _products_search, ttl.LISTING_CACHE)


# ---- categories ----------------------------------------------------------------------

def _fetch_tree(locale):
    nodes = parsers.tree_nodes(fetch_tree_page(locale))
    if nodes is None:
        raise HMUpstreamError(f"the {locale} page carries no category tree")
    by_path, page_ids = parsers.tree_index(nodes, locale)
    return {"categories": parsers.parse_tree(nodes, locale), "paths": by_path, "page_ids": sorted(page_ids)}


def _tree(locale):
    return cached_call("h_m.tree", {"locale": locale}, _fetch_tree, ttl.CATEGORIES_CACHE)


def categories_list(locale):
    tree = _tree(locale)
    return {
        **_market(locale),
        "count": parsers.count_tree(tree["categories"]),
        "categories": tree["categories"],
    }


def _category(locale, ref):
    """A resolved `category` (refs.resolve_category) -> (page id, category
    code, the tree's record of it, whether the tree could not be read). A
    visitor's link is mapped through the market's tree; a link the tree
    does not have is unknown."""
    kind, _, value = ref.partition(":")
    if kind == "code":
        return None, value, None, False
    if kind == "link":
        parts = value.strip("/").split("/")
        path = "/" + "/".join([locale] + parts[1:])
        tree = _tree(locale)
        page_id = tree["paths"].get(path)
        if not page_id:
            raise HMNotFound(f"category {value} is not in the {refs.MARKETS[locale]['name']} store's category tree")
        node = parsers.find_in_tree(tree["categories"], page_id, refs.site_link(path))
        return page_id, None, node, False
    try:
        node = parsers.find_in_tree(_tree(locale)["categories"], value)
    except HMUpstreamError as e:            # the tree only names the category: answer without it
        print(f"h-m: category tree of {locale} skipped: {type(e).__name__}: {e}")
        return value, None, None, True
    return value, None, node, False


def _categories_products(**data):
    locale = data["locale"]
    page_id, code, node, unnamed = _category(locale, data["category"])
    shown = page_id or code

    def fetch(**kw):
        return fetch_listing(locale, page_id=page_id, category_code=code, **kw)

    payload, whole = _refined(fetch, data)
    if not parsers.listing_total(payload) and not parsers.listing_total(whole or {}):
        # no product at all, refined or not: a category the site does not
        # know answers like an empty one
        raise HMNotFound(f"category {shown} not found: the site lists no products for it")
    answer = {
        "category": {"id": page_id, "code": code, "name": (node or {}).get("name"), "link": (node or {}).get("link")},
        **_market(locale),
        **_listing_echo(data),
        **parsers.parse_listing(payload, locale, data["page"], MAX_PAGE_SIZE),
    }
    return DontCache(answer) if unnamed else answer     # without the category's name: the next ask reads the tree again


def categories_products(**data):
    return cached_call("h_m.category_products", data, _categories_products, ttl.LISTING_CACHE)


# ---- products/details ----------------------------------------------------------------

def _stock(locale, article):
    """The stock of every size, or None when the stock call fails: the
    product is then answered with its stock fields null rather than not at all."""
    try:
        return parsers.parse_stock(fetch_availability(refs.stock_country(locale), article[:7]))
    except (HMUpstreamError, HMBadRequest) as e:
        print(f"h-m: stock of {article} skipped: {type(e).__name__}: {e}")
        return None


def _products_details(product, locale):
    market = refs.MARKETS[locale]
    payload = fetch_article(market["market"], locale.split("_", 1)[0], product)
    stock = _stock(locale, product)
    details = parsers.parse_product(payload, locale, stock)
    answer = {**{k: details[k] for k in ("id", "product_id", "name", "link")}, **_market(locale),
              **{k: v for k, v in details.items() if k not in ("id", "product_id", "name", "link")}}
    return DontCache(answer) if stock is None else answer   # without its stock: the next ask tries the stock call again


def products_details(**data):
    return cached_call("h_m.details", data, _products_details, ttl.PRODUCT_CACHE)


def _fetch_brief(locale, product):
    market = refs.MARKETS[locale]
    return parsers.product_brief(fetch_article(market["market"], locale.split("_", 1)[0], product), locale)


def _brief(locale, product):
    """An article's id, name, link and one variant code (cached). Unknown article -> NotFound."""
    return cached_call("h_m.article_brief", {"locale": locale, "product": product}, _fetch_brief,
                       ttl.ARTICLE_BRIEF_CACHE)


def _product_echo(brief):
    return {k: brief[k] for k in ("id", "product_id", "name", "link")}


# ---- products/bulk -------------------------------------------------------------------

def _products_bulk(products, locale):
    batch = parsers.parse_bulk(fetch_by_ids(locale, products), products, locale)
    return {
        **_market(locale),
        "requested_count": len(products),
        "found_count": len(batch["products"]),
        "not_found": batch["not_found"],
        "products": batch["products"],
    }


def products_bulk(**data):
    return cached_call("h_m.bulk", data, _products_bulk, ttl.BULK_CACHE)


# ---- products/reviews ----------------------------------------------------------------

def _products_reviews(product, locale, page, sort, rating):
    brief = _brief(locale, product)
    offset = (page - 1) * MAX_REVIEWS_LIMIT
    if brief["sku"]:
        payload = fetch_reviews(locale, brief["sku"], MAX_REVIEWS_LIMIT, offset, sort, rating, article=product)
    else:                                   # an article without a variant has no review record
        payload = {"reviews": [], "total": 0, "filters": {}}
    return {
        "product": _product_echo(brief),
        **_market(locale),
        "sort": _REVIEW_SORT_NAMES.get(sort, sort),
        "rating_filter": rating,
        **parsers.parse_reviews(payload, page, MAX_REVIEWS_LIMIT),
    }


def products_reviews(**data):
    return cached_call("h_m.reviews", data, _products_reviews, ttl.REVIEWS_CACHE)


# ---- products/similar ----------------------------------------------------------------

def _products_similar(product, locale):
    brief = _brief(locale, product)         # an unknown article answers no list at all: say 404 instead
    lists = parsers.parse_similar(fetch_recommendations(locale, product), locale)
    return {
        "product": _product_echo(brief),
        **_market(locale),
        "count": sum(len(entry["products"]) for entry in lists),
        "lists": lists,
    }


def products_similar(**data):
    return cached_call("h_m.similar", data, _products_similar, ttl.SIMILAR_CACHE)


# ---- products/suggestions ------------------------------------------------------------

def _products_suggestions(query, locale):
    return {
        "query": query,
        **_market(locale),
        **parsers.parse_suggestions(fetch_suggestions(locale, query)),
    }


def products_suggestions(**data):
    return cached_call("h_m.suggestions", data, _products_suggestions, ttl.SUGGESTIONS_CACHE)


# ---- products/suppliers --------------------------------------------------------------

def _products_suppliers(product):
    countries = parsers.parse_suppliers(fetch_suppliers(product))
    suppliers = [s for c in countries for s in c["suppliers"]]
    return {
        "id": product,
        "product_id": product[:7],
        "countries_count": len(countries),
        "suppliers_count": len(suppliers),
        "factories_count": sum(len(s["factories"]) for s in suppliers),
        "countries": countries,
    }


def products_suppliers(**data):
    return cached_call("h_m.suppliers", data, _products_suppliers, ttl.SUPPLIERS_CACHE)


# ---- stores --------------------------------------------------------------------------

def _stores_list(country):
    stores = parsers.parse_stores(fetch_stores(country))
    return {"country": country.lower(), "count": len(stores), "stores": stores}


def stores_list(**data):
    return cached_call("h_m.stores", data, _stores_list, ttl.STORES_CACHE)


def _stores_search(location, radius_km, limit):
    origin = (location["lat"], location["lng"])
    rows = fetch_stores_near(origin[0], origin[1], radius_km * 1000, limit)
    stores = parsers.parse_stores(rows, origin)[:limit]
    return {
        "location": {"latitude": origin[0], "longitude": origin[1]},
        "radius_km": radius_km,
        "count": len(stores),
        "stores": stores,
    }


def stores_search(**data):
    return cached_call("h_m.stores_search", data, _stores_search, ttl.STORES_CACHE)


# ---- countries -----------------------------------------------------------------------

def countries_list():
    markets = refs.markets_list()
    return {"count": len(markets), "countries": markets}
