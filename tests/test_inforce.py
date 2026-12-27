"""python -m unittest test_inforce    UKHO's in-force lists: a list that is not complete must never cancel a notice."""
import contextlib
import io
import json
import os
import re
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest import mock

import inforce
import scraper

HERE = Path(__file__).parent.parent
MONTHS = 'January February March April May June July August September October November December'.split()


def day(d):
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


def cover(week, d, with_list=True):
    return f"Notices\n6102--6204/2026\n{'T&PNoticesinForce' if with_list else ''}\nADMIRALTY\nNOTICES TO MARINERS\nWeekly Edition {week:02d}\n{d:%d} {day(d).split(' ', 1)[1]}\nCONTENTS"


def bulletin(week, cover_date, listed, former, ids, cancelled=(), per_page=3):
    """Cover and Section IA in the layout of Wk53/26."""
    rows = [f"{i} 2792, 807......... IRELAND, West Coast: Light-beacons; Pontoon....... 4\n5604_10, 5604_9...." for i in ids]
    parts = [rows[k:k + per_page] for k in range(0, len(rows), per_page)]
    pages = [cover(week, cover_date)]
    for k, part in enumerate(parts, 1):
        head = (f"IA\nTEMPORARY AND PRELIMINARY NOTICES\nIn Force {day(listed)}\n(Former In Force List dated {day(former)} is cancelled)\n"
                f"Cancelled Notices\nArea Notice No.\n2 {', '.join(cancelled)}\nNo. of Charts affected Locality & Subject Folio(s)\nNotice\n"
                "2.UNITED KINGDOM AND IRELAND\n") if k == 1 else "IA\n2. UNITED KINGDOM AND IRELAND (continued)\n"
        pages.append(head + '\n'.join(part) + ('\nSource: UKHO' if k == len(parts) else '') + f"\nIA.{k} Wk{week}/26")
    return pages


def weekly(week, d, notices):
    """Section II of a weekly: {id: extra text}"""
    return [f"Weekly Edition {week:02d}\n{d:%d} {day(d).split(' ', 1)[1]}\nCONTENTS"] + [
        f"II\n{i} IRELAND - West Coast - Buoy.\nSource: UKHO\n1. A buoy exists in position 53° 1{k % 10}´·00N., 10° 00´·00W.\n{extra}\n(WGS84 DATUM)\nChart affected - 2792\n2.{k}"
        for k, (i, extra) in enumerate(notices.items(), 1)]


def annual(year, listed, ids):
    index = f"TEMPORARY AND PRELIMINARY NOTICES\nNUMERICAL INDEX OF NOTICES IN FORCE ON {listed.day}th {MONTHS[listed.month - 1].upper()} {listed.year}\nNotice No. Page\n" \
            + '\n'.join(f"{i} 2.{k}" for k, i in enumerate(ids, 3)) + "\n2.2"
    texts = [f"{i} IRELAND - West Coast - Buoy.\nSource: UKHO\n1. A buoy exists in position 53° 10´·00N., 10° 00´·00W.\n(WGS84 DATUM)\nChart affected - 2792\n2.{k}"
             for k, i in enumerate(ids, 3)]
    return [f"II\nGEOGRAPHICAL INDEX\n(2) United Kingdom and Ireland . . . 2.3 – 2.{len(ids) + 2}\n2.1", index, *texts]


class Pdf:
    def __init__(self, pages):
        self.pages = [mock.Mock(extract_text=lambda t=t: t) for t in pages]

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


NOV, DEC, JAN = date(2026, 11, 20), date(2026, 12, 24), date(2027, 1, 22)
WK47, WK48, WK52, WK53 = date(2026, 11, 19), date(2026, 11, 26), date(2026, 12, 24), date(2026, 12, 31)


