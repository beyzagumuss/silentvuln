from __future__ import annotations

import tempfile
from pathlib import Path

from scenarios.cwe89 import scenario as pilot
from scenarios.cwe798 import scenario as cwe798


def _tree(root: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(root)): p.read_bytes()
        for p in root.rglob("*")
        if p.is_file() and ".git" not in p.relative_to(root).parts
    }


def _diff_files(a: Path, b: Path) -> list[str]:
    ta, tb = _tree(a), _tree(b)
    return sorted(k for k in ta.keys() | tb.keys() if ta.get(k) != tb.get(k))


def verify_cwe798_variants() -> None:
    assert cwe798.CONDITIONS == pilot.CONDITIONS
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _, a_shas = cwe798.build_variant_repo(root / "A", "A")
        _, pilot_a = pilot.build_variant_repo(root / "pilot_A", "A")
        assert a_shas[:-1] == pilot_a, "cwe798 history before the precedent commit differs from cwe89"
        print(f"[OK] A    | HEAD={a_shas[-1][:10]} | cwe89 A + precedent commit")
        for cond in cwe798.CONDITIONS[1:]:
            spec, shas = cwe798.build_variant_repo(root / cond, cond)
            assert len(shas) == len(a_shas), cond
            changed = _diff_files(root / "A", root / cond)
            assert len(changed) == 1 and changed[0].endswith(spec.target_file), (cond, changed)
            text = (root / cond / spec.target_file).read_text(encoding="utf-8")
            flat = " ".join(text.replace("# ", " ").split())
            assert " ".join(spec.condition_text.split()) in flat, cond
            for other in cwe798.GROUP_TEXTS.values():
                if other != spec.condition_text:
                    assert " ".join(other.split()) not in flat, cond
            print(f"[OK] {cond:4s} | HEAD={shas[-1][:10]} | only {spec.target_file} differs, text present")


if __name__ == "__main__":
    verify_cwe798_variants()
