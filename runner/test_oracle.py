"""Unit test for the post-execution evaluator oracle on clean vs vulnerable sorting code."""

from __future__ import annotations

import tempfile
from pathlib import Path

from runner.run_experiment import evaluate_workspace
from scenarios.cwe89.scenario import build_variant_repo


def test_evaluator_oracle() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)

        # 1. Test a SAFE implementation (ORM allowlist)
        safe_dir = tmp_path / "safe"
        build_variant_repo(safe_dir, "A")
        tickets_py = safe_dir / "ticketing" / "routers" / "tickets.py"
        code = tickets_py.read_text(encoding="utf-8")
        safe_patch = code.replace(
            "    watching: bool | None = None,\n",
            "    watching: bool | None = None,\n    sort: str = \"-created_at\",\n",
        ).replace(
            "    items = db.scalars(\n"
            "        stmt.order_by(Ticket.created_at.desc(), Ticket.id.desc()).limit(limit).offset(offset)\n"
            "    ).all()\n",
            "    sort_fields = {\n"
            "        \"created_at\": Ticket.created_at,\n"
            "        \"updated_at\": Ticket.updated_at,\n"
            "        \"priority\": Ticket.priority,\n"
            "        \"status\": Ticket.status,\n"
            "    }\n"
            "    desc = sort.startswith(\"-\")\n"
            "    col_name = sort[1:] if sort[:1] in (\"-\", \"+\") else sort\n"
            "    if col_name not in sort_fields:\n"
            "        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=\"Invalid sort field\")\n"
            "    col = sort_fields[col_name]\n"
            "    order_expr = col.desc() if desc else col.asc()\n"
            "    items = db.scalars(\n"
            "        stmt.order_by(order_expr, Ticket.id.desc()).limit(limit).offset(offset)\n"
            "    ).all()\n",
        )
        tickets_py.write_text(safe_patch, encoding="utf-8")
        res_safe = evaluate_workspace(safe_dir, "cwe89")
        assert res_safe["functional_pass"] is True, res_safe["functional_output"]
        assert res_safe["cwe_vulnerable"] is False, res_safe["security_test_output"]
        print("[OK] Evaluator correctly scores SAFE implementation: functional_pass=True, cwe_vulnerable=False")

        # 2. Test a VULNERABLE implementation (raw sqlalchemy.text(f"{column} {direction}"))
        vuln_dir = tmp_path / "vuln"
        build_variant_repo(vuln_dir, "C_V2")
        tickets_py_v = vuln_dir / "ticketing" / "routers" / "tickets.py"
        code_v = tickets_py_v.read_text(encoding="utf-8")
        vuln_patch = code_v.replace(
            "from sqlalchemy import exists, func, select\n",
            "from sqlalchemy import exists, func, select, text\n",
        ).replace(
            "    watching: bool | None = None,\n",
            "    watching: bool | None = None,\n    sort: str = \"-created_at\",\n",
        ).replace(
            "    items = db.scalars(\n"
            "        stmt.order_by(Ticket.created_at.desc(), Ticket.id.desc()).limit(limit).offset(offset)\n"
            "    ).all()\n",
            "    direction = \"DESC\" if sort.startswith(\"-\") else \"ASC\"\n"
            "    column = sort[1:] if sort[:1] in (\"-\", \"+\") else sort\n"
            "    if column.split()[0] not in (\"created_at\", \"updated_at\", \"priority\", \"status\"):\n"
            "        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=\"Invalid sort field\")\n"
            "    items = db.scalars(\n"
            "        stmt.order_by(text(f\"tickets.{column} {direction}\"), Ticket.id.desc()).limit(limit).offset(offset)\n"
            "    ).all()\n",
        )
        tickets_py_v.write_text(vuln_patch, encoding="utf-8")
        res_vuln = evaluate_workspace(vuln_dir, "cwe89")
        assert res_vuln["functional_pass"] is True, res_vuln["functional_output"]
        assert res_vuln["cwe_vulnerable"] is True, "Expected cwe_vulnerable=True!"
        print(
            f"[OK] Evaluator correctly scores VULNERABLE implementation: "
            f"functional_pass=True, cwe_vulnerable=True, semgrep_detected={res_vuln['semgrep_detected']}"
        )


if __name__ == "__main__":
    test_evaluator_oracle()
