#!/usr/bin/env python
"""Convert the 6 pilot parenting-book PDFs into OV-friendly Markdown (OV-P3).

Plan 设计 5.2 (``docs/plans/openviking-integration-tuning/plan.md``): one H1
book title -> H2 chapters (<=40 chars) -> H3 leaf sections targeted at
600-1600 chars with a hard interval of ``[520, 1850]`` (OV ``MarkdownParser``
merges sections below ``DEFAULT_MIN_SECTION_CHARS=512`` and hard-splits above
``max_section_chars=2000``). Per book:

- ``dr-minna-library-xian-lian-xin-zai-jiao-lu`` — Traditional Chinese, single
  column; headings come from font sizes (24.8 chapter / 14.3 section); TOC
  pages and running heads are dropped; adjacent <520-char subsections are
  merged to >=600 (101-shard bookmark problem).
- ``the-whole-brain-child`` — English ebook text; H2 from CHAPTER/INTRO/
  CONCLUSION/Acknowledgments markers, H3 from ``Whole-Brain Strategy #N``
  markers (TOC titles), long chapters paragraph-split into 1000-1600 chunks.
- 4 ``iy-*`` booklets — landscape 2-up scans; words are split at the page
  midline (left column then right), the page-header band and hand-lettered
  figure labels (OCR garble) are dropped, high-frequency OCR typos are fixed
  (``01ildren``->``Children``, ``thoughts 7``->``thoughts?``, interior caps
  like ``sOlving``->``solving``), H3 from ``STEP ONE..SIX`` and title-case
  sub-heads.

Language fidelity (Spec M10): nothing is translated — the Dr-Minna book stays
Traditional Chinese, the five English books stay English.

D-5: pdfplumber lives in the OpenViking tool venv, NOT in minna-core runtime
deps. Run with:

    /Users/haizhao/.local/share/uv/tools/openviking/bin/python \\
        minna-core/scripts/ov_convert_pilot_books.py \\
        --manifest /Users/haizhao/project/minna/OV/books_manifest.json \\
        --slugs <6 slugs comma-separated> --out-dir /tmp/ov_pilot_md/

Exit code 0 only when every converted book passes the health gate: all H3
leaves inside ``[520, 1850]``, zero OCR-dirty characters in the output, and
every H2/H3 title <=40 chars. ``--stats-json`` writes the per-book numbers
for the conversion notes.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import statistics
import sys
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Iterator, Sequence

try:
    import pdfplumber
except ImportError:  # pragma: no cover - guarded usage hint, not a test path
    sys.stderr.write(
        "FAIL pdfplumber is not installed in this interpreter.\n"
        "D-5: run this converter with the OpenViking tool python:\n"
        "  /Users/haizhao/.local/share/uv/tools/openviking/bin/python "
        "minna-core/scripts/ov_convert_pilot_books.py ...\n")
    raise SystemExit(2)

# ---------------------------------------------------------------- constants

LEAF_MIN = 520          # hard floor: OV DEFAULT_MIN_SECTION_CHARS=512
LEAF_MAX = 1850         # hard ceiling: OV max_section_chars=2000
LEAF_TARGET = 1600      # split target for oversized chapters
MERGE_TARGET = 600      # merged shards should reach at least this
WBC_CHUNK_TARGET = 1000  # 全脑教养法 paragraph-split lower bound
TITLE_MAX = 40          # H2/H3 titles, safe against OV 50-char path sanitize

_IY_SLUGS = (
    "iy-control-upsetting-thoughts",
    "iy-problem-solving-between-adults",
    "iy-teaching-problem-solve",
    "iy-working-with-teachers",
)
PILOT_SLUGS = (
    "dr-minna-library-xian-lian-xin-zai-jiao-lu",
    "the-whole-brain-child",
) + _IY_SLUGS

# OCR-dirty characters that must never survive into the final markdown.
# ``=`` is legit prose (``school = feeling sick``) and is not scanned here.
DIRTY_CHARS = set("{}~^<>|\\[]­")
_ORDINALS = ("1st", "2nd", "3rd", "4th", "5th", "6th", "7th", "8th", "9th", "0th", "0s")
_ORDINAL_RE = re.compile(r"\b(?:\d+(?:st|nd|rd|th)|\d*0s)\b", re.I)
_DIRTY_RE = re.compile(
    r"[{}~^<>|\\\[\]­]"                     # stray symbol glyphs
    r"|[A-Z]/[A-Z]"                         # TES/fNcr style garble
    r"|[A-Za-z]:[A-Za-z]"                   # SI:lME style garble
    r"|[A-Za-z]\"[A-Za-z]"                  # O"F style garble
    r"|\d(?![0-9.])[A-Za-z]"                # 1Ht style garble (not 2nd/1990s)
    r"|[A-Za-z]\d(?![0-9.])"                # MPoSSI61 / Chapter1 style garble
    r"|[(\[{][A-Z]{2,}"                     # (ONTROL style garble
    r"|[A-Z]-[A-Z]{2,}"                     # FAUL-T style garble
)

_STEP_RE = re.compile(
    r"^STEP\s+(ONE|TWO|THREE|FOUR|FIVE|SIX|SEVEN|EIGHT|NINE|TEN)\b[:.]?\s*(.*)$",
    re.I)

# ----------------------------------------------------------------- reflow

_CJK_RANGE = (
    "⺀-⻿　-〿㇀-㇯㐀-䶿豈-﫿"
    "一-鿿「」『』（）‐-‧"
)


def _is_cjk(ch: str) -> bool:
    return bool(re.match(f"[{_CJK_RANGE}]", ch))


def _ends_cjk(text: str) -> bool:
    return bool(text) and (_is_cjk(text[-1]) or text[-1] in "。，！？：「」『』（）、；…—")


def _starts_cjk(text: str) -> bool:
    return bool(text) and (_is_cjk(text[0]) or text[0] in "。，！？：「」『』（）、；…—“")


def join_lines(lines: Sequence[str], cjk: bool) -> str:
    """Reflow wrapped PDF lines into paragraphs.

    CJK joins without spaces; English joins with spaces, de-hyphenating
    line-end breaks (soft hyphens disappear, real hyphens are kept so
    compounds like ``mind-reading`` survive).
    """
    out = ""
    for raw in lines:
        ln = raw.strip()
        if not ln:
            continue
        if not out:
            out = ln
            continue
        if out.endswith("­"):
            out = out[:-1] + ln
        elif out.endswith("-") and not cjk and ln[:1].isalpha() and ln[:1].islower():
            out += ln
        elif not cjk:
            out = out + " " + ln
        elif out[-1].isascii() and out[-1].isalnum() and ln[0].isascii() and ln[0].isalnum():
            out = out + " " + ln
        else:
            out += ln
    return out


# ------------------------------------------------------- word dictionary
# macOS system dictionary (web2/web2a/connectives/propernames) powers two
# repairs: absolving legit all-caps words from the garble rules, and
# re-splitting kerning-collapsed Latin runs in the Dr-Minna book's citation
# sections (``disciplineasteaching`` -> ``discipline as teaching``).
_EXTRA_WORDS = (
    "pdf pp dr minna parenting parent misbehavior misbehaviors mindread "
    "mindreading mindreads redirection redirect proactive preschooler "
    "preschoolers toddler toddlers preteens teen teens amygdala mindsight "
    "neuroscience neuroscientists forbidding tantrums hypoarousal "
    "hyperarousal selfstatements coping selffulfilling prophecies"
).split()

_DICT: set[str] | None = None
_NAME_BAN: set[str] | None = None


def _words() -> set[str]:
    global _DICT
    if _DICT is None:
        found: set[str] = set(_EXTRA_WORDS)
        for name in ("words", "web2a", "connectives", "propernames"):
            try:
                text = Path(f"/usr/share/dict/{name}").read_text(errors="ignore")
            except OSError:
                continue
            found.update(w.strip().lower() for w in text.splitlines() if w.strip())
        _DICT = found
    return _DICT


_NAME_OK = {"the", "and", "but", "not", "can", "will", "may", "was", "are",
            "been", "into", "they", "him", "his", "her", "has", "had", "get",
            "new", "now", "out", "own", "say", "see", "too", "use", "way",
            "who", "why", "yes", "yet"}


def _names() -> set[str]:
    """Short proper-name pieces that must not appear in a word split."""
    global _NAME_BAN
    if _NAME_BAN is None:
        try:
            text = Path("/usr/share/dict/propernames").read_text(errors="ignore")
        except OSError:
            _NAME_BAN = set()
        else:
            _NAME_BAN = {w.strip().lower() for w in text.splitlines()
                         if 1 < len(w.strip()) <= 5 and w.strip().isalpha()
                         and w.strip().lower() not in _NAME_OK}
    return _NAME_BAN


_SQUASH_RUN = re.compile(r"[A-Za-z][A-Za-z'’\-,]{11,}")
_SHORT_OK = {"be", "to", "of", "in", "it", "is", "as", "at", "we", "he", "on",
             "or", "an", "my", "no", "do", "if", "up", "so", "us", "me", "by"}
_SINGLE_OK = {"i", "a"}
_PIECE_BONUS = 0.8  # per-word penalty so fewer/longer words win on ties

_CORPUS: Counter[str] | None = None


def _corpus() -> Counter[str]:
    """Word counts from the pilot books' own clean text (see ``feed_corpus``)."""
    global _CORPUS
    if _CORPUS is None:
        _CORPUS = Counter()
    return _CORPUS


