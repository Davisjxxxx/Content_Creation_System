# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec for the Avatar V2 Linux desktop app (onedir).
import os

from PyInstaller.utils.hooks import collect_submodules

hiddenimports = collect_submodules("webview") + ["bottle", "proxy_tools"]

a = Analysis(
    [os.path.join(SPECPATH, "desktop_entry.py")],
    pathex=[os.path.dirname(SPECPATH)],
    binaries=[],
    datas=[
        (os.path.join(os.path.dirname(SPECPATH), "avatar_v2", "ui", "index.html"), "avatar_v2/ui"),
        (os.path.join(os.path.dirname(SPECPATH), "avatar_v2", "data", "prompt_libraries.json"), "avatar_v2/data"),
        (os.path.join(os.path.dirname(SPECPATH), "avatar_v2", "sdk_client.py"), "avatar_v2"),
        (os.path.join(os.path.dirname(SPECPATH), "workflows", "animatediff_sd15_api.json"), "workflows"),
        (os.path.join(os.path.dirname(SPECPATH), "workflows", "animatediff_sdxl_api.json"), "workflows"),
        (os.path.join(os.path.dirname(SPECPATH), "workflows", "wan22_i2v_14b_gguf_api.json"), "workflows"),
        (os.path.join(os.path.dirname(SPECPATH), "workflows", "wan22_i2v_5b_turbo_gguf_api.json"), "workflows"),
        *[
            (os.path.join(os.path.dirname(SPECPATH), "assets", "icons", f"avatar_v2_{size}.png"), "assets/icons")
            for size in (16, 24, 32, 48, 64, 128, 256, 512)
        ],
    ],
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter", "pkg_resources", "setuptools"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="AvatarV2",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="AvatarV2",
)
