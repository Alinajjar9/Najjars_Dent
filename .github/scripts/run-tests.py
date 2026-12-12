"""Run the project's unittest suite and summarize it on the Actions run page."""

import os
import unittest
from pathlib import Path


def main() -> int:
    suite = unittest.defaultTestLoader.discover("tests")
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    passed = result.wasSuccessful() and result.testsRun > 0

    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(summary).open("a", encoding="utf-8") as report:
            print("## Tests passed\n" if passed else "## Tests failed\n", file=report)
            print("| Tests run | Failures | Errors | Skipped |", file=report)
            print("| ---: | ---: | ---: | ---: |", file=report)
            print(
                f"| {result.testsRun} | {len(result.failures)} | "
                f"{len(result.errors)} | {len(result.skipped)} |\n",
                file=report,
            )
            if not result.testsRun:
                print("No tests ran. Check the discovery log.", file=report)
            for test, _ in result.failures + result.errors:
                print(f"- Failed — `{test.id()}`", file=report)
            for test in result.unexpectedSuccesses:
                print(f"- Unexpected success — `{test.id()}`", file=report)
            for test, reason in result.skipped:
                print(f"- Skipped — `{test.id()}` ({reason})", file=report)

    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
