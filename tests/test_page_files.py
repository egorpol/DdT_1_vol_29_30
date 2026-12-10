"""XML smoke tests for the tracked BSB page-level MEI files."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

from lxml import etree

ROOT = Path(__file__).resolve().parents[1]
PAGE_DIR = '29_30_instrumentalkonzerte_deutscher_meister_bsb00023250'
MEI_NS = 'http://www.music-encoding.org/ns/mei'
M = f'{{{MEI_NS}}}'
XID = '{http://www.w3.org/XML/1998/namespace}id'

# XML 1.0 Fifth Edition NCName (NameStartChar / NameChar without ':').
_NAME_START = (
    r'A-Za-z_'
    r'\u00C0-\u00D6\u00D8-\u00F6\u00F8-\u02FF'
    r'\u0370-\u037D\u037F-\u1FFF\u200C-\u200D\u2070-\u218F'
    r'\u2C00-\u2FEF\u3001-\uD7FF\uF900-\uFDCF\uFDF0-\uFFFD'
    r'\U00010000-\U000EFFFF'
)
_NAME_CHAR = _NAME_START + r'\-\.0-9\u00B7\u0300-\u036F\u203F-\u2040'
NCNAME_RE = re.compile(f'\\A[{_NAME_START}][{_NAME_CHAR}]*\\Z')


def tracked_page_files() -> list[Path]:
    out = subprocess.run(
        ['git', 'ls-files', '-z', f'{PAGE_DIR}/*.mei'],
        cwd=ROOT, capture_output=True, text=True, check=True,
    ).stdout
    return [ROOT / name for name in out.split('\0') if name]


def check_page_structure(path: Path) -> list[str]:
    rel = path.relative_to(ROOT) if path.is_relative_to(ROOT) else path
    try:
        tree = etree.parse(str(path), etree.XMLParser(collect_ids=False))
    except etree.XMLSyntaxError as exc:
        return [f'{rel}: XML syntax error: {exc}']
    root = tree.getroot()
    errors: list[str] = []
    if root.tag != M + 'mei':
        errors.append(f'{rel}: unexpected root tag {root.tag!r}')
    if root.find(M + 'music') is None:
        errors.append(f'{rel}: missing <music>')
    if root.find(f'.//{M}section') is None:
        errors.append(f'{rel}: missing <section>')
    surfaces = root.findall(f'.//{M}surface')
    if len(surfaces) != 1:
        errors.append(f'{rel}: expected 1 <surface>, found {len(surfaces)}')
    return errors


def check_page_xml_ids(path: Path) -> list[str]:
    rel = path.relative_to(ROOT) if path.is_relative_to(ROOT) else path
    errors: list[str] = []
    try:
        etree.parse(str(path))  # default collect_ids=True validates xml:id syntax
    except etree.XMLSyntaxError as exc:
        errors.append(f'{rel}: strict XML parse failed: {exc}')
    try:
        tree = etree.parse(str(path), etree.XMLParser(collect_ids=False))
    except etree.XMLSyntaxError:
        return errors
    seen: set[str] = set()
    for el in tree.iter():
        if not isinstance(el.tag, str):
            continue
        xid = el.get(XID)
        if xid is None:
            continue
        tag = etree.QName(el).localname
        if not NCNAME_RE.fullmatch(xid):
            errors.append(f'{rel}:{el.sourceline} {tag}/@xml:id={xid!r} is not a valid NCName')
        if xid in seen:
            errors.append(f'{rel}:{el.sourceline} duplicate xml:id={xid!r} on <{tag}>')
        seen.add(xid)
    return errors


def test_page_files_are_found():
    files = tracked_page_files()
    assert len(files) == 300


def test_page_files_are_well_formed_mei():
    errors = [err for path in tracked_page_files() for err in check_page_structure(path)]
    assert not errors, '\n'.join(errors)


def test_page_files_have_valid_unique_xml_ids():
    errors = [err for path in tracked_page_files() for err in check_page_xml_ids(path)]
    assert not errors, '\n'.join(errors)


def test_page_xml_smoke_checks_catch_defects_and_allow_unicode_ncnames(tmp_path):
    broken = tmp_path / 'broken.mei'
    broken.write_text('<mei xmlns="http://www.music-encoding.org/ns/mei"><music></mei>', encoding='utf-8')
    assert any('XML syntax error' in e for e in check_page_structure(broken))

    bad_ids = tmp_path / 'bad_ids.mei'
    bad_ids.write_text(
        f'<mei xmlns="{MEI_NS}"><music>'
        '<facsimile><surface xml:id="s1"/></facsimile>'
        '<body><mdiv><score><section>'
        '<note xml:id="4bad" pname="c" oct="4"/>'
        '<beam xml:id=" leadspace"/>'
        '<note xml:id="dup1" pname="d" oct="4"/>'
        '<note xml:id="dup1" pname="e" oct="4"/>'
        '<note xml:id="pdsüv" pname="f" oct="4"/>'
        '</section></score></mdiv></body></music></mei>',
        encoding='utf-8',
    )
    assert check_page_structure(bad_ids) == []
    id_errors = check_page_xml_ids(bad_ids)
    assert any("'4bad'" in e for e in id_errors), id_errors
    assert any("' leadspace'" in e for e in id_errors), id_errors
    assert any("duplicate xml:id='dup1'" in e for e in id_errors), id_errors
    assert not any('pdsüv' in e for e in id_errors), id_errors
    assert not NCNAME_RE.fullmatch('abc\n')
    assert NCNAME_RE.fullmatch('pdsüv')
