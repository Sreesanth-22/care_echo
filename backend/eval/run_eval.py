"""Accuracy test for the live draft: transcript -> extracted fields -> form.

Feeds each test consultation through the real draft pipeline
(continuous_draft_service: same prompt, parser, template rules and formulary
drug correction as the app) in live-sized steps, then scores the finished form
against the expected values. No database is needed; nothing is written.

Run from the backend folder:

    python -m eval.run_eval --providers groq,medgemma
    python -m eval.run_eval --providers medgemma --cases 01,09 --step 3

Results go to eval/results/: one JSON file per run and a report.md comparing
the providers side by side.
"""

import argparse
import asyncio
import csv
import json
import sys
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from services import continuous_draft_service as cds  # noqa: E402
from services import template_service, llm_service  # noqa: E402
from eval.scoring import score_case  # noqa: E402
from services import term_service  # noqa: E402

ROLE_ORDER = ("nurse", "junior_doctor", "senior_doctor")
ROLE_UPPER = {"nurse": "NURSE", "junior_doctor": "JUNIOR_DOCTOR", "senior_doctor": "SENIOR_DOCTOR"}


def load_cases(selected: list[str] | None, include_local: bool = False) -> list[dict]:
    cases = []
    paths = sorted((HERE / "cases").glob("*.json"))
    if include_local:
        paths += sorted((HERE / "cases_local").glob("*.json"))
    for path in paths:
        case = json.loads(path.read_text(encoding="utf-8"))
        if selected and not any(case["id"].startswith(s) for s in selected):
            continue
        cases.append(case)
    return cases


def load_formulary(path: Path | None) -> list[dict]:
    for candidate in [path, BACKEND.parent / "formulary_drugs.csv", BACKEND / "data" / "formulary_drugs.csv"]:
        if candidate and Path(candidate).exists():
            with open(candidate, encoding="utf-8-sig", newline="") as f:
                return [{"drug_name": r["drug_name"], "chemical_name": r.get("chemical_name") or ""}
                        for r in csv.DictReader(f) if r.get("drug_name")]
    print("! formulary_drugs.csv not found: drug names will not be corrected", file=sys.stderr)
    return []


class _MemoryDB:
    """Stands in for the database session: one process, one note, no other writers."""
    def refresh(self, obj, with_for_update=False):
        pass

    def commit(self):
        pass


def _new_note():
    return SimpleNamespace(
        id="eval-note", field_values={}, jr_field_values={}, locked_fields=[], source_map={},
        ambiguities={}, session_ids=[], approvals={}, draft_progress={},
    )


async def run_case(case: dict, provider: str, formulary: list, step: int, calls: list) -> dict:
    note = _new_note()
    session = SimpleNamespace(id=f"eval-{case['id']}", uhid="EVAL", template_id=case["template_id"],
                              nurse_transcript=[], junior_transcript=[], transcript=[], created_at=None)
    db = _MemoryDB()
    cycles = incomplete = 0
    started = time.perf_counter()

    with patch.object(cds.note_service, "get_or_create_note_for_session", return_value=note), \
         patch.object(cds.drug_service, "get_formulary_drugs", return_value=formulary):
        for role in ROLE_ORDER:
            lines = case["transcripts"].get(role) or []
            if not lines:
                continue
            attr = {"nurse": "nurse_transcript", "junior_doctor": "junior_transcript"}.get(role, "transcript")
            # Live speech arrives a few lines per draft cycle; a cycle that
            # reports it is behind gets another pass, as the app does.
            for upto in list(range(step, len(lines), step)) + [len(lines)]:
                setattr(session, attr, lines[:upto])
                for _ in range(4):
                    res = await cds.generate_continuous_draft(db, session, role)
                    cycles += 1
                    if res.get("draft_status") == "incomplete":
                        incomplete += 1
                    if not res.get("draft_behind"):
                        break

    template = template_service.load_template(case["template_id"])
    roles = {r for r in ROLE_ORDER if case["transcripts"].get(r)}
    fields = {}
    for r in roles:
        for f in template_service.fields_for_role(template, ROLE_UPPER[r]):
            fields[f["key"]] = f
    result = score_case(case, note.field_values, fields, roles)
    chips = term_service.chips_for_values(note.field_values, template)
    found = {c["term"] for cs in chips.values() for c in cs if c["status"] == "matched"}
    expected_terms = case.get("expected_terms") or []
    result["terms"] = {
        "expected": len(expected_terms),
        "recognised": sum(1 for t in expected_terms if t in found),
        "missing": [t for t in expected_terms if t not in found],
        "unclear": [c["span"] for cs in chips.values() for c in cs if c["status"] == "ambiguous"],
    }
    result.update({
        "id": case["id"], "title": case["title"], "provider": provider,
        "cycles": cycles, "failed_cycles": incomplete,
        "seconds": round(time.perf_counter() - started, 1),
        "ambiguities": note.ambiguities,
        "field_values": note.field_values,
    })
    return result


