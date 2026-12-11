"""Offline tests for the H&M transport: what goes out with each kind of
call, the error taxonomy, the retry on a fresh session, and the shared
exit www2.hm.com lets in (found once, kept for every thread, replaced once
when the site turns against it). Fake sessions, no network.

    python -m pytest h_m/test_fetch.py -q
"""
import json
import os
import re
import sys
import threading

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: E402
from h_m import fetch  # noqa: E402

UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
DENIED = "<HTML><HEAD><TITLE>Access Denied</TITLE></HEAD><BODY>You don't have permission</BODY></HTML>"
CHALLENGE = '<html><body><div id="sec-if-cpt-container"></div><script src="/x/sec-cpt.js"></script></body></html>'


class _Resp:
    def __init__(self, status=200, text='{"ok": true}', content_type="application/json"):
        self.status_code, self.text = status, text
        self.headers = {"content-type": content_type}

    def json(self):
        return json.loads(self.text)


def _html(status, text):
    return _Resp(status, text, "text/html")


class _Session:
    """Answers from a queue (the last answer repeats) and records what was sent."""

    def __init__(self, *answers, proxy=None):
        self.answers, self.calls, self.proxy, self.closed = list(answers), [], proxy, False
        self.visitor_key = "11111111-2222-4333-8444-555555555555"

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append({"url": url, "params": params, "headers": headers})
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        return answer

    def close(self):
        self.closed = True


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(config, "MAX_RETRIES", 3)
    monkeypatch.setattr(config, "RETRY_BACKOFF", 0)
    fetch._www_exits.reset()
    fetch._www_local.__dict__.clear()
    yield
    fetch._www_exits.reset()
    fetch._www_local.__dict__.clear()


def _use(monkeypatch, *answers):
    """Every own-exit call of the test goes to one fake session; `drops` counts the retries' fresh sessions."""
    sess = _Session(*answers)
    sess.drops = 0

    def drop():
        sess.drops += 1
    monkeypatch.setattr(fetch, "_session", lambda: sess)
    monkeypatch.setattr(fetch, "_drop_session", drop)
    return sess


# ---- what goes out -------------------------------------------------------------------

def test_search_call(monkeypatch):
    sess = _use(monkeypatch, _Resp(text='{"searchHits": {"productList": []}}'))
    fetch.fetch_search("en_gb", "linen shirt", page=2, sort="NEWEST_FIRST", department="men_all",
                       facets="fits:Oversized", price_range="priceRange:10|20")
    call = sess.calls[0]
    assert call["url"] == "https://api.hm.com/search-services/v1/en_gb/search/resultpage"
    assert call["params"] == {"pageSource": "search", "query": "linen shirt", "page": 2, "pageSize": 72,
                              "department": "men_all", "sort": "NEWEST_FIRST", "facets": "fits:Oversized",
                              "rFacets": "priceRange:10|20", "touchPoint": "desktop"}
    headers = call["headers"]
    assert headers["accept"] == "application/json" and headers["origin"] == "https://www2.hm.com"
    assert headers["referer"] == "https://www2.hm.com/" and headers["sec-fetch-site"] == "same-site"
    assert headers["x-session-key"] == headers["x-customer-key"] == sess.visitor_key
    assert headers["x-consent-value"] == ""
    assert not {"user-agent", "accept-language", "cookie"} & set(headers)       # the session's own


def test_search_page_size_is_capped_at_the_sites_limit(monkeypatch):
    sess = _use(monkeypatch, _Resp(text='{"searchHits": {}}'))
    fetch.fetch_search("en_us", "shirt", page_size=500)
    assert sess.calls[0]["params"]["pageSize"] == 72
    fetch.fetch_search("en_us", "shirt", page_size=1)
    assert sess.calls[1]["params"]["pageSize"] == 1
    assert "sort" not in sess.calls[1]["params"] and "facets" not in sess.calls[1]["params"]


