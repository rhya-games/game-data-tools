"""Tests for the baseline engine (bin/baseline.py), the RMS parsers (bin/rms.py) and the wiki claims importer. No downloaded data needed."""
import json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'bin'))
import baseline, import_wiki_changes, rms

def fake(sources, name='Thing', extra=None):
    return lambda key: {'id': '1', 'name': name, 'sources': sources, 'extra': extra or {}}

def run(kind, sources, overrides=(), claims=(), client_variant='Renewal'):
    d = tempfile.mkdtemp(); os.makedirs(f'{d}/data')
    with open(f'{d}/data/uaro-overrides.jsonl', 'w') as f: f.write('# comment\n' + ''.join(json.dumps(o) + '\n' for o in overrides))
    with open(f'{d}/data/uaro-claims.jsonl', 'w') as f: f.write(''.join(json.dumps(c) + '\n' for c in claims))
    old = baseline.LOADERS[kind]
    baseline.LOADERS[kind] = fake(sources, extra={'client_variant': client_variant})
    try: return baseline.judge(kind, '1', root=d)
    finally: baseline.LOADERS[kind] = old

def row(v, f): return next(r for r in v['fields'] if r['field'] == f)

class Votes(unittest.TestCase):
    def test_pre_re_thing_uses_pre_re_sources_and_shows_renewal_ones_as_context(self):
        v = run('item', {'herc pre-re': {'Level': '50'}, 'herc re': {'Level': '60'}, 'rath pre-re': {'Level': '50'}, 'client': {'Level': '60'}})
        self.assertEqual(v['era'], 'pre-re')
        self.assertEqual(v['voting'], ['herc pre-re', 'rath pre-re']); self.assertIn('client', v['context'])
        self.assertEqual((row(v, 'Level')['official'], row(v, 'Level')['change']), ('50', 'same'))

    def test_renewal_only_thing_counts_client_and_renewal_sources(self):
        v = run('item', {'herc re': {'Level': '60'}, 'rath re': {'Level': '60'}, 'client': {'Level': '60'}})
        self.assertEqual(v['era'], 'renewal-only'); self.assertEqual(v['voting'], ['client', 'herc re', 'rath re'])

    def test_pre_renewal_client_file_counts_for_pre_re_things(self):
        v = run('item', {'herc pre-re': {'Level': '50'}, 'client': {'Level': '50'}}, client_variant='Pre-Renewal')
        self.assertIn('client', v['voting'])

    def test_hercules_gap_counts_as_change_but_unconfirmed(self):
        v = run('item', {'herc pre-re': {'Atk': '30'}, 'rath pre-re': {'Atk': '20'}, 'rms pre-re': {'Atk': '20'}})
        r = row(v, 'Atk')
        self.assertEqual((r['official'], r['uaro'], r['change'], r['status']), ('20', '30', 'differs', 'unconfirmed'))
        self.assertEqual(v['overall']['change'], 'differs'); self.assertEqual(v['overall']['status'], 'unconfirmed')
        self.assertIn('Hercules differs', v['overall']['reason'])

    def test_one_to_one_split_goes_by_source_order_and_is_low_confidence(self):
        v = run('item', {'herc pre-re': {'Atk': '30'}, 'rath pre-re': {'Atk': '20'}})
        r = row(v, 'Atk'); self.assertEqual((r['official'], r['confidence']), ('30', 'low')); self.assertEqual(r['official_disagree'], {'rath pre-re': '20'})

    def test_equal_numbers_in_different_formats_agree(self):
        v = run('item', {'herc pre-re': {'Weight': '7'}, 'rath pre-re': {'Weight': '7.0'}})
        self.assertEqual(row(v, 'Weight')['official_disagree'], {})

