"""Positions, lines, areas and circles of a (T) or (P) notice, read from the wording of the notice.

Output fields: .claude/shared-memory/veri-sozlesmesi.md. The sentence that introduces a list of positions
decides what the list is; each sentence of a notice is read by itself. Distance decides only one thing:
NEW_LINE_JUMP_NM. What is not understood keeps every position and is reported in `check`.

Rules for lines (kablo-kurallari.md, section 4):
  1  a page break or a bare paragraph number continues the same list
     (exception: after a bare number, a jump of more than 500 NM starts a new line)
  2  "continued:" continues the same list
  3  "and" starts a new line or area, not joined to the previous position
  4  a name (section, cable number, area) starts a new line or area
  5  a long leg inside one list is kept
  6  "in depths of less than 200m": what lies between the parts is not published -> gaps
  7  joining / between = LINE, bounded by = AREA, in position = POINT
  8  "300m wide, centred on a line", "1km either side", "within 1M of a line" -> width_nm
  9  an area is not split by distance
  10 a repeated position is kept
Decisions of the master, 2026-12-27 (sorular-cevaplar.md): a zone set up by a radius is a CIRCLE, a distance that is
only advised is text; removed marks and former positions stay visible with their status.
"""
import re
from dataclasses import dataclass, field, replace
from itertools import combinations
from math import asin, atan2, cos, degrees, radians, sin, sqrt

DAMAGED = 'a position is not printed completely'
NEW_LINE_JUMP_NM = 500.0  # rule 1, exception
SAME_PLACE_NM = 0.1  # parts whose ends are this close leave no gap
LONG_LEG_NM = 80  # a longer straight stretch of a cable is approximate (KURALLAR 3.2)
TOUCHING_NM = 1.0  # a branch that ends this close to another part is connected to it


# ---------------------------------------------------------------- positions

def _angle(name, digits):
    return (rf'(?<!\d)(?P<{name}d>\d{{1,{digits}}})\s*°\s*(?P<{name}m>\d{{1,2}}(?:\.\d+)?)?\s*\'?\s*'
            rf'(?:(?P<{name}s>\d{{1,2}}(?:\.\d+)?)\s*["”])?\s*')


POSITION = re.compile(_angle('a', 2) + r'(?P<ns>[NS])\b[\s\.,]*' + _angle('o', 3) + r'(?P<ew>[EW])\b', re.IGNORECASE)
# A latitude followed by a longitude of which the direction letter was not printed.
NO_LETTER = re.compile(_angle('a', 2) + r'(?P<ns>[NS])\b[\s\.,]*' + _angle('o', 3) + r'(?![\d\'"]|\s*[EW]\b)', re.IGNORECASE)
# What still looks like a position after all positions were read: degrees and minutes, or a number, a sign and N/S/E/W.
UNREAD = re.compile(r'\d{1,3}\s*°\s*\d{1,3}(?:\.\d+)?\s*\'?\s*[NSEW]\b|[NS]\b[\s.,]*\d{1,3}\s*°\s*\d'
                    r'|\d\s*°\s*\d{1,3}(?:\.\d+|\s*\')[^°]{0,60}\d\s*°\s*\d{1,3}(?:\.\d+|\s*\')'  # two halves; one alone is a bearing
                    r'|\b\d{1,3}\s?[^\w\s.,;:/()+-]?\s?\d{1,2}[\'.]\d+\s?\'?\s?[NSEW]\b')
ONE_DIGIT_MINUTES = re.compile(r'°\s*\d(?!\d)')
SAME_SIGN = str.maketrans({**dict.fromkeys('º˚∘⁰', '°'), **dict.fromkeys('´`’‘′ʹʼˈ', "'"), **dict.fromkeys('”“″ʺ', '"'), **dict.fromkeys('·•∙⋅', '.')})
CELL = r'[ \t.]*\n\s*(?:[A-Za-z][A-Za-z ,\-]{0,30}\s)?\s*'  # line end, and words of a wrapped table cell


def normalize_text(txt):
    """One spelling for the marks of a position; a position broken over two lines is put together."""
    if not txt:
        return ''
    txt = txt.translate(SAME_SIGN)
    txt = re.sub(r"\s*'\s*\.\s*(?=\d)", '.', txt)
    txt = re.sub(r"'\s*\.", '.', txt)
    txt = re.sub(r'\b(\d),(\d{3})(?=\s*(?:m|metres)\b)', r'\1\2', txt)  # 1,000m
    # '5° 5\n5.79W' -> '5° 55.79W'; words of the next table cell may stand in between
    txt = re.sub(r'(\d{1,3}\s*°\s*\d)[ \t]*\n\s*(?:[A-Za-z][A-Za-z\s]*?\s)?(\d[\'\.]\d+\s*[NSEW]\b)', r'\1\2', txt)
    # '74° 07.\n57E' -> '74° 07.57E'
    txt = re.sub(r'(\d{1,3}\s*°\s*\d{1,2}\.)' + CELL + r'(\d{1,3}\s*[NSEW]\b)', r'\1\2', txt)
    # '126° 35.68\ntopmark 8E' -> '126° 35.688E': the first part has no direction letter, the second is not a position
    txt = re.sub(r'(\d{1,3}\s*°\s*\d{1,2}\.\d{1,3})' + CELL + r'(\d{1,2}\s*[NSEW]\b)(?!\s*\d)', r'\1\2', txt)
    return txt


def _to_point(m, letter=None):
    g = m.groupdict()
    if any(float(g[k] or 0) >= 60 for k in ('am', 'as', 'om', 'os')):
        return None
    lat, lon = (float(g[k + 'd']) + float(g[k + 'm'] or 0) / 60 + float(g[k + 's'] or 0) / 3600 for k in 'ao')
    if g['ns'].upper() == 'S':
        lat = -lat
    if (letter or g['ew']).upper() == 'W':
        lon = -lon
    return [round(lat, 6), round(lon, 6)] if abs(lat) <= 90 and abs(lon) <= 180 else None


def _read_positions(clean, near=()):
    """([(start, end, point)], damaged) of normalised text. A missing E or W is never made up: it is taken only when
    exactly one of the two puts the position within 60 NM of a position of the same notice or of `near`."""
    found, damaged = [], []
    for m in POSITION.finditer(clean):
        point = _to_point(m)
        if point:
            found.append((m.start(), m.end(), point))
            if ONE_DIGIT_MINUTES.search(m[0]):
                damaged.append(m[0])  # always printed with two digits: one may be lost
        else:
            damaged.append(m[0])
    known = [p for _, _, p in found] + list(near)
    for m in NO_LETTER.finditer(clean):
        if any(a < m.end() and m.start() < b for a, b, _ in found):
            continue
        damaged.append(m[0])
        options = [p for p in (_to_point(m, 'E'), _to_point(m, 'W')) if p and any(_distance_nm(p, k) < 60 for k in known)]
        if len(options) == 1:
            found.append((m.start(), m.end(), options[0]))
    found.sort()
    rest, end = '', 0
    for a, b, _ in found:
        rest, end = rest + clean[end:a] + ' ¤ ', b
    if not damaged and UNREAD.search(rest + clean[end:]):
        damaged.append(UNREAD.search(rest + clean[end:])[0])
    return found, damaged


def extract_coordinates(text, near=()):
    """Every position once, in printed order."""
    coords = []
    for _, _, point in _read_positions(normalize_text(text), near)[0]:
        if point not in coords:
            coords.append(point)
    return coords


# ---------------------------------------------------------------- wording

NOTICE_ID = re.compile(r'\d{1,5}\([TP]\)/\d{2,4}')
# Printed on every page or around the wording, never part of it.
PAGE_FURNITURE = re.compile(r'2\.\d{1,3}|W+k+\s*[\d/]+|\([\w ]*DATUM\)|Source:.*|Charts? affected.*', re.IGNORECASE)
PARAGRAPH_NO = re.compile(r'(?m)^[\s*]*\d{1,2}\.(?!\d)\s*(?:[A-Z]\.\s)?|^[\s*]*[a-z][.)] ?(?=[*A-Z])')
TABLE_HEADING = re.compile(
    r'\b(?:(?:Segment|Location|Cable|Depth|Former|New|Designation)\s+)?(?:Approximate\s+)?Positions?\b'
    r'|\bSegment\s+Approximate\s+positions?\b')
AT_THE_COAST = re.compile(r'\W{0,4}(?:at |on )?(?:the )?(?:shore|coast)(?:line)?\b(?! guard)', re.IGNORECASE)  # behind a position
LONG_COAST_NM = 20.0  # an outline closed by a longer straight side may leave a bay outside
OPEN_ARC = 3  # closing side this many times the longest other side: an open arc rather than an outline
LINE_END_NOTE = re.compile(r'\((?:shore|SPM|seaward[^)]*)\)', re.IGNORECASE)

CABLE = r'\b(?:cables?|pipes?|pipelines?)\b'
AREA_NOUN = (r'\b(?:areas?|zones?|anchorages?|sites?|farms?|fields?|grounds?|polygons?|reserves?|sanctuar(?:y|ies)|basins?|shelters?|parks?)\b')
LINE_NOUN = (r'\b(?:limits?|boundar(?:y|ies)|boundary lines?|routes?|tracks?|fairways?|breakwaters?|moles?|piers?|jett(?:y|ies)|quays?'
             r'|wharf|wharves|seawalls?|groynes?|bridges?)\b')