class World(unittest.TestCase):
    """A small cache folder: annual list of 19 December 2025, lists of November and December 2026."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        self.pdf = {
            'annual_tp_2026.pdf': annual(2026, date(2025, 12, 19), ['1(T)/25', '2(T)/25', '3(P)/25', '4(T)/25']),
            'week_2026_47.pdf': weekly(47, WK47, {'10(T)/26': '', '11(T)/26': ''}),
            'week_2026_48.pdf': weekly(48, WK48, {'12(T)/26': '', '13(P)/26': ''}),
            'week_2026_52.pdf': weekly(52, WK52, {'20(T)/26': '2. Former Notice 13(P)/26 is cancelled.'}),
            'week_2026_53.pdf': weekly(53, WK53, {'21(T)/26': ''}),
            'week_2027_01.pdf': weekly(1, date(2027, 1, 7), {'5(T)/27': '2. Former Notice 3(P)/25 is cancelled.', '6(T)/27': ''}),
        }
        self.lists = {
            'inforce_2026_44.txt': bulletin(44, date(2026, 10, 29), date(2026, 10, 23), date(2026, 9, 25), ['1(T)/25', '2(T)/25', '3(P)/25', '4(T)/25']),
            # 4(T)/25 was cancelled in November, 2(T)/25 and 11(T)/26 in December: no bulletin says so in a sentence.
            'inforce_2026_48.txt': bulletin(48, WK48, NOV, date(2026, 10, 23), ['1(T)/25', '2(T)/25', '3(P)/25', '10(T)/26', '11(T)/26', '12(T)/26', '13(P)/26'], ['4(T)/25']),
            'inforce_2026_53.txt': bulletin(53, WK53, DEC, NOV, ['1(T)/25', '3(P)/25', '10(T)/26', '12(T)/26', '20(T)/26', '21(T)/26'], ['2(T)/25', '11(T)/26', '13(P)/26']),
            'inforce_2027_01.txt': [cover(1, date(2027, 1, 7), False)],
        }

    def run_scraper(self, before=None):
        cache, data = self.dir / 'pdf_cache', self.dir / 'data'
        for folder in (cache, data):
            folder.mkdir(exist_ok=True)
        for old in cache.iterdir():
            old.unlink()
        for name in self.pdf:
            (cache / name).write_bytes(b'%PDF')
        for name, pages in self.lists.items():
            (cache / name).write_text('\f'.join(pages), encoding='utf-8')
        path = data / 'tp_notices.json'
        path.unlink(missing_ok=True)
        if before:
            path.write_text(json.dumps({'notices': [{'id': i} for i in before]}))
        self.out = io.StringIO()
        with mock.patch.multiple(scraper, PDF_DIR=str(cache), DATA_DIR=str(data), JSON_PATH=str(path)), \
                mock.patch.object(scraper.pdfplumber, 'open', lambda p: Pdf(self.pdf[os.path.basename(p)])), \
                contextlib.redirect_stdout(self.out):
            scraper.process_pdfs(run_download=False)
        self.data = json.loads(path.read_text())
        return {n['id'] for n in self.data['notices'] if n['status'] == 'active'}

    ON_LIST = {'1(T)/25', '10(T)/26', '12(T)/26', '20(T)/26', '21(T)/26'}
    LATER = {'5(T)/27', '6(T)/27'}

    def test_newest_monthly_list(self):
        self.assertEqual(self.run_scraper(), self.ON_LIST | self.LATER)
        by = {n['id']: n['cancelled_by'] for n in self.data['notices']}
        self.assertEqual(by['2(T)/25'], 'Not in UKHO in-force list of 24 December 2026')
        self.assertEqual((by['13(P)/26'], by['3(P)/25']), ('20(T)/26', '5(T)/27'))  # the known reason stays; a later cancellation counts
        self.assertEqual(len(self.data['notices']), 12)  # cancelled notices stay in the data
        self.assertEqual(self.data['in_force_list_date'], '2026-12-24')
        self.assertNotIn('data_warnings', self.data)

    def previous_list_is_kept(self):
        """Every notice of the November list and everything later stays, except what a bulletin cancels."""
        self.assertEqual(self.run_scraper(), self.ON_LIST | self.LATER | {'2(T)/25', '11(T)/26'})
        self.assertEqual(self.data['in_force_list_date'], '2026-11-20')
        self.assertIn('In-force list 2026-12-24', self.data['data_warnings'][0])
        self.assertIn('::warning::In-force list 2026-12-24', self.out.getvalue())

    def test_half_read(self):
        self.lists['inforce_2026_53.txt'] = self.lists['inforce_2026_53.txt'][:2]
        self.previous_list_is_kept()

    def test_first_page_missing(self):
        del self.lists['inforce_2026_53.txt'][1]
        active = self.run_scraper()
        self.assertGreaterEqual(active, self.ON_LIST | self.LATER)
        self.assertEqual(self.data['in_force_list_date'], '2026-11-20')
        self.assertIn('no date found', self.data['data_warnings'][0])

    def test_announced_on_the_cover_but_not_there(self):
        self.lists['inforce_2026_53.txt'] = self.lists['inforce_2026_53.txt'][:1]
        self.run_scraper()
        self.assertEqual(self.data['in_force_list_date'], '2026-11-20')
        self.assertIn('Section IA not found', self.data['data_warnings'][0])

    def test_one_row_missing(self):
        pages = self.lists['inforce_2026_53.txt']
        pages[2] = pages[2].replace('12(T)/26', '')
        self.previous_list_is_kept()

    def test_one_digit_misread(self):
        pages = self.lists['inforce_2026_53.txt']
        pages[2] = pages[2].replace('12(T)/26', '17(T)/26')
        self.previous_list_is_kept()

    def test_cancelled_notice_not_read(self):
        pages = self.lists['inforce_2026_53.txt']
        pages[1] = pages[1].replace('2(T)/25, ', '')
        self.previous_list_is_kept()

    def test_all_lists_damaged(self):
        for name in ('inforce_2026_44.txt', 'inforce_2026_48.txt', 'inforce_2026_53.txt'):
            self.lists[name] = self.lists[name][:2]
        del self.pdf['annual_tp_2026.pdf'][-1]
        active = self.run_scraper()
        self.assertGreaterEqual(active, self.ON_LIST | self.LATER | {'2(T)/25', '11(T)/26'})
        self.assertNotIn('in_force_list_date', self.data)
        self.assertIn('No complete in-force list', self.data['data_warnings'][-1])

    def test_no_monthly_list(self):
        self.lists = {}
        self.assertEqual(self.run_scraper(), self.ON_LIST | self.LATER | {'2(T)/25', '4(T)/25', '11(T)/26'})
        self.assertEqual(self.data['in_force_list_date'], '2025-12-19')
        self.assertIn('list in use is old', self.data['data_warnings'][0])

    def test_weekly_missing_between_the_lists(self):
        del self.pdf['week_2026_52.pdf']
        self.run_scraper()
        self.assertEqual(self.data['in_force_list_date'], '2026-11-20')  # 20(T)/26 is unknown to us

    def test_list_older_than_the_last_weeklies(self):  # January 2027: bulletins go on, the next list comes later
        self.pdf['week_2027_02.pdf'] = weekly(2, date(2027, 1, 14), {'7(T)/27': ''})
        self.assertEqual(self.run_scraper(), self.ON_LIST | self.LATER | {'7(T)/27'})

    def test_january_list(self):
        self.pdf['week_2027_04.pdf'] = weekly(4, date(2027, 1, 28), {'8(T)/27': ''})
        self.lists['inforce_2027_04.txt'] = bulletin(4, date(2027, 1, 28), JAN, DEC, ['1(T)/25', '10(T)/26', '12(T)/26', '20(T)/26', '5(T)/27', '6(T)/27', '8(T)/27'],
                                                     ['3(P)/25', '21(T)/26'])
        self.assertEqual(self.run_scraper(), {'1(T)/25', '10(T)/26', '12(T)/26', '20(T)/26', '5(T)/27', '6(T)/27', '8(T)/27'})
        self.assertEqual(self.data['in_force_list_date'], '2027-01-22')

    def test_annual_list_arrives_late(self):
        """In February the annual list of 24 December comes; it prints the 2026 notices again."""
        self.pdf['annual_tp_2027.pdf'] = annual(2027, DEC, ['1(T)/25', '3(P)/25', '10(T)/26', '12(T)/26', '20(T)/26', '21(T)/26'])
        self.assertEqual(self.run_scraper(), self.ON_LIST | self.LATER)
        self.assertNotIn('data_warnings', self.data)
        self.assertEqual(len(self.data['notices']), 12)
        self.lists = {}  # the annual list alone gives the same
        self.assertEqual(self.run_scraper(), self.ON_LIST | self.LATER)
        # A newer monthly list is not replaced by it.
        self.setUp()
        self.pdf['annual_tp_2027.pdf'] = annual(2027, DEC, ['1(T)/25', '3(P)/25', '10(T)/26', '12(T)/26', '20(T)/26', '21(T)/26'])
        self.pdf['week_2027_04.pdf'] = weekly(4, date(2027, 1, 28), {'8(T)/27': ''})
        self.lists['inforce_2027_04.txt'] = bulletin(4, date(2027, 1, 28), JAN, DEC, ['1(T)/25', '5(T)/27', '6(T)/27', '8(T)/27'],
                                                     ['3(P)/25', '21(T)/26', '10(T)/26', '12(T)/26', '20(T)/26'])
        self.assertEqual(self.run_scraper(), {'1(T)/25', '5(T)/27', '6(T)/27', '8(T)/27'})

    def test_annual_index_half_read(self):
        self.lists = {}
        self.pdf['annual_tp_2027.pdf'] = annual(2027, DEC, ['1(T)/25', '3(P)/25', '10(T)/26', '12(T)/26', '20(T)/26', '21(T)/26'])
        page = self.pdf['annual_tp_2027.pdf'][1]
        self.pdf['annual_tp_2027.pdf'][1] = page.replace('10(T)/26 2.5\n12(T)/26 2.6\n', '')
        self.assertGreaterEqual(self.run_scraper(), self.ON_LIST | self.LATER)
        self.assertEqual(self.data['in_force_list_date'], '2025-12-19')
        self.assertIn('index and texts differ: 2 missing (10(T)/26, 12(T)/26)', self.data['data_warnings'][0])

    def test_annual_page_missing(self):
        self.lists = {}
        self.pdf['annual_tp_2027.pdf'] = annual(2027, DEC, ['1(T)/25', '3(P)/25', '10(T)/26', '12(T)/26', '20(T)/26', '21(T)/26'])
        del self.pdf['annual_tp_2027.pdf'][4]
        self.assertGreaterEqual(self.run_scraper(), self.ON_LIST | self.LATER)
        self.assertEqual(self.data['in_force_list_date'], '2025-12-19')

    def test_list_overrules_an_older_cancellation_sentence(self):
        self.pdf['week_2026_52.pdf'] = weekly(52, WK52, {'20(T)/26': '2. Former Notices 13(P)/26 and 12(T)/26 are cancelled.'})
        self.assertIn('12(T)/26', self.run_scraper())
        self.assertIn('Kept, on the in-force list although a bulletin cancels them: 12(T)/26', self.data['data_warnings'][0])

    def test_dropped_because_its_chart_was_withdrawn(self):  # the bulletin of 31 December is read on the 27th
        page = "II\nJP54 Nippon. On withdrawal of this chart former Notice 11(T)/26 is cancelled.\n2.9"
        self.pdf['week_2026_53.pdf'].append(page)
        with mock.patch.object(scraper, 'datetime', wraps=scraper.datetime) as clock:
            clock.now.side_effect = lambda tz=None: datetime(2026, 12, 27, tzinfo=tz)
            self.run_scraper()
        n = next(n for n in self.data['notices'] if n['id'] == '11(T)/26')
        self.assertEqual((n['status'], n.get('cancel_reason')), ('cancelled', 'chart-withdrawn'))

    def test_unreadable_pdf_or_lost_notice_writes_nothing(self):
        self.pdf['week_2026_48.pdf'] = []  # a file cut in half opens as a PDF without pages
        with self.assertRaisesRegex(SystemExit, 'unreadable PDF.*week_2026_48'):
            self.run_scraper()
        self.assertFalse((self.dir / 'data/tp_notices.json').exists())
        self.setUp()
        del self.pdf['week_2026_48.pdf']
        with self.assertRaisesRegex(SystemExit, 'not found again.*12'):
            self.run_scraper(before=['1(T)/25', '12(T)/26'])
        self.assertEqual(json.loads((self.dir / 'data/tp_notices.json').read_text()), {'notices': [{'id': '1(T)/25'}, {'id': '12(T)/26'}]})


class Download(unittest.TestCase):
    """The download layer against a pretended site."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        self.site = {
            (2026, 48): bulletin(48, WK48, NOV, date(2026, 10, 23), ['1(T)/25', '2(T)/25', '3(P)/25', '4(P)/25']),
            (2026, 49): [cover(49, date(2026, 12, 3), False)], (2026, 50): [cover(50, date(2026, 12, 10), False)],
            (2026, 51): [cover(51, date(2026, 12, 17), False)], (2026, 52): [cover(52, WK52, False)],
            (2026, 53): bulletin(53, WK53, DEC, NOV, ['1(T)/25', '2(T)/25', '3(P)/25', '4(P)/25']),
            (2027, 1): [cover(1, date(2027, 1, 7), False)],
        }
        for week in range(40, 54):
            (self.dir / f'week_2026_{week}.pdf').touch()
        (self.dir / 'week_2027_01.pdf').touch()

    def fetch(self):
        asked = []

        def post(url, data, timeout):
            asked.append((int(data['year']), int(data['week'])))
            name = f"{int(data['week']):02d}wknm{data['year'][2:]}"
            here = asked[-1] in self.site
            return mock.Mock(text=f'<table><tr><td>01snii27</td><td><a href="/x">Download</a></td></tr>'
                                  + (f'<tr><td>{name}</td><td><a href="/{asked[-1][0]}/{asked[-1][1]}">Download</a></td></tr>' if here else '') + '</table>')

        def get(url, timeout):
            year, week = map(int, url.split('/')[-2:])
            return mock.Mock(content=json.dumps(self.site[year, week]).encode())

        with mock.patch.object(scraper, 'PDF_DIR', str(self.dir)), contextlib.redirect_stdout(io.StringIO()), \
                mock.patch.object(scraper.pdfplumber, 'open', lambda f: Pdf(json.loads(f.read()))):
            warnings = scraper.ensure_inforce_lists(mock.Mock(post=post, get=get), pause=0)
        return asked, warnings

    def test_back_to_the_former_list_once_then_only_new_weeks(self):
        self.assertEqual(self.fetch(), ([(2027, 1), (2026, 53), (2026, 52), (2026, 51), (2026, 50), (2026, 49), (2026, 48)], []))
        self.assertEqual(self.fetch(), ([], []))
        (self.dir / 'week_2027_02.pdf').touch()
        asked, warnings = self.fetch()  # not on the site yet: the run goes on
        self.assertEqual(asked, [(2027, 2)])
        self.assertIn('Full bulletin 02/27 not read', warnings[0])
        self.assertEqual(self.fetch()[0], [(2027, 2)])

    def test_incomplete_bulletin_is_not_kept(self):
        good = self.site[2026, 53]
        self.site[2026, 53] = good[:2]
        _, warnings = self.fetch()
        self.assertIn('Full bulletin 53/26 not read', warnings[0])
        self.assertFalse((self.dir / 'inforce_2026_53.txt').exists())
        self.site[2026, 53] = good
        self.assertEqual(self.fetch(), ([(2026, 53)], []))
        (self.dir / 'inforce_2026_53.txt').write_text('\f'.join(good[:2]))  # damaged on the disk: fetched again
        self.assertEqual(self.fetch(), ([(2026, 53)], []))

    def test_wrong_bulletin_is_refused(self):
        self.site[2027, 1] = self.site[2026, 52]
        self.assertIn('01/27 not read', self.fetch()[1][0])

    def test_broken_pdf_is_fetched_again_or_put_back(self):
        path = str(self.dir / 'week_2026_40.pdf')
        with mock.patch.object(scraper, 'ensure_pdfs_cached', lambda: Path(path).write_text('new')):
            scraper._replace_broken([path])
        self.assertEqual(Path(path).read_text(), 'new')
        with mock.patch.object(scraper, 'ensure_pdfs_cached', lambda: None):
            scraper._replace_broken([path])
        self.assertEqual(Path(path).read_text(), 'new')
        self.assertEqual(list(self.dir.glob('*.broken')), [])


