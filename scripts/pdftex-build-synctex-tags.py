#!/usr/bin/env python3
"""Relink a trusted existing FastDump build with an experimental SyncTeX object.

Only the copied SyncTeX translation unit is patched and rebuilt. The
reference source, build objects and installed TeX tree remain untouched.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shlex
import shutil
import subprocess as sp
import sys

SCRIPTS = Path(__file__).resolve().parent
SOURCE = Path("texk/web2c/synctexdir/synctex.c")
EXPECTED = "5ec6aba32e095dc364969661984dce4510f12af668bdf77e503f6d075dd86b03"
PATCH = SCRIPTS / "patches/pdftex-synctex-tags-experimental.patch"


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def commands(log, output, source):
    compile_lines = [s for s in log.splitlines()
                     if " -c -o synctexdir/pdftex-synctex.o " in s]
    link_lines = [s for s in log.splitlines()
                  if s.startswith("libtool: link: ") and " -o pdftex " in s]
    if not compile_lines or not link_lines:
        raise ValueError("Missing supported reference compile/link commands")
    marker = " -MT synctexdir/pdftex-synctex.o "
    prefix, sep, _ = compile_lines[-1].partition(marker)
    if not sep:
        raise ValueError("Unsupported SyncTeX compile recipe")
    compile_cmd = shlex.split(prefix)
    link_cmd = shlex.split(link_lines[-1].removeprefix("libtool: link: "))
    if (compile_cmd[0] != "gcc" or link_cmd[0] != "g++" or
            any(a in compile_cmd for a in ("-o", "-c", "-MF")) or
            link_cmd.count("-o") != 1 or link_cmd[link_cmd.index("-o")+1] != "pdftex" or
            link_cmd.count("synctexdir/pdftex-synctex.o") != 1):
        raise ValueError("Unsupported compiler or link recipe")
    compile_cmd += ["-c", "-o", str(output / "synctex.o"), str(source)]
    link_cmd[link_cmd.index("-o")+1] = str(output / "pdftex")
    link_cmd[link_cmd.index("synctexdir/pdftex-synctex.o")] = str(output / "synctex.o")
    return compile_cmd, link_cmd


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path, required=True,
                        help="Trusted completed stock-flag FastDump build directory")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    ref, out = args.reference.resolve(), args.output.resolve()
    if out.exists() or out.is_relative_to(ref) or out.is_relative_to(SCRIPTS.parent):
        parser.error("Use a new output directory outside reference and repository")
    original = ref / "source" / SOURCE
    if sha(original) != EXPECTED:
        raise ValueError("Unsupported upstream SyncTeX source")
    cwd = ref / "build/texk/web2c"
    binary = ref / "bin/pdftex"
    reference_sha = sha(binary)
    object_sha = sha(cwd / "synctexdir/pdftex-synctex.o")
    source = out / SOURCE
    cc, ld = commands((ref / "build.log").read_text(errors="surrogateescape"), out, source)
    source.parent.mkdir(parents=True)
    shutil.copyfile(original, source)
    with PATCH.open("rb") as stream:
        sp.run(["patch", "--batch", "--forward", "--fuzz=0", "-p1"],
               cwd=out, stdin=stream, check=True)
    for name, cmd in (("compile", cc), ("link", ld)):
        with (out / (name + ".log")).open("wb") as stream:
            sp.run(cmd, cwd=cwd, stdout=stream, stderr=sp.STDOUT, check=True)
    if sha(binary) != reference_sha or sha(cwd / "synctexdir/pdftex-synctex.o") != object_sha:
        raise ValueError("Reference artifacts changed")
    result = {"reference_sha256": reference_sha, "reference_object_sha256": object_sha,
              "source_sha256": EXPECTED, "patch_sha256": sha(PATCH),
              "engine_sha256": sha(out / "pdftex"), "compile": cc, "link": ld}
    (out / "build-manifest.json").write_text(json.dumps(result, indent=2) + "\n")
    print(out / "pdftex")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, sp.SubprocessError) as error:
        print(f"SyncTeX tag build: {error}", file=sys.stderr)
        sys.exit(1)