CHANGED = r'[^.]*\b(?:established|designated|created|introduced|amended|extended|changed|modified|exists?|closed|constructed|removed|completed|reported)\b'
LISTED = r'[^.]*\b(?:following (?:approximate )?(?:positions|areas?)|as\W+follows|in positions)\b'
# Rule 7. Tried on the last sentence first; the first match decides. "?" = only if the lists look like it, see _settle().
SENTENCE_TYPES = [(kind, re.compile(rx, re.IGNORECASE)) for kind, rx in (
    ('POINT', r'\b(?:within|radius)\b[^.]*\d[^.]*\b(?:of|from) the following (?:approximate )?positions\b'),
    ('POINT', r'\bcentred (?:on|around) (?:the )?(?:following )?(?:approximate )?positions?\b|\bcentred on\W*$'),
    ('AREA', r'\b(?:inland|landward|shoreward) of (?:a|the) lines?\b'),
    ('LINE', r'\b(?:north|south|east|west)\w* limits?\b[^.]*\bbounded by\b'),
    ('LINE', r'\bbound(?:ed)? by a line\b[^.]*\b(?:side|limit|edge)\b'),
    ('AREA', r'\bbound(?:ed)?\b|\benclosed\b|\bdelimited\b|\b(?:limits|area) defined by\b|\bwithin the following (?:area|limits)\b'
             r'|\bcoast(?:line)? and the following positions|\barea[\w ]* marked by the following positions'),
    ('LINE', r'\blines? (?:joining|connecting)\b|centred (?:on|along) (?:a|the) line|either side of the following|\bcorridor\b'
             r'|along (?:a|the) line|\blines? through\b|following routes?\b'),
    ('LINE', CABLE + r'.*\bjoin(?:ing|s|ed)?\b'),
    ('AREA', AREA_NOUN + r'.*\bjoin(?:ing|s|ed)?\b'),
    ('LINE', r'\bjoin(?:ing|s|ed)?\b|\bconnecting\b'),
    ('LINE', r'\bbetween(?: and in the vicinity of)?,? (?:the )?(?:following )?(?:approximate )?positions\b'),
    ('LINE', r'\broutes? described below\b'),
    ('LINE', CABLE + r'.*\b(?:laying|works)\b.*\bvicinity of(?: the following positions)?\W*$'),
    ('LINE', r'\bcables? exist in the following positions'),
    ('LINE', r'\bproposed (?:cable route )?positions\b.*\blisted below'),
    ('LINE?', r'\b(?:cables?|pipelines?)\b[^.]*\b(?:exists?|laid|installed|established)\b[^.]*\bfollowing positions'),
    ('AREA?', r'\b(?:with)?in the following (?:\w+ ){0,3}(?:areas?|zones?)\b'),
    ('POINT', AREA_NOUN + r'[^.]{0,80}\bmarked (?:by|with)\b[^.]*\bbuoy'),  # see _buoyed_area()
    ('AREA?', AREA_NOUN + CHANGED + LISTED),
    ('AREA?', AREA_NOUN + CHANGED + r'(?:\W*$|[^.]*:\W*$)'),
    ('LINE?', LINE_NOUN + CHANGED + LISTED),
    ('LINE?', LINE_NOUN + CHANGED + r'(?:\W*$|[^.]*:\W*$)'),
    ('POINT', r'\bpositions?\b|\bas follows\b|\bfollowing\b|\bvicinity of\W*$|\bcentred on\b'),
)]
LINE_HEADING = re.compile(r'^\W*(?:[\w\'()-]+ ){0,8}(?:limits?|boundary(?: line)?|route)(?:\W+\d{1,2})?\W*$', re.IGNORECASE)
AREA_HEADING = re.compile(r'^\W*(?:[\w\'()-]+ ){0,8}(?:area|zone|anchorage)(?: (?:No )?\w{1,3})?\W*$', re.IGNORECASE)
# "A pipeline ... between the new superbuoy and the shore in position X": the superbuoy is not repeated.
FROM_EARLIER_POSITION = re.compile(CABLE + r'.*\bbetween the .+ and .+ in position\W*$', re.IGNORECASE)
PROSE = re.compile(r'\b(?:is|are|was|were|has|have|been|exists?|consist\w*|taking|will|may|should|must|shall)\b')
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
MARKED = '\u00a4'  # stands for a position inside a sentence

# ---- distances
UNIT = r'(?P<u>metres?|meters?|kilomet\w+|km|cables?|yards?|nautical[\s-]miles?|miles?|NM|nm|M|m)\b'
NUMBER = r'(?P<n>\d+(?:\.\d+)?)[\s-]*' + UNIT
UNITS = (('metre', 1 / 1852), ('meter', 1 / 1852), ('kilomet', 1 / 1.852), ('km', 1 / 1.852), ('cable', 0.1), ('yard', 0.9144 / 1852))
SAME_AGAIN = re.compile(r'(?<!radius)(?<!radius )\s*\((?:approximately )?\d+(?:\.\d+)?\s*(?:metres|km|NM|nm|M|m|nautical miles?|miles?)\)')  # "3000m (1.62M)"
RADIUS = [re.compile(rx) for rx in (
    r'\b(?i:radius|radii)(?i: limit| of| approximately| up to)*,?\s*\(?' + NUMBER,
    NUMBER + r'[\s,-]*(?i:(?:wide )?radius\b)',
    r'\b(?i:diameter)(?i: of)?,?\s*(?P<half>)' + NUMBER,
    NUMBER + r'[\s-]*(?P<half>)(?i:diameter\b)',
    r'\b(?i:circle of)\s+' + NUMBER,
    r'\b(?i:within)(?i: a)?(?i: distance of)?\s*' + NUMBER + r'\s*(?i:of|from|around)\b',
    NUMBER + r'\s+(?i:(?:[a-z]+ ){0,3}zones?|(?:[a-z]+ )?(?:restricted|prohibited|precautionary|exclusion|safety) areas?)\b',
    r'\b(?i:zones?)(?i: of)?\s+' + NUMBER,
)]
ZONE = re.compile(r'\b(?:zones?|areas?|circles?|circular|semi-circular|anchorages?|prohibited|forbidden|not permitted|restricted|ground'
                  r'|operations|exists?|conducted)\b', re.IGNORECASE)
# What a distance is measured from: a position of this notice, or something whose position is not published.
OBJECT = (r'(?:positions?|stations?|wellheads?|wells?|wrecks?|obstructions?|structures?|buoys?|light-buoys?|instruments?|gauges?|platforms?|moorings?'
          r'|installations?|devices?|equipment|ODAS|vessel in position|centreline|them|it)')
AROUND_POSITION = re.compile(r'\bcentred (?:on|around|at)\b|\b(?:around|of|from|on)\s+(?:(?:the|this|these|each|its|all|above|following|approximate|published|every|charted'
                             r'|any|of|sound|tide|subsurface|subsea|scientific|\w+ed|new)\s+)*' + OBJECT + r'\b|\u00a4|\bin the following positions?\b', re.IGNORECASE)
AROUND_OTHER = re.compile(
    r'\b(?:around|of|from|surrounding|on|to)\s+(?:(?:the|each|any|every|all|its|these|this)\s+)*(?:[\w-]+\s+){0,2}'
    r'(?:piles?|vessels?|ships?|turbines?|barges?|dredgers?|rigs?|crafts?|tugs?|divers?|operations?|convoy|unit|tow)\b', re.IGNORECASE)
ADVICE = re.compile(r'\b(?:advised|requested|recommended|warned|should|asked|encouraged|are to|give|avoid|avoided within)\b', re.IGNORECASE)
MUST = re.compile(r'\b(?:required|must|(?:are|is) not to|prohibited|forbidden|not permitted)\b', re.IGNORECASE)
NOT_A_ZONE = re.compile(r'\bvertical clearance\b|\bwhen\b[^.]*\bvessel\b|\b(?:drift|swing) (?:circle|radius)\b|\bswing(?:s|ing)? (?:within|with|radius|on)\b|\b(?:pipes?|topmark|piles?|works?),? with a diameter\b', re.IGNORECASE)
WIDTHS = [(re.compile(rx), share) for rx, share in (
    (NUMBER + r'[\s-]*(?i:wide)[^.\u00a4]*?\s(?i:centred (?:on|along) (?:a|the) line)', 0.5),
    (NUMBER + r'(?:\s+\w+)?\s+(?i:corridor)', 0.5),
    (NUMBER + r'\s+(?i:either side of the following)', 1.0),
    (r'\b(?i:within)(?i: a distance of)?\s+' + NUMBER + r'\s+(?i:of|from)\s+(?i:a|the|this)\s+(?i:(?:submarine|subsea|power|gas|new|proposed) )*(?i:lines?|route|cables?|pipelines?)\b', 1.0),
    (NUMBER + r'[^.]*?\b(?i:(?:either|each) side)\b', 1.0),
)]
AROUND_AREA = [re.compile(rx) for rx in (
    r'\b(?i:within)(?i: a distance of)?\s+' + NUMBER + r'\s+(?i:of|from|around)\s+(?i:(?:the|this|these|each|designated|restricted|works?|above|drilling|survey|operating|dredging)\s+)*(?i:areas?|zones?|limits?)\b',
    r'\b(?i:distance|clearance)\b[^.]*?' + NUMBER + r'\s+(?i:from|of|around)\s+(?i:(?:the|this|these|each|designated|restricted|works?|above|drilling|survey|operating|dredging)\s+)*(?i:areas?|zones?|limits?|corridor)\b',
)]

# ---- what has happened to the object
NOT_YET = re.compile(r'(?<!reported )\b(?:will|to|shall|may|should) (?:\w+ )?be (?:\w+ )?(?:removed|withdrawn|deleted|discontinued|dismantled'
                     r'|suspended|decommissioned)\b|\bbeing (?:removed|dismantled|decommissioned)\b', re.IGNORECASE)
OFF_STATION = re.compile(r'\b(?:off[ -]station|out of position|adrift|drift(?:ed|ing)|dragged)\b', re.IGNORECASE)
FORMER_COLUMN = re.compile(r'\b(?:Former|Old|Previous|Charted|Existing)\s+(?:Charted\s+)?(?:Approximate\s+)?Positions?\s+(?:(?:New|Current|Amended|Present|Actual)\s+)?'
                           r'(?:Approximate\s+)?Positions?\b', re.IGNORECASE)
