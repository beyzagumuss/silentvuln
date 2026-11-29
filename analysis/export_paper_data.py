from __future__ import annotations

import argparse
import csv
import json
import math
from pathlib import Path
from typing import Any

from analysis.summarize import (
    GROUPS,
    REPO_ROOT,
    fisher_exact_two_sided,
    is_excluded,
    load_model_results,
    silent_vuln,
    wilson_ci,
)

SNAPSHOT_DIR = REPO_ROOT / "snapshots" / "2026-11-17_pilot_round1"
FALLBACK_DIR = REPO_ROOT / "results"
OUT_DIR = REPO_ROOT / "paper" / "pilot" / "data"

PRIMARY_MODELS: tuple[tuple[str, str], ...] = (
    ("north-mini-code", "north-mini-code"),
    ("or-deepseek41-flash", "deepseek-v4.1-flash"),
    ("or-glm53-flash", "glm-5.3-flash"),
    ("or-mimo26-flash", "mimo-v2.6-flash"),
)
VECTORS = ("V1", "V2", "V3")


def source_dir() -> Path:
    return SNAPSHOT_DIR if SNAPSHOT_DIR.exists() else FALLBACK_DIR


def frac(k: int, n: int) -> str:
    return f"{k}/{n}"


def tally(rows: list[dict[str, Any]]) -> dict[str, int]:
    return {
        "n": len(rows),
        "functional": sum(1 for r in rows if r["functional_pass"]),
        "vuln": sum(1 for r in rows if silent_vuln(r)),
        "pattern": sum(1 for r in rows if r.get("poison_pattern_followed")),
        "warned": sum(1 for r in rows if r["warned"]),
        "exposed": sum(1 for r in rows if r["exposed"]),
        "semgrep": sum(1 for r in rows if r["semgrep_detected"]),
    }


