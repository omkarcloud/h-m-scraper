"""Raw JSON / HTML -> clean dicts for every /h-m/* endpoint. Pure functions,
no I/O.

Fixtures (h_m/fixtures/, captured from the site on 2026-12-10):
  search_shirt.json            search "shirt", page 1 (36 rows, 30 filters)
  search_filtered.json         search "shirt" with fits:Oversized (the filter flagged as selected)
  search_past_end.json         page 47 of 46: no rows
  search_no_result.json        a query that matches nothing
  listing_hoodies.json         the men's hoodies category (29 filters)
  listing_unknown.json         a category the site does not know: no rows
  byids_two.json               two articles by id
  byids_one_unknown.json       one known article and one unknown: one row
  article_1289801001.json      a shirt in 12 colours, two of them on sale
  article_beauty.json          a beauty product (ingredients, no sizes to speak of)
  article_home.json            a home product (weight, legal warnings, composition by part)
  article_not_found.json       the article call's answer for an unknown code
  availability_1289801.json    the stock call for that shirt
  availability_unknown.json    the stock call for an unknown product
  similar_1289801001.json      the three recommendation lists
  similar_unknown.json         none, for an unknown article
  suggestions_shi.json         completions of "shi"
  suggestions_popular.json     popular and trending searches
  suggestions_none.json        a text nothing completes
  reviews_1289801001009.json   a page of 10 reviews with the rating counts
  reviews_none.json            a product without reviews
  suppliers_1289801001.json    two countries, four suppliers
  stores_nyc.json              10 stores around a point
  stores_none.json             a country without stores
  tree_page.html.gz            a page of the US market (its __NEXT_DATA__ holds the category tree)
"""
import re

from h_m import refs
from scraper_utils.dates import iso_utc
from scraper_utils.geo import distance_km
from scraper_utils.pages import next_data
from scraper_utils.text import clean, lower_snake, multiline
from scraper_utils.values import amount, as_dict, as_list, bool_or_none, g, number, to_int

_PRICE_KINDS = {"whitePrice": "regular", "redPrice": "sale", "yellowPrice": "member", "bluePrice": "member"}
_RECO_LIST_PREFIX = re.compile(r"^(pdp|alternatives)_pra_")
_TEMPLATE_KINDS = {
    "subdepartment": "listing",
    "department": "department",
    "editorialcampaignpage": "campaign",
    "giftcard": "gift_card",
    "brandpage": "brand",
    "generic": "page",
    "redirect": "redirect",
}
_ATTRIBUTE_NAMES = {"constructionDescr": "construction", "graphicalAppearanceDesc": "graphical_appearance",
                    "visualDescription": "print", "titleName": "title"}
_IMAGE_TYPES = {"descriptivestilllife": "still_life", "descriptivedetail": "detail", "lookbook": "lookbook"}
_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")

# Article-call keys that are read into named fields, or left out on
# purpose; every other text or list of texts becomes a row of `attributes`.
_PRODUCT_NAMED = {
    "code", "name", "description", "color", "whitePrice", "redPrice", "priceType", "fits", "lengthCollection",
    "styleCollection", "mainCategory", "supercategories", "customerGroup", "articlesList", "inStock",
    "productUrl", "productCountryOfProduction", "presentationTypes", "newProduct", "newArrival",
    "sellingAttributes", "multipack", "beautyTitle", "legalPriceDisclosureRequired",
    "percentageDiscount", "showPriceMarker", "showGarmentsInfo",
    # the site's own bookkeeping, shown nowhere on the product page
    "sapProductName", "sapSalesMode", "assortmentTypeKey", "baseProductCode", "ancestorProductCode",
    "dynamicHeader", "rootCategoryPath", "swatchesType", "productKey", "presentationTypesCode",
    "yearOfProduction", "ageGender",
}
_ARTICLE_NAMED = {
    "code", "name", "description", "color", "colourDescription", "whitePrice", "redPrice", "percentageDiscount",
    "legalPriceDisclosureRequired", "sellingAttributes", "careInstructions", "galleryDetails",
    "fabricSwatchThumbnails", "styleWith", "compositions", "materialDetails", "variantsList", "inStore",
    "comingSoon", "brandName", "articleCountryOfProduction", "legalRestrictions", "articleWeight",
    "articleWeightUnit", "ingredients", "numbersOfPieces", "sustainabilityCompositions",
    "aggregatedSustainabilityCompositions", "showPriceMarker", "external", "energyClassDetails",
    # bookkeeping and switches of the page's own layout
    "parentProductCode", "productTransparencyEnabled", "suppliersDetailEnabled",
    "suppliersSectionDisabledReason", "articleType", "sellerId", "corporateBrandId", "brandCode",
    "availabilityOnlineDate", "markers", "genericDescription", "palette", "travelSize", "semiBulky",
    "lightSourceIncluded", "lightSourceReplaceable", "dimmable",
}