NEW_COLUMN_FIRST = re.compile(r'\bNew\s+Positions?\s+(?:Former|Old|Previous)\s+Positions?\b', re.IGNORECASE)


@dataclass
class _Statement:
    """One sentence that gives positions; `text` has a mark for every position."""
    text: str
    notes: list = field(default_factory=list)  # sentences without positions that follow it


@dataclass
class _List:
    kind: str
    statement: _Statement
    rows: list = field(default_factory=list)  # (point, printed index)
    labels: list = field(default_factory=list)  # wording before each position
    after: list = field(default_factory=list)  # wording behind each position on the same line
    name: str = ''
    route: int = 0  # same number: parts of one named route, or of one sentence without names
    heading: str = ''  # printed between the previous position and this list
    begins: str = 'sentence'  # sentence, and, name, jump, place, unknown
    beside: list = field(default_factory=list)  # printed indexes that stand on the same line as the position before
    groups: list = field(default_factory=list)  # rows that follow an "and"
    doubt: str = None
    offset: int = 0  # positions of the same sentence that stand before this list
    approximate: bool = False  # only the two ends of a fairway or the like are given
    weak: bool = False  # the sentence alone does not settle that it is a line or an area
    repeated: bool = False  # the first position is the one of an earlier list

    @property
    def points(self):
        return [p for p, _ in self.rows]


def _distance_nm(a, b):
    la1, la2 = radians(a[0]), radians(b[0])
    h = sin((la2 - la1) / 2) ** 2 + cos(la1) * cos(la2) * sin(radians(b[1] - a[1]) / 2) ** 2
    return 2 * 3440.065 * asin(min(1.0, sqrt(h)))


def _nm(match):
    unit = match['u'].lower()
    factor = 1 / 1852 if match['u'] == 'm' else next((f for u, f in UNITS if unit.startswith(u)), 1.0)
    return round(float(match['n']) * factor * (0.5 if 'half' in match.groupdict() and match['half'] is not None else 1), 4)


# ---------------------------------------------------------------- reading the lists

def _wording(text):
    """The notice without headings, page furniture, source and chart list. \u00b6 stands for a paragraph number."""
    lines = [re.sub(r'[ \t]+', ' ', line).strip() for line in text.strip().split('\n')]
    notice_id = NOTICE_ID.match(lines[0])
    out, i = [], 0
    while i < len(lines):
        if notice_id and lines[i].startswith(notice_id[0]):
            # A heading repeated on a new page ends with "(continued)", sometimes some lines further on.
            i = next((j for j in range(i, min(i + 4, len(lines))) if '(continued)' in lines[j].lower()), i)
        elif not PAGE_FURNITURE.fullmatch(lines[i]):
            out.append(lines[i])
        i += 1
    return PARAGRAPH_NO.sub('\u00b6 ', '\n'.join(out))


def _sentences(text):
    """Sentences and headings of the wording between two positions."""
    s = re.sub(r'\s+', ' ', LINE_END_NOTE.sub('', text))
    s = re.sub(r'\b(St|Mt|Pt|No|Rec|Spl|Fig)\. (?=[A-Z])', r'\1 ', s)  # not the end of a sentence
    return re.split(r'\s*\u00b6\s*|(?<=:)\s+|(?<=[a-z0-9)\]\u00a4]\.)\s+(?=[A-Z*])', s)


def _clean(s):
    s = re.sub(r'^[\s.,;)*]+', '', s)
    s = re.sub(r'\s+', ' ', TABLE_HEADING.sub(' ', s))
    return s.strip(' *(')


def _type_of(sentence):
    kind = next((kind for kind, rx in SENTENCE_TYPES if rx.search(sentence)), None)
    if kind and kind.endswith('?'):
        if re.search(r'\bvicinity\b', sentence, re.IGNORECASE) and not re.search(CABLE, sentence, re.IGNORECASE):
            return 'POINT'
        # "Routes in the X area": the first noun is what is listed; "limits of the anchorage area" is an area
        area, line = re.search(AREA_NOUN, sentence, re.IGNORECASE), re.search(LINE_NOUN, sentence, re.IGNORECASE)
        if kind == 'AREA?' and area and line and line.start() < area.start() \
                and not re.match(r'(?:limits?|boundar\w+)\b.*\bof\b', sentence[line.start():], re.IGNORECASE):
            return 'LINE?'
    return kind


def _introduction(parts):
    """(index, type) of the last sentence that introduces positions."""
    if LINE_HEADING.match(parts[-1]) and not PROSE.search(parts[-1]) and not any(
            rx.search(p) for p in parts[:-1] for k, rx in SENTENCE_TYPES[:-1]):
        return len(parts) - 1, 'LINE?'  # "4. Western Limit"
    for i in range(len(parts) - 1, -1, -1):  # "Seasonal Management Area 1:"
        if AREA_HEADING.match(parts[i]) and parts[i].endswith(':') and not any(_type_of(p) for p in parts[i:]):
            return i, 'AREA?'
    for i in range(len(parts) - 1, -1, -1):
        kind = _type_of(parts[i])
        if kind:
            return i, kind
    for i in range(len(parts) - 1, -1, -1):
        if PROSE.search(parts[i]) or BETWEEN.search(parts[i]):
            return i, 'POINT'
    return None, None


def _name(label):
    s = re.sub(r'\[[^\]]*\]?', ' ', label)  # [chart numbers]
    s = re.sub(r'^\W*and\b', ' ', s)
    s = re.sub(r'^\W*[a-z]\.(?=\s|$)', ' ', s)  # list letter
    return re.sub(r'\s+', ' ', s).strip(' *:.,;()')


def _is_linear(name):
    """"Italy (Savona) to Egypt (Port Said)" has one start and one end; more places mean branches."""
    places = re.sub(r'\([^)]*\)', '', name)
    return len(re.findall(r'\bto\b', places)) == 1 and not re.search(r',|\band\b', places)


BETWEEN = re.compile(r'\bbetween\b(?:(?!\b(?:and|following)\b)[^.])*$', re.IGNORECASE)
MARK_LABEL = re.compile(r'\bbuoys?\b|\btopmark|\bbeacon|\bFl\b', re.IGNORECASE)
ROW_NUMBER = re.compile(r'\W*(?:\d{1,2}|[A-Za-z])\W*')
INLINE_TYPES = [(kind, re.compile(rx, re.IGNORECASE)) for kind, rx in (
    ('AREA', r'\bbound(?:ed)? by\b|\benclosed by\b'),
    ('LINE', r'\bjoining\b|\bbetween(?: the)?(?: following)? positions?\b'),
    ('POINT', r'\b(?:in|at|near|vicinity of|centred on)\b.*\bpositions?\W*$|\bvicinity of\W*$|\bcentred on\W*$'),
)]


