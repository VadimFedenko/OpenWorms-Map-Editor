from hashlib import sha256
import json
from pathlib import Path
from shutil import which
from subprocess import run
import sys
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "core"))

from maps import generate_mask
from map_converter.land_shape import W, H


@unittest.skipUnless(which("node"), "Node.js is needed to check the browser generator")
class BrowserGenerationTests(unittest.TestCase):
    def test_templates_match_classic_masks_at_both_resolutions(self):
        thumbnail_width, thumbnail_height = 152, 55
        x = np.arange(thumbnail_width) * W // thumbnail_width
        y = np.arange(thumbnail_height) * H // thumbnail_height
        cases = [dict(land_seed=seed, cavern_flag=cavern, style=style)
                 for seed in (0, 10200, 324508639, 0x7FFFFFFF, 0x80000000, 0xFFFFFFFF)
                 for cavern in (0, 1) for style in range(4)]
        script = """
            import { createHash } from 'node:crypto';
            import { readFileSync } from 'node:fs';
            const source = readFileSync('web/land-shape.js').toString('base64');
            const { landMask } = await import('data:text/javascript;base64,' + source);
            const { cases, width, height } = JSON.parse(readFileSync(0, 'utf8'));
            const hash = mask => createHash('sha256').update(mask).digest('hex');
            console.log(JSON.stringify(cases.map(info => [
              hash(landMask(info)), hash(landMask(info, width, height)),
            ])));
        """
        response = run(["node", "--input-type=module", "-e", script], cwd=ROOT, check=True,
                       capture_output=True, text=True, timeout=30,
                       input=json.dumps(dict(cases=cases, width=thumbnail_width, height=thumbnail_height)))
        results = json.loads(response.stdout)
        for info, (full_hash, thumbnail_hash) in zip(cases, results, strict=True):
            with self.subTest(**info):
                full = generate_mask(info)
                pixels = np.unpackbits(np.frombuffer(full, np.uint8).reshape(H, -1), axis=1)
                thumbnail = np.packbits(pixels[np.ix_(y, x)], axis=1).tobytes()
                self.assertEqual(full_hash, sha256(full).hexdigest())
                self.assertEqual(thumbnail_hash, sha256(thumbnail).hexdigest())
