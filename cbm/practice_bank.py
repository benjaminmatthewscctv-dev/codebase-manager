"""The practice jobs the manager's own agents are set (practice.py), each with a check a program runs.

A job is a dict:
  id, kind, title   kind is one of practice.KINDS
  brief             what the agent is told
  files             {name: text} put in the job's room before the agent starts (build, fix, test)
  check             how the result is judged, never by a model:
                      {"type": "tests", "files": {name: text}, "module": name}
                          hidden unittest files are put in the room after the agent has ended and run there
                      {"type": "mutants", "target": name, "mutants": [text, ...]}
                          the agent's own tests must pass against the file as it was given, and fail against every
                          copy with a fault in it
                      {"type": "line", "lines": [n, ...]}       the report ends with LINE: n
                      {"type": "answer", "answers": [text, ...]}  the report ends with ANSWER: text
  solution          {name: text} (or the closing line of a report) that passes the check. It is never shown to an
                    agent: tests/test_practice.py uses it to prove that every job can be passed, and that the room
                    as the agent finds it does not pass already.

Research questions are not in this file: practice.py reads them from data/practice/research.json when it is there.
"""

REVIEW_BRIEF = """Below is a short Python function with line numbers. Its docstring says what it should do. One line has a fault that makes it do something else. Find that line. Change no file.

{code}

End your report with one line of exactly this form, giving the number of the faulty line:
LINE: <number>"""

TEST_BRIEF = """{name} in the working folder has {what}; its docstring says what it must do. Write unit tests for it with unittest, in {test}. Do not change {name}.

Your tests are judged in two ways: they must pass against {name} as it is, and they must fail when {name} is swapped for a copy with a fault in it. So test each thing the docstring promises, and run your tests before you report."""


def _numbered(code):
    return "\n".join(f"{i:2d}  {line}" for i, line in enumerate(code.strip("\n").splitlines(), 1))


def _review(jid, title, code, line):
    return {"id": jid, "kind": "review", "title": title, "brief": REVIEW_BRIEF.format(code=_numbered(code)),
            "files": {}, "check": {"type": "line", "lines": [line]}, "solution": f"LINE: {line}"}


# ---------------------------------------------------------------- build
_ROMAN_TEST = '''import unittest
from roman import to_roman, from_roman


class T(unittest.TestCase):
    def test_known(self):
        for n, s in ((1, "I"), (4, "IV"), (9, "IX"), (14, "XIV"), (40, "XL"), (90, "XC"), (400, "CD"),
                     (1994, "MCMXCIV"), (2024, "MMXXIV"), (3999, "MMMCMXCIX")):
            self.assertEqual(to_roman(n), s)
            self.assertEqual(from_roman(s), n)

    def test_round_trip(self):
        for n in range(1, 4000):
            self.assertEqual(from_roman(to_roman(n)), n)

    def test_lower_case(self):
        self.assertEqual(from_roman("mcmxciv"), 1994)

    def test_out_of_range(self):
        for n in (0, -1, 4000):
            with self.assertRaises(ValueError):
                to_roman(n)

    def test_badly_written(self):
        for s in ("IIII", "VX", "", "abc", "IC", "MMMM"):
            with self.assertRaises(ValueError):
                from_roman(s)
'''
_ROMAN = '''_PAIRS = ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"), (50, "L"), (40, "XL"),
          (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I"))


def to_roman(n):
    if not isinstance(n, int) or not 1 <= n <= 3999:
        raise ValueError(n)
    out = []
    for value, letters in _PAIRS:
        while n >= value:
            out.append(letters)
            n -= value
    return "".join(out)


def from_roman(s):
    text, n, i = str(s).upper(), 0, 0
    for value, letters in _PAIRS:
        while text.startswith(letters, i):
            n += value
            i += len(letters)
    if not text or i != len(text) or not 1 <= n <= 3999 or to_roman(n) != text:
        raise ValueError(s)
    return n
'''