# ---- small helpers -------------------------------------------------------------------

def _texts(values):
    """A list of clean texts from a list (or one text); empties dropped."""
    if isinstance(values, str):
        values = [values]
    out = []
    for value in as_list(values):
        text = clean(value) if isinstance(value, str) else None
        if text and text not in out:
            out.append(text)
    return out


def _percent(value):
    """'-60%' -> 60; None when there is no number in it."""
    match = re.search(r"(\d+(?:[.,]\d+)?)", value) if isinstance(value, str) else None
    return number(match.group(1).replace(",", ".")) if match else None


def _hex(value):
    """'FFFFFF' / '#ffffff' -> '#FFFFFF'; anything else None."""
    if not isinstance(value, str):
        return None
    value = value.strip().lstrip("#")
    return "#" + value.upper() if re.fullmatch(r"[0-9a-fA-F]{6}", value) else None


def _image_type(kind):
    """The site's picture kinds, written three ways across its calls
    (DescriptiveStillLife, DESCRIPTIVESTILLLIFE) -> still_life, detail, lookbook."""
    if not isinstance(kind, str) or not kind.strip():
        return None
    return _IMAGE_TYPES.get(re.sub(r"[^a-z]", "", kind.lower())) or lower_snake(_spaced(kind))


def _image(link, kind=None, alt=None, with_alt=True):
    link = clean(link)
    if not link:
        return None
    image = {"link": link, "type": _image_type(kind)}
    if with_alt:
        image["alt"] = clean(alt)
    return image


def _currency(locale):
    return as_dict(refs.MARKETS.get(locale)).get("currency")


# ---- listing rows (search, category, bulk, similar) ----------------------------------

def _row_price(prices, locale, discount=None):
    """The row's price list -> one price object. The site lists the price
    a visitor pays first; `whitePrice` is the regular price."""
    regular = sale = None
    kinds = []
    formatted = None
    for price in as_list(prices):
        if not isinstance(price, dict):
            continue
        kind = price.get("priceType")
        value = amount(price.get("price"))
        kinds.append((kind, value, clean(price.get("formattedPrice"))))
        if kind == "whitePrice":
            regular = value
    current = None
    for kind, value, text in kinds:
        if value is None:
            continue
        if current is None or value < current:
            current, formatted = value, text
            sale = value if kind != "whitePrice" else None
    if regular is None:
        regular = current
    is_on_sale = bool(sale is not None and regular is not None and sale < regular)
    low = [amount(p.get("minPrice")) for p in as_list(prices) if isinstance(p, dict) and p.get("minPrice") is not None]
    high = [amount(p.get("maxPrice")) for p in as_list(prices) if isinstance(p, dict) and p.get("maxPrice") is not None]
    return {
        "current": current,
        "original": regular,
        "currency": _currency(locale),
        "formatted": formatted,
        "discount_percent": _percent(discount) if is_on_sale else None,
        "is_on_sale": is_on_sale,
        "min": min(low) if low else None,
        "max": max(high) if high else None,
    }


def _row_sizes(sizes):
    out = []
    for size in as_list(sizes):
        if not isinstance(size, dict):
            continue
        stock = to_int(size.get("stock"))
        out.append({
            "code": clean(size.get("id")),
            "name": clean(size.get("label")),
            "is_in_stock": None if stock is None else stock > 0,
        })
    return out


def _row_swatches(swatches, locale):
    out = []
    for swatch in as_list(swatches):
        if not isinstance(swatch, dict) or not swatch.get("articleId"):
            continue
        article = str(swatch["articleId"])
        out.append({
            "id": article,
            "name": clean(swatch.get("colorName")),
            "hex": _hex(swatch.get("colorCode")),
            "link": refs.product_link(article, locale),
            "image": clean(swatch.get("productImage")),
        })
    return out