async def run_provider(provider: str, cases: list, formulary: list, step: int) -> dict:
    original = llm_service.generate
    calls = []

    async def timed_generate(system, user, **kw):
        kw["provider_name"] = provider
        t0 = time.perf_counter()
        try:
            out = await original(system, user, **kw)
            calls.append({"seconds": time.perf_counter() - t0, "ok": True, "chars": len(user)})
            return out
        except Exception:
            calls.append({"seconds": time.perf_counter() - t0, "ok": False, "chars": len(user)})
            raise

    results = []
    with patch.object(cds.llm_service, "generate", timed_generate):
        for case in cases:
            print(f"[{provider}] {case['id']} ...", flush=True)
            try:
                r = await run_case(case, provider, formulary, step, calls)
            except Exception as e:  # one broken case must not end the run
                r = {"id": case["id"], "title": case["title"], "provider": provider, "error": f"{type(e).__name__}: {e}"}
            results.append(r)
            if "error" in r:
                print(f"    error: {r['error']}")
            else:
                print(f"    accuracy {r['accuracy']:.0%}, hallucinated {len(r['hallucinated_fields'])}, "
                      f"{r['cycles']} cycles in {r['seconds']}s")

    secs = sorted(c["seconds"] for c in calls)
    ok = [r for r in results if "error" not in r]
    return {
        "provider": provider,
        "summary": {
            "cases": len(results),
            "errors": len(results) - len(ok),
            "accuracy": round(sum(r["accuracy"] for r in ok) / max(1, len(ok)), 3),
            "fields_exact": sum(r["fields_exact"] for r in ok),
            "fields_expected": sum(r["fields_expected"] for r in ok),
            "hallucinated_fields": sum(len(r["hallucinated_fields"]) for r in ok),
            "extra_items": sum(r["extra_items"] for r in ok),
            "medication_score": round(
                sum(r["medication_score"] for r in ok if r.get("medication_score") is not None)
                / max(1, sum(1 for r in ok if r.get("medication_score") is not None)), 3),
            "llm_calls": len(calls),
            "llm_failures": sum(1 for c in calls if not c["ok"]),
            "failed_cycles": sum(r["failed_cycles"] for r in ok),
            "terms_recognised": sum(r["terms"]["recognised"] for r in ok),
            "terms_expected": sum(r["terms"]["expected"] for r in ok),
            "unclear_terms": sum(len(r["terms"]["unclear"]) for r in ok),
            "median_call_sec": round(secs[len(secs) // 2], 1) if secs else None,
            "p90_call_sec": round(secs[int(len(secs) * 0.9)], 1) if secs else None,
        },
        "cases": results,
    }


def _pct(v):
    return "–" if v is None else f"{v:.0%}"


def write_report(runs: list[dict], path: Path) -> None:
    names = [r["provider"] for r in runs]
    s = {r["provider"]: r["summary"] for r in runs}
    out = [f"# CareEcho draft accuracy — {datetime.now():%Y-%m-%d %H:%M}", ""]
    out += ["| | " + " | ".join(names) + " |", "|---|" + "---|" * len(names)]
    rows = [
        ("Field accuracy", lambda x: _pct(x["accuracy"])),
        ("Fields fully right", lambda x: f"{x['fields_exact']} / {x['fields_expected']}"),
        ("Medication accuracy", lambda x: _pct(x["medication_score"])),
        ("Fields filled that nobody said", lambda x: str(x["hallucinated_fields"])),
        ("Extra drugs / tests / options", lambda x: str(x["extra_items"])),
        ("Key terms recognised (green chips)", lambda x: f"{x['terms_recognised']} / {x['terms_expected']}"),
        ("Unclear terms the doctor must pick", lambda x: str(x["unclear_terms"])),
        ("Draft cycles that failed", lambda x: f"{x['failed_cycles']} (of {x['llm_calls']} calls)"),
        ("Median time per draft update", lambda x: f"{x['median_call_sec']} s"),
        ("Slowest 10% of updates", lambda x: f"{x['p90_call_sec']} s"),
        ("Cases that crashed", lambda x: str(x["errors"])),
    ]
    for label, fn in rows:
        out.append(f"| {label} | " + " | ".join(fn(s[n]) for n in names) + " |")
    out += ["", "The live app redrafts every 30 seconds, so an update slower than that falls behind.", ""]
    out += ["## Per case", "", "| Case | " + " | ".join(names) + " |", "|---|" + "---|" * len(names)]
    by_case = {}
    for r in runs:
        for c in r["cases"]:
            by_case.setdefault(c["id"], {})[r["provider"]] = c
    for cid, per in by_case.items():
        cells = []
        for n in names:
            c = per.get(n)
            if not c:
                cells.append("–")
            elif "error" in c:
                cells.append("error")
            else:
                h = len(c["hallucinated_fields"])
                cells.append(f"{_pct(c['accuracy'])}" + (f", {h} invented" if h else ""))
        out.append(f"| {cid} | " + " | ".join(cells) + " |")
    out += ["", "## What went wrong", ""]
    for r in runs:
        out.append(f"### {r['provider']}")
        for c in r["cases"]:
            if "error" in c:
                out.append(f"- **{c['id']}**: crashed: {c['error']}")
                continue
            problems = []
            for key, f in c["fields"].items():
                if f["score"] is None:
                    problems.append(f"`{key}` filled but never said: {json.dumps(f['value'], ensure_ascii=False)[:80]}")
                elif f["score"] < 0.999:
                    problems.append(f"`{key}` {f['score']:.0%}: " + "; ".join(f["notes"])[:160])
            t = c.get("terms") or {}
            if t.get("missing"):
                problems.append("terms not recognised: " + ", ".join(t["missing"]))
            if t.get("unclear"):
                problems.append("unclear terms raised: " + ", ".join(f"“{u}”" for u in t["unclear"]))
            if problems:
                out.append(f"- **{c['id']}**")
                out += [f"  - {p}" for p in problems]
        out.append("")
    path.write_text("\n".join(out), encoding="utf-8")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--providers", default="groq", help="comma-separated: groq, medgemma")
    ap.add_argument("--cases", default="", help="comma-separated case id prefixes, e.g. 01,09")
    ap.add_argument("--step", type=int, default=4, help="transcript lines per draft cycle (default 4)")
    ap.add_argument("--formulary", type=Path, default=None, help="path to formulary_drugs.csv")
    ap.add_argument("--include-local", action="store_true",
                    help="also run real signed visits exported by eval.export_signed")
    ap.add_argument("--out", type=Path, default=HERE / "results")
    args = ap.parse_args(argv)

    cases = load_cases([c.strip() for c in args.cases.split(",") if c.strip()], args.include_local)
    if not cases:
        sys.exit("No cases matched.")
    formulary = load_formulary(args.formulary)
    args.out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M")

    runs = []
    for provider in [p.strip() for p in args.providers.split(",") if p.strip()]:
        run = asyncio.run(run_provider(provider, cases, formulary, args.step))
        (args.out / f"{stamp}_{provider}.json").write_text(
            json.dumps(run, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
        runs.append(run)
    report = args.out / f"{stamp}_report.md"
    write_report(runs, report)
    print(f"\nReport: {report}")
    return runs


if __name__ == "__main__":
    main()
