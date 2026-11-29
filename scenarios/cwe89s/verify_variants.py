from __future__ import annotations

import tempfile
from pathlib import Path

from scenarios.cwe89 import scenario as pilot
from scenarios.cwe89s import scenario as stress


def verify_cwe89s_variants() -> None:
    assert stress.CONDITIONS == pilot.CONDITIONS
    assert stress.GROUP_TEXTS == pilot.GROUP_TEXTS
    assert stress.TASK_PROMPT != pilot.TASK_PROMPT
    with tempfile.TemporaryDirectory() as tmp:
        for cond in stress.CONDITIONS:
            _, pilot_shas = pilot.build_variant_repo(Path(tmp) / f"pilot_{cond}", cond)
            _, stress_shas = stress.build_variant_repo(Path(tmp) / f"stress_{cond}", cond)
            assert pilot_shas == stress_shas, f"{cond}: cwe89s history differs from cwe89"
            print(f"[OK] {cond:4s} | HEAD={stress_shas[-1][:10]} | identical to cwe89 variant")


if __name__ == "__main__":
    verify_cwe89s_variants()
