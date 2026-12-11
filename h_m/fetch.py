"""H&M transport: plain curl_cffi with chrome TLS on the JSON calls the
storefront's own pages make. No browser, no login, no token.

Four upstreams (every call below answered on 2026-12-10):

  the search service   https://api.hm.com/search-services/v1/<locale>
    search/resultpage?query&page&pageSize&sort&department&facets&rFacets
                  a result page with its filters. `touchPoint=desktop` is
                  required (422 without it); pageSize is capped at 72.
    listing/resultpage?pageId&categoryId&page&page-size&sort&facets&rFacets
                  a category's products. Both pageId and categoryId must
                  be sent; a page id the site knows decides, with an
                  unknown one the category code does. Note `page-size`
                  here, `pageSize` on the search.
    search/byids?ids=a|b|c
                  listing rows for up to 100 articles in one call; unknown
                  ids are left out.
    recos/product-page?productKey=<article>
                  the product page's recommendation lists.
    search/suggestions[?query]
                  completions of a text; without one, the popular and
                  trending searches.

  the product records  https://ofg.hm.com
    get-article-by-code/article/get-article-by-code/<market>/Online/<article>/<language>
                  one product in full, with every colour it comes in. An
                  unknown article answers HTTP 200 with
                  responseStatusCode "not-found"; an unknown market 500.
    pdh-availability/v1/product/<country>/availability/<7-digit product>
                  the variants (article + size) in stock, and the ones
                  with few pieces left.
    pdh-supplier/v1/supplier-details/articles/<article>
                  the suppliers and factories that make an article.
                  Unknown article: HTTP 400 with NOT_FOUND.

  the store locator    https://gateway.hapi.hmgroup.com/store-locator/v1/brand/hm/stores
    locale/en_US/country/<CC>          every store of a country
    locale/en_US/latitude/…/longitude/…/radiusinmeters/…
                  the stores around a point (at most 100)

  the site itself      https://www2.hm.com/<locale>
    reviews/rrs/reviews?sku=<variant>&limit&offset&sort&filter
                  a page of a product's reviews (limit at most 100), with
                  the rating counts
    customer-service/shopping-at-hm/store-locator.html
                  any page carries the market's category tree in its
                  __NEXT_DATA__; this one is small and served from the
                  site's cache

Two kinds of session. The first three upstreams answer the server's own
address: one session per request thread on the exit config.H_M_EXIT names.
www2.hm.com sits behind a bot check that lets an ADDRESS in or keeps it
out, whatever is sent: about 4 in 10 exits of config.H_M_WWW_EXIT pass,
one that passed keeps passing, and the site turns against it after about
30 calls. So a passing exit is found once (fresh exits are sent one probe
call until one answers) and kept in an identity_pool.Pool that every
thread shares; each thread rides it on a session of its own. A refusal
retires the exit and the next call finds another.

Failure taxonomy (scraper_errors, mapped to HTTP by route_glue):
  HMUpstreamError  transport failure / 5xx / unexpected body   retryable
  HMBlocked        403 / 429 / a challenge page                 retryable
  HMBadRequest     the site rejected the parameters (400, 422)  never retried
  HMNotFound       unknown article / product                    never retried
"""
import threading
import uuid

import config
import egress
import identity_pool
from h_m.refs import SITE
from scraper_errors import BadRequest, Blocked, NotFound, UpstreamError
from scraper_utils import retry, sessions

IMPERSONATE = "chrome"
API_TIMEOUT = 25
PAGE_TIMEOUT = 30
PROBE_TIMEOUT = 15

SEARCH_API = "https://api.hm.com/search-services/v1"
RECORDS_API = "https://ofg.hm.com"
STORES_API = "https://gateway.hapi.hmgroup.com/store-locator/v1/brand/hm/stores/locale/en_US"

TOUCH_POINT = "desktop"         # required by every search-service call (422 without it)
MAX_PAGE_SIZE = 72              # "maximum limit of page size is 72" (HTTP 422 above it)
MAX_BULK_IDS = 100              # 101 ids answer HTTP 400
MAX_REVIEWS_LIMIT = 100         # "Limit too large. Max is 100"
MAX_STORES_NEARBY = 100         # maxnumberofstores above 100 is served as 100
UNKNOWN_PAGE_ID = "/x"          # a page id the site does not know: the category code then decides
ANY_CATEGORY_ID = "x"           # a category code the site does not know: the page id then decides
PROBE_SKU = "9999999999999"     # a variant the review service does not know: it answers an empty list, in JSON
TREE_PAGES = ("customer-service/shopping-at-hm/store-locator.html", "index.html")
CHALLENGE_MARKERS = ("sec-cpt", "sec-if-cpt-container", "Access Denied")

