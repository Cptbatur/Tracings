"""Lines, areas and points of a cable / pipeline notice, read from the wording of the notice.

Rule numbers refer to .claude/shared-memory/kablo-kurallari.md, section 4 (option 2, approved
by the master on 2026-12-27). The wording decides what is joined, never the distance:

  1  a page break or a bare paragraph number continues the same line
     (exception: after a bare number, a jump of more than 500 NM starts a new line)
  2  "continued:" continues the same line
  3  "and" starts a new line, not joined to the previous position
  4  a section name or cable number starts a new line
  5  a long leg inside one "joining" list is kept
  6  "in depths of less than 200m": what lies between the parts is not published -> gaps
  7  each paragraph has its own type: joining = LINE, bounded by = AREA, in position = POINT
  8  "300m wide, centred on a line", "1km either side", "1000m corridor" -> width_nm
  9  an area is not split by distance
  10 a repeated position is kept
"""
import re
from itertools import combinations
from math import asin, cos, radians, sin, sqrt

NEW_LINE_JUMP_NM = 500.0  # rule 1, exception
SAME_PLACE_NM = 0.1  # parts whose ends are this close leave no gap
TOUCHING_NM = 1.0  # a branch that ends this close to another part is connected to it
METRES_PER_NM = 1852.0

POSITION = re.compile(  # same pattern as scraper.extract_coordinates
    r'(\d{1,2})\s*°\s*(\d{1,2}(?:\.\d+)?)?\s*\'?\s*(?:(\d{1,2}(?:\.\d+)?)\s*["”])?\s*([NS])\b[\s\.,]*'
    r'(\d{1,3})\s*°\s*(\d{1,2}(?:\.\d+)?)?\s*\'?\s*(?:(\d{1,2}(?:\.\d+)?)\s*["”])?\s*([EW])\b',
    re.IGNORECASE)
UNREAD_POSITION = re.compile(r'\d\s*°\s*\d')
NOTICE_ID = re.compile(r'\d{1,5}\([TP]\)/\d{2,4}')
# Printed on every page or around the wording, never part of it.
PAGE_FURNITURE = re.compile(r'2\.\d{1,3}|W+k+\s*[\d/]+|\([\w ]*DATUM\)|Source:.*|Charts? affected.*', re.IGNORECASE)
PARAGRAPH_NO = re.compile(r'(?m)^[\s*]*\d{1,2}\.(?!\d)\s*')
TABLE_HEADING = re.compile(
    r'\b(?:(?:Segment|Location|Cable|Depth|Former|New|Designation)\s+)?(?:Approximate\s+)?Positions?\b'
    r'|\bSegment\s+Approximate\s+positions?\b')
LINE_END_NOTE = re.compile(r'\((?:shore|SPM|seaward[^)]*)\)', re.IGNORECASE)

# Rule 7. Tried on the last sentence first; the first match decides.
CABLE = r'\b(?:cables?|pipes?|pipelines?)\b'
SENTENCE_TYPES = [(kind, re.compile(rx, re.IGNORECASE)) for kind, rx in (
    ('AREA', r'\bbounded\b'),
    ('LINE', r'\bjoining\b|centred on a line|either side of the following|\bcorridor\b|along (?:a|the) line'
             r'|\blines? through\b|following routes?\b'),
    ('LINE', CABLE + r'.*\bbetween (?:the following )?positions\b'),
    ('LINE', CABLE + r'.*\b(?:laying|works)\b.*\bvicinity of(?: the following positions)?\W*$'),
    ('LINE', r'\bcables? exist in the following positions'),
    ('LINE', r'\bproposed (?:cable route )?positions\b.*\blisted below'),
    ('POINT', r'\bpositions?\b|\bas follows\b|\bfollowing\b.*\bbuoys\b|\bvicinity of\W*$'),
)]
# "A pipeline ... between the new superbuoy and the shore in position X": the superbuoy is not repeated.
FROM_EARLIER_POSITION = re.compile(CABLE + r'.*\bbetween the .+ and .+ in position\W*$', re.IGNORECASE)
PROSE = re.compile(r'\b(?:is|are|was|were|has|have|been|exists?|consist\w*|taking)\b|[a-z]{2}\. ')
UNFINISHED_NAME = re.compile(r'(?:\b(?:Al|El|as|az|de|del|of|to|and)|[-–])$')  # the name goes on in the next row

