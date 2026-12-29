"""python -m unittest test_notice_shapes    (texts at the end are the published notices)"""
import unittest

from notice_shapes import DAMAGED, _printed, extract_coordinates, notice_shapes

A, B, C, D = "57° 41´·00N., 2° 37´·00W.", "57° 42´·00N., 2° 37´·00W.", "57° 42´·00N., 2° 35´·00W.", "57° 41´·00N., 2° 35´·00W."
FOUR = '\n'.join((A, B, C, D))


def read(notice_id):
    text = NOTICES[notice_id].strip()
    return notice_shapes(text.split('\n')[0], text)


def told(body, title='SCOTLAND - East Coast - Works.'):
    return notice_shapes(title, f'1(T)/26 {title}\nSource: UKHO\n{body}\n(WGS84 DATUM)\nChart affected - 1409')


def outline(result):
    return ' '.join(s['type'][0] + str(len(s['points'])) for s in result['shapes'])


def summary(result):
    """"P2 removed": kind, number of positions, everything else that is not the positions"""
    return [' '.join([s['type'][0] + str(len(s['points']))] + [
        str(v) if k == 'status' else f'{k}={v}' for k, v in s.items() if k not in ('type', 'points')]) for s in result['shapes']]


class Shapes(unittest.TestCase):
    def test_wording_decides_what_is_joined(self):
        for notice_id, expected in {
            '4534(P)/25': 'L7',  # rule 5: legs of up to 351 NM stay in the line
            '2686(P)/26': 'L2 L4',  # rule 3
            '3269(P)/26': 'L3 L11 L3 L5 L6 L3 L2 L2 L2 L3 L2 L3',  # rules 1, 4
            '3512(P)/26': 'L41 A10',  # rules 1, 7
            '1436(P)/24': 'L4 P2',  # rule 7
            '5898(P)/26': 'L23',  # title says "Restricted area"
            '311(P)/25': 'L3',
            '6070(P)/26': 'L72 L7 L9 L49 L2 L10 L16 L9',  # "and Position" repeats the table heading
            '5359(P)/24': 'L8 L12 L9 L20 L8 L10 L17 L18 L15 L25 L19 L5 L24 L15 L6 L19 L3 L10',
            '1036(P)/26': 'L8 L3 P1 L2 L4',  # Medina Bank (position) is a place, not a cable position
            '1541(T)/25': 'L2 P1',  # "between positions A and B; and in the vicinity of position C"
            '659(P)/19': 'P1 L2',  # "between the new superbuoy and the shore": position not repeated
            '2382(T)/26': 'P4',
        }.items():
            with self.subTest(notice_id):
                self.assertEqual(outline(read(notice_id)), expected)

    def test_repeated_positions_are_kept(self):
        kuwait = read('3269(P)/26')['shapes'][2]['points']
        self.assertEqual(kuwait[0], [29.1453, 49.000983])  # also the ninth position of the trunk
        self.assertIn(kuwait[0], read('3269(P)/26')['shapes'][1]['points'])

    def test_width(self):
        self.assertEqual(read('311(P)/25')['shapes'][0]['width_nm'], 0.081)  # 300m wide: 150m each side
        self.assertEqual(read('5898(P)/26')['shapes'][0]['width_nm'], 0.27)  # 500m either side
        self.assertNotIn('width_nm', read('4534(P)/25')['shapes'][0])

    def test_a_place_name_instead_of_a_position(self):
        self.assertEqual(summary(read('3559(P)/17')), ['L2 approximate=True', 'P1'])

    def test_unread_position_is_reported(self):
        unread = NOTICES['4534(P)/25'].replace('10° 53´·91N., 74° 23´·68E.', '10° 53´·91N., 74° 23´·68')
        self.assertIn(DAMAGED, notice_shapes('INDIA - Submarine cable.', unread)['check'])


class Gaps(unittest.TestCase):
    def test_one_cable_between_two_places(self):
        self.assertEqual(read('2686(P)/26')['gaps'], [[[4.213833, 73.550667], [6.713167, 79.6535]]])

    def test_no_gap_without_the_200m_wording(self):
        for notice_id in ('4534(P)/25', '3269(P)/26', '3512(P)/26', '6070(P)/26'):
            self.assertEqual(read(notice_id)['gaps'], [], notice_id)

    def test_parts_are_paired_in_order_within_one_named_route(self):
        result = read('5359(P)/24')
        parts = [s['points'] for s in result['shapes']]
        routes = [parts[:8], parts[8:13], parts[13:]]
        ends = lambda parts_: {tuple(p) for part in parts_ for p in (part[0], part[-1])}
        self.assertEqual(len(result['gaps']), 7 + 3 + 4)  # parts 9 and 10 join, so no gap there
        for a, b in result['gaps']:
            self.assertEqual(sum({tuple(a), tuple(b)} <= ends(r) for r in routes), 1)
        # Part 17 is written from the far end: it is entered at its last position.
        self.assertIn([parts[14][-1], parts[15][-1]], result['gaps'])
        self.assertIn([parts[15][0], parts[16][0]], result['gaps'])

    def test_sections_of_one_cable_follow_the_ukho_diagram(self):
        result = read('1036(P)/26')
        k, l, m, n = [s['points'] for s in result['shapes'] if s['type'] == 'LINE']
        pairs = [tuple(next(i for i, part in enumerate((k, l, m, n)) if p in part) for p in gap) for gap in result['gaps']]
        self.assertEqual(sorted(pairs), [(0, 2), (0, 3), (1, 2), (2, 3)])  # not K-L, not L-N
        self.assertTrue(result['shelf_only'])

    def test_one_cable_in_parts_that_do_not_touch(self):
        self.assertEqual(len(read('1822(P)/25')['gaps']), 3)  # order unknown: every two parts


class Positions(unittest.TestCase):
    def test_cut_by_the_end_of_a_line(self):
        for text, expected in (
            ("55° 1´·50N., 5° 5\n5´·79W", [[55.025, -5.929833]]),
            ("12° 10´·00N., 74° 07´·\n57E.", [[12.166667, 74.126167]]),
        ):
            self.assertEqual(extract_coordinates(text), expected)

    def test_direction_letter_is_never_made_up(self):
        lone = "1. A buoy in position 56° 32´·02N., 20° 57´·670. has been temporarily removed."
        result = told(lone)
        self.assertEqual((result['shapes'], result['check']), ([], [DAMAGED]))
        # Another notice on the same chart shows on which side of Greenwich the chart lies.
        near = notice_shapes('LATVIA - Buoy.', '1(T)/26 LATVIA - Buoy.\n' + lone, [[56.5, 21.0]])
        self.assertEqual(near['shapes'], [{'type': 'POINT', 'points': [[56.533667, 20.961167]], 'status': 'removed'}])
        self.assertEqual(near['check'], [DAMAGED])


    def test_look_alike_signs(self):
        for degree, minute in (("º", "´"), ("˚", "′"), ("°", "ʹ"), ("∘", "‘")):
            text = "In position 57° 41´·50N., 2° 37´·00W.".replace("°", degree).replace("´", minute)
            self.assertEqual(extract_coordinates(text), [[57.691667, -2.616667]])

    def test_impossible_or_incomplete_position_is_reported(self):
        for text in ("57° 41´·00N., 2° 75´·00W.", "57° 75´·00N., 2° 15´·00W.", "95° 41´·00N., 2° 15´·00W.", "57° 41´·00N., 182° 15´·00W.",
                     "57° 41´·00N., 1002° 15´·00W.", "57° 41´ 75\"N., 2° 15´ 10\"W.", "57* 41´·00N., 2* 15´·00W.", "57 41´·00N., 2 15´·00W.",
                     "57° 41´ 10\"N., 2° 15´ 1\nlight buoy\n0\"W.", "57° 41´ 10\", 2° 15´ 10\"W.", "57° 41´ 10\"N., 2° 15´ 10\""):
            with self.subTest(text):
                self.assertEqual(extract_coordinates(text), [])
                self.assertIn(DAMAGED, told(f"1. A buoy exists in position {text}")['check'])
        self.assertIn(DAMAGED, told("1. A buoy exists in position 57° 4´·00N., 2° 15´·00W.")['check'])  # one digit lost?

    def test_a_bearing_is_not_a_position(self):
        self.assertEqual(told(f"1. A light, sector 090° - 180°, in line 320°36´ with the church, exists in position {A}")['check'], [])