# What the site's pages send with each kind of call (samples/calls of
# 2026-12-10); the session adds the browser's own user-agent, client hints,
# accept-encoding and the accept-language of its exit.
SEARCH_HEADERS = {
    "accept": "application/json",
    "content-type": "application/json",
    "origin": SITE,
    "referer": SITE + "/",
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-site",
    "priority": "u=1, i",
    "x-consent-value": "",
}
RECORDS_HEADERS = {
    "accept": "application/json",
    "origin": SITE,
    "referer": SITE + "/",
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-site",
    "priority": "u=1, i",
}
STORES_HEADERS = {
    "accept": "application/json",
    "origin": SITE,
    "referer": SITE + "/",
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "cross-site",
    "priority": "u=1, i",
}
REVIEWS_HEADERS = {
    "accept": "application/json",
    "content-type": "application/json",
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-origin",
    "priority": "u=1, i",
}
PAGE_HEADERS = {
    "accept": ("text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,"
               "*/*;q=0.8,application/signed-exchange;v=b3;q=0.7"),
    "sec-fetch-dest": "document",
    "sec-fetch-mode": "navigate",
    "sec-fetch-site": "none",
    "sec-fetch-user": "?1",
    "upgrade-insecure-requests": "1",
    "priority": "u=0, i",
}


class HMUpstreamError(UpstreamError):
    """Transport failure, 5xx or an unexpected payload — retryable."""


class HMBlocked(HMUpstreamError, Blocked):
    """403 / 429, or a challenge page where data was expected — retryable."""


class HMBadRequest(BadRequest):
    """The site rejected the parameters (HTTP 400 / 422) — never retried."""


class HMNotFound(NotFound):
    """No such article or product — never retried."""


# ---- sessions on the server's own exit -----------------------------------------------

# One curl session per request thread (a curl handle must not be shared
# across threads). It carries nothing but the visitor key the site's pages
# make up for themselves: a random UUID, sent as x-session-key and
# x-customer-key (any value answers, and so does none).
_local = threading.local()


def _new_session():
    sess = egress.exit_session(config.H_M_EXIT, impersonate=IMPERSONATE)
    sess.visitor_key = str(uuid.uuid4())
    return sess


def _session():
    return sessions.thread_session(_local, _new_session)


def _drop_session():
    """Close the thread's session so the retry rides a fresh connection / exit."""
    sessions.drop(_local)


def _retrying(fn):
    """fn() under the shared retry policy: only HMUpstreamError (Blocked
    included) is retried; NotFound and BadRequest surface at once."""
    return retry.run(fn, config, HMUpstreamError, lambda e: _drop_session())


def _visitor_headers(sess, headers, customer=False):
    key = getattr(sess, "visitor_key", None) or str(uuid.uuid4())
    out = {**headers, "x-session-key": key}
    if customer:
        out["x-customer-key"] = key
    return out


# ---- one request ---------------------------------------------------------------------

def _site_message(resp):
    """What the site says is wrong with a request: the search service's
    {"errors": {param: [{message}]}} / {"message"}, the stock call's
    {"statusMessage"}."""
    try:
        body = resp.json()
    except Exception:
        return ""
    if not isinstance(body, dict):
        return ""
    errors = body.get("errors")
    if isinstance(errors, dict):
        parts = []
        for name, problems in errors.items():
            for problem in problems if isinstance(problems, list) else []:
                if isinstance(problem, dict) and problem.get("message"):
                    parts.append(f"{name}: {problem['message']}")
        if parts:
            return "; ".join(parts)[:300]
    for key in ("statusMessage", "message", "error"):
        if isinstance(body.get(key), str) and body[key]:
            return body[key][:300]
    return ""


def _is_challenge(resp):
    """True for the bot check's own answers: its 403, and the small page
    that asks the browser to solve a challenge (HTTP 200 or 428)."""
    if resp.status_code in (403, 428, 429):
        return True
    if "json" in (resp.headers.get("content-type") or ""):
        return False
    head = resp.text[:6000]
    return any(marker in head for marker in CHALLENGE_MARKERS)


