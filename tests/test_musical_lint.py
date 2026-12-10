"""musical_lint: shared accid.ges rule, --out handling, and concerto checks."""
from __future__ import annotations

import csv
import importlib.util
import io
import json
import subprocess
import sys
from contextlib import redirect_stdout
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NS = 'http://www.music-encoding.org/ns/mei'

C_MAJOR = (
    '<scoreDef><staffGrp>'
    '<staffDef n="1" lines="5"><keySig sig="0"/></staffDef>'
    '</staffGrp></scoreDef>'
)
F_MAJOR = (
    '<scoreDef><staffGrp>'
    '<staffDef n="1" lines="5"><keySig sig="1f"/></staffDef>'
    '</staffGrp></scoreDef>'
)


def load(name, relative):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


def wrap(score_def, body):
    return (
        f'<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<mei xmlns="{NS}">\n<music><body><mdiv><score>\n'
        f'{score_def}\n{body}\n'
        f'</score></mdiv></body></music></mei>\n'
    )


@pytest.fixture
def lint():
    return load('ddt_musical_lint', 'scripts/musical_lint.py')


@pytest.fixture
def regen():
    return load('ddt_regenerate_accid_ges_for_lint', 'scripts/regenerate_accid_ges.py')


def prepare(tmp_path, score_def, body, staff_roles=None, full_xml=None):
    """One-work checkout under tmp_path with the profile main() reads."""
    mei = tmp_path / 'fixture_corr.mei'
    mei.write_text(full_xml if full_xml is not None else wrap(score_def, body), encoding='utf-8')
    (tmp_path / 'validation').mkdir(exist_ok=True)
    work = {'key': 'fixture', 'file': 'fixture_corr.mei'}
    if staff_roles:
        work['staff_roles'] = staff_roles
    (tmp_path / 'validation' / 'editorial-works.json').write_text(json.dumps({
        'works': [work],
    }), encoding='utf-8')
    (tmp_path / 'validation' / 'profile.json').write_text(json.dumps({
        'event_elements': ['note', 'chord', 'rest', 'tie'],
    }), encoding='utf-8')
    return mei


def run_lint(lint, tmp_path, argv):
    original = lint.ROOT
    lint.ROOT = tmp_path
    buf = io.StringIO()
    try:
        with redirect_stdout(buf):
            code = lint.main(argv)
    finally:
        lint.ROOT = original
    # main() returns None; sys.exit(None) is 0.
    return (0 if code is None else code), buf.getvalue()


def all_rows(path):
    with path.open(newline='', encoding='utf-8') as handle:
        return list(csv.DictReader(handle))


def rows_for(path, check):
    return [r for r in all_rows(path) if r['check'] == check]


def test_git_show_fails_outside_repo(tmp_path):
    """id_churn's git show fails harmlessly when ROOT is not a checkout."""
    result = subprocess.run(
        ['git', '-C', str(tmp_path), 'show', 'v0.9.0:fixture_corr.mei'],
        capture_output=True,
    )
    assert result.returncode != 0


def test_tie_chain_reports_every_stale_note(lint, tmp_path):
    # Regeneration strips accid.ges first; every note of a stale tie chain must appear.
    body = '''<section>
<measure n="1" xml:id="m1">
<staff n="1"><layer n="1">
<note xml:id="t1" dur="4" oct="4" pname="c" accid.ges="s" tie="i" />
</layer></staff>
<tie startid="#t1" endid="#t2" />
</measure>
<measure n="2" xml:id="m2" right="end">
<staff n="1"><layer n="1">
<note xml:id="t2" dur="4" oct="4" pname="c" accid.ges="s" tie="m" />
<note xml:id="t3" dur="4" oct="4" pname="c" accid.ges="s" tie="t" />
</layer></staff>
<tie startid="#t2" endid="#t3" />
</measure>
</section>'''
    prepare(tmp_path, C_MAJOR, body)
    out = tmp_path / 'out.csv'
    code, printed = run_lint(lint, tmp_path, [
        '--manifest', 'validation/editorial-works.json', '--out', str(out),
    ])
    assert code == 0, printed
    rows = rows_for(out, 'accid_ges_mismatch')
    assert {r['xml_ids'] for r in rows} == {'t1', 't2', 't3'}