class Sentences(unittest.TestCase):
    """Wording of published notices, positions shortened."""

    def check(self, expected, body, doubt=(), title='SCOTLAND - East Coast - Works.'):
        with self.subTest(body[:70]):
            result = told(body, title)
            self.assertEqual(summary(result), expected)
            self.assertEqual(result['check'], list(doubt))
            self.assertEqual({tuple(p) for s in result['shapes'] for p in s['points']}, set(map(tuple, extract_coordinates(body))))

    def test_every_sentence_decides_for_its_own_list(self):
        self.check(['A4', 'L2', 'P2'], f"1. Works are taking place within an area bounded by the following positions:\n{FOUR}\n"
                   f"2. A jetty has been established, joining the following positions:\n{A}\n{B}\n"
                   f"3. Wrecks exist in the following positions:\n{C}\n{D}")

    def test_sentence_broken_over_lines(self):
        self.check(['A4'], f"1. Works are taking place within an area bounded\nby the\nfollowing positions:\n{FOUR}")
        self.check(['P4 removed'], f"1. The following light-buoys have been temporarily\nwithdrawn:\nDesignation Position\n1 {A}\n2 {B}\n3 {C}\n4 {D}")

    def test_and(self):
        self.check(['A4', 'A3'], f"1. Areas have been established, bounded by the following positions:\n{FOUR}\n2. and\n{A}\n{B}\n{C}")
        self.check(['A5'], f"1. Works are taking place within an area bounded by the following positions:\n{A}\n{B}\n{C}\nand\n{D}\n57° 40´·50N., 2° 36´·00W.",
                   ['parts of one outline joined'])

    def test_circles(self):
        for expected, body in (
            ('C1 radius_nm=0.54', f"1. A safety zone of 1000m has been established, centred on position {A}"),
            ('C2 radius_nm=1.0', f"1. Restricted areas have been established within a distance of 1 nautical mile of the following positions:\n{A}\n{B}"),
            ('C1 radius_nm=0.2469', f"1. A dangerous wreck exists in position {A}\n2. A circular safety zone, radius 500 yards, has been established, centred on the wreck."),
            ('C1 radius_nm=0.5', f"1. A circular anchorage area, diameter 1NM, has been established, centred on position {A}"),
            ('C1 radius_nm=0.2', f"1. A circular restricted area, radius 2 cables, has been established centred on {A}"),
            ('C1 radius_nm=1.5 advice_nm=2.5', f"1. Eight special light buoys exist within 1·5M radius of {A} 2·5M clearance requested."),
            ('C1 radius_nm=0.54', f"1. Exercises are taking place in the vicinity of position {A}\n2. Mariners are required to maintain a minimum passing distance of 1,000m."),
        ):
            self.check([expected], body)

    def test_two_circles_round_one_position(self):
        self.check(['C1 radius_nm=0.027', 'C1 radius_nm=0.054'], f"1. A prohibited area has been established, radius 50m, centred on {A}\n"
                   "2. Navigation, transit, the mooring of any unit and generally, any activity will be prohibited of a distance of 100m.")

    def test_radius_in_the_table(self):
        self.check(['C1 radius_nm=0.027', 'C1 radius_nm=0.054'],
                   f"1. Circular protected areas have been established in the following locations:\nArea Radius Position\nNorth 50m {A}\nSouth 100m {B}")

    def test_not_a_circle(self):
        for expected, body in (
            ('P1 advice_nm=0.54', f"1. Drilling is taking place in position {A}\n2. Mariners are advised to navigate with caution and maintain a safety margin, radius 1000m, centred on the drilling site."),
            ('P1', f"1. A yellow light-buoy has been established in position {A}\n2. The buoy has a drift circle radius of 700m."),
            ('P1 advice_nm=0.27', f"1. Works are taking place in position {A}\n2. All activities are prohibited within a 500m radius of the works vessels."),
            ('P1 advice_nm=0.27', f"1. Works are taking place in position {A}\n2. A 500m exclusion zone exists around the vessel."),
            ('P1 advice_nm=1.0', f"1. Works are taking place in position {A}\n2. A moving exclusion zone, radius 1M, exists around the pipelaying vessel."),
        ):
            self.check([expected], body)

    def test_width_to_the_edge(self):
        self.check(['A4 width_nm=0.027'], f"1. Dredging works are taking place in an area bounded by the following positions:\n{FOUR}\n"
                   "2. Mariners must keep a safe distance of no less than 50m from the designated area.")
        self.check(['A4 width_nm=0.54'], f"1. Vessels are conducting survey operations in an area bounded by the following positions:\n{FOUR}\n"
                   "2. Mariners are advised to navigate with caution in the area. 1000m clearance required.")
        self.check(['L2 width_nm=0.108'], f"1. A submarine pipeline has been established, joining the following positions:\n{A}\n{B}\n"
                   "2. Trawling is prohibited within 200m of the submarine pipeline.")

    def test_removed(self):
        self.check(['P1 removed'], f"1. The light-buoy, Fl.G.2s6M No1, in position {A}, has been removed.")
        self.check(['A4 removed'], f"1. The Hazardous Cargo Anchorage, bounded by the following positions, has been deleted:\n{FOUR}")
        self.check(['P1 removed', 'P1'], f"1. The light-buoy in position {A}, has been removed.\n2. A wreck exists in position {B}")

    def test_wording_that_must_not_become_removed(self):
        for body in (
            f"1. The AIS on the light-buoy in position {A} has been temporarily discontinued.",
            f"1. The topmark of the beacon in position {A} has been removed.",
            f"1. The White sector at the Lighthouse in position {A} has been withdrawn.",
            f"1. The special light-buoy in position {A} may be removed without notice.",
            f"1. The 4 special mark light buoys marking the dredging area centred on position {A} have been withdrawn.",
            f"1. Construction works on the wind farm in position {A} are now complete; buoyage marking the construction area has been removed.",
            f"1. Dredged areas centred on the following positions no longer exist:\n{A}",
            f"1. The beacon in position {A} has been removed for maintenance.\n2. A red can light-buoy has been established at the same position.",
            f"1. The light-beacon in position {A} has been destroyed.",
            f"1. The pontoon in position {A} has been decommissioned due to damage.",
        ):
            self.check(['P1'], body)
        self.check(['A4'], f"1. A wind farm exists, bounded by the following positions:\n{FOUR}\n2. The buoys marking the works have been removed.\n"
                   "3. Chart 1409 has been withdrawn.")
        self.check(['P2 to-be-removed'], f"1. The following buoys will be removed:\nBuoy Position\nNorth {A}\nSouth {B}")

    def test_moved(self):
        self.check(['P2 former', 'P2'], f"1. The following light-buoys have been moved:\nDesignation Former Position New Position\nNo 1 {A} {B}\nNo 2 {C} {D}")
        self.check(['P1 former', 'P1'], f"1. The light-buoy, No 1, in position {A} has been moved to position {B}")
        self.check(['P1 former', 'P1 off-station'], f"1. The special light buoy, Fl.Y.5s ({A}) is off station and in position\n{B}")
        self.check(['P1 off-station'], f"1. The light-buoy in position {A} is reported off station.")
        self.check(['P1 missing'], f"1. The light-buoy in position {A} is reported missing.")
        self.check(['P1'], f"1. The light-buoy in position {A} has been moved.", ['moved: new position not given'])
        self.check(['P2'], f"1. The pilot boarding places have moved to the following positions:\n{A}\n{B}")

    def test_between(self):
        self.check(['L2'], f"1. Buoyage has changed in the fairway, between positions {A} and {B}")
        self.check(['L2 approximate=True'], f"1. Dredging works are taking place in the fairway between the following positions:\n{A}\n{B}")
        self.check(['L2'], f"1. A new dredged channel is being established between positions {A} and {B}")
        self.check(["W2 names=['Karavia Bay', 'Nodup']"], f"1. The coastline between Karavia Bay ({A}) and Nodup ({B}) may differ to what is currently charted.")
        self.check(['A4'], f"1. A floating solar panel has been deployed between the following positions:\n{FOUR}", ['area or line: not clear'])

    def test_area_marked_by_buoys(self):
        self.check(['A4', 'P4'], f"1. The wind farm work area is marked by light-buoys in the following positions:\nDesignation Position\nN1 {A}\nN2 {B}\nN3 {C}\nN4 {D}")
        self.check(['A4', 'P4'], f"1. A marine farm is marked by light-buoys in the following positions:\n{A}\n{C}\n{B}\n{D}", ['outline drawn round the marking buoys'])
        self.check(['P4'], f"1. A wreck is marked by light-buoys in the following positions:\n{FOUR}")

    def test_coast(self):
        self.check(['A4 coast=True'], f"1. Entry is prohibited in an area bounded by the coastline and the following positions:\n{FOUR}")
        self.check(['L2 coast=True'], f"1. Entry is prohibited in an area bounded by the coastline and the following positions:\n{A}\n{B}")

    def test_a_note_does_not_round_a_position(self):  # 1440(P)/26
        self.assertEqual(_printed([(-32.262167, 115.673333), (-33.319, 115.632)]), ["32° 15.73'S 115° 40.40'E", "33° 19.14'S 115° 37.92'E"])
        self.assertEqual(_printed([(41.675, -69.935)]), ["41° 40.5'N 069° 56.1'W"])
        self.assertEqual(_printed([(0.99999999, 1.00001667)]), ["01° 00.000'N 001° 00.001'E"])

    def test_coast_named_at_a_position(self):  # 2681(P)/16, 4211(T)/16
        self.check(['A4 coast=True'], f"1. Works are in progress within an area bounded by the following positions:\n{A} (shore)\n{B}\n{C}\n{D}")
        far = "42° 30´·00N., 67° 00´·00W.\n44° 00´·00N., 66° 00´·00W.\n45° 00´·00N., 67° 00´·00W."
        self.check(['A4 coast=True', "W2 names=[\"the coast at 42° 00.0'N 070° 00.0'W\", \"the coast at 45° 00.0'N 067° 00.0'W\"]"],
                   f"1. A habitat has been established within an area bounded by the following positions:\n"
                   f"45° 00´·00N., 67° 00´·00W.\n44° 00´·00N., 66° 00´·00W.\n42° 30´·00N., 67° 00´·00W.\n42° 00´·00N., 70° 00´·00W.(shore)",
                   ['long side along the coast'])
        self.check(['A3'], f"1. An area is bounded by the following positions:\n{far}")

    def test_inland_of_a_line_that_bends_behind_its_ends(self):  # 2682(P)/16
        line = [(0, 0), (-10, 20), (-40, -40), (-80, -40), (-110, 20), (-120, 0)]  # minutes from 32° N 78° W; the coast lies to the west
        rows = [f"{int((1920 + n) // 60):02d}° {(1920 + n) % 60:02d}´·00N., {int((4680 - e) // 60)}° {(4680 - e) % 60:02d}´·00W." for n, e in line]
        rows[0] += '(shore)'
        rows[-1] += '(shore)'
        body = "1. A habitat has been established, inland of a line joined by the following positions:\n" + '\n'.join(rows)
        self.check(['L6 coast=True', "W2 names=[\"the coast at 30° 00.0'N 078° 00.0'W\", \"the coast at 32° 00.0'N 078° 00.0'W\"]"], body, ['long side along the coast'])

    def test_open_arc_without_a_word_about_the_coast(self):  # 379(P)/22
        arc = [(0, 0), (6, 4), (8, 12), (8, 20), (8, 28), (6, 36), (0, 40)]  # minutes north and east of 10° 00' N 20° 00' E
        body = "1. Fishing is prohibited within an area bounded by the following positions:\n" + '\n'.join(f"10° {n:02d}´·00N., 20° {e:02d}´·00E." for n, e in arc)
        self.check(['A7', "W2 names=[\"10° 00.0'N 020° 40.0'E\", \"10° 00.0'N 020° 00.0'E\"]"], body, ['the notice does not say how the long side is closed'])
        self.check(['A5'], body.replace('10° 08´·00N., 20° 12´·00E.\n', '').replace('10° 08´·00N., 20° 20´·00E.\n', ''))  # one side of 20 NM: an outline

    def test_three_parts_of_one_outline(self):  # 5673(T)/26: the first two alone cross
        p = [f"10° {n:02d}´·00N., 20° {e:02d}´·00E." for e, n in ((0, 13), (0, 0), (10, 0), (10, 14), (5, 14), (5, 11), (8, 11), (8, 2), (2, 2), (2, 13))]
        body = "1. Works are taking place within an area bounded by the following positions:\n" + '\n'.join(p[:3]) + '\n2. and\n' + '\n'.join(p[3:7])
        self.check(['A3', 'A4'], body)
        self.check(['A10'], body + '\n3. and\n' + '\n'.join(p[7:]), ['parts of one outline joined'])

    def test_only_in_the_diagram(self):  # 1452(P)/22
        self.check(['P1'], f"1. A new deep water route has been established, starting at {A}. (See accompanying diagram).",
                   ['part of it is only in the diagram of the notice'])

    def test_drifting_vessel_has_no_station(self):  # 5583(T)/25
        self.check(['P1'], f"1. A fishing vessel is reported to be drifting in the vicinity of position {A}")
        self.check(['P1 off-station'], f"1. The light vessel, Fl.10s, in position {A} is reported to be out of position.")

    def test_closed_channel(self):  # 2502(T)/23
        self.check(['L2 approximate=True'], f"1. Transit of all vessels between the First Elbow of the Lymans´kyy Kanal ({A}) and the Third Elbow of the Spasskiy Kanal ({C}) is prohibited.")

    def test_buoyage_in_tables(self):  # 869(P)/26
        table = f"1. A work area, within which entry is prohibited, has been established, marked by the following buoyage:\n2. Special buoys:\nDesignation Position\nB1 {A}\nB2 {C}\n" \
                f"3. Virtual aids to navigation (V-AIS):\nDesignation Position\nV1 {B}\nV2 {D}"
        self.check(['A4', 'P4'], table, ['outline drawn round the marking buoys'])

    def test_two_columns_are_two_lines(self):
        result = told(f"1. The limits of the scheme have been established joining the following positions:\nNorthern limits Southern limits\n{A} {D}\n{B} {C}")
        self.assertEqual([s['points'][0] for s in result['shapes']], [extract_coordinates(A)[0], extract_coordinates(D)[0]])

    def test_uncertain_is_reported(self):
        for expected, body, doubt in (
            ('A4', f"1. Works are taking place in an area bounded by the following positions:\n{A}\n{C}\n{B}\n{D}", 'the outline crosses itself'),
            ('L2', f"1. Works are taking place in an area bounded by the following positions:\n{A}\n{B}", 'an area with only two positions'),
            ('P3', f"1. Two scientific moorings exist on the seabed in the following positions:\n{A}\n{B}\n{C}", 'number of positions differs from the text'),
        ):
            self.check([expected], body, [doubt])

    def test_prohibited(self):
        area = f"has been established, bounded by the following positions:\n{FOUR}"
        self.assertEqual(told(f"1. An area, fishing and trawling prohibited, {area}")['prohibited'], 'fishing, trawling')
        self.assertIsNone(told(f"1. An area, entry and fishing prohibited, {area}")['prohibited'])

    def test_a_cable_that_runs_on_after_and_is_one_line(self):
        def at(*minutes):
            return '\n'.join(f"57° {m:02d}´·00N., 2° 30´·00W." for m in minutes)

        def lines(first, second, words='A submarine cable is being laid, joining the following positions:'):
            return outline(told(f'1. {words}\n{at(*first)}\n2. and\n{at(*second)}', 'SCOTLAND - East Coast - Submarine cable.'))
        self.assertEqual(lines((1, 3, 5, 15), (23, 25, 27, 29)), 'L8')  # 4918(P)/25: the stretch between them was left out
        self.assertEqual(lines((1, 3, 5, 15), (23, 21, 19, 17)), 'L4 L4')  # comes back: another line
        self.assertEqual(lines((1, 3, 5, 7), (20, 22, 24, 26)), 'L4 L4')  # too far, 2923(P)/25
        self.assertEqual(lines((1, 9), (11, 19)), 'L2 L2')  # short sections, 4121(T)/26
        self.assertEqual(lines((1, 3, 5, 15), (23, 25, 27, 29), 'Submarine cables are being laid, joining the following positions:'), 'L4 L4')

    def test_a_line_that_crosses_itself_is_marked(self):
        body = '1. A submarine cable is being laid, joining the following positions:\n'
        crossed = told(body + '\n'.join((A, C, B, D)), 'SCOTLAND - East Coast - Submarine cable.')
        self.assertIn('the line crosses itself: a position may be misprinted', crossed['check'])
        self.assertEqual(told(body + FOUR, 'SCOTLAND - East Coast - Submarine cable.')['check'], [])

    def test_a_zone_marked_by_buoys_in_the_next_sentence(self):
        result = told(f'1. An exclusion zone exists off the pier. It is marked by special light-buoys, Fl.Y.2s, in the following positions:\n{FOUR}')
        self.assertEqual(outline(result), 'A4 P4')  # 1602(T)/22