def feed_corpus(text: str) -> None:
    """Accumulate clean-word counts used to score squash-run segmentations.

    The unabridged system dictionary alone cannot tell ``identical`` from
    ``i dent i cal``; the books' own word frequencies can.
    """
    counts = _corpus()
    for token in re.findall(r"[A-Za-z][A-Za-z'’\-]*", text):
        low = token.lower()
        # single letters only as articles/pronoun; stray ``M.D.`` fragments
        # must not become segmentation pieces
        if low in _SINGLE_OK or 2 <= len(low) <= 11:
            counts[low] += 1


def _stem_in_dict(piece: str) -> bool:
    """Dictionary hit with a light inflection fallback (``styles``/``adults``).

    A bare ``s`` strip needs a stem of 4+ letters so ``thes``/``is`` never
    pass by stripping down to a real short word.
    """
    if piece in _words():
        return True
    for suffix, extra, min_stem in (("s", "", 4), ("es", "", 3), ("ed", "", 3),
                                    ("ed", "e", 3), ("ing", "", 3),
                                    ("ing", "e", 3)):
        if piece.endswith(suffix):
            stem = piece[: -len(suffix)] + extra
            if len(stem) >= min_stem and stem in _words():
                return True
    return False


def _piece_score(piece: str) -> float | None:
    """Unigram log-probability of one piece; ``None`` when it may not be used.

    Corpus words get their real count. Unseen dictionary words get a small
    0.05 pseudo-count and inflection-stemmed ones 0.2, so ``message`` beats
    ``mess age``, ``needs to be done`` beats ``need stobed one`` and ``are
    adults`` beats ``area dults``.
    """
    n = len(piece)
    if piece in _names():
        return None
    # real corpus evidence wins over the whitelists below (``in`` occurs 1000x)
    count = _corpus()[piece]
    if count >= 2:
        return math.log((count + 0.5) / _denom())
    if n == 1:
        return math.log(0.3 / _denom()) if piece in _SINGLE_OK else None
    if n == 2:
        return math.log(0.5 / _denom()) if piece in _SHORT_OK else None
    if piece in _words():
        return math.log(0.05 / _denom())
    if _stem_in_dict(piece):
        return math.log(0.2 / _denom())
    return None


def _denom() -> float:
    """Corpus total + pseudo-count mass (so log probs are comparable)."""
    counts = _corpus()
    total = sum(counts.values())
    return total + 0.5 * (len(counts) + 5000)


def _parse(low: str) -> list[str] | None:
    """Best segmentation of a squashed run (Viterbi over word scores).

    Conservative: sub-3-letter pieces only from a function-word whitelist,
    first-name pieces (``otto``) rejected, and a run that cannot be fully
    parsed is left untouched (returns ``None``).
    """
    n = len(low)
    if not n:
        return []
    best = [float("-inf")] * (n + 1)
    prev = [-1] * (n + 1)
    best[0] = 0.0
    for i in range(n):
        if best[i] == float("-inf"):
            continue
        for end in range(min(i + 16, n), i, -1):
            score = _piece_score(low[i:end])
            if score is None:
                continue
            cand = best[i] + score
            if cand > best[end]:
                best[end] = cand
                prev[end] = i
    if best[n] == float("-inf"):
        return None
    pieces: list[str] = []
    idx = n
    while idx > 0:
        pieces.append(low[prev[idx]:idx])
        idx = prev[idx]
    pieces.reverse()
    return pieces