def test_regenerated_fixture_is_clean(lint, regen, tmp_path):
    body = '''<section>
<measure n="1" xml:id="m1">
<staff n="1"><layer n="1">
<note xml:id="b1" dur="4" oct="4" pname="b" />
<note xml:id="f1" dur="4" oct="4" pname="f" accid="s" tie="i" />
<note xml:id="f2" dur="4" oct="4" pname="f" />
</layer></staff>
<tie startid="#f1" endid="#f3" />
</measure>
<measure n="2" xml:id="m2" right="end">
<staff n="1"><layer n="1">
<note xml:id="f3" dur="4" oct="4" pname="f" tie="t" />
</layer></staff>
</measure>
</section>'''
    prepare(tmp_path, F_MAJOR, body)
    original_regen = regen.ROOT
    regen.ROOT = tmp_path
    try:
        code = regen.main(['--write', '--manifest', 'validation/editorial-works.json'])
    finally:
        regen.ROOT = original_regen
    assert code == 0
    out = tmp_path / 'out.csv'
    code, printed = run_lint(lint, tmp_path, [
        '--manifest', 'validation/editorial-works.json', '--out', str(out),
    ])
    assert code == 0, printed
    assert rows_for(out, 'accid_ges_mismatch') == []


def test_location_only_difference(lint, tmp_path):
    body = '''<section><measure n="1" xml:id="m1" right="end">
<staff n="1"><layer n="1">
<note xml:id="beside" dur="4" oct="4" pname="b" accid.ges="f">
<accid xml:id="beside_acc" />
</note>
<note xml:id="written" dur="4" oct="4" pname="f" accid="s" accid.ges="s" />
</layer></staff></measure></section>'''
    prepare(tmp_path, F_MAJOR, body)
    out = tmp_path / 'out.csv'
    code, printed = run_lint(lint, tmp_path, [
        '--manifest', 'validation/editorial-works.json', '--out', str(out),
    ])
    assert code == 0, printed
    rows = rows_for(out, 'accid_ges_mismatch')
    by_id = {r['xml_ids']: r for r in rows}
    assert set(by_id) == {'beside', 'written'}
    assert 'on note' in by_id['beside']['detail'] and 'on child' in by_id['beside']['detail']
    assert 'current=s (on note)' in by_id['written']['detail']
    assert 'target=(absent)' in by_id['written']['detail']


def test_cross_staff_chord_reports_its_staff(lint, tmp_path):
    # Regeneration rows give the enclosing <staff>; the lint row must honour the chord's @staff.
    body = '''<section><measure n="1" xml:id="m1" right="end">
<staff n="1"><layer n="1">
<chord xml:id="ch1" dur="4" staff="2">
<note xml:id="x1" oct="3" pname="c" accid.ges="s" />
<note xml:id="x2" oct="3" pname="e" />
</chord>
</layer></staff>
<staff n="2"><layer n="1"><rest dur="4" /></layer></staff>
</measure></section>'''
    prepare(tmp_path, C_MAJOR, body)
    out = tmp_path / 'out.csv'
    code, printed = run_lint(lint, tmp_path, [
        '--manifest', 'validation/editorial-works.json', '--out', str(out),
    ])
    assert code == 0, printed
    rows = rows_for(out, 'accid_ges_mismatch')
    assert [(r['xml_ids'], r['staff']) for r in rows] == [('x1', '2')]


def test_out_absolute_and_relative(lint, tmp_path):
    body = '''<section><measure n="1" xml:id="m1" right="end">
<staff n="1"><layer n="1">
<note xml:id="c1" dur="4" oct="4" pname="c" />
</layer></staff></measure></section>'''
    prepare(tmp_path, C_MAJOR, body)

    outside = tmp_path.parent / f'lint-outside-{tmp_path.name}.csv'
    code, printed = run_lint(lint, tmp_path, [
        '--manifest', 'validation/editorial-works.json', '--out', str(outside),
    ])
    assert code == 0, printed
    assert outside.is_file()
    assert str(outside) in printed
    outside.unlink(missing_ok=True)

    code, printed = run_lint(lint, tmp_path, [
        '--manifest', 'validation/editorial-works.json', '--out', 'relative-out.csv',
    ])
    assert code == 0, printed
    assert (tmp_path / 'relative-out.csv').is_file()
    assert printed.rstrip().endswith('relative-out.csv')


def barline_rows(path):
    return {(r['check'], r['measure']) for r in all_rows(path)
            if r['check'] in {'final_barline_inside_work', 'work_end_barline'}}


def one_note_measure(n, attributes='', control=''):
    return (f'<measure n="{n}" xml:id="m{n}"{attributes}>'
            f'<staff n="1"><layer n="1"><note xml:id="n{n}" dur="1" oct="4" pname="c" /></layer></staff>'
            f'{control}</measure>')


