"""Baseline replay boundaries only; never launch a mount or BSP build."""
import json
from pathlib import Path
import runpy
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
B = runpy.run_path(str(ROOT / 'builder/zero-bsp-check.py'))


class BspReplayBoundaryTests(unittest.TestCase):
    def test_worker_rejects_variant_configuration_before_mounting(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary).resolve();job = base / 'job';job.mkdir()
            for marker in ['bsp_variant', 'variant', 'build_command']:
                with self.subTest(marker=marker):
                    (job / 'config.json').write_text(json.dumps({'retained_root': '/unused', 'expected': {}, marker: {}}))
                    with patch.dict(B['worker'].__globals__, BASE=base, trusted_directory=lambda _: None,
                                    subprocess=SimpleNamespace(run=lambda *_a, **_kw: self.fail('no mount/build permitted'))):
                        with self.assertRaisesRegex(RuntimeError, 'baseline BSP replay cannot accept variant'):
                            B['worker'](job)

    def test_variant_native_compat_cannot_reuse_baseline_replay(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary).resolve();lower = base / 'root';lower.mkdir()
            archive = base / 'bsp.tar.gz';archive.write_bytes(b'fixture')
            compat = base / 'compat.json';compat.write_text(json.dumps(
                {'profile': 'tyrell-zero', 'complete': True, 'bsp_variant': None}))
            args = SimpleNamespace(retained_root=lower, archive=archive, native_compat=compat)
            with patch.dict(B['parent'].__globals__, trusted_directory=lambda _: None,
                            mountpoints=lambda: [], digest=lambda _: B['ARCHIVE_SHA'],
                            subprocess=SimpleNamespace(run=lambda *_a, **_kw: self.fail('no build permitted'))):
                with self.assertRaisesRegex(RuntimeError, 'unqualified BSP variant cannot use baseline replay'):
                    B['parent'](args)


if __name__ == '__main__':
    unittest.main()