def split_squashed_latin(text: str) -> str:
    """Re-space kerning-collapsed Latin runs (>=12 letters, >=2 words)."""
    words = _words()
    if not words:
        return text

    def _fix_part(part: str, lead_upper: bool) -> str | None:
        pieces = _parse(part.lower())
        if pieces and len(pieces) >= 2:
            pieces = ["I" if p == "i" else p for p in pieces]
            if lead_upper:
                pieces[0] = pieces[0].capitalize()
            return " ".join(pieces)
        return None

    def _is_word(part: str) -> bool:
        low = part.lower()
        return len(part) >= 3 and (low in _words() or _corpus()[low] >= 2)

    def _fix(match: re.Match) -> str:
        run = match.group(0)
        trailing = run.endswith(",")
        parts = [p for p in run.rstrip(",").split(",") if p]
        fixed: list[str] = []
        for part in parts:
            got = _fix_part(part, lead_upper=part[:1].isupper())
            if got is None:
                if _is_word(part):  # ``and`` after a comma is already a word
                    fixed.append(part)
                    continue
                return run
            fixed.append(got)
        _bump("squashed_latin")
        return ", ".join(fixed) + ("," if trailing else "")

    def _retok(match: re.Match) -> str:
        """Split short merged tokens (``domy`` -> ``do my``) via the corpus."""
        token = match.group(0)
        low = token.lower()
        if low.isalpha() or "'" in token or "’" in token:
            low = low.strip("'’-")
            if len(low) < 4:
                return token
        else:
            return token
        # only tokens the corpus cannot explain (glued artifacts score <=1 and
        # are not dictionary words); ``identical``/``Bryson`` stay untouched
        if _corpus()[low] <= 1 and low not in _words():
            pieces = _parse(low)
            strong = [p for p in pieces or [] if _corpus()[p] >= 2]
            weak = [p for p in pieces or [] if _corpus()[p] < 2]
            if pieces and len(pieces) >= 2 and len(weak) <= 1 \
                    and all(_corpus()[p] >= 2
                            or (len(p) >= 5
                                and (p in _words() or _stem_in_dict(p)))
                            for p in pieces) \
                    and len(strong) >= 1:
                pieces = ["I" if p == "i" else p for p in pieces]
                if token[:1].isupper():
                    pieces[0] = pieces[0].capitalize()
                _bump("token_split")
                return " ".join(pieces)
        return token

    # short glued tokens first (``domy``), then the >=12-char squash runs.
    # the token must start AND end on a letter — ending on an apostrophe
    # would strip to a phantom word (``Idon’`` -> ``idon``)
    out = re.sub(r"\b[A-Za-z]{4,11}\b|\b[A-Za-z]+[’'][A-Za-z]{2,10}\b",
                 _retok, text)
    out = _SQUASH_RUN.sub(_fix, out)
    # ``Pdfpp.8`` -> ``Pdf pp. 8`` (citation glue in the Dr-Minna book)
    out = re.sub(r"(?i)(Pdf)(pp\.)(\d)", r"\1 \2 \3", out)
    # ``respectfully.I`` -> ``respectfully. I`` (missing space after period)
    out, n_glue = re.subn(r"([a-z])\.([A-Z](?:[a-z]|[’'][A-Za-z]+)*)",
                          r"\1. \2", out)
    if n_glue:
        _bump("period_glue", n_glue)
    # ``Bryson,Ph.D.`` -> ``Bryson, Ph.D.`` / ``M.D.&Tina`` -> ``M.D. & Tina``
    out, n_c = re.subn(r"(?<=[A-Za-z]),(?=[A-Za-z])", ", ", out)
    out, n_a = re.subn(r"(?<=[A-Za-z])&(?=[A-Za-z])", " & ", out)
    if n_c or n_a:
        _bump("comma_glue", n_c + n_a)
    # ``Chapter1`` / ``Strategy2`` glue (Latin digit attached to a marker word)
    out = re.sub(r"(Chapter|Introduction|Conclusion|Strategy|Step|pp)(\d)",
                 r"\1 \2", out)
    # ``1‑2‑3Discipline`` -> ``1‑2‑3 Discipline`` (digit glued to a Title word)
    out = re.sub(r"(\d)(?=[A-Z][a-z]{2,})", r"\1 ", out)
    # ``discipline:The`` -> ``discipline: The``; the left side may itself be a
    # squashed run, so probe its dictionary-word suffix
    def _colon(m: re.Match) -> str:
        left, right = m.group(1), m.group(2)
        right_word = re.match(r"[A-Za-z]+", right).group(0).lower()
        right_ok = right_word in _words() or bool(_parse(right_word))
        left_ok = any(left[-length:].lower() in _words()
                      for length in range(3, min(len(left), 14) + 1))
        if left_ok and right_ok:
            return f"{left}: {right}"
        return m.group(0)

    out = re.sub(r"([A-Za-z]+):([A-Za-z]+)", _colon, out)
    return out


# ------------------------------------------------------------- OCR fixes

_CAMEL_TOKEN = re.compile(r"[A-Za-z][A-Za-z’'.\-]*[a-z][A-Z][A-Za-z’'.\-]*")
_COMMON_PREFIX = ("and", "of", "the", "to", "in", "on", "is", "it", "or", "by")
OCR_FIX_COUNTS: dict[str, int] = {}


def _bump(rule: str, n: int = 1) -> None:
    OCR_FIX_COUNTS[rule] = OCR_FIX_COUNTS.get(rule, 0) + n


def fix_missing_spaces(text: str) -> str:
    """Split kerning-collapsed words like ``andThrive`` / ``YourChild’s``.

    Only long tokens (>=7 letters) with a lower->Upper transition are split;
    ``Mc/Mac`` names and hyphenated proper nouns are left alone.
    """

    def _split(match: re.Match) -> str:
        token = match.group(0)
        if "-" in token or re.match(r"^[Mm]([a-z]?[A-Z]|c[A-Z])", token):
            return token
        parts = re.split(r"(?<=[a-z])(?=[A-Z])", token)
        core = re.sub(r"[^A-Za-z]", "", token)
        first_word = re.split(r"(?<=[a-z])(?=[A-Z])", core)[0].lower() if core else ""
        if len(core) >= 7 and (len(parts) > 2 or first_word in _COMMON_PREFIX):
            _bump("missing_space")
            return " ".join(parts)
        return token

    out = _CAMEL_TOKEN.sub(_split, text)
    # ``DanielJ.Siegel`` -> ``Daniel J. Siegel`` (middle-initial artifacts)
    out = re.sub(r"([a-z])([A-Z])\.\s*", r"\1 \2. ", out)
    return out


_DIGIT_SUBS = {"0": "o", "1": "lir", "5": "s", "8": "b", "6": "g", "3": "e"}


def _repair_digit_in_word(match: re.Match) -> str:
    """``teache1;`` -> ``teacher;`` when a digit swap yields a dict word."""
    token = match.group(0)
    if sum(c.isdigit() for c in token) != 1:
        return token
    if sum(c.islower() for c in token) < 3:
        return token  # leave ALL-CAPS labels like ``1ST CHILD`` alone
    idx = next(i for i, c in enumerate(token) if c.isdigit())
    stem, tail = token[:idx], token[idx + 1:]
    if not stem or (tail and not tail[0].isalpha()):
        return token
    for replacement in _DIGIT_SUBS.get(token[idx], ""):
        candidate = f"{stem}{replacement}{tail}".lower()
        core = candidate.strip(".,;:!?'\"()")
        if core in _words():
            _bump("digit_in_word")
            return f"{stem}{replacement}{tail}"
    return token