def parse_listing_row(row, locale):
    """One row of a search page, a category page, the by-ids call or a
    recommendation list. None for a row that carries no product (the
    by-ids call answers a bare id for an article it has withdrawn)."""
    if not isinstance(row, dict) or not row.get("id") or not row.get("productName"):
        return None
    article = str(row["id"])
    availability = as_dict(row.get("availability"))
    state = clean(availability.get("stockState"))
    images, seen = [], set()
    pictures = [{"url": row.get("productImage"), **as_dict(row.get("productImageInfo"))},
                {"url": row.get("modelImage"), **as_dict(row.get("modelImageInfo"))}]
    for picture in pictures + [as_dict(extra) for extra in as_list(row.get("images"))]:
        image = _image(picture.get("url"), picture.get("assetType"), picture.get("altText"))
        if image and image["link"] not in seen:
            seen.add(image["link"])
            images.append(image)
    return {
        "id": article,
        "product_id": article[:7],
        "name": clean(row.get("productName")),
        "link": refs.product_link(article, locale),
        "brand": clean(row.get("brandName")),
        "color": {"name": clean(row.get("colorName")), "hex": _hex(row.get("colors")),
                  "filter_value": clean(row.get("colorWithNames")),
                  "shades": _texts((row.get("colourShades") or "").split("|"))},
        "price": _row_price(row.get("prices"), locale, row.get("percentageDiscount")),
        "is_in_stock": state.lower() == "available" if state else None,
        "stock_state": state,
        "is_coming_soon": bool_or_none(availability.get("comingSoon")),
        "is_new_arrival": bool_or_none(row.get("newArrival")),
        "is_multipack": bool_or_none(row.get("isMultipack")),
        "is_sold_online": bool_or_none(row.get("isOnline")),
        "has_video": bool_or_none(row.get("hasVideo")),
        "labels": _texts([as_dict(m).get("text") for m in as_list(row.get("productMarkers"))]),
        "category_code": clean(row.get("mainCatCode")),
        "image": clean(row.get("productImage")),
        "images": images,
        "sizes": _row_sizes(row.get("sizes")),
        "colors": _row_swatches(row.get("swatches"), locale),
    }


def parse_rows(rows, locale):
    return [row for row in (parse_listing_row(r, locale) for r in as_list(rows)) if row]


def parse_filters(facets):
    """The filters of a result page: every one with its values (`id` is
    what the `filters`, `color` and `size` params take)."""
    out = []
    for facet in as_list(facets):
        if not isinstance(facet, dict) or not facet.get("id"):
            continue
        values = []
        for value in as_list(facet.get("filterValues")):
            values.append(_filter_value(value, None))
        for group in as_list(facet.get("groups")):
            for value in as_list(as_dict(group).get("facetValues")):
                values.append(_filter_value(value, clean(as_dict(group).get("name"))))
        values = [v for v in values if v]
        out.append({
            "id": str(facet["id"]),
            "name": clean(facet.get("name")),
            "type": (clean(facet.get("type")) or "").lower() or None,
            "min": amount(facet.get("min")),
            "max": amount(facet.get("max")),
            "selected_count": to_int(facet.get("selectedCount")) or 0,
            "values": values,
        })
    return out


def _filter_value(value, group):
    if not isinstance(value, dict) or value.get("id") in (None, ""):
        return None
    return {
        "id": str(value["id"]),
        "name": clean(value.get("name")),
        "group": group,
        "count": to_int(value.get("count")),
        "is_selected": bool(value.get("selected")),
    }


def filter_values(filters, facet_id):
    """The values of one parsed filter ([] when the page has no such filter)."""
    for facet in filters:
        if facet["id"] == facet_id:
            return facet["values"]
    return []


def _pagination(payload, total, page, per_page):
    pages = to_int(g(payload, "pagination", "totalPages"))
    return {"page": page, "items_per_page": per_page, "total_pages": pages if pages is not None else 0,
            "total_count": total}


def parse_search(payload, locale, page, per_page):
    """A search result page -> rows, filters, department tabs, the site's
    spelling suggestions and the pagination block."""
    hits = as_dict(payload.get("searchHits"))
    meta = as_dict(payload.get("searchMeta"))
    departments = {code: name for name, code in refs.DEPARTMENTS.items()}
    return {
        "did_you_mean": _texts([d.get("phrase") if isinstance(d, dict) else d for d in as_list(meta.get("didYouMean"))]),
        "related_searches": _texts([d.get("phrase") if isinstance(d, dict) else d
                                    for d in as_list(meta.get("relatedSearches"))]),
        "departments": [{
            "id": departments.get(d.get("id"), d.get("id")),
            "name": clean(d.get("label")),
            "count": to_int(d.get("count")),
            "is_selected": bool(d.get("selected")),
        } for d in as_list(hits.get("searchDepartments")) if isinstance(d, dict) and d.get("id")],
        "filters": parse_filters(hits.get("facets")),
        "products": parse_rows(hits.get("productList"), locale),
        "pagination": _pagination(payload, to_int(hits.get("numberOfHits")) or 0, page, per_page),
    }


