"""Fetch only the eight public anonymized Nginx samples used in the report.

Requires Git; writes raw inputs OUTSIDE the project by default. Do not publish
the raw records; the dataset contains request paths even though IPs are anonymized.
"""
from pathlib import Path
import argparse
import subprocess

URL = "https://github.com/cdsl-research/website-access-logs-public.git"
COMMIT = "0a6b6a3bf8500e0735b73be6b023b5e8072bfe7e"
DATES = ["20260101000001", "20260102000001", "20260103000006", "20260104000001",
         "20260105000001", "20260106000004", "20260107000002", "20260108000003"]
PATHS = [f"202601/log-backup-{d}/access.doktor.log.1" for d in DATES]


def git(*args, cwd):
    subprocess.run(["git", *args], cwd=cwd, check=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, default=Path("../log-anomaly-real-input"))
    args = p.parse_args()
    out = args.output.resolve()
    if out.exists():
        raise SystemExit(f"Choose an unused output directory: {out}")
    out.mkdir(parents=True)
    src = out / "source"
    src.mkdir()
    git("init", cwd=src)
    git("remote", "add", "origin", URL, cwd=src)
    git("fetch", "--depth=1", "--filter=blob:none", "origin", COMMIT, cwd=src)
    git("sparse-checkout", "init", "--no-cone", cwd=src)
    git("sparse-checkout", "set", "--no-cone", *PATHS, cwd=src)
    git("checkout", "--detach", "FETCH_HEAD", cwd=src)
    for name, paths in [("reference.log", PATHS[:6]), ("target.log", PATHS[6:])]:
        with (out/name).open("wb") as f:
            for path in paths:
                data = (src/path).read_bytes()
                f.write(data)
                if not data.endswith(b"\n"):
                    f.write(b"\n")
    print("Reference:", out / "reference.log")
    print("Target:", out / "target.log")
    print("Real logs are unlabelled; do not interpret unverified alerts as false positives.")


if __name__ == "__main__":
    main()