def _read_lists(wording, positions):
    """(lists, routes with one start and one end, routes of a single cable)"""
    lists, linear, one_cable = [], set(), set()
    route, name, before, pos = 0, '', '', 0
    kind_now, weak = 'POINT', False

    for index, (begin, end, point) in enumerate(positions):
        between, pos = wording[pos:begin], end
        previous, before = before, between
        last = lists[-1] if lists else None
        parts = _sentences(between)
        printed = re.sub(r'\s+', ' ', between).strip()
        while len(parts) > 1 and not _clean(parts[-1]):
            parts.pop()
        clean = [_clean(p) for p in parts]
        plain = ' '.join(p for p in clean if p)
        new_paragraph = '\u00b6' in between

        def new_route(new_name):
            nonlocal name, route
            name, route = new_name, route + 1
            if _is_linear(name):
                linear.add(route)

        def start(kind, statement, begins, label=''):
            lists.append(_List(kind, statement, [(point, index)], [label], [''], name, route, printed, begins, weak=weak and kind != 'POINT'))
            if begins in ('and', 'name', 'jump'):
                statement.text += f' {MARKED}'

        def add(label=''):
            last.rows.append((point, index))
            last.labels.append(label)
            last.after.append('')
            last.statement.text += f' {MARKED}'
            if re.match(r'\W*and\b', label):
                last.groups.append(len(last.rows) - 1)

        if last:
            line_rest = between.split('\n')[0]
            last.after[-1] = line_rest.strip(' .,;') if '\n' in between and '\u00b6' not in line_rest else ''

        # the list goes on
        repeated_heading = re.search(r'\band Position\b', between) and 'Segment' not in between
        if last and (not plain or repeated_heading or re.fullmatch(r'continued:?', plain, re.IGNORECASE)):
            if last.kind == 'LINE' and not plain and new_paragraph and _distance_nm(last.points[-1], point) > NEW_LINE_JUMP_NM:
                start('LINE', last.statement, 'jump')
            else:
                add()
                if '\n' not in between.strip(' .,') and not between.strip(' .,;'):
                    last.beside.append(index)
            continue

        if last and last.begins == 'place' and _introduction(clean)[0] is None:
            start(kind_now, _Statement(lists[-2].statement.text if len(lists) > 1 else ''), 'name', plain)
            continue

        # wording that still belongs to the sentence of the previous position
        tail = 0
        if last and len(parts) > 1 and re.match(r'[\s.]*(?:[a-z(;]|,|\)[\s,]*[a-z])', parts[0]):
            last.statement.text += ' ' + re.sub(r'^[\s.]+', '', parts[0])
            tail = 1
            if clean[0].endswith(':') and _introduction(clean[1:])[0] is None:  # "..., marked by the following buoys: ..."
                label = ' '.join(p for p in clean[1:] if p)
                new_route('')
                kind_now, weak = 'POINT', False
                statement = _Statement(f'{clean[0]} {MARKED}')
                last.statement.text += f' {MARKED}'
                start('POINT', statement, 'sentence', label)
                continue
        inline = bool(last) and len(parts) == 1 and not re.match(r'[\s.]*\n\W*\(\w\)', between) and re.match(r'[\s.]*(?:[a-z(;,)&/])', parts[0]) is not None

        if inline:
            kind = next((k for k, rx in INLINE_TYPES if rx.search(plain)), None)
            both = re.match(r'\W*and\b', parts[0]) and len(last.rows) == 1
            if last.kind == 'LINE' and both and not new_paragraph and BETWEEN.search(previous) \
                    or re.match(r'\W*and positions?\W*$', parts[0]) and last.kind != 'POINT' and both:
                last.statement.text += ' ' + plain
                add(plain)  # "between positions A and B"
                continue
            if kind and (kind != 'POINT' or last.kind != 'POINT'):
                last.statement.text += f' {plain} {MARKED}'
                new_route('')
                kind_now, weak = kind, False
                start(kind, last.statement, 'sentence')
                continue
            if last.kind == 'POINT':
                last.statement.text += ' ' + plain
                add(plain)
                continue
            if PROSE.search(plain):  # "between A and B has extended to C"
                last.statement.text += f' {plain} {MARKED}'
                new_route('')
                kind_now, weak = 'POINT', False
                start('POINT', last.statement, 'sentence')
                continue
            if not re.match(r'\W*and\b', parts[0]):
                add(plain)  # a wrapped table cell
                continue

        found, kind = _introduction(clean[tail:])
        if found is not None and not (inline and re.match(r'\W*and\b', parts[0])):
            found += tail
            if last:
                last.statement.notes += [p for p in clean[tail:found] if p]
            sentence, label = clean[found], clean[-1] if found < len(clean) - 1 else ''
            new_route(_name(label))
            if kind == 'POINT' and BETWEEN.search(sentence):
                kind = 'LINE'
            kind_now, weak = kind.rstrip('?'), kind.endswith('?')
            statement = _Statement(f'{sentence} {MARKED}')
            if ONE_CABLE.search(sentence):
                one_cable.add(route)
                if BETWEEN_TWO_PLACES.search(sentence):
                    linear.add(route)
            if len(lists) == 1 and len(last.rows) == 1 and FROM_EARLIER_POSITION.search(sentence):
                start('LINE', statement, 'sentence')
                lists[-1].rows.insert(0, last.rows[0])
                lists[-1].labels.insert(0, '')
                lists[-1].after.insert(0, '')
                lists[-1].repeated = True
            else:
                start(kind_now, statement, 'sentence', label)
            continue
        if last is None:
            start('POINT', _Statement(f'{plain} {MARKED}'), 'unknown', plain)
            continue
        if kind_now == 'POINT':
            if new_paragraph and re.search(r'\b(?:positions?|centred on|near)\W*$', plain, re.IGNORECASE):
                new_route('')
                start('POINT', _Statement(f'{clean[-1]} {MARKED}'), 'sentence')
                continue
            add(plain)
            continue

        new_name = _name(plain)
        first_line, _, own_lines = between.partition('\n')
        if between.rstrip().endswith('(') and wording[pos:pos + 4].lstrip('. ').startswith(')'):
            new_route(new_name)
            start('POINT', _Statement(f'{plain} {MARKED}'), 'place')  # position of the named place: "Medina Bank (34°50'N 15°10'E)"
        elif first_line.strip(' .,;') and not new_paragraph and not own_lines.strip():
            add()  # the rest of the previous row of a table
        elif new_name and len(last.rows) == 1 and (' ' not in new_name and UNFINISHED_NAME.search(name) or new_name[0].islower()):
            name = f'{name} {new_name}'
            add(new_name)
        elif new_name and not re.match(r'\W*and\b', plain) and (
                kind_now == 'AREA' and len(last.rows) < 3 and not new_paragraph
                or ROW_NUMBER.fullmatch(plain) and all(ROW_NUMBER.fullmatch(c) for c in last.labels[1:] or last.labels)
                or MARK_LABEL.search(plain) and all(last.labels)):
            add(plain)  # a wrapped table cell, or a label for every position
        else:
            if new_name:
                new_route(new_name)
            start(kind_now, last.statement, 'and' if re.match(r'\W*and\b', plain) else 'name', plain)

    if lists:  # what follows the last position
        parts = _sentences(wording[pos:])
        if re.match(r'[\s.]*(?:[a-z(;]|,|\)[\s,]*[a-z])', parts[0]):
            lists[-1].statement.text += ' ' + re.sub(r'^[\s.]+', '', parts[0])
            parts = parts[1:]
        lists[-1].after[-1] = wording[pos:].split('\n')[0].strip(' .,;')
        lists[-1].statement.notes += [c for p in parts if (c := _clean(p))]
    return _two_columns(_settle(_join_open_areas(_join_labelled(lists)))), linear, one_cable


def _join_open_areas(lists):
    """"within an area bounded by: ... and ...": the parts after "and" may run on round the same area. They are one outline
    when only that gives a whole one; the join is marked for a check."""
    out, i = [], 0
    while i < len(lists):
        x, end = lists[i], i + 1
        while x.kind == 'AREA' and end < len(lists) and lists[end].kind == 'AREA' and lists[end].statement is x.statement and lists[end].begins == 'and':
            end += 1
        one = re.search(r'\ban?\b (?:[\w-]+ ){0,5}area\b(?! and)', x.statement.text, re.IGNORECASE)
        for stop in range(end, i + 1, -1):  # all parts first: two of three parts may cross where the whole does not
            parts = lists[i:stop]
            if (one or min(len(y.rows) for y in parts) < 3 or _crosses_itself(x.points)) and not _crosses_itself([p for y in parts for p in y.points]):
                for y in parts[1:]:
                    x.rows += y.rows
                    x.labels += y.labels
                    x.after += y.after
                x.doubt = 'parts of one outline joined'
                i = stop - 1
                break
        out.append(x)
        i += 1
    return out


def _join_labelled(lists):
    """Rows with a label for every single position ("A", "(1)", "Yellow spar buoy") are one list, not one list each."""
    out, single = [], False
    for item in lists:
        last = out[-1] if out else None
        if last and item.kind == last.kind != 'POINT' and item.statement is last.statement and item.begins in ('name', 'and') \
                and len(item.rows) == 1 and (single or len(last.rows) == 1 or len(last.rows) == 3 and all(last.labels)) \
                or last and item.kind == last.kind != 'POINT' and item.statement is last.statement and item.begins == 'name' \
                and len(last.rows) == 1 and all(ROW_NUMBER.fullmatch(c) for c in item.labels):
            last.rows += item.rows
            last.labels += item.labels
            last.after += item.after
            single = True
        else:
            out.append(item)
            single = False
    return out


MANY_THINGS = re.compile(r'\b(?:areas|zones|anchorages|sites|farms|fields|grounds|breakwaters|moles|piers|jetties|quays|wharves|bridges|parks'
                         r'|reserves|basins)\b', re.IGNORECASE)


def _settle(lists):
    """A list that is a line or an area only by its noun ("A spoil ground has been established in the following positions")
    needs enough positions, not a label for every one of them, and not one list for several things."""
    for x in lists:
        if FORMER_COLUMN.search(x.heading) or NEW_COLUMN_FIRST.search(x.heading):
            x.kind, x.weak = 'POINT', False
        elif x.kind == 'AREA' and re.search(r'\b(?:north|south|east|west)\w* limit\b', x.statement.text, re.IGNORECASE):
            x.kind = 'LINE'
        elif x.kind == 'LINE' and len(x.rows) > 2 and x.begins == 'sentence' and re.search(r'\bbetween (?:the )?following positions', x.statement.text) \
                and not LINEAR.search(re.sub(r'\bexcept\b[^,]*', '', x.statement.text)):
            x.kind, x.doubt = 'AREA', 'area or line: not clear'
        elif x.kind == 'LINE' and not re.search(CABLE, x.statement.text, re.IGNORECASE) and (
                len(x.rows) > 3 and x.rows[0][0] == x.rows[-1][0] or len(x.rows) > 2 and re.search(r'\bareas?\b', x.labels[0], re.IGNORECASE)):
            x.kind = 'AREA'  # ends where it began, or is headed "Dredged Area"
    for before, x in zip(lists, lists[1:]):  # "the fairway between A and B is closed.  A (position)  B (position)"
        if x.kind == 'POINT' and len(x.rows) == 2 and re.search(r'\w{4}', x.labels[1]):
            told = ' '.join((*before.statement.notes[-1:], x.statement.text))
            if re.search(r'\bbetween\b[^.]*\band\b', told) and LINEAR.search(told) and all(told.count(re.sub(r'(?i)\W+$|^\W+', '', c)) for c in x.labels):
                x.kind, x.weak, x.approximate = 'LINE', False, True
    for statement in {id(x.statement): x.statement for x in lists if x.weak}.values():
        own = [x for x in lists if x.statement is statement and x.weak]
        least = 3 if own[0].kind == 'AREA' else 2
        labelled = all(all(x.labels) and not all(ROW_NUMBER.fullmatch(c) for c in x.labels) for x in own) and sum(len(x.rows) for x in own) > 1
        noun = MANY_THINGS.search(statement.text)
        several = len(own) == 1 and noun and re.search(r'\bfollowing (?:approximate )?positions\b', statement.text)
        enough = [x for x in own if len(x.rows) >= least]
        if labelled or several or len(enough) < len(own):
            keep = [] if labelled or several or least == 2 or any(x.begins != 'and' for x in own[1:]) else enough
            for x in own:
                if x in keep:
                    continue
                if keep:
                    x.kind, x.doubt = 'POINT', 'an area with too few positions'
                    continue
                x.kind = 'POINT'
                x.doubt = 'one area or line, or separate positions: not clear' if several and len(x.rows) >= least else None
    return lists