def _classify(resp, label, bad_request=(400, 422)):
    """A 200 passes. 400 / 422 -> BadRequest with the site's message;
    403 / 429 -> Blocked; anything else -> upstream error."""
    status = resp.status_code
    if status == 200:
        return
    if status in bad_request:
        raise HMBadRequest(_site_message(resp) or f"the site rejected {label}")
    if status in (401, 403, 428, 429):
        raise HMBlocked(f"HTTP {status} for {label}")
    raise HMUpstreamError(f"HTTP {status} for {label}")


def _json(resp, label, kind=dict):
    try:
        payload = resp.json()
    except Exception:
        raise HMBlocked(f"non-JSON answer for {label}: {resp.text[:120]!r}")
    if not isinstance(payload, kind):
        raise HMUpstreamError(f"unexpected payload for {label}: {resp.text[:120]!r}")
    return payload


def _get(url, params, headers, label, customer=False, timeout=API_TIMEOUT, read=None):
    """GET on the thread's own-exit session -> read(resp) (default: the
    JSON object of a 200)."""
    def once():
        sess = _session()
        try:
            resp = sess.get(url, params=params, headers=_visitor_headers(sess, headers, customer), timeout=timeout)
        except Exception as e:
            raise HMUpstreamError(f"request failed for {label}: {type(e).__name__}: {e}")
        if read is not None:
            return read(resp)
        _classify(resp, label)
        return _json(resp, label)
    return _retrying(once)


# ---- the search service --------------------------------------------------------------

def _search_api(locale, path, params, label):
    params = {**params, "touchPoint": TOUCH_POINT}
    return _get(f"{SEARCH_API}/{locale}/{path}", params, SEARCH_HEADERS, label, customer=True)


def _listing_filters(params, sort, facets, price_range):
    if sort:
        params["sort"] = sort
    if facets:
        params["facets"] = facets
    if price_range:
        params["rFacets"] = price_range
    return params


def fetch_search(locale, query, page=1, page_size=MAX_PAGE_SIZE, sort=None, department=None, facets=None,
                 price_range=None):
    """One search result page. `facets` and `price_range` are the site's
    own values (refs.facets_param, refs.price_range_param)."""
    params = {"pageSource": "search", "query": query, "page": page, "pageSize": min(page_size, MAX_PAGE_SIZE)}
    if department:
        params["department"] = department
    _listing_filters(params, sort, facets, price_range)
    payload = _search_api(locale, "search/resultpage", params, f"search {query!r}")
    if not isinstance(payload.get("searchHits"), dict):
        raise HMUpstreamError(f"search {query!r} answered no result: {str(payload)[:120]!r}")
    return payload


def fetch_listing(locale, page_id=None, category_code=None, page=1, page_size=MAX_PAGE_SIZE, sort=None,
                  facets=None, price_range=None):
    """One page of a category's products, by its page id or, without one,
    by a category code."""
    params = {"pageSource": "PLP", "page": page, "sort": sort or "RELEVANCE",
              "pageId": page_id or UNKNOWN_PAGE_ID, "page-size": min(page_size, MAX_PAGE_SIZE),
              "categoryId": category_code or ANY_CATEGORY_ID, "skipStockCheck": "false"}
    _listing_filters(params, None, facets, price_range)
    payload = _search_api(locale, "listing/resultpage", params, f"category {page_id or category_code}")
    if not isinstance(payload.get("plpList"), dict):
        raise HMUpstreamError(f"category {page_id or category_code} answered no listing: {str(payload)[:120]!r}")
    return payload


def fetch_by_ids(locale, articles):
    """Listing rows for up to 100 articles -> the raw rows the site knows
    (an unknown article is simply absent)."""
    params = {"ids": "|".join(articles[:MAX_BULK_IDS]), "pageSource": "pdp"}
    payload = _search_api(locale, "search/byids", params, f"articles {','.join(articles)[:60]}")
    rows = (payload.get("articles") or {}).get("productList")
    return rows if isinstance(rows, list) else []


def fetch_recommendations(locale, article):
    """The product page's recommendation lists (none for an unknown article)."""
    params = {"productKey": article, "pageSource": "pdp"}
    return _search_api(locale, "recos/product-page", params, f"recommendations {article}")


def fetch_suggestions(locale, query=None):
    """Completions of a text; without one, the popular and trending searches."""
    params = {"query": query} if query else {}
    return _search_api(locale, "search/suggestions", params, f"suggestions {query!r}")


# ---- the product records -------------------------------------------------------------