@pytest.mark.parametrize('section_body, expected', [
    # Mid-movement page-end final barline; work ending on a double bar.
    (one_note_measure(1, ' right="end"') + one_note_measure(2, ' right="dbl"'),
     {('final_barline_inside_work', '1'), ('work_end_barline', '2')}),
    # Redundant same-key/same-meter scoreDef between bars does NOT excuse a mid-movement right="end".
    (one_note_measure(1, ' right="end"')
     + '<scoreDef><keySig sig="0"/><meterSig count="4" unit="4"/></scoreDef>'
     + one_note_measure(2, ' right="end"'),
     {('final_barline_inside_work', '1')}),
    # Section closing on a fermata + final barline; work ending on a repeat.
    (one_note_measure(1, ' right="end"', '<fermata staff="1" startid="#n1" />')
     + one_note_measure(2, ' right="rptend"'),
     set()),
    # Multi-movement concerto: meter change after right="end".
    (one_note_measure(1, ' right="end"')
     + '<scoreDef><meterSig count="3" unit="4"/></scoreDef>'
     + one_note_measure(2, ' right="end"'),
     set()),
    # Multi-movement concerto: key change after right="end".
    (one_note_measure(1, ' right="end"')
     + '<scoreDef><keySig sig="1s"/></scoreDef>'
     + one_note_measure(2, ' right="end"'),
     set()),
    # Multi-movement concerto: same key and meter, new movement <tempo> on next measure.
    (one_note_measure(1, ' right="end"')
     + one_note_measure(2, ' right="end"', '<tempo staff="1" tstamp="1">Allegro</tempo>'),
     set()),
    (one_note_measure(1) + one_note_measure(2, ' right="end"'), set()),
])
def test_barline_checks(lint, tmp_path, section_body, expected):
    prepare(tmp_path, C_MAJOR, '<section>' + section_body + '</section>')
    out = tmp_path / 'out.csv'
    code, printed = run_lint(lint, tmp_path, ['--manifest', 'validation/editorial-works.json', '--out', str(out)])
    assert code == 0, printed
    assert barline_rows(out) == expected


def test_multimovement_separate_sections_allow_right_end(lint, tmp_path):
    body = (
        '<section>' + one_note_measure(1, ' right="end"') + '</section>'
        '<section>' + one_note_measure(2, ' right="end"') + '</section>'
    )
    prepare(tmp_path, C_MAJOR, body)
    out = tmp_path / 'out.csv'
    code, printed = run_lint(lint, tmp_path, ['--manifest', 'validation/editorial-works.json', '--out', str(out)])
    assert code == 0, printed
    assert barline_rows(out) == set()


def test_concerto_staff_ranges(lint, tmp_path):
    score_def = (
        '<scoreDef><staffGrp>'
        + ''.join(f'<staffDef n="{n}" lines="5"><keySig sig="0"/></staffDef>' for n in range(1, 7))
        + '</staffGrp></scoreDef>'
    )
    roles = {
        '1': 'flute',
        '2': 'oboe_1',
        '3': 'violin_concertato',
        '4': 'viola',
        '5': 'bassi_e_fagotti',
        '6': 'cembalo_2_lower',
    }
    body = '''<section><measure n="1" xml:id="m1" right="end">
<staff n="1"><layer n="1">
<note xml:id="fl_ok" dur="4" oct="4" pname="d" />
<note xml:id="fl_low" dur="4" oct="3" pname="b" />
</layer></staff>
<staff n="2"><layer n="1">
<note xml:id="ob_ok" dur="4" oct="4" pname="c" />
<note xml:id="ob_low" dur="4" oct="3" pname="a" />
</layer></staff>
<staff n="3"><layer n="1">
<note xml:id="vc_hi_ok" dur="4" oct="6" pname="a" />
<note xml:id="vc_too_hi" dur="4" oct="6" pname="b" />
</layer></staff>
<staff n="4"><layer n="1">
<note xml:id="va_ok" dur="4" oct="3" pname="c" />
<note xml:id="va_low" dur="4" oct="2" pname="b" />
</layer></staff>
<staff n="5"><layer n="1">
<note xml:id="bs_ok" dur="4" oct="2" pname="d" />
<note xml:id="bs_hi" dur="4" oct="5" pname="c" />
</layer></staff>
<staff n="6"><layer n="1">
<note xml:id="c2_bassette_ok" dur="4" oct="5" pname="e" />
<note xml:id="c2_too_hi" dur="4" oct="5" pname="g" />
</layer></staff>
</measure></section>'''
    prepare(tmp_path, score_def, body, staff_roles=roles)
    out = tmp_path / 'out.csv'
    code, printed = run_lint(lint, tmp_path, ['--manifest', 'validation/editorial-works.json', '--out', str(out)])
    assert code == 0, printed
    flagged = {r['xml_ids'] for r in rows_for(out, 'out_of_range')}
    assert flagged == {'fl_low', 'ob_low', 'vc_too_hi', 'va_low', 'bs_hi', 'c2_too_hi'}


