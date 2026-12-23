"""Local precision checks run before inference for search results and imports."""
import re
import unicodedata


def normalize(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def match_pattern(term, exact):
    """Build a literal pattern, tolerating spacing between Han and Latin characters."""
    if not term:
        return re.compile(r"(?!)")
    han = r"\u3400-\u9fff"
    gap = rf"(?<=[{han}]) *(?=[a-z0-9])|(?<=[a-z0-9]) *(?=[{han}])"
    phrase = " *".join(re.escape(part) for part in re.split(gap, term))
    if exact:
        word = r"[a-z0-9_]"
        if re.fullmatch(word, term[0]):
            phrase = rf"(?<!{word})" + phrase
        if re.fullmatch(word, term[-1]):
            phrase += rf"(?!{word})"
    return re.compile(phrase)


def contains(value, term, exact):
    """Both arguments normalized. Don't require word breaks in CJK prose."""
    return match_pattern(term, exact).search(value) is not None


def keyword_level(keyword, text, origin):
    """2 = exact, 1 = substring, 0 = keyword absent."""
    if origin == "demo":
        return 2
    term, value = normalize(keyword), normalize(text)
    if contains(value, term, True):
        return 2
    return int(contains(value, term, False))


def excerpt(text, keyword, exact, length=160):
    """Locate a literal match, even when it is far beyond the first screen."""
    value = normalize(text)
    match = match_pattern(normalize(keyword), exact).search(value)
    if not match:
        return None
    # Map normalized offsets back to the original text, including collapsed spaces
    # and Unicode expansions. Only needed for the small number of visible items.
    def offset(target):
        low, high = 0, len(text)
        while low < high:
            mid = (low + high) // 2
            if len(normalize(text[:mid])) >= target:
                high = mid
            else:
                low = mid + 1
        return low

    start = offset(match.start() + 1) - 1
    end = offset(match.end())
    left = max(0, start - 12)
    right = min(len(text), max(end + 20, left + length))
    return {
        "before": ("…" if left else "") + text[left:start],
        "hit": text[start:end],
        "after": text[end:right] + ("…" if right < len(text) else ""),
    }
