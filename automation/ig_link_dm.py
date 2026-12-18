"""Comment "LINK" -> private reply with the product's Amazon link.

Checks the comments on every Reel listed in reels.json. When a comment
contains one of the keywords, it sends the commenter one private reply
(Instagram allows one per comment, within 7 days) and answers the
comment publicly. The public answer also marks the comment as handled,
so the script keeps no state between runs.

Usage: META_TOKEN=... python automation/ig_link_dm.py [--dry-run]
"""

import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

API = "https://graph.facebook.com/v21.0/"
CONFIG = Path(__file__).with_name("reels.json")
MAX_AGE = timedelta(days=7)


def call(method, path, token, body=None, **params):
    params["access_token"] = token
    url = API + path + "?" + urllib.parse.urlencode(params)
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        url, data=data, method=method, headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as err:
        return json.load(err)


def comments(media_id, token):
    page = call(
        "GET",
        f"{media_id}/comments",
        token,
        fields="id,text,username,timestamp,replies{username}",
        limit=50,
    )
    while True:
        if "error" in page:
            print(f"  ! comments {media_id}: {page['error'].get('message')}")
            return
        yield from page.get("data", [])
        nxt = page.get("paging", {}).get("next")
        if not nxt:
            return
        with urllib.request.urlopen(nxt, timeout=30) as resp:
            page = json.load(resp)


def main():
    dry = "--dry-run" in sys.argv
    token = os.environ["META_TOKEN"]
    cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    words = re.compile(
        r"\b(" + "|".join(map(re.escape, cfg["keywords"])) + r")\b", re.IGNORECASE
    )
    now = datetime.now(timezone.utc)
    sent = 0

    for ig_id, account in cfg["accounts"].items():
        msgs = cfg["messages"][account["lang"]]
        own = account["username"].lower()
        media = call("GET", f"{ig_id}/media", token, fields="id", limit=50)
        live = {m["id"] for m in media.get("data", [])}
        for media_id, item in cfg["media"].items():
            if media_id not in live:
                continue
            for c in comments(media_id, token):
                if (c.get("username") or "").lower() == own:
                    continue
                if not words.search(c.get("text") or ""):
                    continue
                replies = c.get("replies", {}).get("data", [])
                if any((r.get("username") or "").lower() == own for r in replies):
                    continue
                when = datetime.strptime(c["timestamp"], "%Y-%m-%dT%H:%M:%S%z")
                if now - when > MAX_AGE:
                    continue
                print(f"  -> @{c.get('username')} on {item['product']} ({account['username']})")
                if dry:
                    continue
                dm = call(
                    "POST",
                    f"{ig_id}/messages",
                    token,
                    {
                        "recipient": {"comment_id": c["id"]},
                        "message": {"text": msgs["dm"].format(url=item["url"])},
                    },
                )
                if "error" in dm:
                    print(f"  ! DM failed: {dm['error'].get('message')}")
                    continue
                pub = call(
                    "POST", f"{c['id']}/replies", token, message=msgs["public_reply"]
                )
                if "error" in pub:
                    print(f"  ! public reply failed: {pub['error'].get('message')}")
                sent += 1

    print(f"done, {sent} DM(s) sent{' (dry run)' if dry else ''}")


if __name__ == "__main__":
    main()