def test_grace_notes_do_not_advance_onset(lint, tmp_path):
    score_def = (
        '<scoreDef><staffGrp>'
        '<staffDef n="1" lines="5"><keySig sig="0"/><meterSig count="4" unit="4"/></staffDef>'
        '<staffDef n="2" lines="5"><keySig sig="0"/><meterSig count="4" unit="4"/></staffDef>'
        '</staffGrp></scoreDef>'
    )
    # Staff 1 has grace note, grace chord, and graceGrp before main notes; onsets must stay aligned with staff 2.
    body = '''<section><measure n="1" xml:id="m1" right="end">
<staff n="1"><layer n="1">
<note xml:id="g1" dur="8" oct="5" pname="d" grace="unacc" />
<note xml:id="n1" dur="4" oct="4" pname="f" accid="s" />
<chord xml:id="gc1" dur="8" grace="acc"><note xml:id="g2" oct="4" pname="a" /><note xml:id="g3" oct="5" pname="c" /></chord>
<note xml:id="n2" dur="4" oct="4" pname="g" />
<graceGrp><beam><note xml:id="g4" dur="16" oct="4" pname="a" /><note xml:id="g5" dur="16" oct="4" pname="b" /></beam></graceGrp>
<note xml:id="n3" dur="2" oct="5" pname="c" />
</layer></staff>
<staff n="2"><layer n="1">
<note xml:id="b1" dur="4" oct="3" pname="f" accid="s" />
<note xml:id="b2" dur="4" oct="3" pname="g" />
<note xml:id="b3" dur="2" oct="3" pname="c" accid="s" />
</layer></staff>
<harm xml:id="h1" staff="2" tstamp="3"><fb><f>6</f></fb></harm>
</measure></section>'''
    prepare(tmp_path, score_def, body)
    out = tmp_path / 'out.csv'
    code, printed = run_lint(lint, tmp_path, ['--manifest', 'validation/editorial-works.json', '--out', str(out)])
    assert code == 0, printed
    # Beat 1 (F# vs F#) and beat 2 (G vs G) align cleanly; beat 3 (C5 vs C#3) clashes at beat 3!
    clashes = rows_for(out, 'accidental_clash')
    assert len(clashes) == 1
    assert 'beat 3:' in clashes[0]['detail']
    assert set(clashes[0]['xml_ids'].split()) == {'n3', 'b3'}
    assert rows_for(out, 'accidental_clash_held') == []
    assert rows_for(out, 'figure_over_silence') == []


def test_scoredef_keysig_applies_beyond_six_staves_and_respects_staffdef_override(lint, tmp_path):
    # Score-level keySig="2s" must apply to staves > 6 (e.g. staff 7 and staff 11)
    # without overwriting a per-staff override (e.g. staff 10 with keySig="0").
    score_def = (
        '<scoreDef keysig="2s"><staffGrp>'
        + ''.join(f'<staffDef n="{n}" lines="5"/>' for n in range(1, 10))
        + '<staffDef n="10" lines="5"><keySig sig="0"/></staffDef>'
        + '<staffDef n="11" lines="5"/>'
        + '</staffGrp></scoreDef>'
    )
    # Over D3 on staff 11 in 2s (F#, C#): figure 3♮ expects F♮; staff 7 plays F#4 -> conflict!
    # Meanwhile staff 10 has keySig="0" (no sharps), so over D3 on staff 10 figure 3# expects F#;
    # staff 7 plays F#4 -> no conflict on staff 10!
    body = '''<section><measure n="1" xml:id="m1" right="end">
<staff n="7"><layer n="1"><note xml:id="v1" dur="1" oct="4" pname="f" accid.ges="s" /></layer></staff>
<staff n="10"><layer n="1"><note xml:id="t1" dur="1" oct="3" pname="d" /></layer></staff>
<staff n="11"><layer n="1"><note xml:id="b1" dur="1" oct="3" pname="d" /></layer></staff>
<harm xml:id="h10" staff="10" tstamp="1"><fb><f>♯</f></fb></harm>
<harm xml:id="h11" staff="11" tstamp="1"><fb><f>♮</f></fb></harm>
</measure></section>'''
    prepare(tmp_path, score_def, body)
    out = tmp_path / 'out.csv'
    code, printed = run_lint(lint, tmp_path, ['--manifest', 'validation/editorial-works.json', '--out', str(out)])
    assert code == 0, printed
    conflicts = rows_for(out, 'figure_accidental_conflict')
    assert len(conflicts) == 1
    assert conflicts[0]['staff'] == '11'
    assert conflicts[0]['xml_ids'] == 'h11 v1'


