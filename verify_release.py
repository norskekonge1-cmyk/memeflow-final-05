#!/usr/bin/env python3
"""Offline integrity and replay checks. Compare the ZIP digest separately for authenticity."""
from pathlib import Path
import hashlib
import json
import re
import stat
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
INDEX = "PUBLIC_FILE_LIST.json"
MISSION = "MF-TEAM-LEAD-FINAL-05"
CHECKS = []


def check(name, result):
    CHECKS.append({"check": name, "pass": bool(result)})
    if not result:
        raise ValueError(name)


def run(*args):
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", *args],
        cwd=ROOT, capture_output=True, encoding="utf-8", timeout=45,
    )
    check("exit zero: " + " ".join(args), result.returncode == 0)
    return result


def observed(directory):
    for p in directory.iterdir():
        if p == ROOT / ".git":
            continue
        mode = p.lstat()
        if p.is_symlink() or getattr(mode, "st_file_attributes", 0) & 0x400:
            raise ValueError("unexpected linked entry")
        if stat.S_ISDIR(mode.st_mode):
            yield from observed(p)
        elif stat.S_ISREG(mode.st_mode):
            yield p.relative_to(ROOT).as_posix()
        else:
            raise ValueError("unexpected entry type")


def verify():
    paths = set(observed(ROOT))
    check("manifest present", INDEX in paths)
    document = json.loads((ROOT / INDEX).read_text(encoding="utf-8"))
    check("release identity", document["schema"] == "memeflow.final05.file_list.v1"
          and document["mission"] == MISSION and document["self_exclusions"] == [INDEX])
    rows = document["payload_files"]
    names = [row["path"] for row in rows]
    check("exact file set", set(names) == paths - {INDEX}
          and len(names) == len(set(n.casefold() for n in names)))
    for row in rows:
        name = row["path"]
        blob = (ROOT / name).read_bytes()
        check("size and SHA-256: " + name, len(blob) == row["bytes"]
              and hashlib.sha256(blob).hexdigest() == row["sha256"])
    screenshots = [n for n in names if n.startswith("screenshots/") and n.endswith(".png")]
    check("screenshots", 2 <= len(screenshots) <= 4)
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for shot in screenshots:
        head = (ROOT / shot).read_bytes()[:24]
        check("linked 1600x900 PNG: " + shot, head[:8] == b"\x89PNG\r\n\x1a\n"
              and struct.unpack(">II", head[16:24]) == (1600, 900) and shot in readme)
    env = (ROOT / ".env.example").read_text(encoding="utf-8")
    check("keyless example", [s for s in env.splitlines() if s and not s.startswith("#")]
          == ["COINGECKO_API_KEY="])
    proof = json.loads((ROOT / "evidence/PUBLIC_SOURCE_PROOF.json").read_text(encoding="utf-8"))
    check("independent observation boundary",
          proof["scope"] == "INDEPENDENT_PUBLIC_SOURCE_PROOF_NOT_CANDIDATE_EXECUTION"
          and all(proof[key]["http"] == 200 for key in ("cg", "gt", "rpc")))
    check("source identity and missing fields",
          proof["rpc"]["slot"] == 481339954 and proof["pool"] == proof["rpc"]["request"]["params"][0]
          and proof["gt"]["both_mint_ids_match"] is True and proof["gt"]["source_price_time"] is None
          and proof["gt"]["pool_fee_percentage"] is None and proof["base_mint"] in readme
          and proof["pool"] in readme and proof["base_mint"] in proof["cg"]["url"])
    live = json.loads((ROOT / "evidence/LIVE_RUN.json").read_text(encoding="utf-8"))
    runtime = {"run.py", "memeflow.py", "product/cg_crosscheck.py", "product/pool_screen.py",
               "product/screener_rule.py", "EXPECTED_FRESH_RUN.txt", "evidence/matched_slot.json",
               "synthetic_controls.json", "synthetic_universe.json"}
    actual = {row["path"]: row["sha256"] for row in rows if row["path"] in runtime}
    check("9 frozen execution files match delivered bytes", set(actual) == runtime
          and len(live["files"]) == 9 and actual == {i["path"]: i["sha256"] for i in live["files"]}
          and all(i["bytes"] == (ROOT / i["path"]).stat().st_size for i in live["files"]))
    facts = live["observed"]
    check("executed live receipt distinct from source check",
          live["scope"] == "ACTUAL_EXECUTION_OF_PINNED_FINAL05_CODE"
          and live["status"] == "LIVE_READ_ONLY_OK" and live["exit_code"] == 0
          and "live_status=OK" in live["stdout"] and facts["solana_slot"] == 481343873
          and facts["commitment"] == "finalized" and facts["price_as_of"] is None
          and facts["blocktime"] is None)
    check("no live decision improvement claimed",
          facts["with_reference"] == facts["without_reference"] == "NOT-ELIGIBLE"
          and facts["class_changed"] is False and facts["economic_edge_proven"] is False
          and facts["current_quote"] is False and facts["current_selection"] == "NOT_EMITTED")
    fresh = run("run.py").stdout
    check("exact deterministic replay", fresh == (ROOT / "EXPECTED_FRESH_RUN.txt").read_text(encoding="utf-8"))
    check("historical boundary", all(label in fresh for label in (
        "NO_SELECTION_DELTA", "economic_edge_proven=false", "network_requests=0",
        "UNIVERSE_SELECTION WITHHELD", "current_selection=NOT_EMITTED")))
    check("no missing-as-zero", all(label in fresh for label in (
        "REFUSED_IDENTITY", "REFUSED_FIELD", "measured-zero", "decided=3 unresolved=2")))
    paired = run("memeflow.py", "demo", "--ablation").stdout
    check("one of seven fictional pairs changes class", paired.count("class_changed=true") == 1
          and paired.count("class_changed=false") == 6 and "decision-relevant=SYN-DISAGREE" in paired)
    for script, count in (("test_memeflow.py", 18), ("test_final.py", 6)):
        report = run(script).stderr
        check(f"{count} tests: {script}", re.search(fr"Ran {count} tests in ", report)
              and report.rstrip().endswith("OK"))


if __name__ == "__main__":
    success = False
    try:
        verify()
        success = True
    except Exception as error:
        if not CHECKS or CHECKS[-1]["pass"]:
            CHECKS.append({"check": "verification interrupted: " + type(error).__name__, "pass": False})
    passed = sum(row["pass"] for row in CHECKS)
    print(json.dumps({"schema": "memeflow.final05.verification.v1", "mission": MISSION,
                      "live_endpoint_called": False, "all_pass": success, "checks": CHECKS,
                      "checks_passed": passed, "checks_failed": len(CHECKS) - passed}, indent=2))
    raise SystemExit(0 if success else 3)
