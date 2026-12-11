"""Marshmallow request schemas for every /h-m/* route.

ONE param per input (never a sibling `url` / `id` pair):

    product    an article code of 10 digits (1289801001) OR a www2.hm.com product link
    products   up to 100 of those, comma-separated
    category   a category id from categories/list (/men/shop-by-product/hoodies-and-sweatshirts),
               a category code (men_hoodiessweatshirts) OR a www2.hm.com category link
    location   "lat,lng" (stores/search)

Every product route takes `country` (one of the 41 markets, default us)
and `language` (for a market sold in more than one). The schemas hand the
endpoint the site's own `locale` for the pair ("ca" + "fr" -> "fr_ca");
when neither is given and `product` / `category` is a link, the link's own
market is used.

The listing routes (products/search, categories/products) share sort, the
price bounds, `color`, `size` and `filters` (comma-separated "filter:value"
refinements over the filters a result page returns). The site serves 72
products per page.
"""
from marshmallow import ValidationError, fields, post_load, pre_load, validates_schema

from h_m import refs
from schema_fields import (BaseSchema, ChoiceField, CountryCodeField, PageField, PositiveInt, Price, QueryField,
                           RefField, StrippedString)
from scraper_utils.schema import max_length as _max_length

PAGE_SIZE = 72              # the site's largest page (a larger pageSize answers HTTP 422)
MAX_PAGE = 1000             # the largest listing seen holds 24,125 products (336 pages); a page past the end is empty
REVIEWS_PAGE_SIZE = 100     # the review service's largest page ("Limit too large. Max is 100")
MAX_REVIEWS_PAGE = 1000
MAX_FILTERS = 10
MAX_RADIUS_KM = 5000        # the store locator answered a radius of 5,000 km
DEFAULT_RADIUS_KM = 50
MAX_STORES = 100            # the store locator serves at most 100 stores around a point

_COUNTRY_CHOICES = {**{code: code for code in refs.COUNTRIES}, **refs.COUNTRY_ALIASES}
_LANGUAGE_CHOICES = list(refs.LANGUAGES)


class ProductRefField(RefField):
    resolver = staticmethod(refs.resolve_product)


class ProductsRefField(RefField):
    """'1289801001, 1289801014, <link>' -> the article codes, in order, repeats dropped."""
    resolver = staticmethod(refs.resolve_products)


class CategoryRefField(RefField):
    resolver = staticmethod(refs.resolve_category)


class DefaultedChoice(ChoiceField):
    """A choice whose empty value means its default, as a missing one does
    (StrippedString hands back None for `?sort=`)."""

    def _deserialize(self, value, attr, data, **kwargs):
        value = super()._deserialize(value, attr, data, **kwargs)
        if value is None and isinstance(self.load_default, str):
            return self.load_default
        return value


class DefaultedCountry(CountryCodeField):
    """A country code whose empty value means its default, as a missing one
    does (StrippedString hands back None for `?country=`)."""

    def _deserialize(self, value, attr, data, **kwargs):
        value = super()._deserialize(value, attr, data, **kwargs)
        if value is None and isinstance(self.load_default, str):
            return self.load_default
        return value


class FilterListField(fields.Field):
    """'fits:Oversized, patterns:Checked' -> [(filter id, value id)] over
    the filters a result page returns (a filter's `id` and a value's `id`)."""

    def __init__(self, max_items=MAX_FILTERS, **kwargs):
        kwargs.setdefault("load_default", None)
        super().__init__(**kwargs)
        self.max_items = max_items

    def _deserialize(self, value, attr, data, **kwargs):
        pairs = []
        for raw in str(value).split(","):
            item = " ".join(raw.split())
            if not item:
                continue
            name, sep, val = item.partition(":")
            name, val = name.strip(), val.strip()
            if not sep or not name or not val:
                raise ValidationError(f"'{item}' must be filter:value (e.g. fits:Oversized).")
            if "|" in val or ":" in val:
                raise ValidationError(f"'{item}': a filter value cannot contain ':' or '|'.")
            if name in (refs.PRICE_FACET,):
                raise ValidationError("Use min_price and max_price for the price.")
            if (name, val) not in pairs:
                pairs.append((name, val))
        if not pairs:
            return None
        if len(pairs) > self.max_items:
            raise ValidationError(f"At most {self.max_items} filters.")
        return pairs


class RatingField(PositiveInt):
    """A star rating, 1 to 5."""

    def __init__(self, **kwargs):
        super().__init__(max_value=5, **kwargs)


class LocationField(StrippedString):
    """'40.7128,-74.0060' -> {"lat", "lng"}."""

    def __init__(self, **kwargs):
        kwargs.setdefault("required", True)
        super().__init__(**kwargs)

    def _deserialize(self, value, attr, data, **kwargs):
        value = super()._deserialize(value, attr, data, **kwargs)
        if value is None:
            return None
        parts = [p.strip() for p in value.split(",")]
        try:
            if len(parts) != 2:
                raise ValueError
            lat, lng = float(parts[0]), float(parts[1])
        except ValueError:
            raise ValidationError("Must be a latitude and a longitude, comma-separated (40.7128,-74.0060).")
        if not (-90 <= lat <= 90 and -180 <= lng <= 180):
            raise ValidationError("Latitude must be -90..90 and longitude -180..180.")
        return {"lat": lat, "lng": lng}


def _country_field():
    return ChoiceField(_COUNTRY_CHOICES, load_default=None,
                       metadata={"description": "the H&M market, a 2-letter country code (us, gb, de, fr, jp ...; "
                                                "eu = the Europe store; countries/list has all 41). Default us"})


def _language_field():
    return ChoiceField(_LANGUAGE_CHOICES, load_default=None,
                       metadata={"description": "language, for a market sold in several (ca: en, fr; ch: de, fr, it; "
                                                "be: nl, fr; fi: fi, sv; hk, mo, tw: en, zh). Default: the market's first"})


