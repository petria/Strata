import shutil
import subprocess
import unittest
from pathlib import Path


@unittest.skipUnless(shutil.which('node'), 'node is required')
class TimingBrowserLogicTests(unittest.TestCase):
    def test_timing_visualizations(self):
        result = subprocess.run(['node', str(Path(__file__).with_suffix('.js'))],
                                text=True, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
