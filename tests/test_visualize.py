import os
import subprocess
import sys
import tempfile

tmp = tempfile.mkdtemp()
out = os.path.join(tmp, 'architecture.svg')
res = subprocess.run(
    [sys.executable, 'validation/tools/visualize.py', 'generated/design.yml', '--out', out],
    capture_output=True, text=True,
)
assert res.returncode == 0, res.stdout + res.stderr
with open(out) as fh:
    fresh = fh.read()
with open('docs/images/architecture.svg') as fh:
    committed = fh.read()
assert fresh == committed, 'docs/images/architecture.svg is stale; rerun validation/tools/visualize.py'
print('ok')