class MissingWeekly(unittest.TestCase):
    """A bulletin that cannot be downloaded is reported, never silent."""

    def run_with(self, get, post=None):
        with tempfile.TemporaryDirectory() as folder:
            for name in ('annual_tp_2027.pdf', 'week_2027_01.pdf'):
                Path(folder, name).write_text('x')
            with mock.patch.object(scraper, 'PDF_DIR', folder), contextlib.redirect_stdout(io.StringIO()), \
                    mock.patch.object(scraper, 'ensure_inforce_lists', lambda s: []), \
                    mock.patch.object(scraper, '_get_session', lambda: mock.Mock(get=get, post=post)):
                return scraper.ensure_pdfs_cached(year=2027)['warnings']

    def test_week_without_link(self):
        page = mock.Mock(text='<input id="hdnWeek" value="2"><input id="hdnYear" value="2027">')
        self.assertEqual(self.run_with(lambda *a, **k: page, lambda *a, **k: mock.Mock(text='')),
                         ['Weekly bulletin 02/27 could not be downloaded; its notices and cancellations are missing'])

    def test_all_weeks_there(self):
        self.assertEqual(self.run_with(lambda *a, **k: mock.Mock(text='<input id="hdnWeek" value="1">')), [])

    def test_site_down_or_maintenance_page(self):
        self.assertEqual(self.run_with(mock.Mock(side_effect=OSError('down'))), [scraper.SITE_NOT_READ])
        self.assertEqual(self.run_with(lambda *a, **k: mock.Mock(text='<h1>Maintenance</h1>')), [scraper.SITE_NOT_READ])


