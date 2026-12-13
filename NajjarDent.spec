import sys
import tomllib
from pathlib import Path

root = Path(SPECPATH)
source = root / "src"
package = source / "najjars_dent"

project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
app_version = project["project"]["version"]
version_file = Path(workpath) / "VERSION"
version_file.write_text(app_version, encoding="utf-8")

version_info = None
if sys.platform == "win32":
    from packaging.version import Version
    from PyInstaller.utils.win32 import versioninfo

    version = Version(app_version)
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
    datas=[
        (str(package / "assets"), "najjars_dent/assets"),
        (str(version_file), "najjars_dent"),
    ],
)
archive = PYZ(analysis.pure)
EXE(
    archive,
    analysis.scripts,
    analysis.binaries,
    analysis.datas,
    [],
    name="NajjarDent",
    icon=str(package / "assets" / "tooth.png") if sys.platform == "win32" else None,
    console=False,
    upx=False,
    version=version_info,
)