NOTICES = {
'4534(P)/25': """
4534(P)/25 INDIA - West Coast - Submarine cable. Works.
Source: Alcatel Submarine Networks
1. A submarine cable is being laid joining the following positions:
19° 07´·99N., 72° 48´·67E.
18° 45´·37N., 72° 08´·99E.
16° 26´·30N., 71° 18´·91E.
10° 53´·91N., 74° 23´·68E.
7° 16´·57N., 73° 52´·30E.
5° 15´·62N., 74° 36´·55E.
1° 41´·61N., 77° 37´·45E.
2. Mariners are advised to navigate with caution in the area.
3. Charts will be updated when works are complete.
(WGS84 DATUM)
Charts affected — 707 — 709 — 1014 — 4703 — 4705 — 4706 — 4707 — IN 22 — IN 211 — IN 255 — IN 257 —
IN 258 — IN 259 — IN 272 — IN 273 — IN 292 — IN 293 — IN 294 — IN 2016
""",
'2686(P)/26': """
2686(P)/26 SRI LANKA - West Coast - Submarine cables.
Source: Sri Lankan Port Authority and UKHO
1. A submarine cable has been laid between Hulhumalé, Maldives and Mount Lavinia Beach, Sri Lanka, joining the
following positions:
4° 13´·21N., 73° 32´·80E.
4° 12´·83N., 73° 33´·04E.
2. and
6° 49´·88N., 79° 51´·75E.
6° 47´·83N., 79° 45´·24E.
6° 44´·58N., 79° 40´·14E.
6° 42´·79N., 79° 39´·21E.
3. Mariners are advised to navigate with caution in the area.
4. Charts will be updated when full details are available.
(WGS84 DATUM)
Charts affected - 813 (INT 7386) - 3323 (INT 7372) - 3700 - IN 32 (INT 754) - IN 263 (INT 7383)
2.94
Wk23/26
""",
'3269(P)/26': """
3269(P)/26 ARABIAN SEA - Submarine cables. Works.
Source: UKHO
1. Cable installation works are taking place in the Persian Gulf, Arabian Sea and Red Sea to install telecoms cables, joining
the following approximate positions:
Segment Approximate Position
Persian Gulf to Arabian Sea 21° 42´·000N., 62° 48´·178E.
22° 34´·705N., 62° 24´·765E.
23° 03´·941N., 61° 44´·953E.
Persian Gulf to Arabian Sea 2 23° 57´·494N., 57° 55´·645E.
24° 55´·027N., 56° 38´·656E.
25° 11´·436N., 56° 48´·192E.
26° 32´·409N., 56° 32´·360E.
25° 27´·315N., 54° 59´·199E.
25° 23´·567N., 53° 02´·695E.
26° 00´·325N., 52° 15´·453E.
26° 32´·199N., 51° 12´·939E.
27° 09´·600N., 50° 46´·450E.
29° 08´·718N., 49° 00´·059E.
29° 54´·782N., 48° 30´·207E.
2.
Kuwait 29° 08´·718N., 49° 00´·059E.
29° 11´·216N., 48° 21´·357E.
29° 20´·251N., 48° 05´·721E.
Saudi Arabia East 27° 09´·600N., 50° 46´·450E.
26° 59´·462N., 50° 42´·724E.
26° 39´·618N., 50° 21´·691E.
26° 14´·253N., 50° 18´·711E.
26° 14´·592N., 50° 13´·227E.
3.
Bahrain 26° 32´·199N., 51° 12´·939E.
26° 28´·37N., 50° 49´·20E.
26° 23´·08N., 50° 39´·95E.
26° 20´·91N., 50° 33´·19E.
26° 16´·954N., 50° 32´·194E.
26° 14´·516N., 50° 33´·526E.
4.
Qatar 26° 00´·325N., 52° 15´·453E.
25° 44´·267N., 51° 59´·663E.
25° 37´·569N., 51° 32´·837E.
United Arab Emirates 24° 55´·032N., 56° 38´·647E.
25° 04´·118N., 56° 21´·628E.
5.
Oman 1 23° 57´·494N., 57° 55´·645E.
23° 44´·677N., 57° 48´·851E.
6.
Pakistan 2 23° 48´·921N., 62° 24´·678E.
25° 11´·732N., 62° 16´·592E.
Arabian Sea 1 17° 30´·002N., 62° 51´·030E.
18° 46´·176N., 63° 27´·932E.
21° 33´·991N., 62° 52´·119E.
Arabian Sea 2 18° 46´·176N., 63° 27´·932E.
18° 30´·983N., 66° 10´·000E.
2.110
Wk28/26
3269(P)/26 ARABIAN SEA - Submarine cables. Works. (continued)
7.
Yemen 12° 55´·422N., 56° 27´·443E.
13° 05´·632N., 56° 29´·050E.
13° 24´·432N., 56° 48´·995E.
8. Mariners are advised to navigate with caution in these areas.
9. Charts will be updated when works are complete.
10.*Former Notice 1743(P)/26 is cancelled.
*Indicates new or revised entry
(WGS84 DATUM)
Charts affected - 38 (INT 7019) - 707 - 1268 - 2441 (INT 7233) - 2442 - 2443 (INT 7238) - 2444 (INT 7239) - 2523
(INT 7250) - 2851 - 2882 (INT 7264) - 2883 (INT 7260) - 2884 (INT 7278) - 2886 (INT 7243) - 2887 (INT 7232) -
2888 (INT 7199) - 2889 (INT 7211) - 3171 - 3172 - 3174 (INT 7209) - 3175 (INT 7212) - 3176 (INT 7216) - 3520
(INT 7200) - 3523 - 3723 - 3735 (INT 7259) - 3737 (INT 7255) - 3738 (INT 7254) - 3761 - 3773 - 3774 (INT 7275) -
3775 - 3786 - 3788 (INT 7265) - 3790 (INT 7252) - 3950 (INT 7244)
2.111
Wk28/26
""",
'3512(P)/26': """
3512(P)/26 INDONESIA - Sumatera - Submarine cable.
Source: Indonesian Notice 41/366(P)/25 and Marine Department, Malaysia Notice 82(T)/26
1. Submarine cable laying operations are taking place in connection with Asia Link Cable (ALC) system, joining the
following positions:
1° 01´·004N., 103° 34´·756E.
1° 17´·287N., 104° 07´·610E.
1° 17´·221N., 104° 08´·703E.
1° 17´·573N., 104° 10´·225E.
1° 16´·951N., 104° 10´·755E.
1° 17´·054N., 104° 12´·420E.
1° 17´·006N., 104° 15´·715E.
1° 17´·356N., 104° 18´·830E.
1° 18´·376N., 104° 20´·854E.
1° 19´·934N., 104° 21´·147E.
1° 20´·007N., 104° 21´·179E.
1° 22´·466N., 104° 24´·438E.
1° 23´·625N., 104° 25´·012E.
1° 26´·815N., 104° 29´·220E.
1° 29´·667N., 104° 32´·370E.
1° 39´·603N., 104° 37´·091E.
1° 40´·022N., 104° 38´·693E.
1° 49´·675N., 104° 41´·960E.
1° 51´·197N., 104° 42´·442E.
1° 52´·503N., 104° 41´·616E.
2° 06´·007N., 104° 46´·147E.
2° 09´·181N., 104° 44´·614E.
2° 37´·978N., 104° 52´·119E.
2° 40´·808N., 105° 07´·428E.
2° 46´·112N., 105° 08´·286E.
2.
3° 09´·794N., 105° 20´·287E.
3° 15´·533N., 105° 25´·863E.
3° 21´·776N., 105° 34´·247E.
3° 21´·929N., 105° 34´·341E.
3° 29´·757N., 105° 33´·374E.
3° 40´·416N., 105° 44´·759E.
3° 45´·459N., 106° 03´·651E.
3° 41´·949N., 106° 09´·725E.
4° 02´·685N., 106° 56´·817E.
5° 12´·782N., 107° 58´·815E.
6° 09´·412N., 110° 21´·675E.
6° 26´·378N., 110° 29´·947E.
6° 28´·826N., 110° 34´·839E.
6° 29´·840N., 110° 42´·820E.
6° 42´·264N., 110° 47´·061E.
6° 51´·779N., 110° 57´·408E.
2.107
Wk30/26
3512(P)/26 INDONESIA - Sumatera - Submarine cable. (continued)
3. *Submarine cable laying operations are taking place in connection with Asia Link Cable (ALC) system, within an area
bounded by the following positions:
1° 53´·00N., 104° 08´·13E.
1° 59´·90N., 104° 14´·67E.
2° 06´·93N., 104° 20´·81E.
2° 09´·48N., 104° 36´·27E.
2° 12´·89N., 104° 46´·43E.
2° 13´·63N., 104° 44´·69E.
2° 10´·92N., 104° 36´·14E.
2° 07´·92N., 104° 19´·84E.
2° 00´·28N., 104° 14´·05E.
1° 54´·48N., 104° 06´·93E.
4. Mariners are advised to navigate with caution in the area and consult the local port authorities for the latest information.
5. Charts will be updated when works are complete.
6. *Former Notice 5685(P)/25 is cancelled.
*Indicates new or revised entry
(WGS84 DATUM)
Charts affected - 1312 - 1348 - 2403 - 2414 - 2422 - 2435 - 2436 - 2470 - 2868 - 2869 - 3445 - 3482 (INT 550) -
3831 - 3833 - 3902 - 3937 - 3948
2.108
Wk30/26
""",
'1436(P)/24': """
1436(P)/24 SCOTLAND - Shetland Islands - Works. Submarine pipeline. Manifolds.
Source: Shell UK Limited
1. Work is taking place in the Victory Gas field.
2. Submarine pipeline laying operations are taking place until August 2024, joining the following positions:
60° 56´·04N., 2° 14´·01W.
60° 56´·28N., 2° 10´·76W.
60° 58´·10N., 1° 54´·61W.
60° 50´·00N., 1° 48´·18W.
3. Manifolds will be installed in the following positions.
60° 50´·00N., 1° 48´·18W.
60° 58´·10N., 1° 54´·61W.
4. Work will continue until the end of 2025.
5. Charts will be updated when full details become available.
6. Mariners are advised to navigate with caution in the area.
(ETRS89 DATUM)
Charts affected — 219 — 1233 — 1239 — 2182C — 2182D
""",
'5898(P)/26': """
5898(P)/26 INDIAN OCEAN - Submarine cable. Restricted area.
Source: Indian Notice 3/45(T)/26 and Myanmar Navy Notice 11/26
1. A submarine cable is being laid, joining the following positions:
19° 55´·9N., 91° 44´·9E.
14° 43´·5N., 93° 18´·0E.
14° 33´·6N., 93° 28´·3E.
14° 25´·8N., 93° 39´·7E.
*14° 11´·9N., 93° 56´·1E.
*14° 05´·0N., 93° 57´·2E.
*13° 59´·9N., 94° 00´·5E.
*13° 55´·1N., 94° 07´·2E.
*13° 53´·7N., 94° 15´·2E.
*13° 57´·4N., 94° 32´·1E.
*13° 54´·5N., 94° 59´·4E.
*13° 50´·8N., 95° 07´·1E.
*13° 41´·2N., 95° 19´·6E.
*13° 25´·8N., 95° 28´·3E.
*13° 17´·4N., 95° 30´·0E.
*13° 12´·4N., 95° 33´·0E.
*13° 10´·5N., 95° 39´·0E.
*13° 16´·5N., 95° 55´·1E.
*13° 24´·2N., 96° 00´·7E.
*14° 01´·9N., 96° 17´·1E.
*14° 02´·4N., 96° 21´·7E.
*14° 06´·6N., 96° 25´·0E.
*14° 07´·8N., 96° 23´·4E.
2. A 500m protection zone has been established either side of the cable.
3. Mariners are advised to navigate with caution in the area.
4. *Former Notice 1652(P)/26 is cancelled.
*Indicates new or revised entry
(WGS84 DATUM)
Charts affected - 817 (INT 7430) - 818 (INT 7433) - 830 - 4071 (INT 71) - 4073 (INT 73) - 4706 (INT 706) - IN 31
(INT 756) - IN 33 (INT 755) - IN 473 (INT 7031)
2.118
Wk51/26
""",
'311(P)/25': """
311(P)/25 CHINA - South Coast - Submarine power cable.
Source: Chinese Notice 23/813(T)/21 and 51/1991/24
1. A submarine power cable is being laid, within an area 300m wide, centred on a line joining the following positions:
21° 31´·76N., 111° 39´·31E.
21° 30´·42N., 111° 40´·78E.
*21° 28´·62N., 111° 39´·86E.
2. Vessels should navigate with caution and avoid anchoring or trawling in the vicinity of the cable route.
3. Charts will be updated when full details are available.
4. *Former Notice 4313(P)/21 is cancelled.
*Indicates new or revised entry
(CGCS 2000 DATUM)
Charts affected — 1537 — 1555
""",
'6070(P)/26': """
6070(P)/26 CARIBBEAN SEA - Submarine cables.
Source: Alcatel Submarine Networks and UKHO
1. *Submarine cable laying operations are taking place to install the Celia cable system. The proposed positions of the
segments are listed below. The accompanying diagram shows the overall coverage of the proposed cables.
Segment Position
*Bonaire to USA (Fort Lauderdale) * 12° 08´·5N., 68° 16´·6W.
* 12° 08´·4N., 68° 17´·2W.
* 12° 07´·6N., 68° 18´·3W.
* 12° 06´·7N., 68° 20´·9W.
* 12° 05´·4N., 68° 21´·9W.
* 12° 02´·5N., 68° 25´·6W.
* 11° 56´·1N., 68° 31´·4W.
* 11° 54´·3N., 68° 35´·4W.
* 11° 54´·4N., 68° 42´·2W.
* 11° 56´·1N., 68° 50´·9W.
* 11° 55´·2N., 68° 54´·9W.
* 11° 56´·7N., 69° 02´·2W.
* 11° 57´·5N., 69° 03´·1W.
* 12° 05´·2N., 69° 20´·2W.
* 12° 14´·4N., 69° 23´·8W.
* 12° 23´·1N., 69° 41´·4W.
* 12° 27´·9N., 69° 45´·0W.
2.
and Position
12° 50´·0N., 69° 42´·3W.
13° 37´·2N., 69° 39´·2W.
14° 16´·1N., 69° 27´·6W.
14° 51´·5N., 69° 09´·7W.
15° 09´·6N., 68° 54´·0W.
15° 41´·0N., 68° 51´·5W.
17° 08´·0N., 68° 29´·2W.
17° 16´·9N., 68° 29´·8W.
17° 25´·6N., 68° 27´·2W.
17° 33´·2N., 68° 22´·8W.
17° 38´·3N., 68° 22´·0W.
17° 51´·1N., 68° 25´·4W.
17° 55´·5N., 68° 25´·4W.
* 18° 11´·8N., 68° 15´·0W.
18° 14´·9N., 68° 12´·8W.
18° 33´·9N., 68° 03´·4W.
18° 40´·8N., 68° 03´·0W.
* 18° 57´·2N., 67° 55´·6W.
* 19° 06´·3N., 68° 00´·0W.
* 19° 23´·4N., 68° 00´·9W.
* 20° 02´·5N., 68° 12´·8W.
20° 43´·0N., 68° 46´·7W.
21° 29´·2N., 69° 44´·7W.
21° 41´·2N., 70° 14´·6W.
2.148
Wk52/26
6070(P)/26 CARIBBEAN SEA - Submarine cables. (continued)
3.
and Position
22° 38´·3N., 71° 38´·1W.
22° 45´·8N., 71° 43´·0W.
23° 08´·0N., 71° 40´·4W.
23° 21´·2N., 71° 45´·0W.
24° 00´·8N., 72° 32´·0W.
24° 59´·8N., 73° 52´·3W.
25° 24´·5N., 74° 10´·7W.
25° 46´·8N., 74° 48´·8W.
27° 06´·9N., 77° 19´·0W.
27° 26´·7N., 77° 50´·3W.
27° 30´·3N., 78° 18´·6W.
27° 36´·0N., 78° 29´·8W.
27° 32´·2N., 79° 06´·5W.
27° 29´·5N., 79° 14´·4W.
27° 26´·8N., 79° 17´·3W.
27° 23´·7N., 79° 28´·9W.
27° 23´·1N., 79° 29´·7W.
27° 21´·7N., 79° 30´·3W.
27° 17´·2N., 79° 30´·1W.
26° 49´·1N., 79° 29´·2W.
26° 45´·6N., 79° 30´·0W.
26° 41´·4N., 79° 32´·5W.
26° 37´·2N., 79° 36´·6W.
26° 36´·2N., 79° 38´·9W.
4.
and Position
26° 32´·5N., 79° 41´·8W.
26° 29´·2N., 79° 48´·9W.
26° 29´·0N., 79° 51´·1W.
26° 26´·6N., 79° 54´·7W.
26° 23´·9N., 80° 01´·6W.
26° 22´·8N., 80° 02´·3W.
26° 22´·7N., 80° 04´·1W.
5. and
Segment Position
*Curaçao * 12° 07´·0N., 68° 57´·9W.
* 12° 06´·9N., 68° 57´·9W.
* 12° 04´·0N., 68° 59´·1W.
* 12° 03´·2N., 68° 59´·1W.
* 11° 58´·9N., 69° 00´·7W.
* 11° 57´·8N., 69° 01´·8W.
* 11° 57´·5N., 69° 03´·1W.
6. and
Segment Position
*Aruba * 12° 24´·8N., 69° 53´·0W.
* 12° 24´·5N., 69° 53´·1W.
* 12° 23´·8N., 69° 52´·8W.
* 12° 23´·4N., 69° 52´·4W.
* 12° 23´·0N., 69° 51´·8W.
* 12° 22´·8N., 69° 50´·4W.
* 12° 23´·1N., 69° 49´·2W.
* 12° 24´·2N., 69° 47´·5W.
* 12° 27´·9N., 69° 45´·0W.
2.149
Wk52/26
6070(P)/26 CARIBBEAN SEA - Submarine cables. (continued)
7. and
Segment Position
Mona Passage to Martinique * 18° 57´·2N., 67° 55´·6W.
* 18° 48´·7N., 67° 48´·8W.
* 18° 47´·9N., 67° 40´·0W.
* 18° 52´·9N., 67° 34´·4W.
* 18° 54´·9N., 67° 23´·2W.
* 18° 57´·1N., 67° 18´·0W.
* 19° 04´·4N., 67° 09´·4W.
* 19° 07´·1N., 67° 03´·3W.
* 19° 04´·5N., 66° 42´·6W.
* 18° 56´·1N., 66° 30´·4W.
* 18° 55´·3N., 66° 18´·1W.
* 18° 57´·9N., 66° 10´·2W.
* 18° 55´·1N., 65° 59´·0W.
* 18° 51´·7N., 65° 54´·9W.
8.
and Position
18° 43´·0N., 65° 36´·0W.
18° 42´·6N., 65° 33´·0W.
* 18° 43´·2N., 65° 30´·2W.
* 18° 52´·7N., 65° 16´·0W.
* 18° 56´·5N., 64° 54´·6W.
* 18° 59´·4N., 64° 50´·1W.
* 19° 01´·2N., 64° 33´·4W.
19° 00´·1N., 64° 21´·0W.
18° 52´·1N., 64° 04´·9W.
18° 46´·4N., 63° 58´·7W.
18° 15´·0N., 63° 47´·7W.
18° 10´·9N., 63° 39´·7W.
18° 05´·8N., 63° 36´·9W.
17° 52´·7N., 63° 16´·8W.
* 17° 49´·2N., 63° 05´·3W.
17° 48´·1N., 63° 00´·7W.
17° 45´·9N., 62° 56´·6W.
9.
and Position
17° 32´·2N., 62° 35´·2W.
17° 14´·3N., 62° 18´·3W.
* 16° 55´·9N., 62° 02´·2W.
* 16° 53´·9N., 62° 01´·1W.
16° 40´·9N., 61° 59´·7W.
16° 33´·5N., 62° 03´·8W.
15° 52´·2N., 62° 00´·9W.
15° 07´·5N., 61° 49´·0W.
14° 44´·7N., 61° 32´·8W.
14° 40´·3N., 61° 24´·5W.
14° 40´·3N., 61° 20´·8W.
14° 37´·0N., 61° 16´·6W.
14° 35´·8N., 61° 10´·6W.
14° 33´·4N., 61° 05´·3W.
14° 34´·1N., 61° 04´·7W.
14° 34´·1N., 61° 02´·6W.
14° 35´·2N., 61° 01´·8W.
14° 35´·2N., 61° 01´·5W.
2.150
Wk52/26
6070(P)/26 CARIBBEAN SEA - Submarine cables. (continued)
10.and
Segment Position
* 17° 48´·0N., 63° 04´·0W.
* 17° 49´·2N., 63° 05´·3W.
11. and
Segment Position
Puerto Rico 18° 36´·5N., 65° 40´·3W.
18° 36´·6N., 65° 38´·7W.
18° 36´·5N., 65° 36´·0W.
18° 35´·9N., 65° 33´·8W.
18° 35´·9N., 65° 32´·5W.
18° 36´·6N., 65° 31´·3W.
18° 37´·9N., 65° 30´·5W.
18° 39´·6N., 65° 30´·4W.
18° 41´·4N., 65° 31´·3W.
18° 42´·6N., 65° 33´·0W.
12.and
Segment Position
Saint Barthélemy 17° 54´·2N., 62° 50´·1W.
17° 54´·4N., 62° 50´·1W.
17° 54´·8N., 62° 50´·0W.
17° 55´·3N., 62° 49´·9W.
17° 55´·9N., 62° 49´·1W.
17° 56´·1N., 62° 48´·5W.
17° 56´·2N., 62° 47´·8W.
17° 55´·8N., 62° 47´·0W.
17° 55´·2N., 62° 46´·3W.
17° 54´·2N., 62° 45´·9W.
17° 53´·3N., 62° 46´·0W.
17° 52´·5N., 62° 46´·4W.
17° 50´·7N., 62° 48´·0W.
17° 47´·9N., 62° 51´·6W.
17° 46´·2N., 62° 54´·6W.
17° 45´·9N., 62° 56´·6W.
13.and
Segment Position
Antigua 17° 01´·0N., 61° 50´·7W.
17° 00´·9N., 61° 50´·8W.
17° 00´·0N., 61° 51´·1W.
16° 59´·0N., 61° 51´·5W.
16° 57´·9N., 61° 52´·3W.
16° 56´·6N., 61° 53´·8W.
16° 55´·4N., 61° 55´·9W.
16° 55´·0N., 61° 58´·9W.
* 16° 55´·9N., 62° 02´·2W.
14.Mariners are advised to navigate with caution in the area and to avoid anchoring or trawling in the vicinity of the cable
route.
2.151
Wk52/26
6070(P)/26 CARIBBEAN SEA - Submarine cables. (continued)
15.Charts will be updated when works are complete.
16.*Former Notices 654(P)/25 and 2008(P)/25 are cancelled.
*Indicates new or revised entry
(WGS84 DATUM)
Charts affected - 254 - 368 - 369 - 472 - 494 - 583 - 584 - 585 - 593 - 594 - 596 - 780 - 781 - 782 - 1025 (INT
4182) - 1042 (INT 4184) - 1966 - 2016 (INT 4180) - 2064 - 2066 - 2192 - 2193 - 2600 - 2710 - 2866 - 2996 - 3001 -
3408 - 3908 (INT 4162) - 3910 - 3914 - 4401 (INT 401) - 4402 (INT 402)
2.152
Wk52/26
""",
'5359(P)/24': """
5359(P)/24 MEDITERRANEAN SEA - Submarine cables.
Source: Alcatel Submarine Networks and UKHO.
1. The Oryx submarine fibre optic cable system is due to be laid. The proposed positions in depths of less than 200m are
listed below with details of the relevant, largest scale Admiralty Charts affected [in brackets]. The accompanying diagram
shows the overall coverage of the proposed cables.
2. A - Italy (Savona) to Egypt (Port Said eastwards) [Charts 166, 167, 183, 350, 964, 1913, 1998, 1999, 2122, 2123, 2124,
2578]:
44° 15´·154N., 8° 27´·038E.
44° 15´·123N., 8° 27´·025E.
44° 15´·115N., 8° 27´·024E.
44° 15´·107N., 8° 27´·027E.
44° 15´·100N., 8° 27´·032E.
44° 15´·085N., 8° 27´·054E.
44° 14´·944N., 8° 27´·515E.
44° 14´·34N., 8° 28´·90E.
3. and
43° 12´·2N., 9° 51´·9E.
43° 07´·6N., 9° 56´·2E.
43° 05´·9N., 9° 57´·4E.
43° 04´·9N., 9° 57´·9E.
43° 03´·5N., 9° 58´·2E.
43° 02´·5N., 9° 58´·1E.
42° 59´·1N., 9° 56´·8E.
42° 58´·2N., 9° 56´·3E.
42° 56´·6N., 9° 54´·2E.
42° 55´·6N., 9° 53´·4E.
42° 53´·0N., 9° 52´·7E.
42° 51´·7N., 9° 51´·9E.
4. and
37° 46´·1N., 11° 52´·2E.
37° 46´·0N., 11° 52´·2E.
37° 45´·1N., 11° 53´·1E.
37° 44´·6N., 11° 53´·7E.
37° 44´·3N., 11° 54´·5E.
37° 44´·2N., 11° 55´·1E.
37° 44´·0N., 11° 56´·3E.
37° 43´·9N., 11° 57´·6E.
37° 43´·9N., 11° 58´·9E.
5. and
37° 40´·26N., 12° 07´·66E.
37° 34´·2N., 12° 15´·8E.
37° 30´·7N., 12° 20´·5E.
37° 29´·6N., 12° 22´·0E.
37° 25´·1N., 12° 28´·3E.
37° 24´·9N., 12° 28´·5E.
37° 24´·7N., 12° 28´·7E.
37° 24´·4N., 12° 28´·9E.
37° 24´·1N., 12° 29´·2E.
37° 23´·8N., 12° 29´·6E.
37° 23´·6N., 12° 30´·0E.
37° 22´·7N., 12° 32´·7E.
37° 22´·6N., 12° 32´·9E.
37° 22´·5N., 12° 33´·0E.
37° 22´·4N., 12° 33´·1E.
37° 20´·7N., 12° 34´·4E.
37° 20´·6N., 12° 34´·6E.
37° 20´·4N., 12° 34´·9E.
37° 20´·3N., 12° 35´·2E.
37° 18´·6N., 12° 43´·3E.
2.186
5359(P)/24 MEDITERRANEAN SEA - Submarine cables. (continued)
6. and
37° 14´·8N., 12° 53´·5E.
37° 13´·3N., 12° 54´·4E.
37° 13´·1N., 12° 54´·6E.
37° 12´·8N., 12° 54´·8E.
37° 12´·6N., 12° 55´·1E.
37° 12´·3N., 12° 55´·3E.
37° 11´·9N., 12° 55´·5E.
37° 11´·6N., 12° 55´·9E.
7. and
36° 33´·5N., 14° 22´·3E.
36° 33´·5N., 14° 22´·7E.
36° 33´·4N., 14° 23´·3E.
36° 33´·3N., 14° 23´·7E.
36° 33´·1N., 14° 24´·0E.
36° 32´·9N., 14° 24´·3E.
36° 32´·3N., 14° 25´·1E.
36° 31´·4N., 14° 26´·4E.
36° 30´·5N., 14° 28´·0E.
36° 29´·7N., 14° 30´·0E.
8. and
36° 29´·5N., 14° 31´·8E.
36° 29´·3N., 14° 32´·2E.
36° 29´·2N., 14° 32´·5E.
36° 29´·1N., 14° 33´·0E.
36° 29´·0N., 14° 33´·9E.
36° 26´·0N., 14° 44´·6E.
36° 24´·6N., 14° 49´·9E.
36° 24´·0N., 14° 54´·8E.
36° 23´·1N., 15° 00´·1E.
36° 23´·2N., 15° 17´·1E.
36° 23´·3N., 15° 19´·1E.
36° 23´·4N., 15° 20´·3E.
36° 23´·7N., 15° 21´·8E.
36° 24´·1N., 15° 23´·2E.
36° 24´·6N., 15° 24´·3E.
36° 25´·6N., 15° 25´·8E.
36° 26´·0N., 15° 26´·5E.
9. and
31° 42´·98N., 32° 45´·86E.
31° 41´·71N., 32° 45´·56E.
31° 40´·85N., 32° 45´·08E.
31° 39´·89N., 32° 44´·22E.
31° 35´·42N., 32° 38´·45E.
31° 34´·69N., 32° 38´·05E.
31° 33´·93N., 32° 38´·09E.
31° 32´·67N., 32° 37´·77E.
31° 31´·68N., 32° 37´·58E.
31° 30´·60N., 32° 37´·57E.
31° 29´·48N., 32° 37´·75E.
31° 22´·96N., 32° 38´·36E.
31° 22´·30N., 32° 38´·42E.
31° 21´·11N., 32° 38´·81E.
31° 18´·83N., 32° 39´·90E.
31° 17´·46N., 32° 40´·29E.
31° 16´·20N., 32° 40´·40E.
31° 14´·75N., 32° 40´·20E.
2.187
5359(P)/24 MEDITERRANEAN SEA - Submarine cables. (continued)
10.B - France (Marseille southwards) to Egypt (Port Said) [Charts 153, 166, 167, 176, 183, 1705, 2116, 2122, 2123, 2578,
3403]:
43° 15´·17N., 5° 22´·48E.
43° 15´·19N., 5° 22´·44E.
43° 15´·20N., 5° 22´·36E.
43° 15´·15N., 5° 22´·04E.
43° 15´·10N., 5° 21´·85E.
43° 15´·10N., 5° 21´·81E.
43° 15´·11N., 5° 21´·72E.
43° 15´·10N., 5° 21´·69E.
43° 15´·04N., 5° 21´·45E.
43° 15´·02N., 5° 21´·41E.
43° 14´·80N., 5° 20´·88E.
43° 14´·74N., 5° 20´·78E.
43° 14´·70N., 5° 20´·74E.
43° 14´·54N., 5° 20´·63E.
43° 14´·50N., 5° 20´·63E.
11. and
43° 14´·46N., 5° 20´·63E.
43° 14´·42N., 5° 20´·62E.
43° 14´·36N., 5° 20´·60E.
43° 14´·28N., 5° 20´·54E.
43° 14´·15N., 5° 20´·42E.
43° 13´·85N., 5° 20´·05E.
43° 13´·14N., 5° 19´·26E.
43° 12´·95N., 5° 19´·13E.
43° 12´·81N., 5° 19´·07E.
43° 12´·55N., 5° 19´·02E.
43° 12´·36N., 5° 19´·03E.
43° 12´·16N., 5° 19´·08E.
43° 07´·6N., 5° 20´·6E.
43° 06´·9N., 5° 20´·9E.
43° 06´·6N., 5° 21´·1E.
43° 05´·6N., 5° 22´·1E.
43° 05´·2N., 5° 22´·4E.
43° 05´·0N., 5° 22´·7E.
43° 04´·6N., 5° 23´·2E.
43° 04´·5N., 5° 23´·3E.
43° 04´·3N., 5° 23´·3E.
43° 04´·1N., 5° 23´·3E.
43° 03´·8N., 5° 23´·4E.
43° 03´·5N., 5° 23´·6E.
43° 03´·2N., 5° 23´·9E.
2.188
5359(P)/24 MEDITERRANEAN SEA - Submarine cables. (continued)
12.and
37° 33´·6N., 11° 38´·9E.
37° 33´·1N., 11° 39´·8E.
37° 31´·0N., 11° 42´·1E.
37° 30´·0N., 11° 42´·8E.
37° 29´·0N., 11° 43´·4E.
37° 28´·3N., 11° 44´·1E.
37° 27´·5N., 11° 44´·9E.
37° 26´·8N., 11° 46´·1E.
37° 24´·3N., 11° 52´·6E.
37° 23´·3N., 11° 55´·2E.
37° 20´·6N., 11° 59´·8E.
37° 16´·6N., 12° 05´·4E.
37° 14´·8N., 12° 07´·5E.
37° 14´·0N., 12° 08´·7E.
37° 13´·3N., 12° 10´·1E.
37° 10´·8N., 12° 13´·9E.
37° 08´·5N., 12° 16´·5E.
36° 56´·7N., 12° 25´·4E.
36° 53´·5N., 12° 28´·8E.
13.and
34° 47´·6N., 15° 21´·1E.
34° 49´·2N., 15° 17´·3E.
34° 50´·1N., 15° 13´·3E.
34° 50´·4N., 15° 08´·6E.
34° 50´·3N., 15° 03´·9E.
14.and
31° 55´·30N., 31° 41´·03E.
31° 53´·15N., 31° 43´·91E.
31° 48´·94N., 31° 51´·16E.
31° 47´·51N., 31° 52´·97E.
31° 46´·28N., 31° 53´·98E.
31° 39´·97N., 31° 57´·01E.
31° 38´·78N., 31° 57´·81E.
31° 37´·79N., 31° 57´·97E.
31° 37´·20N., 31° 58´·38E.
31° 35´·83N., 31° 58´·95E.
31° 35´·34N., 31° 59´·75E.
31° 35´·27N., 32° 00´·82E.
31° 35´·28N., 32° 02´·01E.
31° 33´·17N., 32° 04´·19E.
31° 32´·89N., 32° 05´·78E.
31° 31´·10N., 32° 07´·09E.
31° 30´·78N., 32° 08´·97E.
31° 28´·73N., 32° 09´·89E.
31° 27´·38N., 32° 12´·89E.
31° 20´·82N., 32° 15´·52E.
31° 20´·36N., 32° 16´·03E.
31° 19´·69N., 32° 16´·22E.
31° 19´·07N., 32° 16´·06E.
31° 16´·41N., 32° 18´·08E.
2.189
5359(P)/24 MEDITERRANEAN SEA - Submarine cables. (continued)
15.C - Spain (Barcelona) to Egypt (Al Iskandariyah south-westwards) [Charts 166, 167, 176, 183, 302, 1196, 1704, 2122,
2123, 2681, 3403]:
41° 25´·38N., 2° 14´·02E.
41° 25´·27N., 2° 14´·35E.
41° 25´·24N., 2° 14´·54E.
41° 25´·17N., 2° 14´·91E.
41° 24´·1N., 2° 20´·1E.
41° 24´·0N., 2° 21´·1E.
41° 23´·9N., 2° 21´·9E.
41° 23´·9N., 2° 22´·4E.
41° 23´·9N., 2° 23´·0E.
41° 24´·0N., 2° 23´·7E.
41° 24´·6N., 2° 29´·2E.
41° 24´·7N., 2° 31´·7E.
41° 24´·7N., 2° 35´·1E.
41° 24´·4N., 2° 38´·6E.
41° 24´·0N., 2° 41´·3E.
16.and
37° 44´·7N., 10° 31´·3E.
37° 42´·4N., 10° 36´·8E.
37° 40´·9N., 10° 41´·8E.
37° 40´·2N., 10° 45´·2E.
37° 40´·7N., 10° 47´·4E.
37° 39´·9N., 10° 51´·2E.
17.and
36° 53´·0N., 12° 17´·4E.
36° 54´·9N., 12° 16´·5E.
36° 56´·4N., 12° 15´·1E.
36° 59´·7N., 12° 10´·7E.
37° 03´·1N., 12° 03´·5E.
37° 04´·6N., 12° 01´·4E.
37° 06´·5N., 11° 59´·5E.
37° 15´·1N., 11° 52´·8E.
37° 15´·6N., 11° 52´·2E.
37° 17´·1N., 11° 48´·5E.
37° 20´·9N., 11° 36´·8E.
37° 21´·3N., 11° 34´·9E.
37° 21´·7N., 11° 31´·7E.
37° 22´·2N., 11° 30´·5E.
37° 23´·1N., 11° 29´·8E.
37° 24´·0N., 11° 29´·6E.
37° 24´·9N., 11° 28´·8E.
37° 30´·9N., 11° 16´·1E.
37° 31´·3N., 11° 14´·5E.
18.and
34° 40´·4N., 15° 02´·5E.
34° 39´·9N., 15° 04´·7E.
34° 39´·3N., 15° 14´·9E.
19.and
31° 09´·5N., 29° 22´·6E.
31° 07´·28N., 29° 26´·66E.
31° 05´·17N., 29° 30´·04E.
31° 04´·31N., 29° 31´·27E.
31° 03´·70N., 29° 32´·00E.
31° 02´·86N., 29° 33´·16E.
31° 01´·17N., 29° 35´·01E.
31° 01´·09N., 29° 35´·28E.
31° 01´·31N., 29° 37´·09E.
31° 01´·30N., 29° 37´·17E.
2.190
5359(P)/24 MEDITERRANEAN SEA - Submarine cables. (continued)
20.Vessels are advised to monitor NAVAREA III; also local warnings and Notices to Mariners of other nations for the latest
information regarding the cable laying activity.
21.Vessels should give the cable laying vessels a wide berth and avoid anchoring or trawling in the vicinity of the cable.
22.For further information regarding submarine cables, see The Mariners Handbook (NP100).
23.Charts will be updated when the works are complete.
(WGS84 DATUM)
Charts affected — 153 — 166 — 167 — 176 — 183 — 302 — 350 — 964 — 1196 — 1704 — 1705 — 1913 —
1998 — 1999 — 2116 — 2122 — 2123 — 2124 — 2578 — 2681 — 3403
2.191
""",
'1036(P)/26': """
1036(P)/26 MEDITERRANEAN SEA - Submarine cable.
Source: Alcatel Submarine Networks and UKHO
1. *The BLUE SCS submarine fibre optic cable system is due to be laid during the years 2022 – 2024. The cable is made
up of many segments and the proposed positions in water depths of less than 200m are listed below with details of the
largest scale relevant Admiralty Charts affected [in brackets]. The accompanying diagram shows the overall coverage of
the proposed cables.
2. K Italy – Stretto di Messina and approaches [917]
38° 21´·81N., 15° 31´·64E.
38° 20´·52N., 15° 36´·79E.
38° 19´·21N., 15° 39´·95E.
38° 18´·39N., 15° 40´·71E.
38° 16´·59N., 15° 40´·38E.
38° 15´·85N., 15° 39´·86E.
38° 14´·58N., 15° 35´·93E.
38° 13´·80N., 15° 35´·71E.
3. L Libya - Ţarābulus (Tripoli) [3403]
33° 13´·6N., 13° 22´·4E.
32° 59´·1N., 13° 09´·9E.
32° 53´·0N., 13° 09´·4E.
4. M Medina Bank (34°50´.00N 15°10´.00E) [3403, 2124]
35° 00´·7N., 15° 23´·1E.
34° 48´·2N., 15° 05´·1E.
5. N Libya – Darnah [3401]
32° 46´·4N., 22° 37´·6E.
32° 50´·0N., 22° 36´·2E.
32° 53´·3N., 22° 33´·8E.
32° 59´·1N., 22° 30´·9E.
6. Vessels are advised to monitor NAVAREA III, local warnings and Notices to Mariners of other nations for the latest
information regarding the cable laying activity. Vessels should give the cable laying vessels a wide berth and avoid
anchoring or trawling in the vicinity of the cable.
7. For further information regarding submarine cables, see The Mariners Handbook (NP100).
8. Charts will be updated when works are complete.
9. *Former Notice 5328(P)/24 is cancelled.
*Indicates new or revised entry
(WGS84 DATUM)
Charts affected - 2124 - 3401 (INT 3508) - 3403 (INT 3216)
2.107
Wk10/26
""",
'1822(P)/25': """
1822(P)/25 BRAZIL - South Coast - Submarine cables.
Source: SubCom
1. A submarine cable has been laid joining the following positions:
24° 03´·38S., 46° 32´·21W.
24° 04´·63S., 46° 31´·05W.
24° 09´·32S., 46° 29´·88W.
24° 11´·26S., 46° 28´·77W.
24° 20´·27S., 46° 20´·99W.
24° 45´·26S., 45° 58´·75W.
25° 01´·92S., 45° 43´·73W.
25° 26´·86S., 45° 19´·95W.
25° 30´·44S., 45° 14´·67W.
25° 36´·50S., 45° 13´·97W.
25° 41´·58S., 45° 08´·98W.
25° 58´·58S., 44° 40´·52W.
2. and
34° 57´·1S., 54° 55´·7W.
34° 58´·2S., 54° 54´·6W.
34° 58´·9S., 54° 54´·2W.
34° 59´·3S., 54° 53´·7W.
34° 59´·2S., 54° 52´·2W.
35° 00´·0S., 54° 50´·9W.
35° 01´·8S., 54° 49´·8W.
35° 07´·1S., 54° 44´·6W.
35° 07´·3S., 54° 44´·3W.
35° 25´·6S., 53° 52´·1W.
35° 27´·4S., 53° 48´·2W.
35° 35´·6S., 52° 52´·3W.
35° 36´·8S., 52° 44´·2W.
35° 38´·1S., 52° 39´·7W.
35° 40´·6S., 52° 34´·4W.
35° 47´·4S., 52° 17´·5W.
3. and
36° 29´·1S., 56° 41´·5W.
36° 31´·1S., 55° 49´·7W.
36° 34´·0S., 55° 32´·0W.
36° 40´·7S., 54° 46´·1W.
36° 43´·2S., 54° 31´·3W.
36° 46´·8S., 54° 07´·6W.
36° 47´·3S., 54° 02´·8W.
36° 47´·7S., 54° 01´·2W.
36° 47´·9S., 54° 00´·0W.
36° 49´·0S., 53° 31´·9W.
36° 50´·8S., 53° 22´·1W.
36° 50´·7S., 53° 17´·6W.
36° 50´·0S., 53° 13´·5W.
4. Mariners are advised to navigate with caution in the area.
5. Charts will be updated when works are complete.
(WGS84 DATUM)
Charts affected — 191 — 530 — 556 — 3064 — 3324 — 3980
2.533
""",
'1541(T)/25': """
1541(T)/25 AUSTRALIA - Western Australia - Submarine cables.
Source: Australian Notice 5/222(T)/25
1. Vessel Ile de Brehat is conducting cable laying operations between positions 12° 58´·1S., 124° 26´·7E.and
13° 26´·5S., 124° 34´·9E.; and in the vicinity of position 19° 53´·1S., 113° 14´·0E.
2. Mariners are advised to navigate with caution in the area.
(WGS84 DATUM)
Charts affected — 4603 — 4708 — 4722 — 4723
""",
'659(P)/19': """
659(P)/19 VENEZUELA - Superbuoy. Submarine pipeline.
Source: Venezuelan Notice 44/16
1. A superbuoy will be established in position 10° 09´·4N., 64° 51´·4W.
2. A submarine pipeline will be established between the new superbuoy and the shore in position 10° 05´·0N., 64° 50´·7W.
3. Mariners are advised to navigate with caution in the area.
4. Former notice 1263(P)/17 is cancelled.
5. NOTE: Content of Notice unchanged, re-issued to include Chart 230.
(WGS84 DATUM)
Charts affected — 230 — 2191
""",
'2382(T)/26': """
2382(T)/26 SPAIN - Mediterranean Sea Coast - Buoyage. Submarine pipeline.
Source: Spanish Notice 14/80(T)/26
1. The following light-buoys have been established:
Characteristic Buoy Type Position
Fl(5)Y.20s1M Yellow spherical buoy with X shape 39° 40´·2N., 0° 11´·7W.
topmark
Fl(5)Y.20s1M Yellow spherical buoy with X shape 39° 41´·7N., 0° 11´·0W.
topmark
Fl(5)Y.20s1M Yellow spherical buoy with X shape 39° 43´·2N., 0° 10´·6W.
topmark
Fl(5)Y.20s1M Yellow ODAS pillar buoy with X 39° 42´·4N., 0° 11´·0W.
shape topmark
2. In the areas near beaches, special yellow coloured mark buoys will be positioned indicating the area where sections of
submerged and floating pipelines are located.
3. Mariners are advised to navigate with caution in the area.
(WGS84 DATUM)
Charts affected - 1460 - 1701
2.156
Wk21/26
""",
'3559(P)/17': """
3559(P)/17 UNITED ARAB EMIRATES - Submarine pipeline. Obstruction.
Source: ADNOC Petroleum Ports Authority
1. Submarine pipeline laying is taking place between Jazīrat Dās ( 25° 08´·73N., 52° 52´·42E.) and Ra's al Qilā (
24° 09´·09N., 52° 58´·73E.). An obstruction, which consists of a 'tie in', exists 3m above the seabed in position
24° 49´·89N., 52° 53´·60E.
2. Mariners are advised to navigate with caution in the area.
(WGS84 DATUM)
Charts affected — 2837 — 3178 — 3179
2.242
""",
}


if __name__ == '__main__':
    unittest.main()
