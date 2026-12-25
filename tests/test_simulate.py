import subprocess
import sys

res = subprocess.run(
    [sys.executable, 'validation/tools/simulate.py', 'generated/design.yml'],
    capture_output=True, text=True,
)
assert res.returncode == 0, res.stdout + res.stderr
assert "0 failed" in res.stdout
assert "17/17 checks passed" in res.stdout
print('ok')
