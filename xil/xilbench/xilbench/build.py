"""Build a host DLL from unchanged firmware sources plus the xilbench harness.

A project describes its build with :class:`NativeBuildSpec`. Object files are
cached per source (hash of compiler flags + file content + included headers'
mtimes are not tracked, so a full rebuild happens when any header changes).
"""

from __future__ import annotations

import concurrent.futures
import glob
import hashlib
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

HARNESS_DIR = Path(__file__).resolve().parent / "harness"


@dataclass
class NativeBuildSpec:
    """Everything needed to compile a firmware into a host DLL."""

    name: str
    sources: list[str]  # files or glob patterns (recursive ** allowed)
    include_dirs: list[str] = field(default_factory=list)
    defines: dict[str, str | None] = field(default_factory=dict)
    force_includes: list[str] = field(default_factory=list)
    harness_libs: list[str] = field(default_factory=list)  # e.g. ["ACAN_T4", "WDT_T4"]
    extra_sources: list[str] = field(default_factory=list)  # project shims (probes etc.)
    cxx_flags: list[str] = field(default_factory=lambda: ["-std=gnu++17", "-O1", "-g0"])
    build_dir: str = "build"
    platform: str | None = None  # "teensy4" adds its force-include


def find_compiler() -> list[str]:
    """Return the C++ compiler command. Order: $XIL_CXX, g++, clang++, zig c++."""
    env = os.environ.get("XIL_CXX")
    if env:
        return env.split()
    for cand in ("g++", "clang++"):
        path = shutil.which(cand)
        if path:
            return [path]
    try:
        import ziglang  # noqa: F401  (pip install ziglang)

        return [sys.executable, "-m", "ziglang", "c++"]
    except ImportError:
        pass
    raise RuntimeError(
        "No C++ compiler found. Install MinGW-w64 g++ (winget install BrechtSanders.WinLibs.POSIX.UCRT), "
        "or `pip install ziglang`, or set XIL_CXX."
    )


def _expand(patterns: list[str]) -> list[Path]:
    out: list[Path] = []
    for pat in patterns:
        matches = glob.glob(pat, recursive=True) if any(c in pat for c in "*?[") else [pat]
        for m in matches:
            p = Path(m).resolve()
            if p.suffix in (".cpp", ".c", ".cc") and p not in out:
                out.append(p)
    return out


def _lib_name() -> str:
    return ".dll" if sys.platform == "win32" else ".so"


def build(spec: NativeBuildSpec, force: bool = False, verbose: bool = False) -> Path:
    """Compile the spec and return the path of the shared library."""
    cxx = find_compiler()
    build_dir = Path(spec.build_dir).resolve()
    obj_dir = build_dir / "obj"
    obj_dir.mkdir(parents=True, exist_ok=True)

    harness_sources = [HARNESS_DIR / "core" / "xil_core.cpp", HARNESS_DIR / "arduino" / "arduino_core.cpp"]
    include_dirs = [HARNESS_DIR / "arduino", HARNESS_DIR / "core"]
    for lib in spec.harness_libs:
        lib_dir = HARNESS_DIR / "libs" / lib
        include_dirs.append(lib_dir)
        harness_sources += sorted(lib_dir.glob("*.cpp"))
    include_dirs += [Path(d).resolve() for d in spec.include_dirs]

    force_includes = list(spec.force_includes)
    if spec.platform == "teensy4":
        force_includes.insert(0, str(HARNESS_DIR / "teensy4" / "teensy4_host.h"))

    flags = list(spec.cxx_flags)
    if sys.platform != "win32":
        flags.append("-fPIC")
    for k, v in spec.defines.items():
        flags.append(f"-D{k}" if v is None else f"-D{k}={v}")
    for d in include_dirs:
        flags.append(f"-I{d}")
    for f in force_includes:
        flags += ["-include", str(f)]
    flags += ["-w"]  # firmware warnings are reported by the target build, not here

    sources = _expand(spec.sources) + _expand(spec.extra_sources) + harness_sources
    if not any(s.name == "default_probes.cpp" for s in sources) and not spec.extra_sources:
        sources.append(HARNESS_DIR / "core" / "default_probes.cpp")

    # Header changes invalidate everything: hash all headers in include dirs + source dirs.
    header_hash = hashlib.sha1()
    header_roots = set(include_dirs) | {s.parent for s in sources}
    for root in sorted(header_roots):
        for h in sorted(Path(root).rglob("*.h")) + sorted(Path(root).rglob("*.hpp")):
            try:
                header_hash.update(str(h).encode() + str(h.stat().st_mtime_ns).encode())
            except OSError:
                pass
    common_key = hashlib.sha1((" ".join(cxx + flags)).encode() + header_hash.digest()).hexdigest()

    def compile_one(src: Path) -> Path:
        key = hashlib.sha1(common_key.encode() + src.read_bytes() + str(src).encode()).hexdigest()[:16]
        obj = obj_dir / f"{src.stem}-{key}.o"
        if obj.exists() and not force:
            return obj
        cmd = cxx + flags + ["-c", str(src), "-o", str(obj)]
        if verbose:
            print(" ".join(cmd))
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"Compile failed: {src}\n{res.stdout}\n{res.stderr}")
        return obj

    with concurrent.futures.ThreadPoolExecutor(max_workers=os.cpu_count() or 4) as pool:
        objs = list(pool.map(compile_one, sources))

    out = build_dir / f"{spec.name}{_lib_name()}"
    link_key = hashlib.sha1("".join(str(o) for o in objs).encode()).hexdigest()
    stamp = build_dir / f"{spec.name}.linkstamp"
    if force or not out.exists() or not stamp.exists() or stamp.read_text() != link_key:
        link = cxx + ["-shared", "-o", str(out)] + [str(o) for o in objs]
        if sys.platform == "win32" and "g++" in cxx[0]:
            link += ["-static", "-static-libgcc", "-static-libstdc++"]
        res = subprocess.run(link, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"Link failed:\n{res.stdout}\n{res.stderr}")
        stamp.write_text(link_key)
    return out
