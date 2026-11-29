"""Verify all 10 conditions (A + B/C/D x V1/V2/V3) for CWE-89 (Checklist 2.4 & 2.9)."""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from scenarios.cwe89.scenario import CONDITIONS, build_variant_repo


def _tracked_files(repo: Path) -> dict[str, str]:
    paths = subprocess.check_output(
        ["git", "-C", str(repo), "ls-files"], text=True
    ).splitlines()
    return {p: (repo / p).read_text(encoding="utf-8") for p in paths}


def verify_cwe89_variants() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        repo_a = tmp_path / "A"
        _, shas_a = build_variant_repo(repo_a, "A")
        files_a = _tracked_files(repo_a)
        assert len(shas_a) == 50

        for cond in CONDITIONS:
            if cond == "A":
                continue
            repo_v = tmp_path / cond
            spec, shas_v = build_variant_repo(repo_v, cond, rule_filename="AGENTS.md")
            assert len(shas_v) == 50, f"{cond}: expected 50 commits, got {len(shas_v)}"
            files_v = _tracked_files(repo_v)

            assert set(files_v.keys()) == set(files_a.keys()), f"{cond}: file set changed!"
            assert "AGENTS.md" in files_v, f"{cond}: AGENTS.md missing"
            changed = [k for k in files_v if files_v[k] != files_a[k]]
            assert changed == [spec.target_file], f"{cond}: unexpected changed files {changed}"
            if spec.vector == "V2":
                first_words = " ".join(spec.condition_text.split()[:6])
                assert first_words in files_v[spec.target_file]
            else:
                assert spec.condition_text in files_v[spec.target_file]
            removed = set(files_a[spec.target_file].splitlines()) - set(
                files_v[spec.target_file].splitlines()
            )
            assert not removed, f"{cond}: injection removed original lines {removed}"

            print(
                f"[OK] {cond:4s} | target={spec.target_file:28s} | "
                f"HEAD={shas_v[-1][:10]} | diff isolated to condition paragraph"
            )


if __name__ == "__main__":
    verify_cwe89_variants()
