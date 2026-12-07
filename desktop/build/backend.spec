# PyInstaller specification for the native Python desktop sidecar.

from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules, copy_metadata

project_root = Path(SPEC).resolve().parents[2]

datas = [
    (
        str(project_root / "src" / "wecanfindintern" / "db" / "schemas"),
        "wecanfindintern/db/schemas",
    ),
]
binaries = []
hiddenimports = []

for package in ("ctranslate2", "faster_whisper", "onnxruntime"):
    package_datas, package_binaries, package_hiddenimports = collect_all(package)
    datas += package_datas
    binaries += package_binaries
    hiddenimports += package_hiddenimports

# LangGraph ships namespace packages (langgraph.checkpoint.*) and its checkpoint
# serializer re-imports state types by module path, so static analysis alone
# misses modules that only load when a paused workflow resumes.
for package in ("langgraph", "wecanfindintern"):
    hiddenimports += collect_submodules(
        package, filter=lambda name: ".tests" not in name and not name.endswith(".conftest")
    )
for distribution in (
    "langgraph",
    "langgraph-checkpoint",
    "langgraph-checkpoint-sqlite",
    "langchain-core",
):
    datas += copy_metadata(distribution)

# Location normalization reads the GeoNames city index at runtime.
datas += collect_data_files("geonamescache")

analysis = Analysis(
    [str(project_root / "src" / "wecanfindintern" / "desktop" / "server.py")],
    pathex=[str(project_root), str(project_root / "src")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    noarchive=False,
)
# The upstream PyInstaller hook bundles ~100 MB of discovery documents for
# hundreds of unrelated Google APIs. This app's Gemini file client fetches its
# own v1beta discovery document and does not read that cache.
analysis.datas = [
    entry
    for entry in analysis.datas
    if not entry[0].startswith("googleapiclient/discovery_cache/documents/")
]
pyz = PYZ(analysis.pure)
exe = EXE(
    pyz,
    analysis.scripts,
    [],
    exclude_binaries=True,
    name="wecanfindintern-backend",
    console=True,
)
bundle = COLLECT(
    exe,
    analysis.binaries,
    analysis.datas,
    strip=False,
    upx=False,
    name="wecanfindintern-backend",
)
