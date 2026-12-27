"""UKHO's lists of T&P notices in force: read, checked for completeness, the newest good one chosen.

Annual list: numerical index of NP247 (annual_tp_YYYY.pdf). Monthly list: Section IA of a full weekly bulletin
(NNwknmYY.pdf); only the text of its cover and of Section IA is kept, inforce_YYYY_WW.txt, pages divided by a form feed.
A list that was read only in part would cancel notices that are in force, so a list with any problem is not used.
"""
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Optional

MONTHS = {m: i for i, m in enumerate(
    ("january", "february", "march", "april", "may", "june", "july", "august",
     "september", "october", "november", "december"), 1)}
_DAY = r'(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]+)\s+(\d{4})'
_ID = r'(\d{1,5})\s*\(\s*([TP])\s*\)\s*/\s*(\d{2})\b'
_ON_COVER = re.compile(r'T\s*&\s*P\s*Notices\s*in\s*Force', re.IGNORECASE)
_MONTHLY_TITLE = re.compile(r'In\s+Force\s+' + _DAY + r'\s*\(Former\s+In\s+Force\s+List\s+dated\s+' + _DAY, re.IGNORECASE)
_ANNUAL_TITLE = re.compile(r'NUMERICAL INDEX OF NOTICES IN FORCE ON\s+' + _DAY, re.IGNORECASE)


def make_date(day, month, year):
    try:
        return date(int(year), MONTHS[month.lower()], int(day))
    except (KeyError, ValueError):
        return None


def notice_ids(text):
    return [f"{int(n)}({t})/{y}" for n, t, y in re.findall(_ID, text)]


@dataclass
class InForceList:
    name: str
    date: Optional[date] = None
    covers: Optional[date] = None  # notices of bulletins up to this cover date are on the list if in force
    former: Optional[date] = None  # monthly: date of the list it replaces
    ids: set = field(default_factory=set)
    cancelled: set = field(default_factory=set)  # monthly: cancelled since the former list
    problems: list = field(default_factory=list)


def has_monthly_list(cover):
    return bool(_ON_COVER.search(cover))


def is_section_ia(page):
    return bool(re.match(r'\s*IA\s*(?:\n|$)', page))


def _missing_numbers(numbers, what):
    """Pages carry their number; None when they run 1, 2, 3 ... without a gap."""
    if numbers == list(range(1, len(numbers) + 1)):
        return None
    gone = sorted(set(range(1, max(filter(None, numbers), default=0) + 1)) - set(numbers))
    return f"{what} pages missing or out of order" + (f": {', '.join(map(str, gone[:10]))}" if gone else '')


def read_monthly(name, pages, cover_date):
    """pages: the cover, then Section IA. None when the cover does not announce a list and there is none.

    The list contains the notices printed in its own bulletin (true of all lists of September to December 2026),
    although the bulletin's cover date is a few days later than the date of the list.
    """
    section = [p for p in pages[1:] if is_section_ia(p)]
    if not section and not has_monthly_list(pages[0]):
        return None
    result = InForceList(name, covers=cover_date)
    text = '\n'.join(section)
    title = _MONTHLY_TITLE.search(text)
    if title:
        result.date, result.former = make_date(*title.groups()[:3]), make_date(*title.groups()[3:])
    if not (result.date and result.former and cover_date):
        result.problems.append("no date found" if section else "Section IA not found")
        return result
    if not -7 <= (cover_date - result.date).days <= 21:
        result.problems.append(f"its date does not fit the bulletin of {cover_date}")
    # "Cancelled Notices" comes first; the list starts below the heading of its table.
    parts = re.split(r'No\. of\s+Charts affected\s+Locality & Subject', text)
    if len(parts) != 2 or 'Cancelled Notices' not in parts[0]:
        result.problems.append("headings not found")
        return result
    result.cancelled = set(notice_ids(parts[0]))
    rows = [i for line in parts[1].splitlines() if re.match(r'\s*' + _ID, line) for i in notice_ids(line)[:1]]
    result.ids = set(rows)
    numbers = [int(m[-1]) if (m := re.findall(r'\bIA\.(\d+)\b', p)) else None for p in section]
    gap = _missing_numbers(numbers, 'Section IA')
    if gap:
        result.problems.append(gap)
    if 'Source: UKHO' not in section[-1]:
        result.problems.append("the end of the list is missing")
    if not rows or len(rows) != len(result.ids) or len(rows) != len(re.findall(r'\([TP]\)', parts[1])):
        result.problems.append("rows read twice or not read")
    if result.ids & result.cancelled:
        result.problems.append("the same notice in force and cancelled")
    return result


def read_annual(name, pages, printed):
    """printed: ids of the notices whose text is in the same file; the index must name exactly these."""
    index = [p for p in pages if _ANNUAL_TITLE.search(re.sub(r'\s+', ' ', p))]
    if not index:
        return None
    result = InForceList(name)
    result.date = result.covers = make_date(*_ANNUAL_TITLE.search(re.sub(r'\s+', ' ', index[0])).groups())
    result.ids = {i for p in index for i in notice_ids(p)}
    if not result.date:
        result.problems.append("no date found")
    labels = [re.findall(r'(?m)(?:^|\s)2\.(\d+)$', p.strip()) for p in pages]
    gap = _missing_numbers([int(m[-1]) if m else None for m in labels], 'Section 2')
    if gap:
        result.problems.append(gap)
    last = max((int(n) for n in re.findall(r'2\.(\d+)', pages[0])), default=0)  # table of contents
    if last != len(pages):
        result.problems.append(f"{len(pages)} pages, the contents name {last}")
    if result.ids != set(printed):
        result.problems.append(_difference("index and texts differ", set(printed) - result.ids, result.ids - set(printed)))
    return result


def _difference(what, missing, extra):
    some = lambda ids: ', '.join(sorted(ids)[:5]) + (' ...' if len(ids) > 5 else '')
    return f"{what}: {len(missing)} missing ({some(missing)}), {len(extra)} unexpected ({some(extra)})"


def check_against_former(new, former, bulletin_ids):
    """former list - cancelled + printed since = new list. bulletin_ids: {id: cover date of the weekly that printed it}"""
    if former is None:
        return f"the former list of {new.former} is not available, completeness not proven"
    if former.problems:
        return f"the former list of {new.former} is not complete: {former.problems[0]}"
    since = {i for i, d in bulletin_ids.items() if d and former.covers < d <= new.covers}
    known = former.ids | since
    expected = known - new.cancelled  # UKHO also names a few that were off the list already (751(T)/21): no harm
    if new.ids != expected:
        return _difference("does not follow from the former list", expected - new.ids, new.ids - expected)
    return None


def choose(lists, bulletin_ids):
    """(newest list without a problem or None, [warning for every newer list that was not used])"""
    monthly = {x.date: x for x in lists if x.former}
    warnings = []
    # A list without a date is looked at first: it may be the newest. Same date: the monthly one covers more bulletins.
    for x in sorted(lists, key=lambda x: (x.date or date.max, x.covers or date.max), reverse=True):
        problems = list(x.problems)
        if not problems and x.former:
            problem = check_against_former(x, monthly.get(x.former), bulletin_ids)
            if problem:
                problems.append(problem)
        if not problems:
            return x, warnings
        warnings.append(f"In-force list {x.date or ''} ({x.name}) not used: {'; '.join(problems)}")
    return None, warnings
