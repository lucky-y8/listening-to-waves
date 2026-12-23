"""Pipe an authorized export into one monitor. No arbitrary code is executed on the server."""

import argparse
import json
import os
import sys
from urllib.parse import urlsplit

import httpx


def submit(client, monitor, rows):
    if not isinstance(rows, list) or not rows:
        raise ValueError("expected a non-empty array")
    batches, batch, size = [], [], 0
    for r in rows:
        if not isinstance(r, dict) or not isinstance(r.get("comment_items", []), list):
            raise TypeError("invalid item")
        comments = r.get("comment_items", [])
        for i in range(0, max(1, len(comments)), 100):
            part = comments[i : i + 100]
            if len(batch) == 30 or size + len(part) > 500:
                batches.append(batch)
                batch, size = [], 0
            batch.append({**r, "comment_items": part})
            size += len(part)
    batches.append(batch)
    for n, b in enumerate(batches, start=1):
        response = client.post(f"/api/v1/monitors/{monitor}/import", json=b)
        response.raise_for_status()
        result = response.json()["results"]["import"]
        print(
            f"Batch {n}: posts +{result['added']}, comments +{result.get('comments_added', 0)},"
            f" filtered {result.get('filtered', 0)}"
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("monitor", type=int)
    parser.add_argument("file", help="UTF-8 JSON file or - for stdin")
    parser.add_argument("--server", default="http://127.0.0.1:30011")
    args = parser.parse_args()
    token = os.environ.get("WAVES_IMPORT_TOKEN")
    url = urlsplit(args.server)
    if (
        not token
        or not url.hostname
        or url.username
        or url.password
        or url.query
        or url.fragment
        or url.path not in ("", "/")
        or not (
            url.scheme == "https"
            or (url.scheme == "http" and url.hostname in ("127.0.0.1", "::1", "localhost"))
        )
    ):
        parser.error("Set WAVES_IMPORT_TOKEN and use an HTTPS server or local loopback.")
    try:
        if args.file == "-":
            data = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"))
        else:
            with open(args.file, encoding="utf-8-sig") as file:
                data = json.load(file)
        with httpx.Client(
            base_url=args.server,
            timeout=330,
            follow_redirects=False,
            trust_env=False,
            headers={"Authorization": "Bearer " + token},
        ) as client:
            submit(client, args.monitor, data)
    except httpx.HTTPStatusError as exc:
        parser.error(f"Server returned HTTP {exc.response.status_code}. Check permissions and input.")
    except (httpx.HTTPError, ValueError, OSError, KeyError, TypeError):
        parser.error("Invalid export or server unavailable. Check the last successful batch.")


if __name__ == "__main__":
    main()