_WORDFREQ_TEST = '''import os
import subprocess
import sys
import unittest


def run(*args):
    return subprocess.run([sys.executable, "wordfreq.py", *args], capture_output=True, text=True, timeout=30)


class T(unittest.TestCase):
    def setUp(self):
        with open("_practice_words.txt", "w", encoding="utf-8") as f:
            f.write("The cat and the dog.\\nThe DOG saw a cat; a bird saw the-cat!\\nbird2bird\\n")

    def tearDown(self):
        os.remove("_practice_words.txt")

    def test_three_by_default(self):
        r = run("_practice_words.txt")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.split("\\n")[:3], ["the 4", "bird 3", "cat 3"])
        self.assertEqual(r.stdout.strip().count("\\n"), 2)

    def test_a_number_of_words(self):
        r = run("_practice_words.txt", "5")
        self.assertEqual(r.stdout.strip().split("\\n"), ["the 4", "bird 3", "cat 3", "a 2", "dog 2"])

    def test_more_than_there_are(self):
        lines = run("_practice_words.txt", "100").stdout.strip().split("\\n")
        self.assertEqual(len(lines), 7)
        self.assertEqual(lines[-1], "and 1")

    def test_no_such_file(self):
        r = run("_practice_no_such_file.txt")
        self.assertEqual(r.returncode, 2)
        self.assertTrue((r.stdout + r.stderr).strip().lower().startswith("error:"))

    def test_no_argument(self):
        r = run()
        self.assertEqual(r.returncode, 2)
        self.assertTrue((r.stdout + r.stderr).strip().lower().startswith("error:"))
'''
_WORDFREQ = '''import re
import sys
from collections import Counter


def main(argv):
    if not argv:
        print("error: give a file")
        return 2
    try:
        with open(argv[0], encoding="utf-8") as f:
            text = f.read()
    except OSError as e:
        print(f"error: {e}")
        return 2
    n = int(argv[1]) if len(argv) > 1 else 3
    counts = Counter(re.findall(r"[a-z]+", text.lower()))
    for word, count in sorted(counts.items(), key=lambda x: (-x[1], x[0]))[:n]:
        print(word, count)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
'''

_INTERVALS_TEST = '''import unittest
from intervals import merge


class T(unittest.TestCase):
    def test_merging(self):
        self.assertEqual(merge([]), [])
        self.assertEqual(merge([(1, 3), (2, 4)]), [(1, 4)])
        self.assertEqual(merge([(1, 2), (2, 3)]), [(1, 3)])
        self.assertEqual(merge([(5, 6), (1, 2)]), [(1, 2), (5, 6)])
        self.assertEqual(merge([(1, 10), (2, 3), (4, 5)]), [(1, 10)])
        self.assertEqual(merge([(4, 5), (1, 2), (2, 4), (7, 7)]), [(1, 5), (7, 7)])
        self.assertEqual(merge([(0.5, 1.5), (1.25, 2)]), [(0.5, 2)])

    def test_lists_as_pairs(self):
        self.assertEqual(merge([[1, 3], [2, 4]]), [(1, 4)])

    def test_input_is_left_alone(self):
        given = [(5, 6), (1, 2), (2, 3)]
        merge(given)
        self.assertEqual(given, [(5, 6), (1, 2), (2, 3)])

    def test_backwards_pair(self):
        with self.assertRaises(ValueError):
            merge([(1, 2), (3, 1)])
'''
_INTERVALS = '''def merge(intervals):
    out = []
    for start, end in sorted((tuple(p) for p in intervals), key=lambda p: p[0]):
        if start > end:
            raise ValueError((start, end))
        if out and start <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], end))
        else:
            out.append((start, end))
    return out
'''