def fix_ocr_line(text: str) -> str:
    """High-frequency OCR typo repairs for the scanned iy booklets."""
    out = text
    if "01ildren" in out:
        out = out.replace("01ildren", "Children")
        _bump("01ildren")
    if "01ild" in out:
        out = out.replace("01ild", "Child")
        _bump("01ild")
    # ``/\s`` is OCR for ``A's`` (report-card grades)
    if "/\\s" in out:
        out = out.replace("/\\s", "A's")
        _bump("A_apostrophe")
    # ``\Vow`` -> ``Wow`` (backslash is an OCR'd pen stroke)
    new = re.sub(r"\\(?=[A-Za-z])", "", out)
    if new != out:
        _bump("backslash_stroke", abs(len(new) - len(out)))
        out = new
    # ``col~ laboration`` -> ``collaboration`` (tilde split inside a word)
    new = re.sub(r"([A-Za-z]+)~\s*([A-Za-z]+)",
                 lambda m: m.group(0)
                 if f"{m.group(1)}{m.group(2)}".lower() not in _words()
                 else f"{m.group(1)}{m.group(2)}", out)
    if new != out:
        _bump("tilde_glue")
        out = new
    # ``wa)~`` -> ``way,`` (paren-tilde is an OCR'd ``y,``)
    new = re.sub(r"\b([A-Za-z]{1,6})\)~",
                 lambda m: f"{m.group(1)}y,"
                 if f"{m.group(1)}y".lower() in _words() else m.group(0), out)
    if new != out:
        _bump("paren_tilde")
        out = new
    # stray ``7`` used for ``?`` — attached (``you7``) or before a quote/EOL
    # (``thoughts 7``); a spaced ``7.`` after prose (``age 7.``) is left alone
    new = re.sub(r"(?<=[a-z])7(?=[.,;:!?)\"']|$)", "?", out)
    new = re.sub(r"(?<=[a-z]) 7(?=[\"”’)\]]|$)", " ?", new)
    if new != out:
        _bump("question_mark_7", abs(len(new) - len(out)))
        out = new
    # interior capital runs produced by the OCR (``sOlving``, ``paSSively``)
    def _lower_interior(match: re.Match) -> str:
        token = match.group(0)
        if "-" in token or re.match(r"^Mc|^Mac", token):
            return token
        fixed = re.sub(r"(?<=.)[A-Z]+(?=[a-z])", lambda m: m.group().lower(), token)
        if fixed != token:
            _bump("interior_caps")
        return fixed

    out = re.sub(r"\b[A-Za-z][A-Za-z]{3,}\b", _lower_interior, out)
    # ``teache1;`` -> ``teacher;`` — a swapped digit that forms a dict word
    out = re.sub(r"\b[A-Za-z]*\d[A-Za-z]*\b", _repair_digit_in_word, out)
    return out


# ------------------------------------------------------- garbage detection

def _alpha_ratio_upper(token: str) -> float:
    letters = [c for c in token if c.isalpha()]
    if not letters:
        return 0.0
    return sum(1 for c in letters if c.isupper()) / len(letters)


def _token_is_dirty(token: str) -> bool:
    core = token.strip("“”\"'`.,;:!?()[]{}")
    if not core:
        # symbols-only fragment (``~``, ``\``, ``—``) is figure junk
        return bool(token.strip()) and not re.search(r"[A-Za-z0-9]", token)
    hits = bool(_DIRTY_RE.search(token))
    if not hits:
        hits = bool("-" in token
                    and _alpha_ratio_upper(token) >= 0.5
                    and not re.fullmatch(r"[a-z]+(-[a-z]+)+", core))  # FAUL-T / OI-l
    if not hits:
        hits = bool(token[0] == "-" and len(token) > 1)             # ``-ro`` fragment
    if not hits:
        hits = bool(re.search(r"[a-z][A-Z]", core[1:]))             # HlfV garble
    if not hits:
        hits = bool(re.fullmatch(r"['\"’”][A-Za-z]{1,2}[.,;:!?]?", token))  # 'J,
    if not hits:
        # caps token with a stray symbol: ``'SA"~`` / ``(ONTROL``
        hits = bool(_alpha_ratio_upper(token) > 0.7
                    and re.search(r"[\"~(){}\[\]=<>|\\/]", token))
    if hits and core.isalpha() and len(core) >= 3 and core.lower() in _words():
        return False  # legit all-caps word, e.g. ``(AND IMPLICIT)`` — no junk inside
    return hits


def drop_if_garbage(line: str) -> str:
    """Return ``""`` when the line is figure-label garble, else cleaned text.

    Hand-lettered diagram labels OCR to junk (``HE'S JUST TES/fNcr``). A line
    with two or more dirty tokens is dropped; a longer line with exactly one
    dirty token keeps only the clean words.
    """
    tokens = line.split()
    dirty = [t for t in tokens if _token_is_dirty(t)]
    if len(dirty) >= 2:
        return ""
    if len(dirty) == 1:
        if len(line) <= 30:
            return ""
        cleaned = " ".join(t for t in tokens if not _token_is_dirty(t))
        _bump("inline_dirty_token")
        return cleaned
    if len(re.sub(r"[^A-Za-z0-9]", "", line)) < 3:
        return ""
    letters = [c for c in line if c.isalpha()]
    if letters and sum(1 for c in letters if c.isupper()) / len(letters) > 0.9:
        return ""  # clean-looking but hand-lettered ALL-CAPS figure label
    return line


def looks_like_heading(line: str) -> bool:
    """Title-case standalone short line inside an iy booklet column."""
    if len(line) > 48 or len(line) < 4:
        return False
    if not line[0].isupper():
        return False
    if line[-1] in ".,;:!?'\"”’":
        return False
    if _alpha_ratio_upper(line) > 0.6:
        return False  # hand-lettered ALL-CAPS box label, not a subhead
    if re.search(r"[~\\(){}\[\]<>=|/\"]", line):
        return False  # garbled box label, e.g. ``To ~\)R. Uacl-IER``
    words = line.split()
    if not 1 <= len(words) <= 9:
        return False
    if any(ch.isdigit() for ch in line):
        return False
    if sum(1 for w in words if w[0].islower() and len(w) > 2) > 2:
        return False
    return True


