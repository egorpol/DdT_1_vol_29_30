from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path

import verovio

ROOT = Path(__file__).resolve().parents[1]
MEI_NS = 'http://www.music-encoding.org/ns/mei'
NS = {'m': MEI_NS}
SVG_NS = {'s': 'http://www.w3.org/2000/svg'}
XML_ID = '{http://www.w3.org/XML/1998/namespace}id'

BASE_OPTS = {
    'breaks': 'encoded',
    'adjustPageHeight': True,
    'footer': 'none',
    'svgViewBox': True,
    'scale': 35,
    'pageWidth': 2800,
    'pageMarginLeft': 120,
    'pageMarginRight': 70,
    'spacingLinear': 0.28,
    'spacingNonLinear': 0.6,
    'spacingStaff': 14,
    'spacingBraceGroup': 16,
    'dynamDist': 1.5,
    'minLastJustification': 0,
}


def _extract_clef(el):
    cl = el.find('m:clef', NS)
    if cl is not None:
        return (cl.attrib.get('shape'), cl.attrib.get('line'))
    if 'clef.shape' in el.attrib:
        return (el.attrib.get('clef.shape'), el.attrib.get('clef.line'))
    return None


def _extract_key(el):
    ks = el.find('m:keySig', NS)
    if ks is not None:
        return ks.attrib.get('sig')
    return el.attrib.get('keysig')


def _extract_meter(el):
    ms = el.find('m:meterSig', NS)
    if ms is not None:
        return (ms.attrib.get('count'), ms.attrib.get('unit'), ms.attrib.get('sym'))
    if 'meter.count' in el.attrib or 'meter.unit' in el.attrib:
        return (el.attrib.get('meter.count'), el.attrib.get('meter.unit'), el.attrib.get('meter.sym'))
    return None


def test_assembled_works_have_no_redundant_midscore_scoredefs():
    """Every mid-score <scoreDef> must change clef, key, or meter, without repeating unchanged state."""
    works = json.loads((ROOT / 'validation/editorial-works.json').read_text(encoding='utf-8'))['works']
    for work in works:
        root = ET.parse(ROOT / work['file']).getroot()
        top_sd = root.find('.//m:body//m:score/m:scoreDef', NS)
        assert top_sd is not None
        cur_clef, cur_key, cur_meter = {}, {}, {}
        top_key = _extract_key(top_sd)
        top_meter = _extract_meter(top_sd)
        for sd in top_sd.findall('.//m:staffDef', NS):
            n = sd.attrib['n']
            cur_clef[n] = _extract_clef(sd)
            cur_key[n] = _extract_key(sd) or top_key
            cur_meter[n] = _extract_meter(sd) or top_meter

        sec = root.find('.//m:body//m:section', NS)
        assert sec is not None
        for ch in sec:
            tag = ch.tag.split('}')[-1]
            if tag == 'measure':
                for st in ch.findall('m:staff', NS):
                    sn = st.attrib['n']
                    for cl in st.findall('.//m:clef', NS):
                        cur_clef[sn] = (cl.attrib.get('shape'), cl.attrib.get('line'))
            elif tag == 'scoreDef':
                sd_id = ch.attrib.get(XML_ID, '(no-id)')
                changed = False
                redundant = []
                k = _extract_key(ch)
                if k is not None:
                    if any(v != k for v in cur_key.values()):
                        changed = True
                        for sn in cur_key:
                            cur_key[sn] = k
                    else:
                        redundant.append(f'key={k}')
                m = _extract_meter(ch)
                if m is not None:
                    if any(v != m for v in cur_meter.values()):
                        changed = True
                        for sn in cur_meter:
                            cur_meter[sn] = m
                    else:
                        redundant.append(f'meter={m}')
                for sdef in ch.findall('.//m:staffDef', NS):
                    sn = sdef.attrib['n']
                    cl = _extract_clef(sdef)
                    if cl is not None:
                        if cur_clef.get(sn) != cl:
                            changed = True
                            cur_clef[sn] = cl
                        else:
                            redundant.append(f'staff {sn} clef={cl}')
                    sk = _extract_key(sdef)
                    if sk is not None:
                        if cur_key.get(sn) != sk:
                            changed = True
                            cur_key[sn] = sk
                        else:
                            redundant.append(f'staff {sn} key={sk}')
                    sm = _extract_meter(sdef)
                    if sm is not None:
                        if cur_meter.get(sn) != sm:
                            changed = True
                            cur_meter[sn] = sm
                        else:
                            redundant.append(f'staff {sn} meter={sm}')
                assert changed, f"{work['key']}: empty/no-op <scoreDef {sd_id}>"
                assert not redundant, f"{work['key']}: redundant entries in <scoreDef {sd_id}>: {redundant}"


