from pathlib import Path

ASSETS = Path(__file__).with_name("assets")


def main() -> int:
    from .app import run

    return run()