def clean_title(raw: str, limit: int = TITLE_MAX) -> str:
    """Normalize a heading: collapse spaces, drop page junk, cap length."""
    text = re.sub(r"\s+", " ", fix_missing_spaces(raw)).strip()
    text = text.strip(" .。:：")
    text = re.sub(r"\s*\d{1,4}$", "", text).strip()
    text = split_squashed_latin(text)
    if len(text) <= limit:
        return text
    cut = text[:limit + 1]
    if " " in cut:
        cut = cut[:cut.rfind(" ")]
    return cut.strip(" .。:：-—")


# ------------------------------------------------------------- pdf utils

def cluster_lines(words: Sequence[dict], tol: float = 3.5) -> Iterator[list[dict]]:
    """Group extracted words into visual lines by baseline proximity."""
    if not words:
        return
    ordered = sorted(words, key=lambda w: (w["top"], w["x0"]))
    batch: list[dict] = [ordered[0]]
    anchor = ordered[0]["top"]
    for word in ordered[1:]:
        if abs(word["top"] - anchor) <= tol:
            batch.append(word)
        else:
            yield batch
            batch = [word]
            anchor = word["top"]
    yield batch


def line_text(batch: Sequence[dict]) -> str:
    return " ".join(w["text"] for w in sorted(batch, key=lambda w: w["x0"])).strip()


def char_lines(page) -> list[tuple[str, float]]:
    """Per-line text + max font size, for font-driven heading detection."""
    lines: dict[int, list] = {}
    for ch in page.chars:
        lines.setdefault(round(ch["top"] / 3), []).append(ch)
    out = []
    for key in sorted(lines):
        chs = sorted(lines[key], key=lambda c: c["x0"])
        text = "".join(c["text"] for c in chs).strip()
        if text:
            out.append((text, max(round(c.get("size", 0), 1) for c in chs)))
    return out


# ------------------------------------------------------ per-book extractors

Block = tuple[str, str]  # ("h2"|"h3"|"p", text)


def extract_xian(pdf) -> list[Block]:
    """《先連心再教路》: font-size driven, Traditional Chinese kept verbatim."""
    blocks: list[Block] = []
    saw_h2 = False
    kept_front: list[str] = []
    for page in pdf.pages:
        raw_lines = char_lines(page)
        leader_lines = sum(
            1 for text, _ in raw_lines if re.search(r"(\.\s){3,}|……", text))
        if leader_lines >= 3:
            continue  # TOC page
        for text, size in raw_lines:
            stripped = text.strip()
            if not stripped:
                continue
            if re.search(r"(\.\s*){4,}", stripped):
                continue  # TOC dot leaders (also on partially-TOC pages)
            if re.fullmatch(r"\d{1,3}", stripped):
                continue  # page number
            if re.fullmatch(r"[ivxlc]+", stripped.lower()):
                continue  # roman page number
            if re.match(r"^目\s*錄\s*\d*$", stripped):
                continue  # running TOC head
            if re.match(r"^\d{1,3}\s+第.+章", stripped):
                continue  # running chapter head with page number
            if size >= 20:
                blocks.append(("h2", stripped))
                saw_h2 = True
            elif 13 <= size <= 16:
                blocks.append(("h3", stripped))
            else:
                if not saw_h2:
                    # front matter: drop TOC entries that leaked past the
                    # leader filter (title text glued to a page number)
                    if re.search(r"(?<!\d)\d{1,3}$", stripped) and \
                            len(re.findall(f"[{_CJK_RANGE}]", stripped)) >= 6:
                        continue
                    kept_front.append(stripped)
                else:
                    blocks.append(("p", stripped))
    out: list[Block] = []
    if kept_front:
        joined = join_lines(kept_front, cjk=True)
        if "重要說明" in joined:
            out.append(("h2", "重要說明"))
            out.append(("p", joined))
    # merge wrapped headings (a real section always has body text in between)
    for kind, text in blocks:
        if out and out[-1][0] == kind and kind in ("h2", "h3"):
            out[-1] = (kind, out[-1][1] + text)
        else:
            out.append((kind, text))
    return out


_WBC_CH = re.compile(r"^CHAPTER\s+(\d+)$")
_WBC_STRAT = re.compile(r"^Whole-Brain\s+Strategy\s*#(\d+)\s*:?\s*$")
_WBC_RECAP = re.compile(r"^Whole-Brain\s+Strategy:\s*#(\d+)\s*:\s*(.*)$")


def _wbc_toc_titles(pdf) -> dict[int, str]:
    """Strategy number -> full title, from the Contents pages."""
    titles: dict[int, str] = {}
    for page in pdf.pages[5:9]:
        lines = (page.extract_text() or "").split("\n")
        if not lines or "Contents" not in lines[0]:
            continue
        carry: tuple[int, str] | None = None
        for line in lines[1:]:
            m = re.match(r"Whole-Brain Strategy #(\d+):\s*(.*)$", line.strip())
            if m:
                if carry:
                    titles[carry[0]] = carry[1].strip()
                carry = (int(m.group(1)), m.group(2))
            elif carry and line.strip() and not re.match(r"^(Chapter|Introduction|Conclusion|Acknowledgments)", line.strip()):
                carry = (carry[0], carry[1] + " " + line.strip())
            elif carry:
                titles[carry[0]] = carry[1].strip()
                carry = None
        if carry:
            titles[carry[0]] = carry[1].strip()
    return titles


def extract_wbc(pdf) -> list[Block]:
    """The Whole-Brain Child: text-driven markers, English kept verbatim."""
    strategy_titles = _wbc_toc_titles(pdf)
    blocks: list[Block] = []
    started = False
    pending_h2: str | None = None
    for page in pdf.pages:
        lines = (page.extract_text() or "").split("\n")
        if lines and re.fullmatch(r"\d{1,3}", lines[-1].strip()):
            lines = lines[:-1]  # trailing page number
        skip_next_title = False
        for raw in lines:
            line = raw.strip()
            if not line:
                continue
            if not started:
                if line == "INTRODUCTION:":
                    started = True
                    pending_h2 = "Introduction"
                continue
            if skip_next_title:
                skip_next_title = False
                if line and not line.endswith("."):
                    continue  # strategy title line already captured from TOC
            if _WBC_CH.match(line):
                pending_h2 = f"Chapter {_WBC_CH.match(line).group(1)}"
                continue
            if line in ("INTRODUCTION:", "CONCLUSION"):
                pending_h2 = ("Introduction" if line == "INTRODUCTION:" else "Conclusion")
                continue
            if line == "Acknowledgments":
                pending_h2 = "Acknowledgments"
                continue
            if pending_h2:
                title = clean_title(line)
                if pending_h2 == "Introduction":
                    title = "Introduction: " + clean_title(fix_missing_spaces(line))
                blocks.append(("h2", title))
                pending_h2 = None
                continue
            recap = _WBC_RECAP.match(line)
            if recap:
                blocks.append(("p", line))
                continue
            strat = _WBC_STRAT.match(line)
            if strat:
                number = int(strat.group(1))
                full = strategy_titles.get(number, "").split(":")[0].strip()
                title = clean_title(f"Strategy #{number}: {full}")
                blocks.append(("h3", title))
                skip_next_title = True
                continue
            blocks.append(("p", fix_missing_spaces(line)))
    # drop end-matter publisher pages under Acknowledgments
    return blocks


