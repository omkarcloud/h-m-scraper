"""Cache TTL per /h-m/* surface (cache.py, keyed on the validated params)."""
from datetime import timedelta

# products/search, categories/products: prices change with a sale's start
# and end (days), the stock flags on the rows through the day
LISTING_CACHE = timedelta(hours=1)
# products/details: the article record plus the stock of every size,
# which moves through the day
PRODUCT_CACHE = timedelta(minutes=30)
# what products/reviews and products/similar need of an article (name,
# link, one variant): none of it changes while the article is sold
ARTICLE_BRIEF_CACHE = timedelta(hours=24)
# products/bulk: the same rows as a listing, asked by id
BULK_CACHE = timedelta(hours=1)
# products/similar: recommendation lists are rebuilt by the site about daily
SIMILAR_CACHE = timedelta(hours=6)
# products/suggestions: completions follow the catalog; the popular and
# trending lists follow the season's campaigns
SUGGESTIONS_CACHE = timedelta(hours=6)
# products/reviews pages: a product gains a review every few days at most,
# and each fresh page costs one of the ~30 calls an exit is good for
REVIEWS_CACHE = timedelta(hours=12)
# products/suppliers: the factory list of an article is set when it is made
SUPPLIERS_CACHE = timedelta(days=7)
# the category tree of a market: moves with merchandising changes (weekly campaigns)
CATEGORIES_CACHE = timedelta(hours=24)
# stores: opening hours and holiday exceptions change rarely
STORES_CACHE = timedelta(hours=12)