def test_listing_call_by_page_id_and_by_code(monkeypatch):
    sess = _use(monkeypatch, _Resp(text='{"plpList": {"productList": []}}'))
    fetch.fetch_listing("en_us", page_id="/men/sale/view-all", page=3, sort="DISCOUNT", facets="sale:true")
    assert sess.calls[0]["url"] == "https://api.hm.com/search-services/v1/en_us/listing/resultpage"
    assert sess.calls[0]["params"] == {
        "pageSource": "PLP", "page": 3, "sort": "DISCOUNT", "pageId": "/men/sale/view-all", "page-size": 72,
        "categoryId": "x", "skipStockCheck": "false", "facets": "sale:true", "touchPoint": "desktop"}
    fetch.fetch_listing("en_us", category_code="men_hoodiessweatshirts")
    params = sess.calls[1]["params"]
    assert params["pageId"] == "/x" and params["categoryId"] == "men_hoodiessweatshirts"
    assert params["sort"] == "RELEVANCE" and "pageSize" not in params


def test_by_ids_recommendations_and_suggestions(monkeypatch):
    sess = _use(monkeypatch, _Resp(text='{"articles": {"productList": [{"id": "1"}]}}'))
    assert fetch.fetch_by_ids("en_us", ["1289801001", "1289801014"]) == [{"id": "1"}]
    assert sess.calls[0]["url"].endswith("/en_us/search/byids")
    assert sess.calls[0]["params"] == {"ids": "1289801001|1289801014", "pageSource": "pdp", "touchPoint": "desktop"}
    fetch.fetch_recommendations("de_de", "1289801001")
    assert sess.calls[1]["url"].endswith("/de_de/recos/product-page")
    assert sess.calls[1]["params"] == {"productKey": "1289801001", "pageSource": "pdp", "touchPoint": "desktop"}
    fetch.fetch_suggestions("en_us", "shi")
    assert sess.calls[2]["params"] == {"query": "shi", "touchPoint": "desktop"}
    fetch.fetch_suggestions("en_us")
    assert sess.calls[3]["params"] == {"touchPoint": "desktop"}


def test_by_ids_answers_no_rows_for_a_payload_without_them(monkeypatch):
    _use(monkeypatch, _Resp(text='{"articles": {"numberOfHits": 0}}'))
    assert fetch.fetch_by_ids("en_us", ["9999999999"]) == []


def test_record_calls(monkeypatch):
    sess = _use(monkeypatch, _Resp(text='{"responseStatusCode": "ok", "product": {"code": "1289801001"}}'))
    fetch.fetch_article("hm-greatbritain", "en", "1289801001")
    assert sess.calls[0]["url"] == ("https://ofg.hm.com/get-article-by-code/article/get-article-by-code/"
                                    "hm-greatbritain/Online/1289801001/en")
    headers = sess.calls[0]["headers"]
    assert headers["x-session-key"] == sess.visitor_key and "x-customer-key" not in headers
    assert "content-type" not in headers and headers["origin"] == "https://www2.hm.com"
    sess.answers = [_Resp(text='{"availability": [], "fewPieceLeft": []}')]
    assert fetch.fetch_availability("asia3", "1306756") == {"availability": [], "fewPieceLeft": []}
    assert sess.calls[1]["url"] == "https://ofg.hm.com/pdh-availability/v1/product/asia3/availability/1306756"
    sess.answers = [_Resp(text='{"responseStatusCode": "OK", "countries": []}')]
    fetch.fetch_suppliers("1289801001")
    assert sess.calls[2]["url"] == "https://ofg.hm.com/pdh-supplier/v1/supplier-details/articles/1289801001"


def test_store_calls(monkeypatch):
    sess = _use(monkeypatch, _Resp(text='{"stores": [{"storeCode": "US0715"}]}'))
    assert fetch.fetch_stores("gb") == [{"storeCode": "US0715"}]
    assert sess.calls[0]["url"].endswith("/store-locator/v1/brand/hm/stores/locale/en_US/country/GB")
    assert sess.calls[0]["params"] == {"_type": "json", "openinghours": "true", "campaigns": "true",
                                       "departments": "true", "isopen": "true", "status": "true"}
    fetch.fetch_stores_near(40.7128, -74.006, 10000, 500)
    assert sess.calls[1]["url"].endswith("/locale/en_US/latitude/40.7128/longitude/-74.006/radiusinmeters/10000")
    assert sess.calls[1]["params"]["maxnumberofstores"] == 100