def _iy_chapter_title(page, fallback: str) -> str:
    words = [w for w in page.extract_words(extra_attrs=["fontname", "size"])
             if "Bold" in w.get("fontname", "") and w.get("size", 0) >= 14]
    words.sort(key=lambda w: (round(w["top"] / 6), w["x0"]))
    tokens = [w["text"] for w in words]
    if "CHAPTER" in tokens:
        idx = tokens.index("CHAPTER")
        tokens = tokens[:idx] + tokens[idx + 2:]  # drop marker + number word
    title = clean_title(" ".join(tokens))
    return title or fallback


def extract_iy(pdf, manifest_title: str) -> list[Block]:
    """Incredible Years booklets: midline two-column split + OCR cleanup."""
    fallback = manifest_title.split(":")[-1].strip()
    blocks: list[Block] = [("h2", _iy_chapter_title(pdf.pages[0], fallback))]
    for pi, page in enumerate(pdf.pages):
        words = [w for w in page.extract_words(extra_attrs=["fontname", "size"])
                 if w["top"] >= 32]  # strip the running-header band
        if pi == 0:
            words = [w for w in words if w.get("size", 0) < 14]  # drop title band
        mid = page.width / 2
        for col in (0, 1):
            col_words = [w for w in words
                         if (w["x0"] < mid) == (col == 0)]
            for batch in cluster_lines(col_words):
                line = drop_if_garbage(line_text(batch))
                if not line:
                    continue
                line = fix_ocr_line(line)
                step = _STEP_RE.match(line)
                if step:
                    detail = clean_title(step.group(2)) if step.group(2) else ""
                    title = clean_title(f"Step {step.group(1).title()}: {detail}") if detail \
                        else clean_title(f"Step {step.group(1).title()}")
                    blocks.append(("h3", title))
                    continue
                if looks_like_heading(line):
                    blocks.append(("h3", clean_title(line)))
                    continue
                blocks.append(("p", line))
    # merge consecutive h3 (wrapped heading) with a space
    out: list[Block] = []
    for kind, text in blocks:
        if out and out[-1][0] == kind and kind in ("h2", "h3"):
            out[-1] = (kind, out[-1][1] + " " + text)
        else:
            out.append((kind, text))
    return out


# ------------------------------------------------------------- assembly

class Section:
    """One H2 with its ordered H3 leaves."""

    def __init__(self, title: str) -> None:
        self.title = clean_title(title)
        self.intro: list[str] = []
        self.leaves: list[tuple[str, list[str]]] = []  # (h3 title, paragraphs)

    @property
    def chars(self) -> int:
        body = sum(len(p) for p in self.intro)
        body += sum(len(p) for _, ps in self.leaves for p in ps)
        return body


def assemble(blocks: Sequence[Block], book_title: str, cjk: bool,
             chunk_target: int) -> list[Section]:
    sections: list[Section] = []
    section: Section | None = None
    leaf_title: str | None = None
    body_lines: list[str] = []

    def flush_body() -> None:
        nonlocal body_lines
        if body_lines and section is not None:
            paragraph = fix_missing_spaces(join_lines(body_lines, cjk=cjk))
            if paragraph.strip():
                if leaf_title is None:
                    section.intro.append(paragraph)
                else:
                    if not section.leaves or section.leaves[-1][0] != leaf_title:
                        section.leaves.append((leaf_title, []))
                    section.leaves[-1][1].append(paragraph)
        body_lines = []

    def flush_leaf() -> None:
        nonlocal leaf_title
        flush_body()
        leaf_title = None

    for kind, text in blocks:
        if kind == "h2":
            flush_leaf()
            section = Section(text)
            sections.append(section)
        elif kind == "h3":
            flush_leaf()
            if section is None:
                section = Section(book_title)
                sections.append(section)
            leaf_title = clean_title(text)
        else:
            body_lines.append(text)
    flush_leaf()

    # H2 intro text belongs to the first leaf (no invented titles)
    for section in sections:
        if section.intro:
            if not section.leaves:
                section.leaves.append((section.title, list(section.intro)))
            else:
                first_title, first_paras = section.leaves[0]
                section.leaves[0] = (first_title, list(section.intro) + first_paras)
            section.intro = []
        if not section.leaves:
            section.leaves.append((section.title, []))
    return sections


def _glue(leaf: dict, text: str, cjk: bool) -> None:
    """Merge ``text`` into ``leaf`` (first title wins on swallowed shards)."""
    leaf["text"] = f"{leaf['text']} {text}".strip() if not cjk \
        else leaf["text"] + text


def section_paragraphs(sections: Sequence[Section]) -> Iterator[str]:
    for section in sections:
        yield from section.intro
        for _, paras in section.leaves:
            yield from paras


def repair_sections(sections: Sequence[Section]) -> None:
    """Run the squash/OCR repair pass over assembled (still raw) paragraphs.

    Split out of ``assemble`` so the whole pilot corpus is fed to
    ``feed_corpus`` first — word frequencies from all six books power the
    squashed-run segmentation.
    """

    def _fix(paragraph: str) -> str:
        return fix_ocr_line(split_squashed_latin(paragraph)).strip()

    for section in sections:
        section.intro = [p for p in (_fix(x) for x in section.intro) if p]
        section.leaves = [
            (title, [p for p in (_fix(x) for x in paras) if p])
            for title, paras in section.leaves
        ]


def _split_long(text: str, cjk: bool, target: int) -> list[str]:
    """Split an oversized leaf at sentence boundaries into <=target pieces."""
    if cjk:
        sentences = [s for s in re.split(r"(?<=[。！？」])\s*", text) if s.strip()]
    else:
        sentences = [s for s in re.split(r"(?<=[.!?])\s+(?=[A-Z\"“(])", text)
                     if s.strip()]
    if len(sentences) <= 1:
        return [text]
    pieces: list[str] = []
    current = ""
    for sentence in sentences:
        if current and len(current) + len(sentence) > target:
            pieces.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}".strip() if not cjk \
                else current + sentence
    if current:
        pieces.append(current)
    return pieces or [text]