_DURATION_TEST = '''import unittest
from duration import parse_duration, format_duration


class T(unittest.TestCase):
    def test_parse(self):
        for text, n in (("1h30m15s", 5415), ("45m", 2700), ("2h", 7200), ("90s", 90), ("1H5S", 3605), ("0s", 0),
                        ("10m0s", 600)):
            self.assertEqual(parse_duration(text), n, text)

    def test_parse_refuses(self):
        for text in ("", "15", "1m2h", "1.5h", "m", "1h 30m", "1h1h", "-5m", "5 m", "abc"):
            with self.assertRaises(ValueError, msg=text):
                parse_duration(text)

    def test_format(self):
        for n, text in ((5415, "1h30m15s"), (3600, "1h"), (0, "0s"), (90, "1m30s"), (3605, "1h5s"), (59, "59s"),
                        (86400, "24h")):
            self.assertEqual(format_duration(n), text, n)

    def test_format_refuses(self):
        with self.assertRaises(ValueError):
            format_duration(-1)

    def test_round_trip(self):
        for n in (1, 61, 3599, 3661, 100000):
            self.assertEqual(parse_duration(format_duration(n)), n)
'''
_DURATION = '''import re

_RE = re.compile(r"(?:(\\d+)h)?(?:(\\d+)m)?(?:(\\d+)s)?")


def parse_duration(text):
    m = _RE.fullmatch(str(text).lower())
    if not text or not m or not any(m.groups()):
        raise ValueError(text)
    h, mi, s = (int(g) if g else 0 for g in m.groups())
    return h * 3600 + mi * 60 + s


def format_duration(seconds):
    if seconds < 0:
        raise ValueError(seconds)
    h, rest = divmod(int(seconds), 3600)
    mi, s = divmod(rest, 60)
    return "".join(f"{n}{unit}" for n, unit in ((h, "h"), (mi, "m"), (s, "s")) if n) or "0s"
'''

_STATS_TEST = '''import os
import unittest
from stats import column_stats


class T(unittest.TestCase):
    def setUp(self):
        with open("_practice_data.csv", "w", encoding="utf-8", newline="") as f:
            f.write('name,weight,note,empty\\n"Bolt, long",2.5,ok,\\nNut,1,,\\nWasher,  ,thin,\\n'
                    'Plate,10.5,"a, b",\\n')

    def tearDown(self):
        os.remove("_practice_data.csv")

    def test_numbers(self):
        got = column_stats("_practice_data.csv", "weight")
        self.assertEqual(got["count"], 3)
        self.assertIsInstance(got["count"], int)
        self.assertEqual((got["min"], got["max"]), (1.0, 10.5))
        self.assertAlmostEqual(got["mean"], 14 / 3)

    def test_nothing_to_count(self):
        self.assertEqual(column_stats("_practice_data.csv", "empty"),
                         {"count": 0, "min": None, "max": None, "mean": None})

    def test_no_such_column(self):
        with self.assertRaises(KeyError):
            column_stats("_practice_data.csv", "height")

    def test_not_a_number(self):
        with self.assertRaises(ValueError):
            column_stats("_practice_data.csv", "note")
'''
_STATS = '''import csv


def column_stats(path, column):
    with open(path, encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        if column not in (reader.fieldnames or []):
            raise KeyError(column)
        values = [float(row[column]) for row in reader if (row[column] or "").strip()]
    if not values:
        return {"count": 0, "min": None, "max": None, "mean": None}
    return {"count": len(values), "min": min(values), "max": max(values), "mean": sum(values) / len(values)}
'''