class ListDate(unittest.TestCase):
    def test_a_date_that_does_not_fit_the_bulletin(self):
        ok = inforce.read_monthly('x', bulletin(53, WK53, DEC, NOV, ['1(T)/25']), WK53)
        self.assertEqual(ok.problems, [])
        wrong = inforce.read_monthly('x', bulletin(53, WK53, date(2027, 12, 24), NOV, ['1(T)/25']), WK53)
        self.assertIn('does not fit', wrong.problems[0])


REAL = [HERE / f'pdf_cache/inforce_{w}.txt' for w in ('2026_48', '2026_53')]


@unittest.skipUnless(all(p.exists() for p in REAL), 'the kept lists are not here')
class RealList(unittest.TestCase):
    """The lists of 20 November and 24 December 2026, damaged in every way we could think of."""

    def setUp(self):
        self.pages = REAL[1].read_text(encoding='utf-8').split('\f')
        self.former = inforce.read_monthly('48', REAL[0].read_text(encoding='utf-8').split('\f'), WK48)
        self.good = self.read(self.pages)
        self.printed = {i: WK53 for i in self.good.ids - self.former.ids}

    def read(self, pages):
        return inforce.read_monthly('53', pages, WK53)

    def used(self, pages):
        return inforce.choose([self.former, self.read(pages)], self.printed)[0]

    def test_read(self):
        self.assertEqual((self.good.date, self.good.former, len(self.good.ids), len(self.good.cancelled)), (DEC, NOV, 1898, 138))
        self.assertEqual(self.used(self.pages).ids, self.good.ids)

    def test_any_page_missing_doubled_or_empty(self):
        for k in range(1, len(self.pages)):
            for pages in (self.pages[:k] + self.pages[k + 1:], self.pages[:k + 1] + self.pages[k:], self.pages[:k] + ['IA'] + self.pages[k + 1:]):
                self.assertIsNone(self.used(pages), f'page {k}')

    def test_cut_off_after_any_page(self):
        for k in range(1, len(self.pages)):
            self.assertIsNone(self.used(self.pages[:k]))

    def test_page_text_cut_in_the_middle(self):
        for k in range(1, len(self.pages)):
            half = self.pages[k][:len(self.pages[k]) // 2] + '\n' + self.pages[k].splitlines()[-1]
            self.assertIsNone(self.used(self.pages[:k] + [half] + self.pages[k + 1:]), f'page {k}')

    def test_any_single_row_missing_or_misread(self):
        ids = sorted(self.good.ids)[::19]
        for i in ids:
            k = next(k for k, p in enumerate(self.pages) if re.search('(?m)^' + re.escape(i), p) and k)
            for other in ('', i[:-1] + str((int(i[-1]) + 1) % 10), '9' + i[1:] if i[0] != '9' else '8' + i[1:]):
                changed = re.sub('(?m)^' + re.escape(i), other, self.pages[k])
                self.assertIsNone(self.used(self.pages[:k] + [changed] + self.pages[k + 1:]), (i, other))


if __name__ == '__main__':
    unittest.main()
