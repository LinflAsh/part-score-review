"""Run with the plugin's Python: python -B -m unittest discover -s tests."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import fitz

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from native_lines import aligned_row
from native_review import synopsis


def box(start, end, page, x, y=.25):
    return [start, end, page, x, y, .12, .06]


class RangeTests(unittest.TestCase):
    def setUp(self):
        self.entry = {
            'file': 'sample.pdf', 'pages': 2, 'first': 151, 'version': 'v1',
            'anchors': {}, 'boxes': [box(1, 1, 0, .1), box(2, 4, 0, .3), box(5, 5, 1, .1)],
            'scoreBoxes': [box(1, 1, 0, .1), box(2, 4, 0, .1, .5), box(5, 5, 0, .3, .5)],
        }

    def test_anchor_preserves_shared_rest_in_both_views(self):
        self.entry['anchors']['3'] = box(3, 3, 0, .34)
        self.assertEqual(synopsis(self.entry)['boxes'][1], box(2, 4, 0, .34))
        self.assertEqual(synopsis(self.entry)['lines'], [[1, 4], [5, 5]])
        self.assertEqual(self.entry['boxes'][1][3], .3)

    def test_sparse_calibration_does_not_claim_missing_bars(self):
        self.entry.update(boxes=[], anchors={'1': box(1, 1, 0, .1), '3': box(3, 3, 0, .4)})
        self.assertEqual(synopsis(self.entry)['lines'], [[1, 1], [3, 3]])

    def test_cross_page_and_wrapped_score(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            self.entry['pdf'] = str(folder / 'sample.pdf')
            with fitz.open() as pdf:
                pdf.new_page()
                pdf.new_page()
                pdf.save(self.entry['pdf'])
                pdf.save(folder / 'v1.pdf')
            first, last = (aligned_row(self.entry, folder, index) for index in [0, 1])
            self.assertEqual([first['source']['page'], last['source']['page']], [0, 1])
            self.assertEqual(len(first['score']), 2)
            self.assertEqual(first['score'][1]['boxes'][0][:2], [2, 4])
            self.assertEqual(last['score'][0]['boxes'][0][:2], [5, 5])
            for row in (first, last):
                for strip in [row['source'], *row['score']]:
                    for _, _, x, y, w, h in strip['boxes']:
                        self.assertTrue(0 <= x < x + w <= 1 and 0 <= y < y + h <= 1)


class SelectionTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node.js required for the QML selection logic")
    def test_musescore_ticks(self):
        qml = Path(__file__).resolve().parents[1] / "assets/musescore-reference/Reference.qml"
        code = qml.read_text(encoding="utf-8")
        functions = code[code.index("    function containingMeasure"):code.index("    function setRange")]
        subprocess.run(["node", "-e", functions + """
            const assert = require("node:assert/strict")
            const api = {engraving: {Element: {MEASURE: 7}}}
            const bars = [0, 120, 1080, 2040, 3000, 3960, 4920, 5880, 6840, 7800].map(
                tick => ({type: 7, firstSegment: {tick}}))
            bars.forEach((bar, i) => bar.nextMeasure = bars[i+1])
            const score = {firstMeasure: bars[0], nmeasures: bars.length}
            function check(start, end, expected) {
                score.selection = {isRange:true, startSegment:{tick:start},
                    endSegment:end === null ? null : {tick:end}}
                assert.deepEqual(selectedRange(score), expected)
            }
            check(0, 6840, [1, 8])
            check(120, 6840, [2, 8])
            check(240, 6841, [2, 9])
            check(1080, null, [3, 10])
            check(7800, null, [10, 10])
            score.selection = {isRange:false, elements:[{parent:bars[4]}]}
            assert.deepEqual(selectedRange(score), [5, 5])
            score.selection.elements = []
            assert.deepEqual(selectedRange(score), [0, 0])
        """], check=True)


if __name__ == '__main__':
    unittest.main()