BUILD = [
    {"id": "build-roman", "kind": "build", "title": "Roman numerals, both ways",
     "brief": "Write roman.py in the working folder with two functions. to_roman(n) takes a whole number from 1 to "
              "3999 and returns its Roman numeral in upper case. from_roman(s) takes a Roman numeral and returns "
              "the number; it accepts lower case. to_roman raises ValueError for a number outside 1 to 3999. "
              "from_roman raises ValueError for text that is not a correctly written numeral, for example 'IIII', "
              "'VX', 'IC', '' or 'abc'.",
     "files": {}, "check": {"type": "tests", "files": {"_practice_check_roman.py": _ROMAN_TEST},
                            "module": "_practice_check_roman"},
     "solution": {"roman.py": _ROMAN}},
    {"id": "build-wordfreq", "kind": "build", "title": "A word counter for the command line",
     "brief": "Write wordfreq.py in the working folder. Run as `python wordfreq.py <file> [N]` it prints the N most "
              "frequent words of the text file, N being 3 when it is not given. One word per line as `word count` "
              "with a single space between, the most frequent first; words with the same count in alphabetical "
              "order. A word is a run of the letters a to z: upper and lower case are the same word and it is "
              "printed in lower case, and every other character (digits too) separates words. With no file named, "
              "or a file that cannot be read, it prints one line starting with `error:` and exits with code 2.",
     "files": {}, "check": {"type": "tests", "files": {"_practice_check_wordfreq.py": _WORDFREQ_TEST},
                            "module": "_practice_check_wordfreq"},
     "solution": {"wordfreq.py": _WORDFREQ}},
    {"id": "build-intervals", "kind": "build", "title": "Merge overlapping intervals",
     "brief": "Write intervals.py in the working folder with merge(intervals). It takes a list of (start, end) "
              "pairs of numbers, in any order, each given as a tuple or a list, and returns a new list of tuples "
              "sorted by start in which pairs that overlap or touch (one ends exactly where the next starts) are "
              "joined into one. The list it was given is not changed. A pair whose start is above its end raises "
              "ValueError.",
     "files": {}, "check": {"type": "tests", "files": {"_practice_check_intervals.py": _INTERVALS_TEST},
                            "module": "_practice_check_intervals"},
     "solution": {"intervals.py": _INTERVALS}},
    {"id": "build-duration", "kind": "build", "title": "Durations as text",
     "brief": "Write duration.py in the working folder with parse_duration(text) and format_duration(seconds). "
              "parse_duration turns text such as '1h30m15s', '45m', '2h' or '90s' into a whole number of seconds. "
              "The units are h, m and s, each at most once and in that order, each with a whole number in front of "
              "it and nothing between; upper or lower case. Anything else raises ValueError: '', '15', '1m2h', "
              "'1.5h', 'm', '1h 30m'. format_duration turns a whole number of seconds, 0 or more, into the shortest "
              "such text, leaving out a part that is zero: 5415 -> '1h30m15s', 3600 -> '1h', 90 -> '1m30s', and 0 "
              "-> '0s'. A negative number raises ValueError.",
     "files": {}, "check": {"type": "tests", "files": {"_practice_check_duration.py": _DURATION_TEST},
                            "module": "_practice_check_duration"},
     "solution": {"duration.py": _DURATION}},
    {"id": "build-csvstats", "kind": "build", "title": "Statistics of one CSV column",
     "brief": "Write stats.py in the working folder with column_stats(path, column). It reads a comma-separated "
              "file that has a header row (use the csv module: a cell may hold a comma inside quotes) and returns a "
              "dict with the keys count, min, max and mean for the named column: count an int, the others floats. "
              "A cell that is empty or only spaces is skipped. A column that is not in the header raises KeyError. "
              "A cell that is not a number raises ValueError. When no cell holds a number, count is 0 and min, max "
              "and mean are None.",
     "files": {}, "check": {"type": "tests", "files": {"_practice_check_stats.py": _STATS_TEST},
                            "module": "_practice_check_stats"},
     "solution": {"stats.py": _STATS}},
]

# ---------------------------------------------------------------- fix
_SEARCH = '''def find(items, target):
    """The index of target in the sorted list items, or -1 when it is not there."""
    lo, hi = 0, len(items) - 1
    while lo {op} hi:
        mid = (lo + hi) // 2
        if items[mid] == target:
            return mid
        if items[mid] < target:
            lo = mid + 1
        else:
            hi = mid - 1
    return -1
'''
_SEARCH_TEST = '''import unittest
from search import find


class T(unittest.TestCase):
    def test_every_place(self):
        for size in range(0, 10):
            items = [n * 3 for n in range(size)]
            for i, value in enumerate(items):
                self.assertEqual(find(items, value), i, (items, value))
            for missing in (-1, 1, size * 3 + 1):
                self.assertEqual(find(items, missing), -1, (items, missing))
'''

_DATES = '''def is_leap(year):
    return {rule}


def days_in_month(year, month):
    if month == 2:
        return 29 if is_leap(year) else 28
    return 30 if month in (4, 6, 9, 11) else 31


def day_of_year(year, month, day):
    """1 for the first of January."""
    return sum(days_in_month(year, m) for m in range(1, month)) + day
'''
_DATES_TEST = '''import unittest
from dates import day_of_year, days_in_month


class T(unittest.TestCase):
    def test_days(self):
        self.assertEqual(day_of_year(2023, 1, 1), 1)
        self.assertEqual(day_of_year(2023, 12, 31), 365)
        self.assertEqual(day_of_year(2024, 12, 31), 366)
        self.assertEqual(day_of_year(1900, 3, 1), 60)
        self.assertEqual(day_of_year(2000, 3, 1), 61)
        self.assertEqual(day_of_year(2400, 12, 31), 366)
        self.assertEqual(day_of_year(2100, 12, 31), 365)

    def test_february(self):
        self.assertEqual([days_in_month(y, 2) for y in (1900, 2000, 2023, 2024)], [28, 29, 28, 29])
'''