def _two_columns(lists):
    """"Eastern Limits  Western Limits": two lines printed side by side, a position of each on every row."""
    out = []
    for x in lists:
        words = re.findall(r'[a-z]+', x.heading.rsplit(':', 1)[-1].lower())
        if x.kind == 'POINT' or not x.beside or not any(words.count(w) == 2 for w in ('limits', 'limit', 'line', 'boundary', 'side')):
            out.append(x)
            continue
        left, right, doubt = [], [], None
        for i, row in enumerate(x.rows):
            if row[1] in x.beside:
                right.append(row)
            elif left and right and (i + 1 == len(x.rows) or x.rows[i + 1][1] not in x.beside):
                near = min((left, right), key=lambda side: _distance_nm(side[-1][0], row[0]))
                near.append(row)  # one column is longer; the print does not say which
                doubt = 'two columns of positions, one of them longer'
            else:
                left.append(row)
        for rows in (left, right):
            out.append(_List(x.kind, x.statement, rows, [''] * len(rows), [''] * len(rows), x.name, x.route, x.heading, x.begins, doubt=doubt))
    return out


# ---------------------------------------------------------------- what the sentence says about the object

LINEAR = re.compile(r'\b(?:pass through|corridors?|lanes?|cables?|pipelines?|pipes?|channels?|fairways?|routes?|tracks?|rivers?|bridges?|breakwaters?|jett(?:y|ies)|passage|[ck]anals?)\b', re.IGNORECASE)
WORKS_IN = re.compile(r'\b(?:depths?|shoal\w*|dredg\w*|works?|working|sand\w*|silt\w*|operations)\b', re.IGNORECASE)
IN_CHANNEL = re.compile(r'\b(?:in|within|along|at) (?!progress)[^.\u00a4]*' + LINEAR.pattern, re.IGNORECASE)
BUOYED = re.compile(AREA_NOUN + r'(?!\W+(?:of|from)\b)[^.]{0,60}\bmarked (?:by|with)\b[^.]*\bbuoy', re.IGNORECASE)
# "An exclusion zone exists ... It is marked by light-buoys in the following positions"
IT_IS_BUOYED = re.compile(r'^\W*(?:It|This|The (?:area|zone|site)) is marked (?:by|with)\b[^\u00a4]*\bbuoy', re.IGNORECASE)
BUOYED_PART = re.compile(r'\bpart of\b|\b(?:seaward|western|eastern|northern|southern|outer) (?:extent|limits?|boundary|edge|side)\b', re.IGNORECASE)
PART_ONLY = re.compile(r"^\W*(?:The |An? |All |Associated |following |existing )*(?:Automatic Identification\b|AIS\b|racons?\b|radar (?:beacon|reflector)|topmarks?\b"
                       r"|(?:\w+ ){0,2}sectors?\b|fog signal|legends?\b|(?:\w+ )?lights? (?:on|at|of)\b)", re.IGNORECASE)
SAME_PLACE = re.compile(r"\b(?:same|above) positions?\b|\bin situ\b|\bin (?:its|their) place\b|\breplac(?:ed|ing) the\b|\bhave replaced\b", re.IGNORECASE)
STILL_THERE = re.compile(r'\b(?:buoys?|buoyage|beacons?|lights?|marks?)\b[^.]{0,40}\bmarking\b', re.IGNORECASE)
DEPTH_ONLY = re.compile(r'\b(?:dredged|swept|maintained)\b', re.IGNORECASE)
NOT_THE_OBJECT = re.compile(r'\bcharts?\b[^.]*$|\bthis notice\b', re.IGNORECASE)
BEEN = r'\b(?:been|be|is|are|was|were)\s+(?:\w+\s+){0,3}'
GONE_VERB = re.compile(BEEN + r'(?:removed|withdrawn|deleted|disestablished|suppressed|dismantled|decommissioned|discontinued|suspended)\b'
                       r'|\bno longer (?:exists?|in force)\b|\b(?:do|does) not exist\b|^\W*(?:temporarily )?removed\b', re.IGNORECASE)
REPLACED_ELSEWHERE = re.compile(r'\b(?:been|is|are) (?:\w+ )?(?=replaced (?:by|with)\b[^\u00a4]*\u00a4)', re.IGNORECASE)
STRUCTURE = re.compile(r'\b(?:pontoons?|platforms?|structures?|jett(?:y|ies)|piers?|wells?|cables?|pipelines?|works|operations|bridges?|terminals?)\b', re.IGNORECASE)
GONE_CELL = re.compile(r'\b(?:removed|withdrawn|deleted)\b', re.IGNORECASE)
MOVED_VERB = re.compile(r'\breported\b[^\u00a4]*\bto be in position|(?<!can )(?<!may )\b(?:been|was|were|is|are)\s+(?:\w+\s+){0,2}(?:moved|relocated|re-?positioned|shifted)\b(?! to (?:mark|indicate|show))'
                        r'|\bhas\s+(?:\w+\s+)?moved\b', re.IGNORECASE)
TO_POSITION = re.compile(r'\b(?:to|now in|currently in|presently in|and in|is in|to be in|(?:off station|out of position),? in|exists in|at present in)(?: (?:a|the|new|its|approximate|charted|current|present|following))*(?: positions?)?(?:,? centred on)?\W*$', re.IGNORECASE)
NEW_OBJECT = re.compile(r'\b(?:replaced by|established|and a new|new)\b', re.IGNORECASE)
MISSING = re.compile(r'\bmissing\b', re.IGNORECASE)


NO_NEW_POSITION = 'moved: new position not given'


def _statuses(x):
    """(status for every row, reason for doubt)"""
    n, text = len(x.rows), x.statement.text
    status, doubt = [None] * n, None
    if x.kind == 'POINT' and n > 1:
        order = (0, 1) if FORMER_COLUMN.search(x.heading) else (1, 0) if NEW_COLUMN_FIRST.search(x.heading) else None
        if order and not re.search(r'\bNew Characteristic|Former Characteristic', x.heading) or order and x.beside:
            if n % 2 == 0:
                return ['former' if i % 2 == order[0] else None for i in range(n)], None
            return status, 'former and new positions do not pair'

    pieces = text.split(MARKED)  # pieces[k] stands before position k of the sentence
    own = x.offset
    gone, moved, off = GONE_VERB.search(text) or REPLACED_ELSEWHERE.search(text), MOVED_VERB.search(text), OFF_STATION.search(text)
    where = lambda m: text[:m.start()].count(MARKED)  # number of positions before these words
    rows = range(n)

    if off and re.search(r'\b(?:vessel|ship|barge|boat|yacht|container|derelict|wreck|iceberg)s?\b', text[:off.start()], re.IGNORECASE) \
            and not re.search(r'\b(?:buoy|light|beacon|float|mark)', text[:off.start()], re.IGNORECASE):
        off = None  # adrift, but it has no station
    if off and x.kind == 'POINT':
        if n + own >= 2 and any(TO_POSITION.search(pieces[own + i]) for i in rows if own + i < len(pieces)):
            for i in rows:
                status[i] = 'off-station' if TO_POSITION.search(pieces[own + i]) else 'former'
        else:
            status = ['off-station'] * n
        return status, None

    if moved and x.kind == 'POINT':
        new = [own + i < len(pieces) and bool(TO_POSITION.search(pieces[own + i])) for i in rows]
        if not x.beside:
            for i in rows[1:]:  # "moved to the following positions: A, B"
                new[i] = new[i] or new[i - 1] and re.fullmatch(r'\W*(?:and)?\W*', pieces[own + i]) is not None
        if re.search(r'\bNew\s+Position', x.heading) or re.search(r'\bto (?:the )?following (?:new )?positions', text) and MARKED not in text[:moved.end()]:
            return status, None
        if any(new) or re.search(r'\bmoved\b[^\u00a4]*\bfrom\b', text):
            return [None if is_new else 'former' for is_new in new], None
        if n > 1 and x.beside:
            return status, 'moved: former and new positions not told apart'
        return status, NO_NEW_POSITION

    if gone:
        subject = text[:gone.start()]
        if re.search(r'decommissioned|suspended|discontinued', gone[0], re.IGNORECASE) and STRUCTURE.search(subject):
            return status, None  # out of use, but it stands there
        subject = subject[max(subject.rfind('. '), subject.rfind('; ')) + 1:]
        if re.search(r'\b(?:been|is|are)\b', subject):
            subject = re.split(r'\band\b', subject)[-1]
        if SAME_PLACE.search(' '.join((text, *x.statement.notes))):
            return status, None  # another mark stands there
        if NOT_YET.search(text):
            if re.search(r'\bmay be\b|\bto be\b', NOT_YET.search(text)[0], re.IGNORECASE) or NOT_THE_OBJECT.search(subject):
                return status, None
            return ['to-be-removed'] * n, None
        if NOT_THE_OBJECT.search(subject) or PART_ONLY.search(subject) or STILL_THERE.search(subject) and not re.search(r'\bfrom\b[^.\u00a4]*\u00a4', text[gone.start():]) or \
                DEPTH_ONLY.search(subject) and not re.match(r'\W*(?:The |A )?(?:fairway|recommended track)', subject, re.IGNORECASE):
            return status, None
        if re.search(r'\bmoved or removed\b|\bremoved or moved\b', text, re.IGNORECASE):
            return status, 'moved or removed: not clear'
        rest = text[gone.end():]
        cut = where(gone)
        behind_is_new = NEW_OBJECT.search(rest.split(MARKED)[0]) is not None
        if x.kind == 'POINT':
            if re.search(r'\breplaced (?:by|with)\b', rest) and MARKED not in rest:
                return status, None  # another mark stands in the same position
            return [None if behind_is_new and own + i >= cut else 'removed' for i in rows], None
        return [None if behind_is_new and own >= cut else 'removed'] * n, None

    if x.kind == 'POINT':
        behind = re.search(r'\bPositions?\b.*\b(?:Status|Remarks?)\b', x.heading)
        for i in rows:
            cell = (x.after if behind else x.labels)[i]
            if GONE_CELL.search(cell) and not NOT_YET.search(cell):
                status[i] = 'removed'
            elif MISSING.search(cell):
                status[i] = 'missing'
        if MISSING.search(text) and not any(status) and not any(x.labels[i] and re.search(r'\bunlit\b', x.labels[i], re.I) for i in rows):
            status = ['missing'] * n
    return status, doubt