SHELF_ONLY = re.compile(r'less than 200\s*m\b', re.IGNORECASE)
# Ruling of 2026-12-27 (kablo-kurallari.md, section 7): with the 200m wording and one cable described,
# sections named after single places are parts of that cable.
ONE_SYSTEM = re.compile(r'\bthe (?:[\w&-]+ )*(?:cable|pipeline) (?:system )?joining the following positions'
                        r'|\bcable is made up of many segments', re.IGNORECASE)
# Which sections are connected, read by hand from the UKHO diagram; it overrides the pairs from the wording.
# Used for the connections only, never for positions.
DIAGRAM_CONNECTIONS = {
    '1036(P)/26': ('KM', 'ML', 'KN', 'MN'),  # annual T&P 2026 p. 2.185, diagram of 5328(P)/24, same sections
}
ONE_CABLE = re.compile(r'^\W*A submarine (?:\w+ )?(?:cable|pipeline)\b', re.IGNORECASE)
BETWEEN_TWO_PLACES = re.compile(r'\bbetween\b.+\band\b', re.IGNORECASE)
METRES = r'(\d+(?:\.\d+)?)\s*(m|km)'
WIDTHS = [(re.compile(METRES + rx, re.IGNORECASE), share) for rx, share in (
    (r'\s+wide,?\s+centred on a line', 0.5),
    (r'\s+corridor', 0.5),
    (r'\s+either side of the following', 1.0),
)]
WIDTH_OF_EVERY_LINE = re.compile(METRES + r'\b[^.]*\beither side of the (?:submarine )?(?:cable|pipeline)', re.IGNORECASE)


class _Doubtful(Exception):
    """The wording is not understood; the caller keeps the old geometry."""


class _Part:
    def __init__(self, kind, point, route=0, width=None, prose=False, name=''):
        self.kind, self.points, self.width, self.prose = kind, [point], width, prose
        self.name = name
        self.route = route  # same number: parts of one named route, or of one sentence without names


def _distance_nm(a, b):
    la1, la2 = radians(a[0]), radians(b[0])
    h = sin((la2 - la1) / 2) ** 2 + cos(la1) * cos(la2) * sin(radians(b[1] - a[1]) / 2) ** 2
    return 2 * 3440.065 * asin(min(1.0, sqrt(h)))


def _half_width_nm(match, share):
    return round(float(match[1]) * (1000 if match[2].lower() == 'km' else 1) * share / METRES_PER_NM, 4)


def _wording(text):
    """The notice without headings, page furniture, source and chart list."""
    lines = [re.sub(r'\s+', ' ', line).strip() for line in text.strip().split('\n')]
    notice_id = NOTICE_ID.match(lines[0])
    out, i = [], 0
    while i < len(lines):
        if notice_id and lines[i].startswith(notice_id[0]):
            # A heading repeated on a new page ends with "(continued)", sometimes some lines further on.
            i = next((j for j in range(i, min(i + 4, len(lines))) if '(continued)' in lines[j].lower()), i)
        elif not PAGE_FURNITURE.fullmatch(lines[i]):
            out.append(lines[i])
        i += 1
    return '\n'.join(out)


def _plain(between):
    """Wording between two positions, without paragraph numbers, table headings and end notes."""
    s = re.sub(r'^[\s.,;)*]+', '', LINE_END_NOTE.sub('', between))
    s = TABLE_HEADING.sub(' ', PARAGRAPH_NO.sub('', s))
    return re.sub(r'\s+', ' ', s).strip(' *(')


def _introduction(plain):
    """(type, sentence, what follows it) of the last sentence that introduces positions."""
    parts = re.split(r'(?<=:)\s+|(?<=[a-z0-9)\]]\.)\s+(?=[A-Z*])', plain)
    for i in range(len(parts) - 1, -1, -1):
        for kind, rx in SENTENCE_TYPES:
            if rx.search(parts[i]):
                return kind, parts[i], parts[-1] if i < len(parts) - 1 else ''
    return None, '', plain


def _name(label):
    s = re.sub(r'\[[^\]]*\]?', ' ', label)  # [chart numbers]
    s = re.sub(r'^\W*and\b', ' ', s)
    s = re.sub(r'^\W*[a-z]\.(?=\s|$)', ' ', s)  # list letter
    return re.sub(r'\s+', ' ', s).strip(' *:.,;()')