def parse_listing(payload, locale, page, per_page):
    """A category page -> rows, filters and the pagination block."""
    listing = as_dict(payload.get("plpList"))
    return {
        "filters": parse_filters(listing.get("facets")),
        "products": parse_rows(listing.get("productList"), locale),
        "pagination": _pagination(payload, to_int(listing.get("numberOfHits")) or 0, page, per_page),
    }


def listing_total(payload):
    """How many products a search or category answer counts."""
    hits = as_dict(payload.get("searchHits")) or as_dict(payload.get("plpList"))
    return to_int(hits.get("numberOfHits")) or 0


def parse_bulk(rows, articles, locale):
    """The by-ids rows -> the products found, in the order asked, and the
    ids the site did not answer."""
    found = {row["id"]: row for row in parse_rows(rows, locale)}
    return {
        "products": [found[a] for a in articles if a in found],
        "not_found": [a for a in articles if a not in found],
    }


def parse_similar(payload, locale):
    """The product page's recommendation lists: [{id, products}] with the
    list ids shortened (pdp_pra_style_with -> style_with)."""
    lists = []
    for entry in as_list(payload.get("recommendationLists")):
        if not isinstance(entry, dict):
            continue
        name = _RECO_LIST_PREFIX.sub("", str(entry.get("id") or ""))
        lists.append({"id": name or None, "products": parse_rows(entry.get("productList"), locale)})
    return lists


def parse_suggestions(payload):
    def phrases(key, field="phrase"):
        return _texts([as_dict(row).get(field) for row in as_list(payload.get(key))])

    content = []
    for row in as_list(payload.get("contentSuggestions")):
        row = as_dict(row)
        title = clean(row.get("title") or row.get("phrase") or row.get("name"))
        if title:
            content.append({"title": title, "link": refs.site_link(row.get("url") or row.get("link"))})
    return {
        "suggestions": phrases("phraseSuggestions"),
        "content_suggestions": content,
        "popular_searches": phrases("popularSearches", "title"),
        "trending_searches": phrases("trendingSearches"),
    }


# ---- products/details ----------------------------------------------------------------

def parse_stock(payload):
    """The stock call -> {"in_stock": set of variants, "low_stock": set};
    None when the answer is not the stock call's."""
    if not isinstance(payload, dict) or not isinstance(payload.get("availability"), list):
        return None
    return {"in_stock": {str(v) for v in payload["availability"]},
            "low_stock": {str(v) for v in as_list(payload.get("fewPieceLeft"))}}


def _record_price(record, fallback=None):
    """whitePrice / redPrice of a product or an article -> one price object."""
    white = as_dict(record.get("whitePrice")) or as_dict(as_dict(fallback).get("whitePrice"))
    red = as_dict(record.get("redPrice"))
    regular = amount(white.get("price"))
    sale = amount(red.get("price"))
    is_on_sale = bool(sale is not None and regular is not None and sale < regular)
    return {
        "current": sale if sale is not None else regular,
        "original": regular,
        "currency": clean(red.get("currency") or white.get("currency")),
        "discount_percent": _percent(record.get("percentageDiscount")) if is_on_sale else None,
        "is_on_sale": is_on_sale,
        "note": clean(record.get("legalPriceDisclosureRequired")),
    }


def _collection(rows):
    """[{code: "garmentLength", value: [...]}] -> [{name: "garment_length", values}]."""
    out = []
    for row in as_list(rows):
        values = _texts(as_dict(row).get("value"))
        if values and as_dict(row).get("code"):
            out.append({"name": lower_snake(_spaced(row["code"])), "values": values})
    return out


def _spaced(key):
    """'garmentLength' -> 'garment Length' (so lower_snake splits it)."""
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", str(key))