def test_pisendel_has_no_spurious_cautionary_keysigs_or_clefs():
    """Pisendel stays in 2 sharps throughout: Verovio must emit zero trailing cautionary keySigs."""
    verovio.enableLog(verovio.LOG_OFF)
    tk = verovio.toolkit()
    tk.setOptions({**BASE_OPTS, 'condense': 'none'})
    assert tk.loadFile(str(ROOT / '29_30_instrumentalkonzerte_final/pisendel_violin_concerto_corr.mei'))
    assert tk.getPageCount() == 32
    trailing_keysigs = []
    trailing_clefs = []
    for p in range(1, 33):
        svg_root = ET.fromstring(tk.renderToSVG(p))
        for si, sys_el in enumerate(svg_root.findall(".//s:g[@class='system']", SVG_NS), 1):
            measures = sys_el.findall("./s:g[@class='measure']", SVG_NS)
            assert measures
            # Every staff at system start has 2 sharps.
            for st in measures[0].findall("./s:g[@class='staff']", SVG_NS):
                assert len(st.findall("./s:g[@class='keySig']//s:use", SVG_NS)) == 2, f'p.{p} sys.{si}'
            for st in measures[-1].findall("./s:g[@class='staff']", SVG_NS):
                children = list(st)
                last_layer = max((i for i, c in enumerate(children) if c.attrib.get('class') == 'layer'), default=-1)
                for c in children[last_layer + 1:]:
                    if c.attrib.get('class') == 'keySig':
                        trailing_keysigs.append((p, si))
                    elif c.attrib.get('class') == 'clef':
                        trailing_clefs.append((p, si))
    assert trailing_keysigs == []
    # Only p. 3 sys. 3 (end of Andante) legitimately previews Cemb. II bass clef before Vivace.
    assert trailing_clefs == [(3, 3)]


def test_viewer_mspace_only_condensing_matches_facsimile_staves():
    """Pinning all-mRest staves under condense='auto' hides only <mSpace/> staves while preserving braces & p.17 Allegro."""
    viewer_js = (ROOT / 'site/viewer.js').read_text(encoding='utf-8')
    assert 'function prepareRenderMei' in viewer_js
    assert 'condenseFirstPage' in viewer_js

    ET.register_namespace('', MEI_NS)
    tree = ET.parse(ROOT / '29_30_instrumentalkonzerte_final/pisendel_violin_concerto_corr.mei')
    root = tree.getroot()
    sec = root.find('.//m:body//m:section', NS)
    systems, cur = [], []
    for ch in sec:
        t = ch.tag.split('}')[-1]
        if t in ('pb', 'sb'):
            if cur:
                systems.append(cur)
            cur = []
        elif t == 'measure':
            cur.append(ch)
    if cur:
        systems.append(cur)

    expected_per_sys = []
    for sys_ms in systems:
        vis = 0
        for sn in [str(i) for i in range(1, 12)]:
            tags = {
                c.tag.split('}')[-1]
                for m in sys_ms
                for st in m.findall(f"m:staff[@n='{sn}']", NS)
                for l in st.findall('m:layer', NS)
                for c in l
            }
            if tags != {'mSpace'}:
                vis += 1
            if tags == {'mRest'}:
                st0 = sys_ms[0].find(f"m:staff[@n='{sn}']", NS)
                l_pin = ET.SubElement(st0, f'{{{MEI_NS}}}layer', {'n': '99'})
                ET.SubElement(l_pin, f'{{{MEI_NS}}}note', {'visible': 'false'})
        expected_per_sys.append(vis)

    verovio.enableLog(verovio.LOG_OFF)
    tk = verovio.toolkit()
    tk.setOptions({**BASE_OPTS, 'condense': 'auto', 'condenseFirstPage': True})
    assert tk.loadData(ET.tostring(root, encoding='unicode'))
    assert tk.getPageCount() == 32

    got_per_sys = []
    for p in range(1, 33):
        svg_root = ET.fromstring(tk.renderToSVG(p))
        for sys_el in svg_root.findall(".//s:g[@class='system']", SVG_NS):
            ms = sys_el.findall("./s:g[@class='measure']", SVG_NS)
            got_per_sys.append(len(ms[0].findall("./s:g[@class='staff']", SVG_NS)))
            assert len(sys_el.findall("./s:g[@class='grpSym']", SVG_NS)) > 0
        if p == 17:
            headings = [
                ''.join(el.itertext()).strip()
                for cls in ('tempo', 'dir')
                for el in svg_root.findall(f".//s:g[@class='{cls}']", SVG_NS)
            ]
            assert 'Allegro.' in headings

    assert got_per_sys == expected_per_sys