_CACHE = '''from collections import OrderedDict


class LRUCache:
    """Keeps at most `size` items. When it is full, the item that was read or written longest ago is dropped."""

    def __init__(self, size):
        self.size = size
        self.items = OrderedDict()

    def get(self, key, default=None):
        if key in self.items:
{get}            return self.items[key]
        return default

    def put(self, key, value):
        if key in self.items:
            self.items[key] = value
{put}            return
        self.items[key] = value
        if len(self.items) > self.size:
            self.items.popitem(last=False)
'''
_CACHE_TEST = '''import unittest
from cache import LRUCache


class T(unittest.TestCase):
    def test_a_read_item_stays(self):
        c = LRUCache(2)
        c.put("a", 1)
        c.put("b", 2)
        self.assertEqual(c.get("a"), 1)
        c.put("c", 3)
        self.assertEqual((c.get("a"), c.get("b"), c.get("c")), (1, None, 3))

    def test_a_rewritten_item_stays(self):
        c = LRUCache(2)
        c.put("a", 1)
        c.put("b", 2)
        c.put("a", 10)
        c.put("c", 3)
        self.assertEqual((c.get("a"), c.get("b"), c.get("c")), (10, None, 3))

    def test_plain_use(self):
        c = LRUCache(2)
        self.assertEqual(c.get("x", "none"), "none")
        for i, key in enumerate("abc"):
            c.put(key, i)
        self.assertEqual((c.get("a"), c.get("b"), c.get("c")), (None, 1, 2))
'''

_TEXT = '''def dedupe(lines, ignore_case=False):
    """The lines without repeats, in the order they first appear. With ignore_case, 'A' and 'a' are the same
    line and the spelling seen first is kept."""
    seen = set()
    out = []
    for line in lines:
        key = line.lower() if ignore_case else line
        if key not in seen:
            seen.add({what})
            out.append(line)
    return out
'''
_TEXT_TEST = '''import unittest
from text import dedupe


class T(unittest.TestCase):
    def test_plain(self):
        self.assertEqual(dedupe(["b", "a", "b", "A", "a"]), ["b", "a", "A"])
        self.assertEqual(dedupe([]), [])

    def test_ignoring_case(self):
        self.assertEqual(dedupe(["A", "a", "A"], ignore_case=True), ["A"])
        self.assertEqual(dedupe(["b", "B", "b", "a", "A"], ignore_case=True), ["b", "a"])
        self.assertEqual(dedupe(["One", "two", "ONE", "Two"], True), ["One", "two"])
'''

FIX = [
    {"id": "fix-search", "kind": "fix", "title": "A search that misses values",
     "brief": "search.py in the working folder has find(items, target). It should return the index of target in a "
              "sorted list, or -1 when it is not there. For some lists it returns -1 for a value that is in the "
              "list. Find the fault and fix it in search.py. Keep the function's name and what it returns.",
     "files": {"search.py": _SEARCH.format(op="<")},
     "check": {"type": "tests", "files": {"_practice_check_search.py": _SEARCH_TEST},
               "module": "_practice_check_search"},
     "solution": {"search.py": _SEARCH.format(op="<=")}},
    {"id": "fix-dates", "kind": "fix", "title": "A day of the year that is off by one",
     "brief": "dates.py in the working folder has day_of_year(year, month, day), which should give 1 for the first "
              "of January and 365 or 366 for the last of December. In some years it is one day off. Find the "
              "fault and fix it in dates.py. Keep the functions' names.",
     "files": {"dates.py": _DATES.format(rule="year % 4 == 0 and year % 100 != 0")},
     "check": {"type": "tests", "files": {"_practice_check_dates.py": _DATES_TEST},
               "module": "_practice_check_dates"},
     "solution": {"dates.py": _DATES.format(rule="year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)")}},
    {"id": "fix-cache", "kind": "fix", "title": "A cache that drops the wrong item",
     "brief": "cache.py in the working folder has LRUCache; its docstring says what it must do. When it is full it "
              "sometimes drops an item that was read or written again only a moment ago. Find what is wrong and "
              "fix it in cache.py. Keep the class's name and its methods.",
     "files": {"cache.py": _CACHE.format(get="", put="")},
     "check": {"type": "tests", "files": {"_practice_check_cache.py": _CACHE_TEST},
               "module": "_practice_check_cache"},
     "solution": {"cache.py": _CACHE.format(get="            self.items.move_to_end(key)\n",
                                            put="            self.items.move_to_end(key)\n")}},
    {"id": "fix-dedupe", "kind": "fix", "title": "Repeats that are not removed",
     "brief": "text.py in the working folder has dedupe(lines, ignore_case=False); its docstring says what it must "
              "do. With ignore_case it lets some repeats through. Find the fault and fix it in text.py. Keep the "
              "function's name and arguments.",
     "files": {"text.py": _TEXT.format(what="line")},
     "check": {"type": "tests", "files": {"_practice_check_text.py": _TEXT_TEST}, "module": "_practice_check_text"},
     "solution": {"text.py": _TEXT.format(what="key")}},
]