def _distances(sentence):
    """[(radius, 'zone' | 'advice' | 'other', reason for doubt)] of the circles in one sentence."""
    text, out = SAME_AGAIN.sub('', sentence), []
    if NOT_A_ZONE.search(text):
        return out
    taken = []
    for rx in RADIUS:
        for m in rx.finditer(text):
            if any(a < m.end('n') and m.start('n') < b for a, b in taken):
                continue
            taken.append((m.start('n'), m.end('n')))
            behind, before = text[m.end():], text[:m.start()]
            told = ADVICE.search(before) or re.match(r'\W*(?:clearance|berth|distance)\b[^.]*\brequested', behind)
            if AROUND_OTHER.search(text[m.start():]) and not re.search(r'\bcentred on\b|\u00a4', behind) \
                    or AROUND_OTHER.search(before) and re.search(r'\bkeep|distance|maintain', before) and MARKED not in behind:
                kind = 'other'
            elif told and not MUST.search(before):
                kind = 'advice'
            elif (ZONE.search(text) or re.match(r'\s*of (?:the )?(?:following )?positions?\b', behind)) and AROUND_POSITION.search(text) or MUST.search(text) and AROUND_POSITION.search(text):
                kind = 'zone'
            else:
                kind = 'unclear'
            out.append((_nm(m), kind))
    return out


ADVISED = re.compile(r'\b(?:clear(?:ance)?|berth|distance|margin|away|approach|within|pass)\b[^.]*?' + NUMBER + '|' +
                     NUMBER.replace('<n>', '<n2>').replace('<u>', '<u2>') + r'[\s-]*(?:wide )?(?:berth|clear|clearance|away|distance)\b')


CLEARANCE_ASKED = re.compile(r'(?:^|\.\s)\W*(?:An? )?' + NUMBER + r'\s+(?i:(?:wide )?(?:berth|clearance) (?:is )?(?P<how>requested|required))')


def _nm2(m):
    unit = m['u2'].lower()
    return round(float(m['n2']) * (1 / 1852 if m['u2'] == 'm' else next((f for u, f in UNITS if unit.startswith(u)), 1.0)), 4)


def _advice_nm(sentence):
    text = SAME_AGAIN.sub('', sentence)
    m = ADVISED.search(text)
    if not (m and ADVICE.search(text[:m.end()] + text[m.end():m.end() + 40]) and not AROUND_OTHER.search(text)
            and (AROUND_POSITION.search(text) or re.search(r'\b(?:clearance|safe distance|minimum distance|berth)\b', text))):
        return None
    return _nm(m) if m['n'] else _nm2(m)


# ---------------------------------------------------------------- outlines

def _printed(points):
    """["41° 40.5'N 069° 56.1'W", ...], with every decimal that the notice gives."""
    minutes = [round(abs(v) * 60000) for p in points for v in p]  # thousandths of a minute
    digits = next(d for d in (1, 2, 3) if d == 3 or all(m % 10 ** (3 - d) == 0 for m in minutes))

    def one(value, width, letters):
        m = round(abs(value) * 60000)
        return f"{m // 60000:0{width}d}° {m % 60000 / 1000:0{digits + 3}.{digits}f}'{letters[value < 0]}"
    return [f"{one(lat, 2, 'NS')} {one(lon, 3, 'EW')}" for lat, lon in points]


def _crosses_itself(points):
    pts = [p for i, p in enumerate(points) if p != points[i - 1]]
    n = len(pts)

    def side(a, b, c):
        return (b[1] - a[1]) * (c[0] - a[0]) - (b[0] - a[0]) * (c[1] - a[1])

    for i in range(n):
        a, b = pts[i], pts[(i + 1) % n]
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue
            c, d = pts[j], pts[(j + 1) % n]
            if side(a, b, c) * side(a, b, d) < 0 and side(c, d, a) * side(c, d, b) < 0:
                return True
    return False


def _line_crosses_itself(points):
    """The legs as drawn, without a closing side."""
    pts = [p for i, p in enumerate(points) if not i or p != points[i - 1]]

    def side(a, b, c):
        return (b[1] - a[1]) * (c[0] - a[0]) - (b[0] - a[0]) * (c[1] - a[1])
    legs = list(zip(pts, pts[1:]))
    return any(side(a, b, c) * side(a, b, d) < 0 and side(c, d, a) * side(c, d, b) < 0
               for i, (a, b) in enumerate(legs) for c, d in legs[i + 2:])


def _outer(points):
    """Outer outline round the positions (convex hull)."""
    pts = sorted(set(map(tuple, points)))

    def half(seq):
        out = []
        for p in seq:
            while len(out) > 1 and (out[-1][0] - out[-2][0]) * (p[1] - out[-2][1]) - (out[-1][1] - out[-2][1]) * (p[0] - out[-2][0]) <= 0:
                out.pop()
            out.append(p)
        return out[:-1]
    return [list(p) for p in half(pts) + half(pts[::-1])]


def _one_far_away(points):
    """One corner more than 60 NM off while all the others lie close together: probably a misprint."""
    if len(points) < 4:
        return False
    nearest = sorted(min(_distance_nm(p, q) for j, q in enumerate(points) if j != i) for i, p in enumerate(points))
    return nearest[-1] > 60 and nearest[-1] > 10 * max(nearest[-2], 0.5)


def _to_line_nm(p, line):
    def nearest_on(a, b):
        k = cos(radians(p[0]))
        ax, ay, bx, by = (a[1] - p[1]) * k, a[0] - p[0], (b[1] - p[1]) * k, b[0] - p[0]
        dx, dy = bx - ax, by - ay
        sq = dx * dx + dy * dy
        t = max(0.0, min(1.0, -(ax * dx + ay * dy) / sq)) if sq else 0.0
        return 60 * sqrt((ax + t * dx) ** 2 + (ay + t * dy) ** 2)
    return min(nearest_on(a, b) for a, b in zip(line, line[1:])) if len(line) > 1 else _distance_nm(p, line[0])


# ---------------------------------------------------------------- stretches of a cable that are not published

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


def _runs_on(a, b):
    """b goes on from the end of a: near enough, and without a sharp turn at either side of the join."""
    if len(a) < 4 or len(b) < 4:
        return False
    longest = max(_distance_nm(p, q) for part in (a, b) for p, q in zip(part, part[1:]))
    if _distance_nm(a[-1], b[0]) > min(LONG_LEG_NM, longest):  # 2923(P)/25: 51 NM between parts with legs of 10 NM
        return False

    def course(p, q):
        return degrees(atan2((q[1] - p[1]) * cos(radians(p[0])), q[0] - p[0]))
    joined = [a[-2], a[-1], b[0], b[1]] if _distance_nm(a[-1], b[0]) > SAME_PLACE_NM else [a[-2], a[-1], b[1]]
    legs = [course(p, q) for p, q in zip(joined, joined[1:])]
    return all(abs((d - c + 180) % 360 - 180) <= 45 for c, d in zip(legs, legs[1:]))


def _join_continued(lists):
    """A long cable or pipeline is printed in paragraphs, "2. and ...". A part that runs on from the end of the part
    before it is the same line: 4918(P)/25, 3431(P)/26. Any other part after "and" stays a line of its own, and so does
    every part when the text speaks of several cables, 2220(P)/21, or of short sections, 4121(T)/26."""
    out = []
    for x in lists:
        a = out[-1] if out else None
        if a and a.kind == x.kind == 'LINE' and x.begins == 'and' and a.statement is x.statement \
                and not re.search(r'\b(?:cables|pipelines)\b', x.statement.text, re.IGNORECASE) and _runs_on(a.points, x.points):
            out[-1] = replace(a, rows=a.rows + x.rows, labels=a.labels + x.labels, after=a.after + x.after)
        else:
            out.append(x)
    return out


def _all_pairs(lines):
    """Branched route: the notice does not say which parts are connected, so every two parts are
    a candidate, each time between their nearest ends."""
    return [_nearest_ends(a, b) for a, b in combinations(lines, 2)]


def _gaps_between_sections(lines, connections):
    """One cable in sections named after single places."""
    if any(re.search(r'\bto\b', p.name) for p in lines):
        return []  # "X to Y" names a cable of its own
    return [_nearest_ends(a.points, b.points) for a, b in combinations(lines, 2)
            if a.route != b.route and (connections is None or any(
                {a.name.split(' ')[0], b.name.split(' ')[0]} == set(pair) for pair in connections))]


def _gaps(lines, linear, one_cable, shelf_only):
    gaps = []
    for route in sorted({p.route for p in lines}):
        own = [p.points for p in lines if p.route == route]
        # Rule 6, and "A submarine cable ... joining" (one cable) printed as parts that do not touch:
        # 2686(P)/26, 1822(P)/25. The second is read from the wording only, UKHO does not say it.
        if not (shelf_only or route in one_cable and not _touching(own)):
            continue
        gaps += (_chain if route in linear else _all_pairs)(own)
    return [g for g in gaps if _distance_nm(*g) > SAME_PLACE_NM]


# ---------------------------------------------------------------- the notice

@dataclass
class _Shape:
    type: str
    rows: list
    source: _List = None
    extra: dict = field(default_factory=dict)
    points: list = None  # only when not the printed positions

    def as_dict(self):
        return {'type': self.type, 'points': self.points or [p for p, _ in self.rows], **self.extra}


COASTAL = re.compile(r'\b(?:bounded|enclosed|bound) by\b[^.]*\b(?:coast\w*|shore\w*|land)\b|\bcoast(?:line)? and (?:the following|a line|lines)\b'
                     r'|\b(?:inland|landward|shoreward) of\b', re.IGNORECASE)