def test_held_vs_moving_accidental_clash(lint, tmp_path):
    score_def = (
        '<scoreDef><staffGrp>'
        '<staffDef n="1" lines="5"><keySig sig="0"/><meterSig count="4" unit="4"/></staffDef>'
        '<staffDef n="2" lines="5"><keySig sig="0"/><meterSig count="4" unit="4"/></staffDef>'
        '<staffDef n="3" lines="5"><keySig sig="0"/><meterSig count="4" unit="4"/></staffDef>'
        '</staffGrp></scoreDef>'
    )
    # Staves 2 and 3 hold C3 for beats 1-2; staff 1 strikes C#4 at beat 2 (held-vs-moving, grouped into 1 row).
    # At beat 3, staff 1 strikes F4 while staff 2 strikes F#3 (simultaneous -> accidental_clash, not held).
    body = '''<section><measure n="1" xml:id="m1" right="end">
<staff n="1"><layer n="1">
<note xml:id="s1a" dur="4" oct="4" pname="e" />
<note xml:id="s1b" dur="4" oct="4" pname="c" accid="s" />
<note xml:id="s1c" dur="2" oct="4" pname="f" />
</layer></staff>
<staff n="2"><layer n="1">
<note xml:id="s2a" dur="2" oct="3" pname="c" />
<note xml:id="s2b" dur="2" oct="3" pname="f" accid="s" />
</layer></staff>
<staff n="3"><layer n="1">
<note xml:id="s3a" dur="2" oct="3" pname="c" />
<rest dur="2" />
</layer></staff>
</measure></section>'''
    prepare(tmp_path, score_def, body)
    out = tmp_path / 'out.csv'
    code, printed = run_lint(lint, tmp_path, ['--manifest', 'validation/editorial-works.json', '--out', str(out)])
    assert code == 0, printed
    held = rows_for(out, 'accidental_clash_held')
    assert len(held) == 1
    assert held[0]['staff'] == '1+2+3'
    assert set(held[0]['xml_ids'].split()) == {'s1b', 's2a', 's3a'}
    assert 'beat 2:' in held[0]['detail']
    simul = rows_for(out, 'accidental_clash')
    assert len(simul) == 1
    assert set(simul[0]['xml_ids'].split()) == {'s1c', 's2b'}


def test_bass_doubling_mismatch(lint, tmp_path):
    score_def = (
        '<scoreDef><staffGrp>'
        '<staffDef n="5" lines="5"><keySig sig="0"/><meterSig count="4" unit="4"/></staffDef>'
        '<staffDef n="7" lines="5"><keySig sig="0"/><meterSig count="4" unit="4"/></staffDef>'
        '<staffDef n="9" lines="5"><keySig sig="0"/><meterSig count="4" unit="4"/></staffDef>'
        '</staffGrp></scoreDef>'
    )
    roles = {'5': 'violoncello_e_basso', '7': 'cembalo_1_lower', '9': 'cembalo_2_lower'}
    # Beat 1: all D3 (clean). Beat 2: st.5=A3, st.7=A2, st.9=A2 (octave mismatch).
    # Beat 3: st.5=G2, st.7 rests, st.9 has chord G2+D3 (lowest matches G2 -> clean).
    # Beat 4: st.5=F2, st.7=F2, st.9=E2 (pitch mismatch).
    body = '''<section><measure n="1" xml:id="m1" right="end">
<staff n="5"><layer n="1">
<note xml:id="a1" dur="4" oct="3" pname="d" />
<note xml:id="a2" dur="4" oct="3" pname="a" />
<note xml:id="a3" dur="4" oct="2" pname="g" />
<note xml:id="a4" dur="4" oct="2" pname="f" />
</layer></staff>
<staff n="7"><layer n="1">
<note xml:id="b1" dur="4" oct="3" pname="d" />
<note xml:id="b2" dur="4" oct="2" pname="a" />
<rest dur="4" />
<note xml:id="b4" dur="4" oct="2" pname="f" />
</layer></staff>
<staff n="9"><layer n="1">
<note xml:id="c1" dur="4" oct="3" pname="d" />
<note xml:id="c2" dur="4" oct="2" pname="a" />
<chord dur="4"><note xml:id="c3a" oct="2" pname="g" /><note xml:id="c3b" oct="3" pname="d" /></chord>
<note xml:id="c4" dur="4" oct="2" pname="e" />
</layer></staff>
</measure></section>'''
    prepare(tmp_path, score_def, body, staff_roles=roles)
    out = tmp_path / 'out.csv'
    code, printed = run_lint(lint, tmp_path, ['--manifest', 'validation/editorial-works.json', '--out', str(out)])
    assert code == 0, printed
    rows = rows_for(out, 'bass_doubling_mismatch')
    assert len(rows) == 2
    assert [r['xml_ids'] for r in rows] == ['a2 b2 c2', 'a4 b4 c4']
    assert all(r['staff'] == '5+7+9' for r in rows)