# ---- the error taxonomy --------------------------------------------------------------

def test_unknown_article_is_not_found_and_not_retried(monkeypatch):
    sess = _use(monkeypatch, _Resp(text='{"responseStatusCode":"not-found","responseDescription":"x"}'))
    with pytest.raises(fetch.HMNotFound) as e:
        fetch.fetch_article("hm-us", "en", "9999999999")
    assert "9999999999" in str(e.value) and len(sess.calls) == 1 and sess.drops == 0


def test_unknown_supplier_record_is_not_found(monkeypatch):
    sess = _use(monkeypatch, _Resp(400, '{"responseStatusCode":"NOT_FOUND"}'))
    with pytest.raises(fetch.HMNotFound):
        fetch.fetch_suppliers("9999999999")
    assert len(sess.calls) == 1


def test_a_rejected_param_is_a_bad_request_with_the_sites_words(monkeypatch):
    body = ('{"status":422,"error":"Unprocessable Entity","message":"Validation error",'
            '"errors":{"ids":[{"code":"pattern","message":"must match digits"}]}}')
    sess = _use(monkeypatch, _Resp(422, body))
    with pytest.raises(fetch.HMBadRequest) as e:
        fetch.fetch_by_ids("en_us", ["abc"])
    assert str(e.value) == "ids: must match digits" and len(sess.calls) == 1
    sess.answers = [_Resp(400, '{"status":400,"error":"Bad Request"}')]
    with pytest.raises(fetch.HMBadRequest) as e:
        fetch.fetch_search("en_us", "shirt", facets="nosuch:x")
    assert str(e.value) == "Bad Request"
    sess.answers = [_Resp(400, '{"statusCode":"400","statusMessage":"Invalid countryCode"}')]
    with pytest.raises(fetch.HMBadRequest) as e:
        fetch.fetch_availability("xx", "1289801")
    assert str(e.value) == "Invalid countryCode"


def test_a_refusal_is_retried_on_a_fresh_session(monkeypatch):
    sess = _use(monkeypatch, _html(403, DENIED), _Resp(503, "busy", "text/plain"),
                _Resp(text='{"searchHits": {"productList": []}}'))
    assert fetch.fetch_search("en_us", "shirt") == {"searchHits": {"productList": []}}
    assert len(sess.calls) == 3 and sess.drops == 2


def test_a_refusal_that_stays_is_blocked(monkeypatch):
    sess = _use(monkeypatch, _html(403, DENIED))
    with pytest.raises(fetch.HMBlocked):
        fetch.fetch_search("en_us", "shirt")
    assert len(sess.calls) == 3 and sess.drops == 3


def test_a_page_where_json_was_expected_is_blocked(monkeypatch):
    _use(monkeypatch, _html(200, "<html>maintenance</html>"))
    with pytest.raises(fetch.HMBlocked):
        fetch.fetch_stores("US")


def test_unexpected_payloads_and_transport_failures_are_upstream_errors(monkeypatch):
    sess = _use(monkeypatch, _Resp(text='{"unexpected": true}'))
    for call in (lambda: fetch.fetch_search("en_us", "shirt"), lambda: fetch.fetch_listing("en_us", page_id="/men"),
                 lambda: fetch.fetch_article("hm-us", "en", "1289801001"), lambda: fetch.fetch_stores("US")):
        with pytest.raises(fetch.HMUpstreamError) as e:
            call()
        assert not isinstance(e.value, fetch.HMBlocked)
    sess.answers = [ConnectionError("reset")]
    with pytest.raises(fetch.HMUpstreamError) as e:
        fetch.fetch_suggestions("en_us", "shi")
    assert "ConnectionError" in str(e.value)