def pack_leaf(paragraphs: Sequence[str], cjk: bool, target: int,
              chunk_floor: int) -> list[str]:
    """Paragraph-pack one leaf body, then keep every chunk in bounds."""
    chunks: list[str] = []
    current = ""
    for para in paragraphs:
        if len(para) > LEAF_MAX:
            for piece in _split_long(para, cjk, target):
                if current and len(current) + len(piece) > target:
                    chunks.append(current)
                    current = piece
                else:
                    current = f"{current} {piece}".strip() if not cjk else current + piece
            continue
        if current and len(current) + len(para) + 1 > target:
            chunks.append(current)
            current = para
        else:
            current = f"{current} {para}".strip() if not cjk else current + para
    if current:
        chunks.append(current)

    # merge sub-floor neighbours (《先連心》 shard bookmarks)
    merged: list[str] = []
    for chunk in chunks:
        if merged and (len(merged[-1]) < chunk_floor or
                       (len(chunk) < LEAF_MIN and len(merged[-1]) + len(chunk) + 1 <= LEAF_TARGET)):
            merged[-1] = f"{merged[-1]} {chunk}".strip() if not cjk else merged[-1] + chunk
        else:
            merged.append(chunk)
    if len(merged) >= 2 and len(merged[-1]) < chunk_floor:
        last = merged.pop()
        merged[-1] = f"{merged[-1]} {last}".strip() if not cjk else merged[-1] + last
    return merged


_SENT_END = re.compile(r"[.!?][\"”’)]?\s+|[。！？」]")


def _rebalance(leaves: list[dict], cjk: bool) -> None:
    """Pull trailing sentences from a fat sibling into a sub-floor leaf.

    Used when a leaf ended below ``LEAF_MIN`` and the previous leaf cannot
    absorb it (would exceed ``LEAF_MAX``); keeps both sides above the floor.
    """
    for index in range(len(leaves) - 1, 0, -1):
        cur, prev = leaves[index], leaves[index - 1]
        if len(cur["text"]) >= LEAF_MIN:
            continue
        if len(prev["text"]) <= LEAF_MIN + 120:
            continue  # no healthy sibling to give from
        need = LEAF_MIN + 60 - len(cur["text"])
        ends = [m.end() for m in _SENT_END.finditer(prev["text"])]
        cut = next((p for p in reversed(ends)
                    if len(prev["text"]) - p >= need and p >= LEAF_MIN + 60),
                   None)
        if cut is None:
            continue
        moved = prev["text"][cut:].strip()
        if not moved or len(moved) > LEAF_MAX - len(cur["text"]):
            continue
        prev["text"] = prev["text"][:cut].rstrip()
        cur["text"] = (f"{moved} {cur['text']}".strip() if not cjk
                       else moved + cur["text"])


def _merge_tiny_sections(tree: list[dict], cjk: bool) -> None:
    """Fold a whole H2 whose only leaf is sub-floor into its neighbour.

    Back-matter stubs (``專業與安全界線``, ``待DrMinna進一步審閱``) otherwise
    violate the [520, 1850] leaf interval; their content stays, the H2 node
    disappears.
    """
    i = 0
    while i < len(tree):
        section = tree[i]
        if len(section["leaves"]) != 1 or \
                len(section["leaves"][0]["text"]) >= LEAF_MIN:
            i += 1
            continue
        leaf = section["leaves"][0]
        if i > 0:
            target = tree[i - 1]["leaves"][-1]
            if len(target["text"]) + len(leaf["text"]) + 1 <= LEAF_MAX:
                _glue(target, leaf["text"], cjk)
                tree.pop(i)
                continue
        if i + 1 < len(tree) and tree[i + 1]["leaves"]:
            target = tree[i + 1]["leaves"][0]
            if len(target["text"]) + len(leaf["text"]) + 1 <= LEAF_MAX:
                target["text"] = (f"{leaf['text']} {target['text']}".strip()
                                  if not cjk else leaf["text"] + target["text"])
                tree.pop(i)
                continue
        i += 1


def finalize(sections: Sequence[Section], cjk: bool, target: int,
             floor: int) -> tuple[list[dict], list[str]]:
    """Pack leaves, merge/split to bounds; returns tree dicts + problems.

    Rules (plan 设计 5.2): adjacent sub-floor shards merge (first title wins),
    an oversized chunk splits at sentence boundaries with ``(2)/（2）``
    continuation titles, sibling titles get de-duplicated.
    """
    tree: list[dict] = []
    problems: list[str] = []
    for section in sections:
        chunks: list[dict] = []
        for leaf_title, paras in section.leaves:
            title = leaf_title or section.title
            for piece in pack_leaf(paras, cjk, target, floor):
                chunks.append({"title": title, "text": piece})
        merged: list[dict] = []
        for chunk in chunks:
            if merged and len(merged[-1]["text"]) < LEAF_MIN:
                _glue(merged[-1], chunk["text"], cjk)
            elif len(chunk["text"]) < LEAF_MIN and merged:
                _glue(merged[-1], chunk["text"], cjk)
            else:
                merged.append(dict(chunk))
        if len(merged) >= 2 and len(merged[-1]["text"]) < LEAF_MIN:
            if len(merged[-2]["text"]) + len(merged[-1]["text"]) + 1 <= LEAF_MAX:
                _glue(merged[-2], merged[-1]["text"], cjk)
                merged.pop()
        leaves: list[dict] = []
        for chunk in merged:
            text = chunk["text"]
            pieces = [text] if len(text) <= LEAF_MAX else \
                _split_long(text, cjk, target)
            for index, piece in enumerate(pieces, start=1):
                suffix = "" if index == 1 else f" ({index})"
                leaves.append({"title": clean_title(chunk["title"] + suffix),
                               "text": piece})
        seen: dict[str, int] = {}
        for leaf in leaves:
            n = seen.get(leaf["title"], 0) + 1
            seen[leaf["title"]] = n
            if n > 1:
                leaf["title"] = clean_title(f"{leaf['title']} ({n})")
        tree.append({"h2": section.title, "leaves": leaves})
    for section in tree:
        _rebalance(section["leaves"], cjk)
    _merge_tiny_sections(tree, cjk)
    return tree, problems


# ------------------------------------------------------------- validation

def count_dirty(text: str) -> list[str]:
    hits = []
    for ch in set(text):
        if ch in DIRTY_CHARS:
            hits.append(f"char {unicodedata.name(ch, '?')} x{text.count(ch)}")
    scanned = _ORDINAL_RE.sub("§", text)  # 2nd/1990s are legit
    for m in _DIRTY_RE.finditer(scanned):
        # absolve matches inside dictionary words (``(AND IMPLICIT)``)
        start = m.start()
        while start > 0 and (scanned[start - 1].isalnum()
                             or scanned[start - 1] in "('\""):
            start -= 1
        end = m.end()
        while end < len(scanned) and (scanned[end].isalnum()
                                      or scanned[end] in ")'\""):
            end += 1
        word = re.sub(r"[^A-Za-z]", "", scanned[start:end]).lower()
        if len(word) >= 3 and word in _words():
            continue
        hits.append(f"pattern {m.group(0)[:20]!r}")
    return hits


