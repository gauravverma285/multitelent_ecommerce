"""Small, dependency-free load test for the public storefront API.

Usage:
    python scripts/loadtest.py --base http://127.0.0.1:8000 --host demo.localhost \
        --concurrency 8 --seconds 20

Each worker thread loops over the storefront's hottest reads (bootstrap, catalog list, a product
page, categories) and records latency per request. Prints throughput and p50 / p95 / p99 per
endpoint. Read-only: it never writes data, so it is safe against any environment you own.
Never point it at a store you do not operate.
"""

from __future__ import annotations

import argparse
import json
import statistics
import threading
import time
import urllib.error
import urllib.request
from collections import defaultdict


def fetch(base: str, host: str, path: str, timeout: float = 10.0) -> tuple[int, float, bytes]:
    req = urllib.request.Request(  # noqa: S310 (scheme checked in main: http/https only)
        base + path, headers={"Host": host, "Accept": "application/json"}
    )
    start = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (operator-supplied URL)
            body = resp.read()
            status = resp.status
    except urllib.error.HTTPError as exc:
        body, status = exc.read(), exc.code
    except (urllib.error.URLError, TimeoutError):
        body, status = b"", 0
    return status, (time.perf_counter() - start) * 1000, body


def pct(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    values = sorted(values)
    k = min(len(values) - 1, max(0, round(p / 100 * (len(values) - 1))))
    return values[k]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--host", default="demo.localhost", help="Store host (tenant) to test")
    ap.add_argument("--concurrency", type=int, default=8)
    ap.add_argument("--seconds", type=float, default=20)
    args = ap.parse_args()
    if not args.base.startswith(("http://", "https://")):
        raise SystemExit("--base must be an http:// or https:// URL")

    status, _, body = fetch(args.base, args.host, "/api/v1/store/catalog/products?page_size=24")
    if status != 200:
        raise SystemExit(f"Store not reachable ({status}). Is the server running and seeded?")
    results = json.loads(body).get("results") or []
    paths = [
        "/api/v1/store/bootstrap",
        "/api/v1/store/catalog/products?page_size=24",
        "/api/v1/store/catalog/categories",
    ]
    if results:
        paths.append(f"/api/v1/store/catalog/products/{results[0]['slug']}")

    lat: dict[str, list[float]] = defaultdict(list)
    errors: dict[str, int] = defaultdict(int)
    lock = threading.Lock()
    stop = time.monotonic() + args.seconds

    def worker(offset: int) -> None:
        i = offset
        while time.monotonic() < stop:
            path = paths[i % len(paths)]
            i += 1
            code, ms, _ = fetch(args.base, args.host, path)
            with lock:
                if code == 200:
                    lat[path].append(ms)
                else:
                    errors[path] += 1

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(args.concurrency)]
    t0 = time.monotonic()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    elapsed = time.monotonic() - t0
    total = sum(len(v) for v in lat.values())
    print(
        f"{args.concurrency} workers, {elapsed:.1f}s, {total} ok requests, "
        f"{sum(errors.values())} errors, {total / elapsed:.1f} req/s"
    )
    print(f"{'endpoint':55} {'n':>6} {'p50 ms':>8} {'p95 ms':>8} {'p99 ms':>8} {'mean':>8}")
    for path in paths:
        v = lat[path]
        mean = statistics.fmean(v) if v else 0.0
        print(
            f"{path[:55]:55} {len(v):6d} {pct(v, 50):8.1f} {pct(v, 95):8.1f} "
            f"{pct(v, 99):8.1f} {mean:8.1f}"
        )


if __name__ == "__main__":
    main()