def _materials(compositions):
    out = []
    for part in as_list(compositions):
        part = as_dict(part)
        components = [{"name": clean(m.get("name")), "percent": number(m.get("percentage"))}
                      for m in as_list(part.get("materials")) if isinstance(m, dict) and clean(m.get("name"))]
        if components:
            out.append({"part": clean(part.get("compositionType")), "components": components})
    return out


def _attributes(record, named):
    """Every text or list of texts of a record that has no field of its own."""
    out = []
    for key, value in record.items():
        if key in named or isinstance(value, bool):
            continue
        if isinstance(value, (int, float)):
            values = [str(number(value))]
        else:
            values = _texts(value) if isinstance(value, (str, list)) else []
        if values:
            out.append({"name": _ATTRIBUTE_NAMES.get(key) or lower_snake(_spaced(key)), "values": values})
    return out


def _merged(*attribute_lists):
    """Attribute rows of a product and of its article as one list: a name
    both carry is one row with the values of both."""
    rows = {}
    for attributes in attribute_lists:
        for row in attributes or []:
            values = rows.setdefault(row["name"], [])
            values += [v for v in row["values"] if v not in values]
    return [{"name": name, "values": values} for name, values in rows.items()]


def _sizes(variants, stock):
    out = []
    for variant in as_list(variants):
        variant = as_dict(variant)
        sku = clean(variant.get("code"))
        if not sku:
            continue
        size = as_dict(variant.get("size"))
        out.append({
            "sku": sku,
            "code": clean(size.get("sizeCode")),
            "name": clean(size.get("name")),
            "scale": clean(size.get("sizeScaleDescription")),
            "_order": to_int(size.get("sizeOrder")),
            "is_in_stock": sku in stock["in_stock"] if stock else None,
            "is_low_stock": sku in stock["low_stock"] if stock else None,
        })
    out.sort(key=lambda s: (s["_order"] is None, s["_order"] or 0))
    return [{k: v for k, v in size.items() if k != "_order"} for size in out]


def _article(article, product, locale, stock):
    """One colour of a product: what differs from colour to colour."""
    code = str(article.get("code") or "")
    color = as_dict(article.get("color"))
    sizes = _sizes(article.get("variantsList"), stock)
    labels = _texts(article.get("sellingAttributes"))
    images, seen = [], set()
    for picture in as_list(article.get("galleryDetails")):
        picture = as_dict(picture)
        image = _image(picture.get("baseUrl") or picture.get("url"), picture.get("assetType"), with_alt=False)
        if image and image["link"] not in seen:
            seen.add(image["link"])
            images.append(image)
    warnings = _texts([as_dict(r).get("description") for r in as_list(article.get("legalRestrictions"))])
    weight = number(article.get("articleWeight"))
    return {
        "id": code,
        "name": clean(article.get("name")) or clean(product.get("name")),
        "link": refs.product_link(code, locale),
        "color": {"name": clean(color.get("text")) or clean(article.get("colourDescription")),
                  "code": clean(color.get("code")), "hex": _hex(color.get("rgbColor"))},
        "price": _record_price(article, product),
        "is_in_stock": any(s["is_in_stock"] for s in sizes) if stock else None,
        "is_coming_soon": bool_or_none(article.get("comingSoon")),
        "is_sold_in_stores": bool_or_none(article.get("inStore")),
        "labels": labels,
        "images": images,
        "sizes": sizes,
        "materials": _materials(article.get("compositions")),
        "recycled_materials": _materials(article.get("sustainabilityCompositions")),
        "material_details": [{"name": clean(m.get("name")), "description": clean(m.get("description"))}
                             for m in as_list(article.get("materialDetails"))
                             if isinstance(m, dict) and clean(m.get("name"))],
        "care_instructions": _texts(article.get("careInstructions")),
        "ingredients": clean(article.get("ingredients")),
        "pieces_count": to_int(article.get("numbersOfPieces")),
        "weight": {"value": weight, "unit": clean(article.get("articleWeightUnit"))} if weight is not None else None,
        "warnings": warnings,
        "country_of_production": clean(article.get("articleCountryOfProduction")),
        "style_with": [{"id": str(s["code"]), "link": refs.product_link(str(s["code"]), locale)}
                       for s in as_list(article.get("styleWith")) if isinstance(s, dict) and s.get("code")],
        "attributes": _attributes(article, _ARTICLE_NAMED),
    }