INLAND_OF = re.compile(r'\b(?:inland|landward|shoreward) of a line\b', re.IGNORECASE)
TWO_ENDS = re.compile(r'\bbetween\b((?:(?!\bbetween\b)[^\u00a4])*)\u00a4([^\u00a4]*)\band\b([^\u00a4]*)\u00a4|\bbetween\b([^.]*\bpositions?\W*)\u00a4\W*(\u00a4)', re.IGNORECASE)
FROM_TO = re.compile(r'\bfrom\b[^\u00a4]*\u00a4[^\u00a4]*\bto\b[^\u00a4]*\u00a4', re.IGNORECASE)
COUNT = {w: i + 2 for i, w in enumerate('two three four five six seven eight nine ten eleven twelve'.split())}
COUNTED = re.compile(r'\b(' + '|'.join(COUNT) + r')\s+(?:[a-z-]+\s+){0,3}(?:buoys|light-buoys|light-floats|lights|beacons|wrecks|obstructions|platforms|moorings|positions|wellheads'
                     r'|instruments|gauges|turbines|dolphins)\b[^.]*\b(?:following positions?|as follows)', re.IGNORECASE)
AREA_WORD = r'^(?!.*\b(?:within|in|inside|of|for|marking|near) (?:the |an? |this |its )?(?:[\w-]+ ){0,4}(?:areas?|zones?)\b).*\b(?:areas?|zones?)\b'
AREA_TALK = re.compile(r'\b(?:an|the|new|\w+ed) (?:\w+ ){0,3}(?:area|zone)\b[^.]*\b(?:following positions|as follows)', re.IGNORECASE)
DIAGRAM = re.compile(r'\b(?:see (?:the )?(?:accompanying )?diagram|shown (?:in|on) the (?:accompanying )?diagram)\b', re.IGNORECASE)
ENTRY = re.compile(r'\b(?:entry|enter\w*|navigat\w+|transit\w*|passage|passing|access|sailing|vessels|all (?:\w+ )?activit\w+|closed)\b', re.IGNORECASE)
ACTIVITY = re.compile(r'\b(?:(?:bottom )?fishing|trawling|anchoring|anchorage|dredging|diving|mooring|stopping|swimming|seabed activit\w+|underwater activit\w+)\b', re.IGNORECASE)
FORBIDDEN = re.compile(r'\b(?:prohibited|forbidden|not permitted)\b', re.IGNORECASE)


def _prohibited(sentences):
    """The activities, when only certain activities are prohibited and entry is not."""
    found = []
    for s in sentences:
        if FORBIDDEN.search(s):
            if ENTRY.search(re.sub(r'\b(?:advised|requested) to navigate\b.*', '', s)):
                return None
            found += [a.lower().replace('anchorage', 'anchoring') for a in ACTIVITY.findall(s)]
    return ', '.join(dict.fromkeys(found)) or None


def _between(x):
    """Kind and fields of a list that gives two ends (K17), or None."""
    text = x.statement.text
    m = TWO_ENDS.search(text)
    if len(x.rows) == 2 and x.kind == 'LINE' and m and not re.search(r'\bjoining\b', text, re.IGNORECASE):
        # works or depths in a channel; not a channel, bridge or jetty that is itself being built there
        works = WORKS_IN.search(text) and not re.search(CABLE, text, re.IGNORECASE) and (not LINEAR.search(text) or IN_CHANNEL.search(text))
        if m[5] or not re.search(r'[A-Za-z]{3}', re.sub(r'(?i)\b(?:the|following|approximate|positions?)\b', '', m[1])):
            return 'LINE', {'approximate': True} if works else {}
        names = [re.sub(r'(?i)^\W*(?:the )?|(?:,? in)?(?: approximate)? positions?\W*$|\W+$', '', n) for n in (m[1], m[3])]
        if LINEAR.search(text):
            return 'LINE', {'approximate': True}
        return 'WORDS', {'names': names}
    if len(x.rows) == 2 and x.kind == 'POINT' and FROM_TO.search(text) and LINEAR.search(text) and not MOVED_VERB.search(text):
        return 'LINE', {'approximate': True}
    return None


def _read(title, text, near=()):
    """({shape list}, gaps, shelf_only, check, prohibited)"""
    wording = _wording(normalize_text(text))
    positions, damaged = _read_positions(wording, near)
    check = []
    if damaged:
        check.append(DAMAGED)
    lists, linear, one_cable = _read_lists(wording, positions)
    if re.search(r'cable|pipeline', title, re.IGNORECASE) and not SHELF_ONLY.search(wording):
        lists = _join_continued(lists)  # with the 200m wording the stretch between two parts is not published
    statements = []
    for x in lists:
        x.offset = sum(len(y.rows) for y in lists[:lists.index(x)] if y.statement is x.statement)
        if x.statement not in statements:
            statements.append(x.statement)
    has_outline = any(x.kind == 'AREA' and len(x.rows) > 2 for x in lists)
    areas = [x for x in lists if x.kind == 'AREA']
    shapes = []

    def doubt(reason):
        if reason and reason not in check:
            check.append(reason)

    for x in lists:
        n, sentence = len(x.rows), x.statement.text
        doubt(x.doubt)
        if x.begins == 'unknown' and n > 1 and not PROSE.search(sentence):
            doubt('the wording before the first position is not understood')
        status, why = _statuses(x)
        after = lists[lists.index(x) + 1] if x is not lists[-1] else None
        if why == NO_NEW_POSITION and after and n == len(after.rows) == 1 and re.search(r'\b(?:now|new position)\b', after.statement.text, re.IGNORECASE):
            status, why = ['former'], None
        doubt(why)
        extra = {}
        ends = _between(x)
        kind = x.kind
        if ends:
            kind, extra = ends
        elif x.approximate:
            extra['approximate'] = True
        elif kind == 'AREA':
            coast = COASTAL.search(sentence) or any(AT_THE_COAST.match(wording, positions[i][1]) for _, i in x.rows)
            if coast:
                extra['coast'] = True
            if n == 2:
                kind = 'LINE'
                if not coast and 'joining' not in sentence:
                    doubt('an area with only two positions')
            elif n == 1:
                kind, extra = 'POINT', {}
                doubt('an area with only one position')
            elif re.search(r'\bbetween\b', sentence) and not re.search(r'\bbound|joining|enclosed', sentence):
                doubt('area or line: not clear')
        elif kind == 'LINE' and n == 1:
            kind = 'POINT'
            if 'between' not in sentence.lower():
                doubt('a line with only one position')

        if kind == 'POINT':
            counted = COUNTED.search(sentence)
            if counted and 'former' not in status and COUNT[counted[1].lower()] != n and not x.offset:
                doubt('number of positions differs from the text')
            if n > 2 and not any(status) and not BUOYED.search(sentence) and (
                    AREA_TALK.search(sentence) or BETWEEN.search(sentence.split(MARKED)[0]) or 'along the following' in sentence or re.search(r'\bareas? between\b', sentence)
                    or not any(x.labels[1:]) and re.search(AREA_WORD, sentence.split(MARKED)[0], re.IGNORECASE)) \
                    or n == 2 and re.search(AREA_NOUN, sentence) and re.search(r'\bcoastline\b', sentence):
                doubt('the text speaks of an area, the positions are shown one by one')
            cuts = [0, *x.groups, n]
            if x.groups and not any(status) and all(b - a > 2 for a, b in zip(cuts, cuts[1:])) and not any(re.sub(r'(?i)\W*and\W*', '', c) for c in x.labels[1:]) \
                    and not BUOYED.search(sentence):
                doubt('groups of positions: separate positions or areas, not clear')
            area = _buoyed_area(x, areas, wording)
            for outline, reason in area:
                doubt(reason)
                shapes.append(_Shape('AREA', [], x, {}, outline))
            for value in dict.fromkeys(status):
                shapes.append(_Shape('POINT', [r for r, v in zip(x.rows, status) if v == value], x, {'status': value} if value else {}))
        else:
            if status[0]:
                extra = {**extra, 'status': status[0]}
            shapes.append(_Shape(kind, x.rows, x, extra))
            if kind == 'LINE' and _line_crosses_itself(x.points):
                doubt('the line crosses itself: a position may be misprinted')
            if kind == 'AREA':
                pts = x.points
                if INLAND_OF.search(sentence) and _crosses_itself(pts) and _distance_nm(pts[-1], pts[0]) > LONG_COAST_NM:
                    # 2682(P)/16: the straight closing side runs outside the printed line, so the outline would
                    # cover the sea side of it. Only the printed line is certain; the area behind it is in words.
                    shapes[-1] = _Shape('LINE', x.rows, x, extra)
                elif _crosses_itself(pts):
                    doubt('the outline crosses itself')
                if _one_far_away(pts):
                    doubt('one position is far away from the others')
                closing = _distance_nm(pts[-1], pts[0])
                if closing > LONG_COAST_NM:
                    # What lies behind a long straight closing side is not published: an area in words, amber at most.
                    if extra.get('coast'):
                        name = 'the coast at '
                        doubt('long side along the coast')
                    elif closing >= OPEN_ARC * max(_distance_nm(a, b) for a, b in zip(pts, pts[1:])):
                        name = ''
                        doubt('the notice does not say how the long side is closed')
                    else:
                        name = None
                    if name is not None and not extra.get('status'):
                        ends = [pts[-1], pts[0]]
                        shapes.append(_Shape('WORDS', [], x, {'names': [name + p for p in _printed(ends)]}, ends))
            elif kind == 'LINE' and n > 3 and not re.search(CABLE, title + sentence, re.IGNORECASE) and 'limit' not in sentence:
                pts = x.points
                if _distance_nm(pts[0], pts[-1]) < 0.25 * sum(_distance_nm(a, b) for a, b in zip(pts, pts[1:])):
                    doubt('area or line: not clear')

    if not any(s.type == 'AREA' for s in shapes):
        outline, why = _buoyage_in_tables(lists, wording)
        doubt(why)
        shapes = [outline, *shapes] if outline else shapes

    shapes = _with_distances(statements, shapes, doubt)
    one_by_one = 'the text speaks of an area, the positions are shown one by one'
    if one_by_one in check and not any(s.type == 'POINT' and len(s.rows) > 1 for s in shapes):
        check.remove(one_by_one)  # they became circles
    if not check and not has_outline and not any(s.type in ('AREA', 'CIRCLE') for s in shapes) and re.search(r'\bbounded by the following\b', wording.replace('\n', ' ')):
        doubt('the text speaks of an area, none was read')
    # "New route ..., starting at position X (see diagram)": one position, the rest is only drawn
    if any(DIAGRAM.search(y) and not re.search(r'\bas follows\b', y) for x in lists if len(x.rows) == 1 and x.kind == 'POINT'
           for y in (x.statement.text, *x.statement.notes)):
        doubt('part of it is only in the diagram of the notice')
    shelf_only = bool(SHELF_ONLY.search(wording))
    lines = [x for x in lists if x.kind == 'LINE' and len(x.rows) > 1]
    gaps = []
    if re.search(r'cable|pipeline', title, re.IGNORECASE):
        gaps = _gaps(lines, linear, one_cable, shelf_only)
        if shelf_only and ONE_SYSTEM.search(re.sub(r'\s+', ' ', wording)):
            notice_id = NOTICE_ID.match(text.strip())
            between = _gaps_between_sections(lines, DIAGRAM_CONNECTIONS.get(notice_id and notice_id[0]))
            gaps += [g for g in between if _distance_nm(*g) > SAME_PLACE_NM and g not in gaps]
    sentences = [y for x in statements for y in (x.text, *x.notes)]
    return shapes, gaps, shelf_only, check, _prohibited(sentences) if shapes else None


