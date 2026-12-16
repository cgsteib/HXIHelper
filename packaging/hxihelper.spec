# PyInstaller build for Windows:  pyinstaller --noconfirm packaging/hxihelper.spec
# Produces dist/HXIHelper/HXIHelper.exe plus its _internal folder (one-folder build,
# which starts faster than a single-file exe and is what the installer packs).
from pathlib import Path

root = Path(SPECPATH).parent  # noqa: F821 - provided by PyInstaller
web = root / "hxihelper" / "web"

a = Analysis(  # noqa: F821
    [str(root / "packaging" / "launcher.py")],
    pathex=[str(root)],
    datas=[(str(web / "templates"), "hxihelper/web/templates"),
           (str(web / "static"), "hxihelper/web/static")],
    hiddenimports=["pystray._win32"],
    excludes=["tkinter", "pytest"],
)
pyz = PYZ(a.pure)  # noqa: F821
exe = EXE(  # noqa: F821
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="HXIHelper",
    console=False,
    icon=str(web / "static" / "icon.ico"),
)
coll = COLLECT(exe, a.binaries, a.datas, name="HXIHelper")  # noqa: F821