class Uaro(unittest.TestCase):
    OV = {'kind': 'item', 'id': 1, 'fields': {'Level': '85'}, 'source': {'type': 'screenshot', 'ref': 'shot.png', 'date': '2026-11-01'}}

    def test_screenshot_override_confirms_a_difference(self):
        v = run('item', {'herc re': {'Level': '100'}, 'rath re': {'Level': '100'}}, [self.OV])
        r = row(v, 'Level'); self.assertEqual((r['uaro'], r['change'], r['status']), ('85', 'differs', 'confirmed'))
        self.assertEqual(v['overall']['status'], 'confirmed')

    def test_stronger_and_newer_evidence_wins(self):
        weak = {**self.OV, 'fields': {'Level': '90'}, 'source': {'type': 'patch-note', 'ref': 'p', 'date': '2026-12-01'}}
        v = run('item', {'herc re': {'Level': '100'}}, [self.OV, weak])
        self.assertEqual(row(v, 'Level')['uaro'], '85')   # screenshot beats a newer patch note
        a = {**weak, 'source': {'type': 'patch-note', 'ref': 'a', 'date': '2026-01-01'}}; b = {**weak, 'fields': {'Level': '95'}, 'source': {'type': 'patch-note', 'ref': 'b', 'date': '2026-06-01'}}
        self.assertEqual(row(run('item', {'herc re': {'Level': '100'}}, [a, b]), 'Level')['uaro'], '95')

    def test_wiki_claim_value_is_accepted(self):
        c = {'kind': 'item', 'id': 1, 'ids': [1], 'name': 'Thing', 'uaro': 'Required Level 85\nUnbreakable', 'page': 'item-changes.md', 'line': 9}
        v = run('item', {'herc re': {'Level': '100'}, 'rath re': {'Level': '100'}}, claims=[c])
        r = row(v, 'Level'); self.assertEqual((r['change'], r['status']), ('differs', 'confirmed')); self.assertIn('wiki claim', r['basis'])
        self.assertEqual(r['official'], '100'); self.assertEqual(r['official_agree'], ['herc re', 'rath re'])   # the wiki value sits beside the databases, it does not replace them

    def test_claim_without_a_structured_field_is_taken_at_the_wikis_word(self):
        c = {'kind': 'item', 'id': 1, 'ids': [1], 'name': 'Thing', 'uaro': 'Auto Bolt only in the main hand', 'page': 'p.md', 'line': 3}
        v = run('item', {'herc re': {'Level': '100'}}, claims=[c])
        self.assertEqual((v['overall']['change'], v['overall']['status'], v['overall']['confidence']), ('differs', 'confirmed', 'medium'))
        self.assertEqual(v['parts'][0]['stated'], ['Auto Bolt only in the main hand'])

    def test_nothing_changed_and_no_evidence_is_same_but_unconfirmed(self):
        v = run('item', {'herc pre-re': {'Buy': '50'}, 'rath pre-re': {'Buy': '50'}})
        self.assertEqual((v['overall']['change'], v['overall']['status']), ('same', 'unconfirmed'))

    def test_maintainer_same_override_confirms_no_change(self):
        ov = {'kind': 'item', 'id': 1, 'change': 'same', 'fields': {'Buy': '50'}, 'source': {'type': 'screenshot', 'ref': 's', 'date': '2026-01-01'}}
        v = run('item', {'herc pre-re': {'Buy': '50'}, 'rath pre-re': {'Buy': '50'}}, [ov])
        self.assertEqual((v['overall']['change'], v['overall']['status']), ('same', 'confirmed'))

    def test_added_override(self):
        ov = {'kind': 'item', 'id': 1, 'change': 'added', 'source': {'type': 'patch-note', 'ref': 'p', 'date': '2026-01-01'}}
        v = run('item', {}, [ov]); self.assertEqual((v['overall']['change'], v['overall']['status']), ('added', 'confirmed'))

    def test_nothing_known_is_unknown(self):
        v = run('item', {'herc pre-re': None}); self.assertEqual(v['overall']['change'], 'unknown')

    def test_mode_sensitive_fields_are_flagged(self):
        v = run('mob', {'herc pre-re': {'Hp': '50'}, 'herc re': {'Hp': '60'}, 'rath pre-re': {'Hp': '50'}})
        self.assertTrue(any('Hercules pre-re and re differ in Hp' in n for n in v['notes']))