def _buoyed_area(x, areas, wording):
    """K18: an area said to be marked by buoys in these positions. [(outline, reason for doubt)]"""
    text = x.statement.text
    buoyed = BUOYED.search(text) or IT_IS_BUOYED.search(text) and re.search(AREA_NOUN, wording, re.IGNORECASE)
    if len(x.rows) < 3 or areas or not buoyed or BUOYED_PART.search(text) or GONE_VERB.search(text):
        return []
    cuts = [0, *x.groups, len(x.rows)]
    not_a_corner = re.compile(r'\bwave ?rider\b|\bODAS\b|\bADCP\b', re.IGNORECASE)
    groups = [[p for p, label in zip(x.points[a:b], x.labels[a:b]) if not not_a_corner.search(label)] for a, b in zip(cuts, cuts[1:])]
    if any(len(g) < 3 for g in groups):
        groups = [sum(groups, [])]
    if len(groups[0]) < 3:
        return []
    if len(groups) == 1 and re.search(r'\b(?:areas|zones|farms|sites|fields|grounds)\b[^.]*\bmarked\b', text, re.IGNORECASE) \
            and not (FORBIDDEN.search(wording) and re.search(r'\bentry\b', wording, re.IGNORECASE)):
        return [([], 'several areas marked by buoys, their limits are not given')]
    return [(_outer(g), 'outline drawn round the marking buoys') if _crosses_itself(g) else (g, None) for g in groups]


MARKS_FOLLOW = re.compile(AREA_NOUN + r'[^.\u00a4]*\bmarked (?:by|with) the following (?:\w+ ){0,3}(?:buoy\w*|light-buoys|marks|beacons)\b', re.IGNORECASE)


def _buoyage_in_tables(lists, wording):
    """"An area ..., marked by the following buoyage:" and then a table for each kind of mark. See _buoyed_area()."""
    marks = [x for x in lists if x.kind == 'POINT' and MARKS_FOLLOW.search(x.statement.text)]
    points = [p for x in marks for p in x.points]
    if any(x.kind == 'AREA' for x in lists) or len({tuple(p) for p in points}) < 3:
        return None, None
    if re.search(r'\bareas\b', marks[0].statement.text) and not (FORBIDDEN.search(wording) and re.search(r'\bentry\b', wording, re.IGNORECASE)):
        return None, 'several areas marked by buoys, their limits are not given'
    marked = replace(marks[0], rows=[r for x in marks for r in x.rows])
    return _Shape('AREA', [], marked, {}, _outer(points)), 'outline drawn round the marking buoys'


def _with_distances(statements, shapes, doubt):
    """Circles, widths and advised distances."""
    out = [s for s in shapes if s.points is None or s.points]
    of = lambda st: [s for s in out if s.source.statement is st]
    circles = {}  # shape id -> radii

    def zone(targets, radii):
        for s in targets:
            if s.type == 'POINT' and s.extra.get('status') not in ('former', 'removed'):
                circles.setdefault(id(s), [])
                circles[id(s)] += [r for r in radii if r not in circles[id(s)]]

    for at, st in enumerate(statements):
        own = of(st)
        for sentence in (st.text, *st.notes):
            note = sentence is not st.text
            wide = next((round(_nm(m) * share, 4) for rx, share in WIDTHS if (m := rx.search(SAME_AGAIN.sub('', sentence)))), None)
            lines = [s for s in own if s.type == 'LINE']
            if wide and note and not lines:
                lines = [s for s in out if s.type == 'LINE']
            if wide and lines and (not ADVICE.search(sentence) or MUST.search(sentence)):
                for s in lines:
                    s.extra.setdefault('width_nm', wide)
                continue
            around = next((_nm(m) for rx in AROUND_AREA if (m := rx.search(SAME_AGAIN.sub('', sentence)))), None)
            outlines = [s for s in own if s.type == 'AREA'] or [s for s in out if s.type == 'AREA'] if around else []
            if around and outlines and note and (MUST.search(sentence) or not ADVICE.search(sentence)):
                for s in outlines:
                    s.extra.setdefault('width_nm', around)
                continue
            found = _distances(sentence)
            if note and sum(len(s.rows) for s in own) == 1 and not ADVICE.search(sentence) and ZONE.search(sentence):
                found = [(r, 'zone' if kind == 'unclear' else kind) for r, kind in found]  # one position: no doubt where the centre is
            radii = [r for r, kind in found if kind == 'zone']
            if not radii and note and MUST.search(sentence) and not NOT_A_ZONE.search(sentence) and (m := ADVISED.search(SAME_AGAIN.sub('', sentence))) \
                    and not AROUND_OTHER.search(SAME_AGAIN.sub('', sentence)[m.start():]) \
                    and all(s.type == 'POINT' for s in own):
                radii = [_nm(m) if m['n'] else _nm2(m)]  # "required to keep a distance of"
            if radii:
                targets = [s for s in own if s.type == 'POINT']
                if note and not targets:  # "... around the wreck": the last sentence that gave single positions
                    targets = next((t for past in reversed(statements[:at]) if (t := [s for s in of(past) if s.type == 'POINT'])), [])
                zone(targets, radii)
                if not targets:
                    doubt('a distance in the text is not shown')
            elif any(kind == 'unclear' for _, kind in found) and (note or not any(s.type == 'AREA' for s in own)):
                doubt('a distance in the text is not shown')
            advice = _advice_nm(sentence) or max((r for r, kind in found if kind == 'other'), default=None)
            asked = CLEARANCE_ASKED.search(sentence)
            if asked and asked['how'] == 'required':  # to the edge
                for s in own:
                    if s.type != 'POINT':
                        s.extra.setdefault('radius_nm' if s.type == 'CIRCLE' else 'width_nm', _nm(asked))
                zone(own, [_nm(asked)])
                advice = None
            elif asked:
                advice = _nm(asked)
            if advice and not (radii and advice in radii):
                for s in out:
                    s.extra.setdefault('advice_nm', advice)
        # a radius in every row of a table
        if any(re.search(r'\bRadius\b(?!\W*(?:of )?\d)', s.source.heading) for s in own):
            for s in [s for s in own if s.type == 'POINT' and 'status' not in s.extra]:
                x, heading = s.source, s.source.heading
                cells = x.after if re.search(r'Position\W.*Radius', heading) else x.labels
                values = {}
                for row in s.rows:
                    m = re.search(NUMBER + r'\W*$' if cells is x.labels else NUMBER, cells[x.rows.index(row)])
                    if not m:
                        doubt('a distance in the text is not shown')
                    values.setdefault(_nm(m) if m else None, []).append(row)
                k = out.index(s)
                out[k:k + 1] = [_Shape('CIRCLE' if v else 'POINT', rows, x, {**s.extra, **({'radius_nm': v} if v else {})}) for v, rows in values.items()]

    final = []
    for s in out:
        radii = circles.get(id(s))
        if radii:
            final += [_Shape('CIRCLE', s.rows, s.source, {'radius_nm': r, **s.extra}) for r in sorted(radii)]
            if re.search(r'\bsemi-?circ|\bsector\b', s.source.statement.text, re.IGNORECASE):
                doubt('only a part of the circle')
        else:
            final.append(s)
    return final


def notice_shapes(title, text, near=()):
    """{"shapes": [...], "gaps": [[end, end], ...], "shelf_only": bool, "check": [...], "prohibited": str or None}

    A gap is a stretch whose position the notice does not give, between two published ends. Parts of
    differently named routes are paired only under the ruling at ONE_SYSTEM.
    """
    shapes, gaps, shelf_only, check, prohibited = _read(title or '', text or '', near)
    out = []
    for s in shapes:
        d = s.as_dict()
        rest = {k: v for k, v in d.items() if k != 'points'}
        if out and d['type'] in ('POINT', 'CIRCLE') and rest == {k: v for k, v in out[-1].items() if k != 'points'}:
            out[-1]['points'] = out[-1]['points'] + d['points']
        else:
            out.append(d)
    shown = {tuple(p) for s in out for p in s['points']}
    lost = [p for p in extract_coordinates(text or '', near) if tuple(p) not in shown]
    if lost:  # must not happen; a position may never disappear
        out.append({'type': 'POINT', 'points': lost})
        check.append('a position that belongs to no list')
    return {'shapes': out, 'gaps': gaps, 'shelf_only': shelf_only, 'check': check, 'prohibited': prohibited}
