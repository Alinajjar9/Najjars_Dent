import sys
import tomllib
from pathlib import Path

root = Path(SPECPATH)
source = root / "src"
package = source / "najjars_dent"

version_info = None
if sys.platform == "win32":
    from packaging.version import Version
    from PyInstaller.utils.win32 import versioninfo

    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    version = Version(project["project"]["version"])
    windows_version = (version.major, version.minor, version.micro, 0)
    version_info = versioninfo.VSVersionInfo(
        versioninfo.FixedFileInfo(filevers=windows_version, prodvers=windows_version),
        [
            versioninfo.StringFileInfo(
                [
                    versioninfo.StringTable(
                        "040904B0",
                        [
                            versioninfo.StringStruct("FileDescription", "Najjar Dent"),
                            versioninfo.StringStruct("FileVersion", str(version)),
                            versioninfo.StringStruct("ProductName", "Najjar Dent"),
                            versioninfo.StringStruct("ProductVersion", str(version)),
                        ],
                    )
                ]
            ),
            versioninfo.VarFileInfo([versioninfo.VarStruct("Translation", [1033, 1200])]),
        ],
    )

analysis = Analysis(
    [str(package / "__main__.py")],
    pathex=[str(source)],
    datas=[(str(package / "assets"), "najjars_dent/assets")],
)
archive = PYZ(analysis.pure)
executable = EXE(
    archive,
    analysis.scripts,
    [],
    exclude_binaries=True,
    name="NajjarDent",
    console=False,
    upx=False,
    version=version_info,
)
COLLECT(
    executable,
    analysis.binaries,
    analysis.datas,
    upx=False,
    name="NajjarDent",
)