class Drops(unittest.TestCase):
    def test_drop_claims_read_ids_and_ignore_was_notes(self):
        got = baseline.claim_values('mob', 'Yggdrasil Leaf 610: drop removed (was 10%)\nMiracle Bandage (23256): 0.5%')
        self.assertEqual(got, {'Drop:610': '0%', 'Drop:23256': '0.5%'})

    def test_added_drop_is_a_difference(self):
        c = {'kind': 'mob', 'id': 1, 'ids': [1], 'name': 'M', 'uaro': 'Hat (5481): 15%', 'page': 'monster-changes.md', 'line': 1}
        v = run('mob', {'herc pre-re': {'Level': '1', 'Drop:501': '5%'}, 'rath pre-re': {'Level': '1', 'Drop:501': '5%'}}, claims=[c])
        r = row(v, 'Drop:5481'); self.assertEqual((r['change'], r['status']), ('differs', 'confirmed'))

    def test_claim_values_read_only_lines_that_state_a_value(self):
        self.assertEqual(baseline.claim_values('item', 'Required Level 85\nATK 200\nAt +7, ATK 5\nNo slots'), {'Level': '85', 'Atk': '200', 'Slots': '0'})
        self.assertEqual(baseline.claim_values('mob', 'HP 12,500,000'), {'Hp': '12500000'})

    def test_hercules_gap_stays_unconfirmed_when_the_wiki_is_silent(self):
        c = {'kind': 'item', 'id': 1, 'ids': [1], 'name': 'T', 'uaro': 'Required Level 85', 'page': 'p.md', 'line': 1}
        v = run('item', {'herc pre-re': {'Atk': '30'}, 'rath pre-re': {'Atk': '20'}, 'rms pre-re': {'Atk': '20'}}, claims=[c])
        self.assertEqual(row(v, 'Atk')['status'], 'unconfirmed')

