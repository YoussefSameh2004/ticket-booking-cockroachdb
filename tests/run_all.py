"""Run the whole reliability test suite."""
import subprocess
import sys
from pathlib import Path

here = Path(__file__).parent
failed = []
for script in ("test_concurrency.py", "test_retry_idempotency.py", "failure_test.py"):
    print(f"\n=== {script} ===", flush=True)
    if subprocess.run([sys.executable, str(here / script)]).returncode:
        failed.append(script)
print("\nResults are in tests/results/")
print("Scripts with failures:", ", ".join(failed) or "none")
sys.exit(1 if failed else 0)