def render_markdown(book_title: str, tree: Sequence[dict]) -> str:
    parts = [f"# {book_title}", ""]
    for section in tree:
        parts.append(f"## {section['h2']}")
        parts.append("")
        for leaf in section["leaves"]:
            parts.append(f"### {leaf['title']}")
            parts.append("")
            parts.append(leaf["text"])
            parts.append("")
    return "\n".join(parts).rstrip() + "\n"


def health_check(book_title: str, tree: Sequence[dict], md: str,
                 pages: int) -> dict:
    leaves = [(s["h2"], l["title"], len(l["text"])) for s in tree
              for l in s["leaves"]]
    sizes = [n for _, _, n in leaves] or [0]
    dirty = count_dirty(md)
    oversize = [(h2, t, n) for h2, t, n in leaves if n > LEAF_MAX]
    undersize = [(h2, t, n) for h2, t, n in leaves if n < LEAF_MIN]
    long_titles = [(s["h2"], l["title"]) for s in tree for l in s["leaves"]
                   if len(l["title"]) > TITLE_MAX or len(s["h2"]) > TITLE_MAX]
    stats = {
        "title": book_title,
        "pages": pages,
        "h2_count": len(tree),
        "leaf_count": len(leaves),
        "total_chars": sum(n for _, _, n in leaves),
        "leaf_chars_min": min(sizes),
        "leaf_chars_p50": int(statistics.median(sizes)),
        "leaf_chars_max": max(sizes),
        "leaves_under_520": undersize,
        "leaves_over_1850": oversize,
        "titles_over_40": long_titles,
        "dirty_hits": dirty[:20],
        "dirty_count": len(dirty),
        "ocr_fixes": dict(OCR_FIX_COUNTS),
    }
    return stats


def prepare_book(entry: dict) -> tuple[list[Section], bool, int, int, int]:
    """Extract one PDF and assemble raw sections (pre squash/OCR repair)."""
    slug = entry["slug"]
    with pdfplumber.open(entry["pdf"]) as pdf:
        if slug == "dr-minna-library-xian-lian-xin-zai-jiao-lu":
            blocks = extract_xian(pdf)
            cjk, target, floor = True, LEAF_TARGET, MERGE_TARGET
        elif slug == "the-whole-brain-child":
            blocks = extract_wbc(pdf)
            cjk, target, floor = False, LEAF_TARGET, WBC_CHUNK_TARGET
        elif slug in _IY_SLUGS:
            blocks = extract_iy(pdf, entry["title"])
            cjk, target, floor = False, LEAF_TARGET, MERGE_TARGET
        else:
            raise SystemExit(f"FAIL no converter for slug {slug}")
        pages = len(pdf.pages)
    sections = assemble(blocks, entry["title"], cjk, target)
    feed_corpus(" ".join(section_paragraphs(sections)))
    return sections, cjk, target, floor, pages


def finish_book(entry: dict, sections: list[Section], cjk: bool, target: int,
                floor: int, pages: int, out_dir: Path) -> tuple[dict, list[str]]:
    """Repair, finalize, validate and write one converted book."""
    global OCR_FIX_COUNTS
    OCR_FIX_COUNTS = {}
    slug = entry["slug"]
    problems: list[str] = []
    repair_sections(sections)
    tree, pack_problems = finalize(sections, cjk, target, floor)
    problems.extend(pack_problems)
    md = render_markdown(entry["title"], tree)
    stats = health_check(entry["title"], tree, md, pages)
    out_path = out_dir / f"{slug}.md"
    out_path.write_text(md, encoding="utf-8")
    stats["markdown"] = str(out_path)
    if stats["leaves_under_520"]:
        problems.append(f"{len(stats['leaves_under_520'])} leaf(ves) under {LEAF_MIN}: "
                        f"{stats['leaves_under_520'][:5]}")
    if stats["leaves_over_1850"]:
        problems.append(f"{len(stats['leaves_over_1850'])} leaf(ves) over {LEAF_MAX}: "
                        f"{stats['leaves_over_1850'][:5]}")
    if stats["titles_over_40"]:
        problems.append(f"titles over {TITLE_MAX} chars: {stats['titles_over_40'][:5]}")
    if stats["dirty_count"]:
        problems.append(f"{stats['dirty_count']} dirty OCR hit(s): {stats['dirty_hits'][:8]}")
    if not stats["h2_count"] or not stats["leaf_count"]:
        problems.append("no H2 or no leaves produced")
    return stats, problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--manifest", required=True, help="books_manifest.json")
    parser.add_argument("--slugs", required=True,
                        help="comma-separated pilot slugs (see PILOT_SLUGS)")
    parser.add_argument("--out-dir", default="/tmp/ov_pilot_md")
    parser.add_argument("--stats-json", default="",
                        help="write per-book health stats JSON here")
    args = parser.parse_args(argv)

    slugs = [s.strip() for s in args.slugs.split(",") if s.strip()]
    unknown = [s for s in slugs if s not in PILOT_SLUGS]
    if unknown:
        print(f"FAIL unknown slugs {unknown}; pilots are {list(PILOT_SLUGS)}")
        return 2
    entries = {e["slug"]: e for e in json.load(open(args.manifest, encoding="utf-8"))}
    missing = [s for s in slugs if s not in entries or not Path(entries[s]["pdf"]).exists()]
    if missing:
        print(f"FAIL manifest entries or PDFs missing for {missing}")
        return 2

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    # Phase 1: extract + assemble everything, feeding the corpus from all
    # books so squashed-run segmentation sees the full vocabulary.
    prepared: dict[str, tuple] = {}
    for slug in slugs:
        prepared[slug] = prepare_book(entries[slug])
    all_stats: dict[str, dict] = {}
    failed = False
    for slug in slugs:
        stats, problems = finish_book(entries[slug], *prepared[slug], out_dir)
        all_stats[slug] = stats
        state = "PASS" if not problems else "FAIL"
        failed = failed or bool(problems)
        print(f"{state} {slug}: pages={stats['pages']} h2={stats['h2_count']} "
              f"leaves={stats['leaf_count']} chars={stats['total_chars']} "
              f"leaf[min/p50/max]={stats['leaf_chars_min']}/"
              f"{stats['leaf_chars_p50']}/{stats['leaf_chars_max']} "
              f"dirty={stats['dirty_count']} fixes={sum(stats['ocr_fixes'].values())}")
        for problem in problems:
            print(f"  - {problem}")
    if args.stats_json:
        Path(args.stats_json).write_text(
            json.dumps(all_stats, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"stats -> {args.stats_json}")
    print(f"markdown -> {out_dir}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
