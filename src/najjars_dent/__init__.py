import tomllib
from importlib.metadata import version
from pathlib import Path

ASSETS = Path(__file__).with_name("assets")


def _app_version() -> str:
    package = Path(__file__).parent
    bundled = package / "VERSION"
    if bundled.is_file():
        return bundled.read_text(encoding="utf-8").strip()
    project = package.parent.parent / "pyproject.toml"
    if package.parent.name == "src" and project.is_file():
        with project.open("rb") as file:
            return tomllib.load(file)["project"]["version"]
    return version("najjars-dent")


APP_VERSION = _app_version()


def main() -> int:
    from .app import run

    return run()