def _is_linear(name):
    """"Italy (Savona) to Egypt (Port Said)" has one start and one end; more places mean branches."""
    places = re.sub(r'\([^)]*\)', '', name)
    return len(re.findall(r'\bto\b', places)) == 1 and not re.search(r',|\band\b', places)


def _read_parts(wording):
    """(parts, numbers of the routes with one start and one end, numbers of the single-cable routes)"""
    from scraper import parse_coord  # imported here: scraper imports this module
    parts, linear, one_cable = [], set(), set()
    kind = width = None
    name, route, pos, before = '', 0, 0, ''

    for match in POSITION.finditer(wording):
        between, pos = wording[pos:match.start()], match.end()
        point = parse_coord(*match.groups())
        if point is None:
            raise _Doubtful('position out of range')
        plain, previous, before = _plain(between), before, between
        last = parts[-1] if parts else None

        def start(k, prose=False):
            parts.append(_Part(k, point, route, width if k == 'LINE' else None, prose, name))

        def new_route(new_name):
            nonlocal name, route
            name, route = new_name, route + 1
            if _is_linear(name):
                linear.add(route)

        repeated_heading = re.search(r'\band Position\b', between) and 'Segment' not in between
        if last and (not plain or repeated_heading or re.fullmatch(r'continued:?', plain, re.IGNORECASE)):
            jump = kind == 'LINE' and not plain and PARAGRAPH_NO.search(between) \
                and _distance_nm(last.points[-1], point) > NEW_LINE_JUMP_NM
            if jump:
                start(kind)
            else:
                last.points.append(point)
                if last.prose and len(last.points) > 2:
                    raise _Doubtful('list of positions without a known introduction')
            continue

        found, sentence, rest = _introduction(plain)
        if found:
            kind = found
            width = next((_half_width_nm(m, share) for rx, share in WIDTHS if (m := rx.search(sentence))), None)
            new_route(_name(rest))
            if ONE_CABLE.search(sentence):
                one_cable.add(route)
                if BETWEEN_TWO_PLACES.search(sentence):
                    linear.add(route)
            if len(parts) == 1 and len(last.points) == 1 and FROM_EARLIER_POSITION.search(sentence):
                parts.append(_Part('LINE', last.points[0], route))
                parts[-1].points.append(point)
                kind = 'LINE'
            else:
                start(kind)
        elif last is None:
            raise _Doubtful('positions without a known introduction')
        elif kind == 'POINT':
            last.points.append(point)
        elif re.fullmatch(r'and', plain, re.IGNORECASE) and len(last.points) == 1 \
                and re.search(r'\bpositions?\s*$', previous) and not PARAGRAPH_NO.search(between):
            last.points.append(point)  # "between positions A and B"
        else:
            new_name = _name(plain)
            if between.rstrip().endswith('(') and wording[pos:pos + 4].lstrip('. ').startswith(')'):
                new_route(new_name)
                start('POINT')  # position of the named place itself: "Medina Bank (34°50'N 15°10'E)"
            elif PROSE.search(plain) or len(new_name) > 200 or (new_name and kind == 'AREA'):
                kind = 'POINT'
                new_route('')
                start(kind, prose=True)
            elif new_name and len(last.points) == 1 and ' ' not in new_name and UNFINISHED_NAME.search(name):
                name = f'{name} {new_name}'
                last.points.append(point)
            else:
                if new_name:
                    new_route(new_name)
                start(kind)

    if UNREAD_POSITION.search(POSITION.sub('', wording)):
        raise _Doubtful('a position could not be read')
    return parts, linear, one_cable


def _to_line_nm(p, line):
    def nearest_on(a, b):
        k = cos(radians(p[0]))
        ax, ay, bx, by = (a[1] - p[1]) * k, a[0] - p[0], (b[1] - p[1]) * k, b[0] - p[0]
        dx, dy = bx - ax, by - ay
        sq = dx * dx + dy * dy
        t = max(0.0, min(1.0, -(ax * dx + ay * dy) / sq)) if sq else 0.0
        return 60 * sqrt((ax + t * dx) ** 2 + (ay + t * dy) ** 2)
    return min(nearest_on(a, b) for a, b in zip(line, line[1:])) if len(line) > 1 else _distance_nm(p, line[0])