def test_challenge_detection():
    assert fetch._is_challenge(_html(403, DENIED)) and fetch._is_challenge(_html(200, CHALLENGE))
    assert fetch._is_challenge(_html(428, "")) and fetch._is_challenge(_Resp(429, "{}"))
    assert not fetch._is_challenge(_Resp(200, '{"reviews": []}'))
    assert not fetch._is_challenge(_Resp(400, '{"message": "No catalog item found"}'))
    assert not fetch._is_challenge(_html(200, "<html><script id=\"__NEXT_DATA__\">{}</script></html>"))


# ---- www2.hm.com: the shared exit ----------------------------------------------------

@pytest.fixture
def exits(monkeypatch):
    """Fake proxy exits. `Exits.passing` names the proxies the site lets in;
    `Exits.answers` what a let-in exit answers a real call with (a queue per proxy)."""
    class Exits:
        handed, sessions, passing, answers = [], [], set(), {}

    def exit_proxy(knob):
        if knob in (None, "direct"):
            return None
        Exits.handed.append(f"http://exit-{len(Exits.handed) + 1}")
        return Exits.handed[-1]

    class Sess(_Session):
        def get(self, url, params=None, headers=None, timeout=None):
            self.calls.append({"url": url, "params": params, "headers": headers})
            if self.proxy is not None and self.proxy not in Exits.passing:
                return _html(403, DENIED)
            if (params or {}).get("sku") == fetch.PROBE_SKU:
                return _Resp(text='{"reviews":[],"offset":0,"limit":1,"total":0,"filters":[]}')
            queue = Exits.answers.get(self.proxy) or [_Resp(text='{"reviews": [], "total": 0}')]
            return queue.pop(0) if len(queue) > 1 else queue[0]

    def exit_session(proxy, impersonate="chrome"):
        sess = Sess(proxy=proxy)
        Exits.sessions.append(sess)
        return sess

    Exits.handed, Exits.sessions, Exits.passing, Exits.answers = [], [], set(), {}
    monkeypatch.setattr(fetch.egress, "exit_proxy", exit_proxy)
    monkeypatch.setattr(fetch.egress, "exit_session", exit_session)
    monkeypatch.setattr(config, "H_M_WWW_EXIT", "datacenter:kr")
    monkeypatch.setattr(config, "H_M_WWW_EXIT_TRIES", 5)
    monkeypatch.setattr(config, "H_M_WWW_EXIT_USES", 25)
    monkeypatch.setattr(config, "H_M_WWW_EXIT_MAX_AGE", 420)
    return Exits


def _real_calls(exits):
    return [(s.proxy, c) for s in exits.sessions for c in s.calls if (c["params"] or {}).get("sku") != fetch.PROBE_SKU]


def test_exits_are_tried_until_one_is_let_in(exits):
    exits.passing = {"http://exit-3"}
    payload = fetch.fetch_reviews("en_us", "1289801001009", 100, 0, "textLength:desc", article="1289801001")
    assert payload == {"reviews": [], "total": 0}
    assert exits.handed == ["http://exit-1", "http://exit-2", "http://exit-3"]
    assert [proxy for proxy, _ in _real_calls(exits)] == ["http://exit-3"]
    probes = [s for s in exits.sessions if any((c["params"] or {}).get("sku") == fetch.PROBE_SKU for c in s.calls)]
    assert len(probes) == 3 and all(s.closed for s in probes)       # a probe session is not kept


def test_reviews_call(exits):
    exits.passing = {"http://exit-1"}
    fetch.fetch_reviews("en_gb", "1289801001009", 100, 200, "dateCreated:desc", rating=4, article="1289801001")
    _, call = _real_calls(exits)[0]
    assert call["url"] == "https://www2.hm.com/en_gb/reviews/rrs/reviews"
    assert call["params"] == {"sort": "dateCreated:desc", "filter": "rating(4)", "limit": 100, "offset": 200,
                              "includeFilters": "true", "includeRelated": "true", "suppressUserPII": "true",
                              "sku": "1289801001009"}
    headers = call["headers"]
    assert headers["referer"] == "https://www2.hm.com/en_gb/productpage.1289801001.html"
    assert headers["sec-fetch-site"] == "same-origin" and UUID_RE.match(headers["x-session-key"])
    assert "x-customer-key" not in headers and "cookie" not in headers
    fetch.fetch_reviews("en_gb", "1289801001009", 500, 0, "textLength:desc")
    assert _real_calls(exits)[1][1]["params"]["limit"] == 100 and _real_calls(exits)[1][1]["params"]["filter"] == ""