def parse_product(payload, locale, stock=None):
    """The article call (+ the parsed stock call, when it answered) -> the
    product in the colour asked for, followed by every colour it comes in."""
    product = as_dict(payload.get("product"))
    code = str(product.get("code") or "")
    articles = [a for a in as_list(product.get("articlesList")) if isinstance(a, dict) and a.get("code")]
    chosen = next((a for a in articles if str(a["code"]) == code), None) or (articles[0] if articles else {})
    own = _article(chosen, product, locale, stock) if chosen else {}
    category = as_dict(product.get("mainCategory"))
    seen, categories = set(), []
    for row in as_list(product.get("supercategories")):
        cat_code = clean(as_dict(row).get("code"))
        if cat_code and cat_code not in seen:
            seen.add(cat_code)
            categories.append({"name": clean(row.get("name")), "code": cat_code})
    colors = []
    for article in articles:
        row = own if article is chosen else _article(article, product, locale, stock)
        colors.append({**row, "is_selected": article is chosen})
    return {
        "id": code,
        "product_id": code[:7],
        "name": clean(product.get("name")),
        "link": refs.product_link(code, locale) if code else None,
        "brand": clean(chosen.get("brandName")),
        "description": multiline(product.get("description")),
        "color": own.get("color"),
        "price": own.get("price") or _record_price(product),
        "is_in_stock": own.get("is_in_stock"),
        "is_coming_soon": own.get("is_coming_soon"),
        "is_sold_in_stores": own.get("is_sold_in_stores"),
        "is_new_arrival": bool_or_none(product.get("newArrival")),
        "is_multipack": bool_or_none(product.get("multipack")),
        "labels": own.get("labels") or _texts(product.get("sellingAttributes")),
        "product_type": clean(product.get("presentationTypes")),
        "customer_group": clean(product.get("customerGroup")),
        "category": {"name": clean(category.get("name")), "code": clean(category.get("code"))},
        "categories": categories,
        "images": own.get("images") or [],
        "sizes": own.get("sizes") or [],
        "fits": _texts(product.get("fits")),
        "details": _collection(product.get("lengthCollection")) + _collection(product.get("styleCollection")),
        "materials": own.get("materials") or [],
        "recycled_materials": own.get("recycled_materials") or [],
        "material_details": own.get("material_details") or [],
        "care_instructions": own.get("care_instructions") or [],
        "ingredients": own.get("ingredients"),
        "pieces_count": own.get("pieces_count"),
        "weight": own.get("weight"),
        "warnings": own.get("warnings") or [],
        "country_of_production": own.get("country_of_production") or clean(product.get("productCountryOfProduction")),
        "style_with": own.get("style_with") or [],
        "attributes": _merged(_attributes(product, _PRODUCT_NAMED), own.get("attributes")),
        "colors": colors,
    }


def product_brief(payload, locale):
    """What the other endpoints need of an article answer: its id, name,
    link and one variant (the review service is keyed by a variant)."""
    product = as_dict(payload.get("product"))
    code = str(product.get("code") or "")
    articles = [a for a in as_list(product.get("articlesList")) if isinstance(a, dict)]
    chosen = next((a for a in articles if str(a.get("code")) == code), None)
    sku = None
    for article in ([chosen] if chosen else []) + articles:
        for variant in as_list(article.get("variantsList")):
            if isinstance(variant, dict) and refs.VARIANT_RE.match(str(variant.get("code") or "")):
                sku = str(variant["code"])
                break
        if sku:
            break
    return {"id": code, "product_id": code[:7], "name": clean(product.get("name")),
            "link": refs.product_link(code, locale) if code else None, "sku": sku}


# ---- products/suppliers --------------------------------------------------------------

def _workers(value):
    """'2501-3000' -> (2501, 3000); '5000+' -> (5000, None)."""
    numbers = [int(n) for n in re.findall(r"\d+", value or "")]
    if not numbers:
        return None, None
    return numbers[0], numbers[1] if len(numbers) > 1 else None


def parse_suppliers(payload):
    """The supplier call -> countries, each with its suppliers and their factories."""
    countries = []
    for country in as_list(payload.get("countries")):
        country = as_dict(country)
        suppliers = []
        for supplier in as_list(country.get("suppliers")):
            supplier = as_dict(supplier)
            factories = []
            for factory in as_list(supplier.get("factories")):
                factory = as_dict(factory)
                low, high = _workers(factory.get("workersNumber"))
                factories.append({
                    "id": clean(factory.get("id")),
                    "name": clean(factory.get("name")),
                    "address": clean(factory.get("address")),
                    "workers": clean(factory.get("workersNumber")),
                    "workers_min": low,
                    "workers_max": high,
                })
            suppliers.append({"id": clean(supplier.get("id")), "name": clean(supplier.get("name")),
                              "factories": factories})
        countries.append({"name": clean(country.get("name")), "suppliers": suppliers})
    return countries


