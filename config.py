"""Configuration for the H&M Scraper. Everything can be set with an environment
variable; the defaults work out of the box.

    PORT        port the API listens on (default 8000)
    H_M_PROXY   proxy URL for every request, e.g. http://user:pass@host:port
                (default: none, requests go out from your own connection).
                No proxy is needed: H&M answers your own connection. Only on a
                cloud server, where H&M's bot protection can refuse the reviews,
                set it to a datacenter proxy.
    CACHE       0 fetches anew on every call (default 1: an answer is kept in memory for
                a while)

Everything else below is a plain constant with a working default.
"""
import os

PORT = int(os.environ.get("PORT", "8000"))

H_M_PROXY = os.environ.get("H_M_PROXY") or None


# ---- what the code reads off config: defaults for a direct run ----
CACHE_ENABLED = os.environ.get("CACHE", "1").lower() not in ("0", "false", "no", "off")   # answers kept in memory for a while (cache.py)
H_M_EXIT = H_M_PROXY      # the exit every session leaves through: your proxy, or direct
H_M_WWW_EXIT = H_M_PROXY      # the service's 'datacenter:kr' exit: in a direct run, your proxy, or direct
H_M_WWW_EXIT_MAX_AGE = 420
H_M_WWW_EXIT_TRIES = 10 if H_M_PROXY else 1      # tries of a refused request: behind a rotating proxy the next one leaves from another address
H_M_WWW_EXIT_USES = 25
MAX_RETRIES = 3
RETRY_BACKOFF = 2