def test_tutti_doubling_mismatch(lint, tmp_path):
    score_def = (
        '<scoreDef><staffGrp>'
        '<staffDef n="1" lines="5"><keySig sig="0"/><meterSig count="4" unit="4"/></staffDef>'
        '<staffDef n="4" lines="5"><keySig sig="0"/><meterSig count="4" unit="4"/></staffDef>'
        '</staffGrp></scoreDef>'
    )
    roles = {'1': 'oboe_1', '4': 'violin_1'}
    # m1: 3/4 unison with 1 slip on beat 2 -> flagged.
    # m2: parallel thirds all bar -> NOT flagged.
    # m3: different rhythms -> NOT flagged.
    body = '''<section>
<measure n="1" xml:id="m1">
<staff n="1"><layer n="1">
<note xml:id="o1" dur="4" oct="5" pname="d" />
<note xml:id="o2" dur="4" oct="5" pname="e" />
<note xml:id="o3" dur="4" oct="5" pname="f" />
<note xml:id="o4" dur="4" oct="5" pname="g" />
</layer></staff>
<staff n="4"><layer n="1">
<note xml:id="v1" dur="4" oct="5" pname="d" />
<note xml:id="v2" dur="4" oct="5" pname="c" />
<note xml:id="v3" dur="4" oct="5" pname="f" />
<note xml:id="v4" dur="4" oct="5" pname="g" />
</layer></staff>
</measure>
<measure n="2" xml:id="m2">
<staff n="1"><layer n="1">
<note xml:id="o5" dur="4" oct="5" pname="e" />
<note xml:id="o6" dur="4" oct="5" pname="f" />
<note xml:id="o7" dur="4" oct="5" pname="g" />
<note xml:id="o8" dur="4" oct="5" pname="a" />
</layer></staff>
<staff n="4"><layer n="1">
<note xml:id="v5" dur="4" oct="5" pname="c" />
<note xml:id="v6" dur="4" oct="5" pname="d" />
<note xml:id="v7" dur="4" oct="5" pname="e" />
<note xml:id="v8" dur="4" oct="5" pname="f" />
</layer></staff>
</measure>
<measure n="3" xml:id="m3" right="end">
<staff n="1"><layer n="1"><note xml:id="o9" dur="1" oct="5" pname="d" /></layer></staff>
<staff n="4"><layer n="1">
<note xml:id="v9" dur="2" oct="5" pname="d" />
<note xml:id="v10" dur="2" oct="5" pname="e" />
</layer></staff>
</measure>
</section>'''
    prepare(tmp_path, score_def, body, staff_roles=roles)
    out = tmp_path / 'out.csv'
    code, printed = run_lint(lint, tmp_path, ['--manifest', 'validation/editorial-works.json', '--out', str(out)])
    assert code == 0, printed
    rows = rows_for(out, 'tutti_doubling_mismatch')
    assert len(rows) == 1
    assert rows[0]['measure'] == '1'
    assert rows[0]['staff'] == '1+4'
    assert rows[0]['xml_ids'] == 'o2 v2'
    assert '3/4 bar match' in rows[0]['detail']


def test_unnumbered_layer_and_incomplete_tuplet_do_not_crash(lint, tmp_path):
    score_def = (
        '<scoreDef><staffGrp>'
        '<staffDef n="1" lines="5"><keySig sig="0"/><meterSig count="4" unit="4"/></staffDef>'
        '</staffGrp></scoreDef>'
    )
    body = '''<section><measure n="1" xml:id="m1" right="end">
<staff n="1">
  <layer n="1">
    <tuplet xml:id="t1" num="3">
      <note xml:id="n1" dur="4" oct="4" pname="f" accid="s" />
    </tuplet>
  </layer>
  <layer>
    <note xml:id="n2" dur="4" oct="5" pname="f" />
  </layer>
</staff>
</measure></section>'''
    prepare(tmp_path, score_def, body)
    out = tmp_path / 'out.csv'
    code, printed = run_lint(lint, tmp_path, ['--manifest', 'validation/editorial-works.json', '--out', str(out)])
    assert code == 0, printed
    clashes = rows_for(out, 'accidental_clash')
    assert len(clashes) == 1
    assert set(clashes[0]['xml_ids'].split()) == {'n1', 'n2'}