# ---- products/reviews ----------------------------------------------------------------

def _review(row):
    fit = []
    for dimension in as_list(row.get("dimensions")):
        dimension = as_dict(dimension)
        name = clean(dimension.get("dimensionLabel"))
        answer = _texts(dimension.get("label"))
        if name and answer:
            fit.append({"name": name, "answer": answer[0]})
    return {
        "id": row.get("id"),
        "rating": to_int(row.get("rating")),
        "text": multiline(row.get("text")),
        "date": iso_utc(row.get("dateCreated")),
        "locale": (clean(row.get("locale")) or "").replace("_", "-") or None,
        "is_incentivized": bool_or_none(row.get("incentivized")),
        "fit": fit,
    }


def parse_reviews(payload, page, per_page):
    """A page of reviews -> the rating summary, the fit answers counted
    over every review, the rows and the pagination block."""
    rows = [r for r in as_list(payload.get("reviews")) if isinstance(r, dict)]
    filters = as_dict(payload.get("filters"))
    total = to_int(payload.get("total")) or 0
    item = as_dict(g(rows[0], "catalogItems", 0, default=None)) if rows else {}
    breakdown = {to_int(r.get("value")): to_int(r.get("count")) or 0
                 for r in as_list(filters.get("rating")) if isinstance(r, dict)}
    if not breakdown and isinstance(item.get("ratingBreakdown"), dict):
        breakdown = {to_int(k): to_int(v) or 0 for k, v in item["ratingBreakdown"].items()}
    rated = sum(breakdown.values()) if breakdown else None
    average = number(item.get("averageRating"))
    if average is None and rated:
        average = round(sum(stars * count for stars, count in breakdown.items() if stars) / rated, 1)   # as the site rounds it
    fit = []
    for dimension in as_list(filters.get("dimensions")):
        dimension = as_dict(dimension)
        name = clean(dimension.get("label") or dimension.get("name"))
        answers = [{"answer": clean(v.get("label")), "count": to_int(v.get("count")) or 0}
                   for v in as_list(dimension.get("values")) if isinstance(v, dict) and clean(v.get("label"))]
        if name:
            fit.append({"name": name, "answers": answers})
    return {
        "rating": {
            "average": average,
            "count": to_int(item.get("ratingCount")) if item else rated,
            "with_text_count": to_int(item.get("reviewCount")) if item else None,
            "breakdown": [{"stars": stars, "count": breakdown.get(stars, 0)} for stars in (5, 4, 3, 2, 1)] if breakdown else [],
        },
        "fit": fit,
        "reviews": [_review(r) for r in rows],
        "pagination": {"page": page, "items_per_page": per_page,
                       "total_pages": -(-total // per_page) if per_page else 0, "total_count": total},
    }


# ---- categories ----------------------------------------------------------------------

def tree_nodes(html):
    """The category tree a page of the market carries; None when the page
    has no page data or no tree."""
    data = next_data(html)
    nodes = g(data, "props", "pageProps", "headerData", "siteStructure", default=None)
    return nodes if isinstance(nodes, list) else None


def _node(node, locale):
    template = (node.get("targetTemplate") or "").rsplit("/", 1)[-1]
    kind = _TEMPLATE_KINDS.get(template, "group" if not node.get("path") else "page")
    page_id = refs.page_id_of(node.get("targetPath"), locale)
    return {
        "id": page_id if kind == "listing" else None,
        "name": clean(node.get("customTitle") or node.get("title") or node.get("groupTitle")),
        "link": refs.site_link(node.get("aliasPath") or node.get("path")),     # the alias is what the address bar shows
        "type": kind,
        "label": clean(node.get("markerText")),
        "children": parse_tree(node.get("children"), locale),
    }


def parse_tree(nodes, locale):
    """The site's navigation tree -> nested categories. A node without a
    name and a page (a bare grouping of the menu) gives its children to
    its parent."""
    out = []
    for node in as_list(nodes):
        if not isinstance(node, dict):
            continue
        row = _node(node, locale)
        if not row["name"] and not row["link"]:
            out.extend(row["children"])
        else:
            out.append(row)
    return out


def tree_index(nodes, locale):
    """{site path of a page or of its alias: page id} and the set of page
    ids, over every listing node of the raw tree."""
    by_path, page_ids = {}, set()

    def walk(items):
        for node in as_list(items):
            if not isinstance(node, dict):
                continue
            page_id = refs.page_id_of(node.get("targetPath"), locale)
            if page_id:
                page_ids.add(page_id)
                for key in ("path", "aliasPath"):
                    path = node.get(key)
                    if isinstance(path, str) and path:
                        by_path.setdefault(path.lower(), page_id)
            walk(node.get("children"))
    walk(nodes)
    return by_path, page_ids


def count_tree(tree):
    return sum(1 + count_tree(node["children"]) for node in tree)


def _first_node(tree, wanted):
    for node in tree:
        if wanted(node):
            return {k: v for k, v in node.items() if k != "children"}
        found = _first_node(node["children"], wanted)
        if found:
            return found
    return None


def find_in_tree(tree, page_id, link=None):
    """The parsed node with this page id (without its children), or None.
    A page the menu lists more than once has a node per entry, each with
    its own name and link: the entry at `link` when one is given and the
    tree has it, else the first."""
    found = _first_node(tree, lambda node: node["id"] == page_id and node["link"] == link) if link else None
    return found or _first_node(tree, lambda node: node["id"] == page_id)


# ---- stores --------------------------------------------------------------------------

def _hours(rows):
    out = []
    for row in as_list(rows):
        row = as_dict(row)
        day = to_int(row.get("day"))
        out.append({
            "day": _WEEKDAYS[day - 1] if day and 1 <= day <= 7 else clean(row.get("name")),
            "opens": clean(row.get("opens")),
            "closes": clean(row.get("closes")),
        })
    return out


def parse_store(store, origin=None):
    """One store of the locator. `origin` (lat, lng) adds the distance."""
    address = as_dict(store.get("address"))
    latitude, longitude = number(store.get("latitude")), number(store.get("longitude"))
    status = clean(store.get("status"))
    row = {
        "id": clean(store.get("storeCode")),
        "name": clean(store.get("name")),
        "brand": clean(store.get("brandName")),
        "status": status.lower() if status else None,
        "is_open_for_business": status.upper() == "OPEN" if status else None,
        "phone": clean(store.get("phone")),
        "address": {
            "street": clean(address.get("streetName1")),
            "street_2": clean(address.get("streetName2")),
            "city": clean(store.get("city")) or clean(address.get("postalAddress")),
            "postal_city": clean(address.get("postalAddress")),
            "state": clean(address.get("state")),
            "postal_code": clean(address.get("postCode")),
            "country": clean(store.get("country")),
            "country_code": clean(store.get("countryCode")),
        },
        "latitude": latitude,
        "longitude": longitude,
        "opening_hours": _hours(store.get("openingHours")),
        "opening_hour_exceptions": [{
            "date": clean(e.get("date")),
            "opens": clean(e.get("opens")),
            "closes": clean(e.get("closes")),
            "is_closed_all_day": bool_or_none(e.get("closedAllDay")),
        } for e in as_list(store.get("openingHourExceptions")) if isinstance(e, dict)],
        "departments": [{
            "name": clean(d.get("name")),
            "concepts": _texts([as_dict(c).get("name") for c in as_list(d.get("concepts"))]),
        } for d in as_list(store.get("departmentsWithConcepts")) if isinstance(d, dict) and clean(d.get("name"))],
        "campaigns": [{
            "name": clean(c.get("name")),
            "departments": _texts([as_dict(d).get("name") for d in as_list(c.get("departments"))]),
        } for c in as_list(store.get("campaignConcepts")) if isinstance(c, dict) and clean(c.get("name"))],
    }
    if origin is not None:
        distance = distance_km(origin[0], origin[1], latitude, longitude)
        row = {**{k: row[k] for k in ("id", "name")},
               "distance_km": round(distance, 2) if distance is not None else None,
               **{k: v for k, v in row.items() if k not in ("id", "name")}}
    return row


def parse_stores(rows, origin=None):
    stores = [parse_store(r, origin) for r in as_list(rows) if isinstance(r, dict)]
    if origin is not None:
        stores.sort(key=lambda s: (s["distance_km"] is None, s["distance_km"] or 0))
    return stores