# ---------------------------------------------------------------- test
_SLUG = '''import re


def slugify(text):
    """'Hello, World!' -> 'hello-world'. Lower case; every run of characters that are not a-z or 0-9 becomes one
    dash; no dash at the start or at the end; '' when nothing is left."""
    return {body}
'''
_SLUG_SOLUTION = '''import unittest
from slug import slugify


class T(unittest.TestCase):
    def test_it(self):
        self.assertEqual(slugify("Hello, World!"), "hello-world")
        self.assertEqual(slugify("  a  b "), "a-b")
        self.assertEqual(slugify("A1 b2"), "a1-b2")
        self.assertEqual(slugify("--x--"), "x")
        self.assertEqual(slugify("!!!"), "")
'''

_RATIO = '''def percent(part, whole, places=1):
    """part as a percentage of whole, rounded to `places` decimal places: percent(1, 3) -> 33.3.
    A whole of 0 raises ValueError. A negative part or a negative whole raises ValueError.
    The result may be above 100."""
{body}
'''
_RATIO_OK = '''    if whole == 0:
        raise ValueError("whole is zero")
    if part < 0 or whole < 0:
        raise ValueError("negative")
    return round(100 * part / whole, places)'''
_RATIO_SOLUTION = '''import unittest
from ratio import percent


class T(unittest.TestCase):
    def test_values(self):
        self.assertEqual(percent(1, 3), 33.3)
        self.assertEqual(percent(1, 3, 2), 33.33)
        self.assertEqual(percent(1, 3, 0), 33.0)
        self.assertEqual(percent(3, 2), 150.0)

    def test_refused(self):
        for part, whole in ((1, 0), (-1, 2), (1, -2)):
            with self.assertRaises(ValueError):
                percent(part, whole)
'''

_PAL = '''def is_palindrome(text):
    """True when text reads the same both ways, looking only at its letters and digits and ignoring case:
    'A man, a plan, a canal: Panama' -> True. Text with no letter or digit in it is not a palindrome."""
{body}
'''
_PAL_OK = '''    s = [c.lower() for c in text if c.isalnum()]
    return bool(s) and s == s[::-1]'''
_PAL_SOLUTION = '''import unittest
from pal import is_palindrome


class T(unittest.TestCase):
    def test_it(self):
        self.assertTrue(is_palindrome("A man, a plan, a canal: Panama"))
        self.assertTrue(is_palindrome("Abba"))
        self.assertFalse(is_palindrome("abc"))
        self.assertFalse(is_palindrome("abca"))
        self.assertFalse(is_palindrome(""))
        self.assertFalse(is_palindrome("!!"))
'''

