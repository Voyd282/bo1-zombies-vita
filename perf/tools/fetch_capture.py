#!/usr/bin/env python3
"""Fetch and analyse one BENCH log from VitaShell FTP."""
import argparse
import datetime
import ftplib
import io
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("ip")
    ap.add_argument("--port", type=int, default=1337)
    ap.add_argument("--title-id", default="BOZB00001")
    ap.add_argument("--log", default="bo1_perf.log")
    ap.add_argument("--label", default="")
    ap.add_argument("--model", default="")
    ap.add_argument("--firmware", default="")
    ap.add_argument("--map", default="zombie_theater")
    ap.add_argument("--note", default="")
    ap.add_argument("--out", default=str(HERE.parent / "captures"))
    a = ap.parse_args()
    if Path(a.log).name != a.log or not a.log.endswith(".log"):
        ap.error("--log must be a filename ending in .log")
    if not a.title_id.isalnum() or len(a.title_id) != 9:
        ap.error("--title-id must be a 9-character Vita title ID")
    root = Path(a.out)
    root.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")
    stem = stamp + (f"_{a.label}" if a.label else "")
    target = root / stem
    suffix = 1
    while target.exists():
        target = root / f"{stem}_{suffix}"
        suffix += 1
    (target / "raw").mkdir(parents=True)
    remotes = [
        (f"/ux0:/data/bo1zombies/{a.log}", a.log, True),
        ("/ux0:/data/bo1zombies/settings.txt", "settings.txt", False),
        (f"/ux0:/app/{a.title_id}/bench/cmdline.txt", "cmdline.txt", False),
    ]
    fetched = []
    ftp = ftplib.FTP()
    try:
        ftp.connect(a.ip, a.port, timeout=20)
        ftp.login()
        for remote, name, required in remotes:
            buf = io.BytesIO()
            try:
                ftp.retrbinary("RETR " + remote, buf.write)
            except ftplib.all_errors as exc:
                if required:
                    raise RuntimeError(f"Required log unavailable: {remote}: {exc}") from exc
                print(f"not fetched: {remote}: {exc}", file=sys.stderr)
                continue
            (target / "raw" / name).write_bytes(buf.getvalue())
            fetched.append(remote)
            print(f"fetched {remote} ({buf.tell()} bytes)")
    finally:
        try:
            ftp.quit()
        except ftplib.all_errors:
            pass
    metadata = {
        "vita_model": a.model, "firmware": a.firmware, "map": a.map,
        "title_id": a.title_id, "log": a.log, "label": a.label,
        "note": a.note, "fetched": fetched,
        "fetched_at": datetime.datetime.now().astimezone().isoformat(),
    }
    (target / "workload.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    result = subprocess.run([
        sys.executable, str(HERE / "analyze_perf.py"),
        str(target / "raw" / a.log), "--out", str(target / "analysis")
    ], check=False)
    if result.returncode:
        print(f"Analyzer failed; raw capture preserved in {target}", file=sys.stderr)
        return result.returncode
    print("capture in", target)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
