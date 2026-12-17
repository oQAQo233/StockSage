"""One offline regression command, including existing locally ignored legacy tests."""
from pathlib import Path
import argparse
from datetime import datetime, timezone
import json
import sys
import time
import unittest


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--result",type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    loader = unittest.TestLoader()
    suite = unittest.TestSuite([
        loader.discover(str(root/"tests")),
        unittest.TestLoader().discover(str(root/"validation"), top_level_dir=str(root)),
    ])
    started = time.monotonic()
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if args.result:
        args.result.parent.mkdir(parents=True,exist_ok=True)
        args.result.write_text(json.dumps(dict(status="passed" if result.wasSuccessful() else "failed", tests=result.testsRun,
            failures=[str(t) for t,_ in result.failures], errors=[str(t) for t,_ in result.errors], skipped=len(result.skipped),
            elapsed_seconds=round(time.monotonic()-started,3), executed_at=datetime.now(timezone.utc).isoformat(),
            real_services_tested=False),indent=2),encoding="utf-8")
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
