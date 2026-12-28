# PyInstaller recipe for the desktop app. Build it from the project folder with:
#   uv run --group build --extra desktop --extra snmp pyinstaller packaging/netmonlt.spec
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

root = Path(SPECPATH).parent
sys.path.insert(0, str(root / "src"))
from netmonlt.desktop_icon import draw  # noqa: E402

icon = Path(workpath) / "netmonlt.ico"
icon.parent.mkdir(parents=True, exist_ok=True)
draw(256).save(icon, sizes=[(n, n) for n in (16, 24, 32, 48, 64, 128, 256)])

entry = Path(workpath) / "netmonlt_app.py"
entry.write_text("from netmonlt.desktop import main\n\nraise SystemExit(main())\n")

analysis = Analysis(
    [str(entry)],
    pathex=[str(root / "src")],
    datas=collect_data_files("netmonlt"),  # pages, scripts, styles and the demo inventory
    # Imported only when needed, so PyInstaller cannot see them by itself.
    hiddenimports=[
        "netmonlt.wifi_wlanapi", "netmonlt.snmp_pysnmp", *collect_submodules("keyring.backends"),
        *collect_submodules("uvicorn"), "pystray._win32" if sys.platform == "win32" else "pystray",
    ],
    excludes=["tkinter", "pytest"],
)
exe = EXE(
    PYZ(analysis.pure),
    analysis.scripts,
    analysis.binaries,
    analysis.datas,
    name="NetMonLT",
    icon=str(icon),
    console=False,  # no terminal window
    upx=False,  # compressed programs are more often mistaken for malware
)