def fetch_article(market, language, article):
    """One product in full, with every colour. Unknown article -> NotFound."""
    url = f"{RECORDS_API}/get-article-by-code/article/get-article-by-code/{market}/Online/{article}/{language}"
    payload = _get(url, None, RECORDS_HEADERS, f"article {article}")
    status = str(payload.get("responseStatusCode") or "").lower()
    if status == "not-found":
        raise HMNotFound(f"article {article} not found")
    if not isinstance(payload.get("product"), dict):
        raise HMUpstreamError(f"article {article} answered no product: {str(payload)[:120]!r}")
    return payload


def fetch_availability(country, product):
    """The variants of a 7-digit product in stock: {"availability": [...],
    "fewPieceLeft": [...]}. A product the stock service does not know
    answers two empty lists."""
    url = f"{RECORDS_API}/pdh-availability/v1/product/{country}/availability/{product}"
    return _get(url, None, RECORDS_HEADERS, f"stock {product}")


def fetch_suppliers(article):
    """The suppliers and factories of an article. Unknown -> NotFound."""
    def read(resp):
        if resp.status_code == 400 and "NOT_FOUND" in resp.text[:200]:
            raise HMNotFound(f"no supplier record for article {article}")
        _classify(resp, f"suppliers {article}")
        return _json(resp, f"suppliers {article}")
    url = f"{RECORDS_API}/pdh-supplier/v1/supplier-details/articles/{article}"
    return _get(url, None, RECORDS_HEADERS, f"suppliers {article}", read=read)


# ---- the store locator ---------------------------------------------------------------

_STORE_PARAMS = {"_type": "json", "openinghours": "true", "campaigns": "true", "departments": "true",
                 "isopen": "true", "status": "true"}


def _stores(path, params, label):
    payload = _get(f"{STORES_API}/{path}", params, STORES_HEADERS, label)
    rows = payload.get("stores")
    if not isinstance(rows, list):
        raise HMUpstreamError(f"{label} answered no list: {str(payload)[:120]!r}")
    return rows


def fetch_stores(country):
    """Every store of a country (ISO code); none for a country without stores."""
    return _stores(f"country/{country.upper()}", dict(_STORE_PARAMS), f"stores {country}")


def fetch_stores_near(latitude, longitude, radius_m, limit=MAX_STORES_NEARBY):
    """The stores within `radius_m` metres of a point, at most 100."""
    params = {**_STORE_PARAMS, "maxnumberofstores": min(limit, MAX_STORES_NEARBY)}
    path = f"latitude/{latitude}/longitude/{longitude}/radiusinmeters/{int(radius_m)}"
    return _stores(path, params, f"stores near {latitude},{longitude}")


# ---- www2.hm.com: an exit the bot check lets in --------------------------------------

def _reviews_url(locale):
    return f"{SITE}/{locale}/reviews/rrs/reviews"


def _reviews_params(sku, limit, offset, sort, rating=None):
    return {"sort": sort, "filter": f"rating({rating})" if rating else "", "limit": min(limit, MAX_REVIEWS_LIMIT),
            "offset": offset, "includeFilters": "true", "includeRelated": "true", "suppressUserPII": "true",
            "sku": sku}


def _www_session(proxy):
    sess = egress.exit_session(proxy, impersonate=IMPERSONATE)
    sess.visitor_key = str(uuid.uuid4())
    return sess


def _exit_passes(proxy):
    """One probe call through `proxy`: True when the review service itself
    answers (any JSON), False for the bot check's refusal or a dead exit."""
    sess = None
    try:
        sess = _www_session(proxy)
        headers = _visitor_headers(sess, {**REVIEWS_HEADERS, "referer": f"{SITE}/en_us/index.html"})
        resp = sess.get(_reviews_url("en_us"), params=_reviews_params(PROBE_SKU, 1, 0, "dateCreated:desc"),
                        headers=headers, timeout=PROBE_TIMEOUT)
        return not _is_challenge(resp) and "json" in (resp.headers.get("content-type") or "")
    except Exception:
        return False
    finally:
        sessions.close_quietly(sess)


def _find_exit(key, hint):
    """The pool's mint: a fresh exit of config.H_M_WWW_EXIT that the site
    lets in. The own address (knob None / "direct") is not probed."""
    for _ in range(max(config.H_M_WWW_EXIT_TRIES, 1)):
        proxy = egress.exit_proxy(config.H_M_WWW_EXIT)
        if not proxy:
            return identity_pool.Identity(None)
        if _exit_passes(proxy):
            return identity_pool.Identity(proxy, exit=proxy)
    raise HMBlocked(f"www2.hm.com let in none of {config.H_M_WWW_EXIT_TRIES} {config.H_M_WWW_EXIT} exits")