def test_one_exit_serves_every_call_and_every_thread(exits):
    exits.passing = {"http://exit-1"}
    for _ in range(4):
        fetch.fetch_reviews("en_us", "1289801001009", 100, 0, "textLength:desc")
    threads = [threading.Thread(target=fetch.fetch_reviews, args=("en_us", "1289801001009", 100, 0, "textLength:desc"))
               for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert exits.handed == ["http://exit-1"]                        # found once
    assert len(_real_calls(exits)) == 10
    assert {proxy for proxy, _ in _real_calls(exits)} == {"http://exit-1"}
    assert len([s for s in exits.sessions if s.calls and not s.closed]) == 7    # a session per thread on the one exit


def test_a_refused_exit_is_retired_and_the_call_moves_on(exits):
    exits.passing = {"http://exit-1", "http://exit-2"}
    exits.answers["http://exit-1"] = [_Resp(text='{"reviews": [], "total": 1}'), _html(403, DENIED)]
    assert fetch.fetch_reviews("en_us", "1289801001009", 100, 0, "textLength:desc")["total"] == 1
    assert fetch.fetch_reviews("en_us", "1289801001009", 100, 0, "textLength:desc")["total"] == 0
    assert exits.handed == ["http://exit-1", "http://exit-2"]
    assert [proxy for proxy, _ in _real_calls(exits)] == ["http://exit-1", "http://exit-1", "http://exit-2"]
    first = next(s for s in exits.sessions if s.proxy == "http://exit-1" and len(s.calls) == 2)
    assert first.closed                                             # the refused exit's session is dropped
    assert fetch.fetch_reviews("en_us", "1289801001009", 100, 0, "textLength:desc")["total"] == 0
    assert exits.handed == ["http://exit-1", "http://exit-2"]       # the next call stays on the new exit


def test_a_challenge_page_retires_the_exit_too(exits):
    exits.passing = {"http://exit-1", "http://exit-2"}
    exits.answers["http://exit-1"] = [_html(200, CHALLENGE)]
    assert fetch.fetch_reviews("en_us", "1289801001009", 100, 0, "textLength:desc")["total"] == 0
    assert [proxy for proxy, _ in _real_calls(exits)] == ["http://exit-1", "http://exit-2"]


def test_an_exit_is_spent_after_its_allowance(exits, monkeypatch):
    monkeypatch.setattr(config, "H_M_WWW_EXIT_USES", 3)
    exits.passing = {"http://exit-1", "http://exit-2"}
    for _ in range(4):
        fetch.fetch_reviews("en_us", "1289801001009", 100, 0, "textLength:desc")
    assert [proxy for proxy, _ in _real_calls(exits)] == ["http://exit-1"] * 3 + ["http://exit-2"]


def test_no_exit_let_in_is_blocked(exits):
    exits.passing = set()
    with pytest.raises(fetch.HMBlocked) as e:
        fetch.fetch_reviews("en_us", "1289801001009", 100, 0, "textLength:desc")
    assert "let in none of 5" in str(e.value)
    assert len(exits.handed) == 15 and _real_calls(exits) == []     # 5 exits per try, 3 tries


def test_the_own_address_is_not_probed(exits, monkeypatch):
    monkeypatch.setattr(config, "H_M_WWW_EXIT", "direct")
    fetch.fetch_reviews("en_us", "1289801001009", 100, 0, "textLength:desc")
    assert exits.handed == [] and len(exits.sessions) == 1 and exits.sessions[0].proxy is None


def test_a_variant_the_review_service_does_not_know_has_no_reviews(exits):
    exits.passing = {"http://exit-1"}
    exits.answers["http://exit-1"] = [_Resp(400, '{"message": "No catalog item found for sku"}')]
    payload = fetch.fetch_reviews("en_us", "1289801001009", 100, 0, "textLength:desc")
    assert payload["reviews"] == [] and payload["total"] == 0
    assert exits.handed == ["http://exit-1"]                        # an answer of the service, not a refusal


def test_review_service_errors(exits):
    exits.passing = {"http://exit-1"}
    exits.answers["http://exit-1"] = [_Resp(400, '{"message": "Limit too large. Max is 100"}')]
    with pytest.raises(fetch.HMBadRequest) as e:
        fetch.fetch_reviews("en_us", "1289801001009", 100, 0, "textLength:desc")
    assert "Limit too large" in str(e.value)
    exits.answers["http://exit-1"] = [_Resp(text='{"unexpected": 1}')]
    with pytest.raises(fetch.HMUpstreamError):
        fetch.fetch_reviews("en_us", "1289801001009", 100, 0, "textLength:desc")


def test_a_failure_of_the_review_service_is_retried_on_the_same_exit(exits):
    exits.passing = {"http://exit-1"}
    exits.answers["http://exit-1"] = [_Resp(503, "busy", "text/plain"), _Resp(text='{"reviews": [], "total": 3}')]
    assert fetch.fetch_reviews("en_us", "1289801001009", 100, 0, "textLength:desc")["total"] == 3
    assert exits.handed == ["http://exit-1"] and len(_real_calls(exits)) == 2       # not a refusal: the exit stays
    exits.answers["http://exit-1"] = [_Resp(503, "busy", "text/plain")]
    with pytest.raises(fetch.HMUpstreamError) as e:
        fetch.fetch_reviews("en_us", "1289801001009", 100, 0, "textLength:desc")
    assert "HTTP 503" in str(e.value) and not isinstance(e.value, fetch.HMBlocked)
    assert exits.handed == ["http://exit-1"] and len(_real_calls(exits)) == 5


# ---- the category tree page ----------------------------------------------------------

TREE_HTML = '<html><script id="__NEXT_DATA__" type="application/json">{"props": {}}</script></html>'


def test_tree_page_comes_from_the_own_address_when_it_answers(exits, monkeypatch):
    sess = _use(monkeypatch, _html(200, TREE_HTML))
    assert fetch.fetch_tree_page("en_gb") == TREE_HTML
    assert sess.calls[0]["url"] == "https://www2.hm.com/en_gb/customer-service/shopping-at-hm/store-locator.html"
    headers = sess.calls[0]["headers"]
    assert headers["sec-fetch-mode"] == "navigate" and headers["sec-fetch-dest"] == "document"
    assert "x-session-key" not in headers and "origin" not in headers
    assert exits.handed == []


def test_tree_page_falls_back_to_the_other_page_then_to_the_shared_exit(exits, monkeypatch):
    sess = _use(monkeypatch, _html(403, DENIED), _html(200, TREE_HTML))
    assert fetch.fetch_tree_page("en_us") == TREE_HTML
    assert [c["url"].rsplit("/", 1)[-1] for c in sess.calls] == ["store-locator.html", "index.html"]
    assert exits.handed == []

    sess = _use(monkeypatch, _html(403, DENIED))
    exits.passing = {"http://exit-1"}
    exits.answers["http://exit-1"] = [_html(200, TREE_HTML)]
    assert fetch.fetch_tree_page("en_us") == TREE_HTML
    assert len(sess.calls) == 2 and exits.handed == ["http://exit-1"]
    proxy, call = _real_calls(exits)[0]
    assert proxy == "http://exit-1" and call["url"].endswith("/en_us/customer-service/shopping-at-hm/store-locator.html")


def test_tree_page_refused_everywhere_is_blocked(exits, monkeypatch):
    _use(monkeypatch, _html(403, DENIED))
    exits.passing = set()
    with pytest.raises(fetch.HMUpstreamError):
        fetch.fetch_tree_page("en_us")