class Overrides(unittest.TestCase):
    def test_validation(self):
        good = {'kind': 'item', 'id': 1, 'fields': {'Level': '1'}, 'source': {'type': 'screenshot', 'ref': 'x'}}
        self.assertEqual(baseline.check_override(good), [])
        self.assertTrue(baseline.check_override({**good, 'source': {'type': 'rumour', 'ref': 'x'}}))
        self.assertTrue(baseline.check_override({**good, 'source': {'type': 'wiki'}}))
        self.assertTrue(baseline.check_override({**good, 'fields': {'Nope': '1'}}))
        self.assertTrue(baseline.check_override({**good, 'kind': 'quest'}))

    def test_shipped_overrides_file_is_valid(self):
        for o in baseline.overrides(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')):
            self.assertEqual(baseline.check_override(o), [], o)

ITEM = '<td>Item ID# 2214 (Bunny_Band)</td><td>Type</td><td>Armor</td><td>Buy</td><td>20z</td><td>Sell</td><td>10z</td><td>Weight</td><td>10</td><td>Defense</td><td>2</td><td>Required Lvl</td><td>None</td><td>Slot</td><td>0</td><td>Description</td><td>A band.</td><td>Item Script</td>'
MOB = '<td>Poring (PORING) Mob-ID#1002</td><td>HP</td><td>50</td><td>Level</td><td>1</td><td>Base Exp</td><td>2</td><td>Attack</td><td>7-10</td><td>Property</td><td>Water 1</td><td>Magic Def</td><td>5</td>'
SKILL = '<b>Heal</b><td>Skill ID# 28</td><td>(AL_HEAL)</td><td>Type</td><td>x</td><td>Max Lv</td><td>10</td><td>Range</td><td>9 cells</td><td>Property</td><td>Holy</td><td>Effect</td><td>Pre text.</td><td>SP Cost</td><td>13</td><td>16</td><td>SP</td><td>Skill ID# 28</td><td>(AL_HEAL)</td><td>Max Lv</td><td>10</td><td>Effect</td><td>Re text.</td><td>SP Cost</td><td>13</td><td>13</td><td>SP</td><td>iRO: Heal</td><td>Restores HP.</td><td>back to top</td>'

class Rms(unittest.TestCase):
    def test_item(self):
        r = rms.parse_item(ITEM); self.assertEqual((r['_id'], r['Buy'], r['Sell'], r['Weight'], r['Def'], r['Slots']), ('2214', '20', '10', '10', '2', '0')); self.assertEqual(r['Description'], 'A band.')
    def test_mob(self):
        r = rms.parse_mob(MOB); self.assertEqual((r['_id'], r['Name'], r['Hp'], r['Exp'], r['Atk'], r['Element'], r['Mdef']), ('1002', 'Poring', '50', '2', '7-10', 'Water 1', '5'))
    def test_skill_modes_and_iro_text(self):
        pre, re_ = rms.parse_skill(SKILL, 'pre-re'), rms.parse_skill(SKILL, 're')
        self.assertEqual((pre['Const'], pre['MaxLevel'], pre['Range'], pre['SP'], pre['Description']), ('AL_HEAL', '10', '9', '13,16', 'Pre text.'))
        self.assertEqual((re_['SP'], re_['Description'], re_['iRO']), ('13', 'Re text.', 'Restores HP.'))
    def test_missing_page_is_none(self):
        self.assertIsNone(rms.load('item', 'pre-re', 99999999, root=tempfile.mkdtemp()))
    def test_urls_distinguish_modes(self):
        self.assertIn('page=re_item_db', rms.url('item', 're', 5)); self.assertIn('page=item_db&', rms.url('item', 'pre-re', 5))

TABLE = '''# Item Changes

| Item | Item ID | Original | uaRO Changes |
|-|-|-|-|
| [](){ #alca } Alca Bringer | 1191 | Required Level 100<br>ASPD +1 | Required Level 85<br>Unbreakable |
| Elven Bow | 1746 (unslotted)<br>35656 ([1]) | ATK 160 | ATK 160<br>Bonus |
'''

NEW_TABLE = '''| Monster | ID | uaRO Changes |
|-|-|-|
| Evil Druid | `1117`{ .copy } | Yggdrasil Leaf `610`{ .copy }: drop removed (was 10%)<br>Miracle Bandage `23256`{ .copy }: 0.5% |
| Anubis | `1098`{ .copy } | Healing Staff `1625`{ .copy }: 0.35% (was 0.50%)<br>Hermode Cap [1] `5481`{ .copy }: 15% |
'''

class Claims(unittest.TestCase):
    def test_item_page_description_column_is_the_uaro_text(self):
        t = '| Card | Item ID | Description |\n|-|-|-|\n| Poring Card | `4001`{ .copy } | LUK +2<br>Perfect Dodge +1 |\n'
        c = import_wiki_changes.parse('item-changes.md', 'item', t)
        self.assertEqual([(x['id'], x['uaro']) for x in c], [(4001, 'LUK +2\nPerfect Dodge +1')])
        self.assertEqual(import_wiki_changes.parse('monster-changes.md', 'mob', t), [])   # only the item page uses that header

    def test_a_page_that_reads_as_empty_stops_the_import(self):
        d = tempfile.mkdtemp()
        with open(f'{d}/item-changes.md', 'w') as f: f.write('| Item | Item ID | Notes |\n|-|-|-|\n| X | 501 | y |\n')
        old = sys.argv; sys.argv = ['x', '--wiki', d, '--dry-run']
        try:
            with self.assertRaises(SystemExit): import_wiki_changes.main()
        finally: sys.argv = old

    def test_new_layout_without_an_original_column(self):
        c = import_wiki_changes.parse('monster-changes.md', 'mob', NEW_TABLE)
        self.assertEqual([x['id'] for x in c], [1117, 1098]); self.assertNotIn('original', c[0])
        self.assertEqual(baseline.claim_values('mob', c[0]['uaro']), {'Drop:610': '0%', 'Drop:23256': '0.5%'})
        self.assertEqual(baseline.claim_values('mob', c[1]['uaro']), {'Drop:1625': '0.35%', 'Drop:5481': '15%'})

    def test_rows_become_claims_with_ids(self):
        c = import_wiki_changes.parse('item-changes.md', 'item', TABLE)
        self.assertEqual([(x['name'], x['ids'], x['line']) for x in c], [('Alca Bringer', [1191], 5), ('Elven Bow', [1746, 35656], 6)])
        self.assertEqual(c[0]['uaro'], 'Required Level 85\nUnbreakable')

class Sources(unittest.TestCase):
    def test_a_folder_that_is_not_a_clone_reports_nothing(self):
        import check_sources
        old, check_sources.ROOT = check_sources.ROOT, tempfile.mkdtemp()
        try: self.assertEqual(check_sources.local('hercules'), (None, None))
        finally: check_sources.ROOT = old

if __name__ == '__main__': unittest.main()