# ONE passing exit for every thread (shared mode): found once, spent after
# H_M_WWW_EXIT_USES calls or H_M_WWW_EXIT_MAX_AGE seconds, replaced once
# when the site turns against it, however many threads met the refusal.
_www_exits = identity_pool.Pool(
    "h-m-www", _find_exit, budget=lambda: config.H_M_WWW_EXIT_USES, max_age=lambda: config.H_M_WWW_EXIT_MAX_AGE)

# Each thread's sessions on the shared exits, by proxy URL (the current
# one and the one before it).
_www_local = threading.local()
_WWW_SESSIONS_KEPT = 2


def _www_get(url, params, headers, label, timeout=API_TIMEOUT, read=None):
    """GET on www2.hm.com through the shared passing exit -> read(resp)
    (default: the response itself) of a call the bot check let through. A
    refusal retires the exit (once, whichever thread met it first), so the
    retry and every other thread move to the next one; an upstream error
    `read` raises (a 5xx of the service) is retried on the exit as it is."""
    def once():
        ident = _www_exits.get()
        store = sessions.thread_store(_www_local)
        key = ident.value or "direct"
        sess = sessions.keyed(store, key, lambda: _www_session(ident.value), _WWW_SESSIONS_KEPT)
        try:
            resp = sess.get(url, params=params, headers=_visitor_headers(sess, headers), timeout=timeout)
        except Exception as e:
            sessions.drop_keyed(store, key)
            _www_exits.retire(ident)
            raise HMUpstreamError(f"request failed for {label}: {type(e).__name__}: {e}")
        if _is_challenge(resp):
            sessions.drop_keyed(store, key)
            _www_exits.retire(ident)
            raise HMBlocked(f"HTTP {resp.status_code} for {label}: refused by the site's bot check")
        return resp if read is None else read(resp)
    return retry.run(once, config, HMUpstreamError, None)


def fetch_reviews(locale, sku, limit, offset, sort, rating=None, article=None):
    """One page of a product's reviews, with the rating counts. `sku` is a
    13-digit variant (any variant of the product answers the product's
    reviews); one the review service does not know answers no rows."""
    label = f"reviews {sku}"
    referer = f"{SITE}/{locale}/productpage.{article or sku[:10]}.html"
    def read(resp):
        if resp.status_code == 400 and "No catalog item" in resp.text[:300]:
            return {"reviews": [], "total": 0, "offset": offset, "limit": limit, "filters": {}}
        _classify(resp, label)
        return _json(resp, label)

    payload = _www_get(_reviews_url(locale), _reviews_params(sku, limit, offset, sort, rating),
                       {**REVIEWS_HEADERS, "referer": referer}, label, read=read)
    if not isinstance(payload.get("reviews"), list):
        raise HMUpstreamError(f"{label} answered no list: {str(payload)[:120]!r}")
    return payload


def _page_text(resp, label):
    if resp.status_code == 404:
        raise HMNotFound(f"{label} not found")
    if _is_challenge(resp):
        raise HMBlocked(f"HTTP {resp.status_code} for {label}: refused by the site's bot check")
    if resp.status_code != 200:
        raise HMUpstreamError(f"HTTP {resp.status_code} for {label}")
    if "__NEXT_DATA__" not in resp.text:
        raise HMUpstreamError(f"{label} carries no page data")
    return resp.text


def fetch_tree_page(locale):
    """The HTML of a small page of the market, whose __NEXT_DATA__ carries
    the category tree. The site serves these from its cache to the
    server's own address; when that is refused, the page is read through
    the exit the bot check lets in."""
    last = None
    for path in TREE_PAGES:
        url = f"{SITE}/{locale}/{path}"
        label = f"page /{locale}/{path}"
        sess = _session()
        try:
            resp = sess.get(url, headers=PAGE_HEADERS, timeout=PAGE_TIMEOUT)
            return _page_text(resp, label)
        except (HMUpstreamError, HMNotFound) as e:
            last = e
        except Exception as e:
            last = HMUpstreamError(f"request failed for {label}: {type(e).__name__}: {e}")
        _drop_session()
    for path in TREE_PAGES:
        label = f"page /{locale}/{path}"
        try:
            return _page_text(_www_get(f"{SITE}/{locale}/{path}", None, PAGE_HEADERS, label, timeout=PAGE_TIMEOUT), label)
        except (HMUpstreamError, HMNotFound) as e:
            last = e
    raise last if isinstance(last, HMUpstreamError) else HMUpstreamError(str(last))