def _product_field():
    return ProductRefField(metadata={"description": "H&M article code of 10 digits (1289801001) or a www2.hm.com "
                                                    "product link"})


def _page_field():
    return PageField(max_page=MAX_PAGE, metadata={"description": "page number, from 1 (72 products per page)"})


def _sort_field():
    return DefaultedChoice(dict(refs.SORTS), load_default=refs.SORTS["relevance"],
                           metadata={"description": "relevance, newest, price_asc, price_desc or discount"})


class _MarketSchema(BaseSchema):
    """`country` + `language` -> `locale`. A product or category link
    names its own market when neither is given."""
    country = _country_field()
    language = _language_field()

    LINK_FIELDS = ()

    @pre_load
    def _market_of_link(self, data, **kwargs):
        data = dict(data)
        if data.get("country") or data.get("language"):
            return data
        for name in self.LINK_FIELDS:
            locale = refs.link_locale(str(data.get(name) or "").split(",", 1)[0])
            if locale:
                data["country"] = refs.MARKETS[locale]["country"]
                data["language"] = refs.MARKETS[locale]["language"]
                break
        return data

    @post_load
    def _locale(self, data, **kwargs):
        country, language = data.pop("country", None), data.pop("language", None)
        try:
            data["locale"] = refs.market_locale(country, language)
        except ValueError as e:
            raise ValidationError({"language": [str(e)]})
        return data


class _ListingSchema(_MarketSchema):
    page = _page_field()
    sort = _sort_field()
    min_price = Price(metadata={"description": "lowest price, in the market's currency"})
    max_price = Price(metadata={"description": "highest price, in the market's currency"})
    color = StrippedString(load_default=None, validate=_max_length(60),
                           metadata={"description": "colour: its name in the market's language (black, beige; "
                                                    "schwarz for de) or the value id of the colorWithNames filter "
                                                    "(black_000000)"})
    size = StrippedString(load_default=None, validate=_max_length(80),
                          metadata={"description": "size: its name (M, XL, 32, 2-4Y) or a value id of the sizes "
                                                   "filter (menswear;NO_FORMAT[SML];XL)"})
    filters = FilterListField(metadata={"description": "more refinements as filter:value, comma-separated, from "
                                                       "the `filters` a result page returns "
                                                       "(fits:Oversized,patterns:Checked,sale:true)"})

    @validates_schema
    def _price_bounds(self, data, **kwargs):
        low, high = data.get("min_price"), data.get("max_price")
        if low is not None and high is not None and low > high:
            raise ValidationError({"max_price": ["Must not be lower than min_price."]})


# ---- products ------------------------------------------------------------------------

class ProductsSearchSchema(_ListingSchema):
    query = QueryField(metadata={"description": "search text (shirt, linen dress); an article code finds that product"})
    department = DefaultedChoice(dict(refs.DEPARTMENTS), load_default=refs.DEPARTMENTS["all"],
                                 metadata={"description": "all, women, men, baby, kids, home, sport or sale"})


class ProductsDetailsSchema(_MarketSchema):
    LINK_FIELDS = ("product",)
    product = _product_field()


class ProductsBulkSchema(_MarketSchema):
    LINK_FIELDS = ("products",)
    products = ProductsRefField(metadata={"description": "up to 100 article codes or product links, comma-separated"})


class ProductsReviewsSchema(_MarketSchema):
    LINK_FIELDS = ("product",)
    product = _product_field()
    page = PageField(max_page=MAX_REVIEWS_PAGE, metadata={"description": "page number, from 1 (100 reviews per page)"})
    sort = DefaultedChoice(dict(refs.REVIEW_SORTS), load_default=refs.REVIEW_SORTS["relevant"],
                           metadata={"description": "relevant (the site's default), newest, oldest, rating_desc "
                                                    "or rating_asc"})
    rating = RatingField(metadata={"description": "only reviews with this star rating, 1 to 5"})


class ProductsSimilarSchema(_MarketSchema):
    LINK_FIELDS = ("product",)
    product = _product_field()


class ProductsSuggestionsSchema(_MarketSchema):
    query = StrippedString(load_default=None, validate=_max_length(100),
                           metadata={"description": "the text typed so far (shi); without it, the popular and "
                                                    "trending searches"})


class ProductsSuppliersSchema(BaseSchema):
    product = _product_field()


# ---- categories ----------------------------------------------------------------------

class CategoriesListSchema(_MarketSchema):
    pass


class CategoriesProductsSchema(_ListingSchema):
    LINK_FIELDS = ("category",)
    category = CategoryRefField(metadata={"description": "category id from categories/list "
                                                         "(/men/shop-by-product/hoodies-and-sweatshirts), a "
                                                         "category code (men_hoodiessweatshirts) or a www2.hm.com "
                                                         "category link"})


# ---- stores and countries ------------------------------------------------------------

class StoresListSchema(BaseSchema):
    country = DefaultedCountry(load_default="US",
                               metadata={"description": "2-letter country code of the stores (US, GB, DE ...). "
                                                        "Default US"})


class StoresSearchSchema(BaseSchema):
    location = LocationField(metadata={"description": "latitude and longitude, comma-separated (40.7128,-74.0060)"})
    radius_km = PositiveInt(max_value=MAX_RADIUS_KM, load_default=DEFAULT_RADIUS_KM,
                            metadata={"description": "search radius in kilometres, up to 5000. Default 50"})
    limit = PositiveInt(max_value=MAX_STORES, load_default=MAX_STORES,
                        metadata={"description": "stores returned, nearest first, up to 100. Default 100"})


class CountriesListSchema(BaseSchema):
    pass