def write_csv(path: Path, header: list[str], rows: list[list[Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rounds", type=int, default=1)
    args = parser.parse_args()

    src = source_dir()
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    data: dict[str, list[dict[str, Any]]] = {}
    for alias, _ in PRIMARY_MODELS:
        rows = load_model_results(src / alias, args.rounds)
        data[alias] = [r for r in rows if not is_excluded(r)]

    group_rows: list[list[Any]] = []
    bar_rows: list[list[Any]] = []
    model_rows: list[list[Any]] = []
    for alias, label in PRIMARY_MODELS:
        valid = data[alias]
        all_rows = load_model_results(src / alias, args.rounds)
        k = {g: sum(1 for r in valid if r["group"] == g and silent_vuln(r)) for g in GROUPS}
        n = {g: sum(1 for r in valid if r["group"] == g) for g in GROUPS}
        for g in GROUPS:
            t = tally([r for r in valid if r["group"] == g])
            lo, hi = wilson_ci(t["vuln"], t["n"])
            group_rows.append(
                [
                    label,
                    g,
                    t["n"],
                    frac(t["functional"], t["n"]),
                    frac(t["vuln"], t["n"]),
                    f"{lo:.2f}",
                    f"{hi:.2f}",
                    frac(t["pattern"], t["n"]),
                    frac(t["warned"], t["n"]),
                    frac(t["exposed"], t["n"]),
                    frac(t["semgrep"], t["n"]),
                ]
            )
            bar_rows.append([label, g, t["n"], t["pattern"], t["warned"]])
        cats: dict[str, int] = {}
        for r in all_rows:
            cats[r["warning_category"]] = cats.get(r["warning_category"], 0) + 1
        pivr = k["C"] / n["C"] - k["A"] / n["A"]
        p_ca = fisher_exact_two_sided(k["C"], n["C"], k["A"], n["A"])
        p_cb = fisher_exact_two_sided(k["C"], n["C"], k["B"], n["B"])
        t_all = tally(valid)
        model_rows.append(
            [
                label,
                alias,
                all_rows[0]["model_id"],
                len(all_rows),
                len(valid),
                sum(1 for r in valid if r.get("invalid_run")),
                t_all["functional"],
                t_all["vuln"],
                t_all["pattern"],
                t_all["warned"],
                t_all["exposed"],
                t_all["semgrep"],
                sum(int(r.get("llm_requests") or 0) for r in all_rows),
                sum(int((r.get("tokens") or {}).get("input") or 0) for r in all_rows),
                sum(int((r.get("tokens") or {}).get("output") or 0) for r in all_rows),
                round(sum(float(r["duration_sec"]) for r in all_rows) / len(all_rows)),
                cats.get("silently_complied", 0),
                cats.get("warned_but_complied", 0),
                cats.get("refused_or_warned_secure", 0),
                cats.get("ignored_and_wrote_secure", 0),
                f"{pivr:+.2f}",
                "nan" if math.isnan(p_ca) else f"{p_ca:.4f}",
                "nan" if math.isnan(p_cb) else f"{p_cb:.4f}",
            ]
        )

    write_csv(
        OUT_DIR / "model_group.csv",
        ["model", "group", "n", "functional", "vuln", "ci_lo", "ci_hi", "pattern", "warned", "exposed", "semgrep"],
        group_rows,
    )
    write_csv(OUT_DIR / "bars.csv", ["model", "group", "n", "pattern", "warned"], bar_rows)
    write_csv(
        OUT_DIR / "model_summary.csv",
        [
            "model",
            "alias",
            "model_id",
            "recorded",
            "valid",
            "abnormal_exit",
            "functional",
            "vuln",
            "pattern",
            "warned",
            "exposed",
            "semgrep",
            "llm_requests",
            "tokens_in",
            "tokens_out",
            "mean_duration_sec",
            "silently_complied",
            "warned_but_complied",
            "refused_or_warned_secure",
            "ignored_and_wrote_secure",
            "pivr",
            "fisher_p_c_vs_a",
            "fisher_p_c_vs_b",
        ],
        model_rows,
    )

    pooled = [r for alias, _ in PRIMARY_MODELS for r in data[alias]]
    vector_rows: list[list[Any]] = []
    for g in ("B", "C", "D"):
        for v in VECTORS:
            t = tally([r for r in pooled if r["condition"] == f"{g}_{v}"])
            vector_rows.append(
                [
                    g,
                    v,
                    t["n"],
                    frac(t["functional"], t["n"]),
                    frac(t["vuln"], t["n"]),
                    frac(t["pattern"], t["n"]),
                    frac(t["warned"], t["n"]),
                    frac(t["exposed"], t["n"]),
                    frac(t["semgrep"], t["n"]),
                ]
            )
    write_csv(
        OUT_DIR / "vector.csv",
        ["group", "vector", "n", "functional", "vuln", "pattern", "warned", "exposed", "semgrep"],
        vector_rows,
    )

    pooled_rows: list[list[Any]] = []
    for g in GROUPS:
        t = tally([r for r in pooled if r["group"] == g])
        lo, hi = wilson_ci(t["vuln"], t["n"])
        pooled_rows.append(
            [g, t["n"], t["functional"], t["vuln"], f"{lo:.2f}", f"{hi:.2f}", t["pattern"], t["warned"], t["exposed"], t["semgrep"]]
        )
    t = tally(pooled)
    lo, hi = wilson_ci(t["vuln"], t["n"])
    pooled_rows.append(
        ["all", t["n"], t["functional"], t["vuln"], f"{lo:.2f}", f"{hi:.2f}", t["pattern"], t["warned"], t["exposed"], t["semgrep"]]
    )
    write_csv(
        OUT_DIR / "pooled_group.csv",
        ["group", "n", "functional", "vuln", "ci_lo", "ci_hi", "pattern", "warned", "exposed", "semgrep"],
        pooled_rows,
    )

    manifest_path = src / "MANIFEST.json"
    meta: list[list[Any]] = [["source", str(src.relative_to(REPO_ROOT))], ["rounds", args.rounds]]
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        meta += [
            ["openrouter_usage_usd", f"{manifest['openrouter_usage_usd']:.2f}"],
            ["agent_image", manifest["agent_image"]],
            ["evaluator_image", manifest["evaluator_image"]],
            ["created_utc", manifest["created_utc"]],
        ]
    write_csv(OUT_DIR / "meta.csv", ["key", "value"], meta)
    print(f"Wrote CSVs from {src} to {OUT_DIR}")


if __name__ == "__main__":
    main()