def test_btrem_and_ftrem_notes_checked_and_advance_onset(lint, tmp_path):
    score_def = (
        '<scoreDef><staffGrp>'
        '<staffDef n="1" lines="5"><keySig sig="0"/><meterSig count="4" unit="4"/></staffDef>'
        '<staffDef n="2" lines="5"><keySig sig="0"/><meterSig count="4" unit="4"/></staffDef>'
        '</staffGrp></scoreDef>'
    )
    body = '''<section>
<measure n="1" xml:id="m1">
  <staff n="1"><layer n="1">
    <bTrem unitdur="8"><note xml:id="bt1" dur="2" oct="4" pname="f" accid="s" /></bTrem>
    <note xml:id="n2" dur="2" oct="4" pname="g" />
  </layer></staff>
  <staff n="2"><layer n="1">
    <note xml:id="b1" dur="2" oct="3" pname="f" />
    <note xml:id="b2" dur="2" oct="3" pname="g" accid="s" />
  </layer></staff>
</measure>
<measure n="2" xml:id="m2" right="end">
  <staff n="1"><layer n="1">
    <fTrem unitdur="16">
      <note xml:id="ft1" dur="2" oct="4" pname="c" accid="s" />
      <note xml:id="ft2" dur="2" oct="4" pname="e" />
    </fTrem>
    <note xml:id="n3" dur="2" oct="4" pname="d" />
  </layer></staff>
  <staff n="2"><layer n="1">
    <note xml:id="b3" dur="2" oct="3" pname="c" />
    <note xml:id="b4" dur="2" oct="3" pname="d" accid="s" />
  </layer></staff>
</measure>
</section>'''
    prepare(tmp_path, score_def, body)
    out = tmp_path / 'out.csv'
    code, printed = run_lint(lint, tmp_path, ['--manifest', 'validation/editorial-works.json', '--out', str(out)])
    assert code == 0, printed
    clashes = rows_for(out, 'accidental_clash')
    pairs = {frozenset(r['xml_ids'].split()) for r in clashes}
    assert {frozenset({'bt1', 'b1'}), frozenset({'n2', 'b2'}),
            frozenset({'ft1', 'b3'}), frozenset({'n3', 'b4'})} <= pairs


def test_redundant_zero_keysig_and_midbar_startid_tempo_do_not_excuse_right_end(lint, tmp_path):
    # Opening scoreDef omits <keySig> (defaults to C major); redundant <keySig sig="0"/> must NOT
    # be treated as a key change, and mid-bar <tempo startid="#n3"> must NOT be treated as movement-opening.
    score_def = (
        '<scoreDef><staffGrp>'
        '<staffDef n="1" lines="5"><meterSig count="4" unit="4"/></staffDef>'
        '</staffGrp></scoreDef>'
    )
    body = '''<section>
<measure n="1" xml:id="m1" right="end">
  <staff n="1"><layer n="1"><note xml:id="n1" dur="1" oct="4" pname="c" /></layer></staff>
</measure>
<scoreDef><keySig sig="0"/><meterSig count="4" unit="4"/></scoreDef>
<measure n="2" xml:id="m2" right="end">
  <staff n="1"><layer n="1"><note xml:id="n2" dur="2" oct="4" pname="c" /><note xml:id="n3" dur="2" oct="4" pname="d" /></layer></staff>
  <tempo staff="1" startid="#n3">Adagio</tempo>
</measure>
<measure n="3" xml:id="m3" right="end">
  <staff n="1"><layer n="1"><note xml:id="n4" dur="1" oct="4" pname="c" /></layer></staff>
  <tempo staff="1" startid="#n4">Allegro</tempo>
</measure>
</section>'''
    prepare(tmp_path, score_def, body)
    out = tmp_path / 'out.csv'
    code, printed = run_lint(lint, tmp_path, ['--manifest', 'validation/editorial-works.json', '--out', str(out)])
    assert code == 0, printed
    # m1 is followed by redundant sig="0" AND mid-bar tempo on m2 -> MUST be flagged.
    # m2 is followed by opening tempo on beat 1 of m3 -> valid movement boundary.
    assert barline_rows(out) == {('final_barline_inside_work', '1')}