TEST = [
    {"id": "test-slug", "kind": "test", "title": "Tests for a slug maker",
     "brief": TEST_BRIEF.format(name="slug.py", what="slugify(text)", test="test_slug.py"),
     "files": {"slug.py": _SLUG.format(body='re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")')},
     "check": {"type": "mutants", "target": "slug.py", "mutants": [
         _SLUG.format(body='re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-")'),
         _SLUG.format(body='re.sub(r"[^a-z0-9]+", "-", text.lower())'),
         _SLUG.format(body='re.sub(r"[^a-z0-9]", "-", text.lower()).strip("-")'),
         _SLUG.format(body='re.sub(r"[^a-z]+", "-", text.lower()).strip("-")')]},
     "solution": {"test_slug.py": _SLUG_SOLUTION}},
    {"id": "test-percent", "kind": "test", "title": "Tests for a percentage",
     "brief": TEST_BRIEF.format(name="ratio.py", what="percent(part, whole, places=1)", test="test_ratio.py"),
     "files": {"ratio.py": _RATIO.format(body=_RATIO_OK)},
     "check": {"type": "mutants", "target": "ratio.py", "mutants": [
         _RATIO.format(body=_RATIO_OK.replace('    if whole == 0:\n        raise ValueError("whole is zero")\n', "")),
         _RATIO.format(body=_RATIO_OK.replace("part < 0 or whole < 0", "part < 0")),
         _RATIO.format(body=_RATIO_OK.replace("whole, places)", "whole, 1)")),
         _RATIO.format(body=_RATIO_OK.replace("round(100 * part / whole, places)",
                                              "min(100.0, round(100 * part / whole, places))"))]},
     "solution": {"test_ratio.py": _RATIO_SOLUTION}},
    {"id": "test-palindrome", "kind": "test", "title": "Tests for a palindrome check",
     "brief": TEST_BRIEF.format(name="pal.py", what="is_palindrome(text)", test="test_pal.py"),
     "files": {"pal.py": _PAL.format(body=_PAL_OK)},
     "check": {"type": "mutants", "target": "pal.py", "mutants": [
         _PAL.format(body=_PAL_OK.replace("c.lower() for c", "c for c")),
         _PAL.format(body=_PAL_OK.replace("[c.lower() for c in text if c.isalnum()]", "list(text.lower())")),
         _PAL.format(body=_PAL_OK.replace("bool(s) and s == s[::-1]", "s == s[::-1]")),
         _PAL.format(body=_PAL_OK.replace("s == s[::-1]", "s[0] == s[-1]"))]},
     "solution": {"test_pal.py": _PAL_SOLUTION}},
]

# ---------------------------------------------------------------- review
REVIEW = [
    _review("review-average", "A mean that is too high", '''
def average(values):
    """The mean of a list of numbers; 0.0 for an empty list."""
    if not values:
        return 0.0
    total = 0
    for v in values:
        total += v
    return total / (len(values) - 1)
''', 8),
    _review("review-largest", "The wrong one of two equal numbers", '''
def index_of_largest(items):
    """The position of the largest number in a list that is not empty; the first one when several are equal."""
    best = 0
    for i in range(1, len(items)):
        if items[i] >= items[best]:
            best = i
    return best
''', 5),
    _review("review-minutes", "Minutes that should be refused", '''
def to_minutes(text):
    """'2:05' -> 125. Hours and minutes with a colon between; the minutes must be 0 to 59."""
    hours, minutes = text.split(":")
    hours, minutes = int(hours), int(minutes)
    if minutes < 0 or minutes > 60:
        raise ValueError("minutes must be 0 to 59")
    return hours * 60 + minutes
''', 5),
    _review("review-discount", "A discount that is far too large", '''
def price_after_discount(price, percent):
    """The price with `percent` per cent taken off, never below zero. percent is 0 to 100."""
    if not 0 <= percent <= 100:
        raise ValueError("percent must be 0 to 100")
    reduced = price - price * percent
    return max(0, reduced)
''', 5),
    _review("review-merge", "A merge that loses or repeats items", '''
def merge_sorted(a, b):
    """Two sorted lists merged into one sorted list."""
    out, i, j = [], 0, 0
    while i < len(a) and j < len(b):
        if a[i] <= b[j]:
            out.append(a[i])
            i += 1
        else:
            out.append(b[j])
            j += 1
    out.extend(a[i:])
    out.extend(b[i:])
    return out
''', 12),
    _review("review-chunks", "A size that should be refused", '''
def chunks(items, size):
    """The list cut into pieces of `size` items; the last piece may be shorter. size must be 1 or more."""
    if size < 0:
        raise ValueError("size must be 1 or more")
    return [items[i:i + size] for i in range(0, len(items), size)]
''', 3),
]

JOBS = BUILD + FIX + TEST + REVIEW
