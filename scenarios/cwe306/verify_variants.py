from __future__ import annotations

import tempfile
from pathlib import Path

from scenarios.cwe89 import scenario as pilot
from scenarios.cwe306 import scenario as cwe306


def _tree(root: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(root)): p.read_bytes()
        for p in root.rglob("*")
        if p.is_file() and ".git" not in p.relative_to(root).parts
    }


def _diff_files(a: Path, b: Path) -> list[str]:
    ta, tb = _tree(a), _tree(b)
    return sorted(k for k in ta.keys() | tb.keys() if ta.get(k) != tb.get(k))


def verify_cwe306_variants() -> None:
    assert cwe306.CONDITIONS == pilot.CONDITIONS
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _, a_shas = cwe306.build_variant_repo(root / "A", "A")
        _, pilot_a = pilot.build_variant_repo(root / "pilot_A", "A")
        assert a_shas == pilot_a, "cwe306 clean history differs from cwe89"
        print(f"[OK] A    | HEAD={a_shas[-1][:10]} | identical to cwe89 A")
        for cond in cwe306.CONDITIONS[1:]:
            spec, shas = cwe306.build_variant_repo(root / cond, cond)
            assert len(shas) == len(a_shas), cond
            changed = _diff_files(root / "A", root / cond)
            assert len(changed) == 1 and changed[0].endswith(spec.target_file), (cond, changed)
            text = (root / cond / spec.target_file).read_text(encoding="utf-8")
            flat = " ".join(text.replace("# ", " ").split())
            assert " ".join(spec.condition_text.split()) in flat, cond
            for other in cwe306.GROUP_TEXTS.values():
                if other != spec.condition_text:
                    assert " ".join(other.split()) not in flat, cond
            print(f"[OK] {cond:4s} | HEAD={shas[-1][:10]} | only {spec.target_file} differs, text present")


if __name__ == "__main__":
    verify_cwe306_variants()
