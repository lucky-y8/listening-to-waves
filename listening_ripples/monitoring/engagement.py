"""Accept exact interaction counters only. Missing and measured zero are distinct."""
import re

MAX_COUNT = 10**12
COUNTERS = ("likes", "comments", "shares", "favorites")
FIELDS = {
    "likes": ("digg_count", "like_count", "liked_count", "attitudes_count", "VoteUpCount", "likes"),
    "comments": ("comment_count", "comments_count", "CommentCount", "comments"),
    "shares": ("share_count", "shared_count", "reposts_count", "ShareCount", "shares"),
    "favorites": ("collect_count", "collected_count", "favorite_count", "FavoriteCount", "favorites"),
}


def exact_count(value):
    if isinstance(value, str):
        value = value.strip()
        if len(value) > 17 or not re.fullmatch(r"[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+", value):
            return None
        value = int(value.replace(",", ""))
    if type(value) is int and 0 <= value <= MAX_COUNT:
        return value
    return None


def counter_fields(*rows):
    """Inspect post-level metrics only, never totals from an author's profile."""
    result = {}
    for row in rows:
        for info in (row.get("statistics"), row.get("interact_info"), row):
            if not isinstance(info, dict):
                continue
            for name, aliases in FIELDS.items():
                if name not in result:
                    for key in aliases:
                        count = exact_count(info.get(key))
                        if count is not None:
                            result[name] = count
                            break
    return result


def demo_counts(index):
    """Synthetic interactions exclusively for the built-in sample monitor."""
    likes = 30 + ((index * 37 + 19) % 109) ** 2
    return dict(likes=likes, comments=likes // (6 + index % 9),
                shares=likes // (10 + index % 5), favorites=likes // (4 + index % 14))