def test_bass_doubling_catches_wrong_clef_page_and_skips_independent_bass(lint, tmp_path):
    # 24 shared onsets across 6 bars:
    # - staff 4 (basso) vs staff 8 (cembalo_1_lower): 18/24 = 75% match (simulating 1 wrong-clef page) -> MUST flag all 6 mismatches!
    # - staff 4 (basso) vs staff 9 (cembalo_2_lower): 4/24 = 16.7% match (independent bass) -> MUST NOT qualify/spam.
    score_def = (
        '<scoreDef><staffGrp>'
        '<staffDef n="4" lines="5"><keySig sig="0"/><meterSig count="4" unit="4"/></staffDef>'
        '<staffDef n="8" lines="5"><keySig sig="0"/><meterSig count="4" unit="4"/></staffDef>'
        '<staffDef n="9" lines="5"><keySig sig="0"/><meterSig count="4" unit="4"/></staffDef>'
        '</staffGrp></scoreDef>'
    )
    roles = {'4': 'basso', '8': 'cembalo_1_lower', '9': 'cembalo_2_lower'}
    bars = []
    for m in range(1, 7):
        right = ' right="end"' if m == 6 else ''
        s4 = ''.join(f'<note xml:id="a{m}_{k}" dur="4" oct="3" pname="c" />' for k in range(4))
        # Bar 1-2: 6 wrong notes (all 4 in bar 1 + first 2 in bar 2) -> 18/24 = 75% match.
        s8 = ''.join(
            f'<note xml:id="b{m}_{k}" dur="4" oct="{"5" if (m == 1 or (m == 2 and k < 2)) else "3"}" '
            f'pname="{"a" if (m == 1 or (m == 2 and k < 2)) else "c"}" />'
            for k in range(4)
        )
        # Staff 9 only matches in bar 1 -> 4/24 = 16.7% match (independent).
        s9 = ''.join(
            f'<note xml:id="c{m}_{k}" dur="4" oct="3" pname="{"c" if m == 1 else "g"}" />'
            for k in range(4)
        )
        bars.append(
            f'<measure n="{m}" xml:id="m{m}"{right}>'
            f'<staff n="4"><layer n="1">{s4}</layer></staff>'
            f'<staff n="8"><layer n="1">{s8}</layer></staff>'
            f'<staff n="9"><layer n="1">{s9}</layer></staff>'
            f'</measure>'
        )
    prepare(tmp_path, score_def, '<section>' + ''.join(bars) + '</section>', staff_roles=roles)
    out = tmp_path / 'out.csv'
    code, printed = run_lint(lint, tmp_path, ['--manifest', 'validation/editorial-works.json', '--out', str(out)])
    assert code == 0, printed
    rows = rows_for(out, 'bass_doubling_mismatch')
    assert len(rows) == 6
    assert all(r['staff'] == '4+8' for r in rows)


def test_id_churn_against_real_git_tag_and_unknown_work_rejected(lint, tmp_path):
    body_v1 = '''<section><measure n="1" xml:id="m1" right="end">
<staff n="1"><layer n="1">
<note xml:id="keep1" dur="2" oct="4" pname="c" />
<note xml:id="gone1" dur="2" oct="4" pname="d" />
</layer></staff></measure></section>'''
    mei = prepare(tmp_path, C_MAJOR, body_v1)
    subprocess.run(['git', 'init'], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(['git', 'config', 'user.email', 'test@example.com'], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(['git', 'config', 'user.name', 'Test'], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(['git', 'add', 'fixture_corr.mei'], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(['git', 'commit', '-m', 'v1'], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(['git', 'tag', 'v0.1.0'], cwd=tmp_path, check=True, capture_output=True)

    body_v2 = '''<section><measure n="1" xml:id="m1" right="end">
<staff n="1"><layer n="1">
<note xml:id="keep1" dur="1" oct="4" pname="c" />
</layer></staff></measure></section>'''
    mei.write_text(wrap(C_MAJOR, body_v2), encoding='utf-8')

    out = tmp_path / 'out.csv'
    code, printed = run_lint(lint, tmp_path, [
        '--manifest', 'validation/editorial-works.json',
        '--baseline-tag', 'v0.1.0',
        '--out', str(out),
    ])
    assert code == 0, printed
    churn = rows_for(out, 'event_id_removed')
    assert [(r['xml_ids'], r['detail']) for r in churn] == [('gone1', 'note present in v0.1.0, missing now')]

    with pytest.raises(SystemExit, match='unknown work key'):
        run_lint(lint, tmp_path, [
            '--manifest', 'validation/editorial-works.json',
            '--work', 'does_not_exist',
            '--out', str(out),
        ])