def _touching(lines):
    return any(_to_line_nm(end, other) <= TOUCHING_NM
               for a in lines for other in lines if other is not a for end in (a[0], a[-1]))


def _chain(lines):
    """One start, one end: the parts are listed in order, but each may be written from either end.
    Joins them in that order with the shortest total length."""
    best = [(0.0, []), (0.0, [])]  # last part as written / reversed
    for a, b in zip(lines, lines[1:]):
        best = [min((best[i][0] + _distance_nm(out, into), best[i][1] + [[out, into]])
                    for i, out in enumerate((a[-1], a[0])))
                for into in (b[0], b[-1])]
    return min(best)[1]


def _nearest_ends(a, b):
    return list(min(([p, q] for p in (a[0], a[-1]) for q in (b[0], b[-1])), key=lambda e: _distance_nm(*e)))


def _all_pairs(lines):
    """Branched route: the notice does not say which parts are connected, so every two parts are
    a candidate, each time between their nearest ends."""
    return [_nearest_ends(a, b) for a, b in combinations(lines, 2)]


def _gaps_between_sections(parts, connections):
    """One cable in sections named after single places."""
    lines = [p for p in parts if p.kind == 'LINE']
    if any(re.search(r'\bto\b', p.name) for p in lines):
        return []  # "X to Y" names a cable of its own
    return [_nearest_ends(a.points, b.points) for a, b in combinations(lines, 2)
            if a.route != b.route and (connections is None or any(
                {a.name.split(' ')[0], b.name.split(' ')[0]} == set(pair) for pair in connections))]


def _gaps(parts, linear, one_cable, shelf_only):
    gaps = []
    for route in sorted({p.route for p in parts if p.kind == 'LINE'}):
        lines = [p.points for p in parts if p.kind == 'LINE' and p.route == route]
        # Rule 6, and "A submarine cable ... joining" (one cable) printed as parts that do not touch:
        # 2686(P)/26, 1822(P)/25. The second is read from the wording only, UKHO does not say it.
        if not (shelf_only or route in one_cable and not _touching(lines)):
            continue
        gaps += (_chain if route in linear else _all_pairs)(lines)
    return [g for g in gaps if _distance_nm(*g) > SAME_PLACE_NM]


def cable_shapes(title, text):
    """{"shapes": [{"type", "points", "width_nm"?}], "gaps": [[end, end], ...], "shelf_only": bool}, or None.

    None means: not a cable / pipeline notice, no positions, or wording that is not understood.
    A gap is a stretch whose position the notice does not give, between two published ends. Parts of
    differently named routes are paired only under the ruling at ONE_SYSTEM.
    """
    if not re.search(r'cable|pipeline', title or '', re.IGNORECASE):
        return None
    from scraper import extract_coordinates, normalize_text
    wording = _wording(normalize_text(text))
    try:
        parts, linear, one_cable = _read_parts(wording)
    except _Doubtful:
        return None
    if not parts:
        return None
    shelf_only = bool(SHELF_ONLY.search(wording))
    gaps = _gaps(parts, linear, one_cable, shelf_only)
    if shelf_only and ONE_SYSTEM.search(re.sub(r'\s+', ' ', wording)):
        notice_id = NOTICE_ID.match(text.strip())
        between = _gaps_between_sections(parts, DIAGRAM_CONNECTIONS.get(notice_id and notice_id[0]))
        gaps += [g for g in between if _distance_nm(*g) > SAME_PLACE_NM and g not in gaps]
    every_line = WIDTH_OF_EVERY_LINE.search(wording)

    shapes = []
    for part in parts:
        kind = 'POINT' if len(part.points) == 1 else part.kind
        if kind == 'POINT' and shapes and shapes[-1]['type'] == 'POINT':
            shapes[-1]['points'] += part.points
            continue
        shape = {'type': kind, 'points': part.points}
        width = part.width or (_half_width_nm(every_line, 1.0) if every_line else None)
        if kind == 'LINE' and width:
            shape['width_nm'] = width
        shapes.append(shape)

    used = {tuple(p) for s in shapes for p in s['points']}
    if any(tuple(c) not in used for c in extract_coordinates(text)):
        return None
    return {'shapes': shapes, 'gaps': gaps, 'shelf_only': shelf_only}
