"""Group filename variants and put the preferred reading copy first."""

import os
import re
import unicodedata
from datetime import date
from difflib import SequenceMatcher

_PRIORITY = {extension: rank for rank, extension in enumerate(
    (".docx", ".doc", ".pptx", ".ppt", ".xlsx", ".xls", ".pdf")
)}
_COPY = re.compile(r"(?:\(\s*\d+\s*\)|(?:[\W_]|^)v(?:er)?\s*\d+(?:\.\d+)*|副本|终版|定稿|修改版)$")
_DATE = re.compile(r"(?<!\d)(?:(20\d{2})[-_. ]?(\d{2})[-_. ]?(\d{2})|(\d{2})(\d{2}))$")


def _stem(path):
    name = os.path.basename(os.fspath(path).replace("\\", "/"))
    stem = unicodedata.normalize("NFKC", os.path.splitext(name)[0]).casefold()
    while True:
        stem = stem.rstrip(" _-.—–")
        stripped = _COPY.sub("", stem)
        if stripped != stem:
            stem = stripped
            continue
        match = _DATE.search(stem)
        if match:
            year, month, day, short_month, short_day = match.groups()
            try:
                date(int(year or 2000), int(month or short_month), int(day or short_day))
            except ValueError:
                pass
            else:
                stem = stem[:match.start()]
                continue
        return "".join(character for character in stem if character.isalnum())


def group_similar_documents(items_or_paths):
    """Return lists of original inputs, with one preferred representative per group."""
    groups = []
    exact = {}
    anchors_by_length = {}
    for item in items_or_paths:
        path = item["path"] if isinstance(item, dict) else item
        stem = _stem(path)
        group = exact.get(stem) if stem else None
        if group is None and len(stem) >= 4:
            # Length bounds follow the maximum possible SequenceMatcher ratio.
            lower = max(4, (44 * len(stem) + 55) // 56)
            upper = 56 * len(stem) // 44
            match = SequenceMatcher(None, stem, autojunk=False)
            best = 0.88
            for length in range(lower, upper + 1):
                for anchor, candidate in anchors_by_length.get(length, ()):
                    match.set_seq2(anchor)
                    if match.quick_ratio() >= best:
                        score = match.ratio()
                        if score >= best:
                            best, group = score, candidate
        if group is None:
            group = []
            groups.append(group)
            if len(stem) >= 4:
                anchors_by_length.setdefault(len(stem), []).append((stem, group))
        if stem:
            exact[stem] = group
        group.append(item)

    def priority(item):
        path = item["path"] if isinstance(item, dict) else item
        return _PRIORITY.get(os.path.splitext(os.fspath(path))[1].casefold(), len(_PRIORITY))

    for group in groups:
        group.sort(key=priority)
    return groups
