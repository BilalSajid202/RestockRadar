from typing import Set

import sqlglot
from sqlglot import exp

from src.shelfwatcher.ai.schemas import SQLValidationResult
from src.shelfwatcher.config import settings

ALLOWED_TABLES: Set[str] = {
    "stores",
    "cameras",
    "shelves",
    "shelf_zones",
    "skus",
    "frames",
    "detections",
    "shelf_snapshots",
    "shelf_events",
    "alerts",
    "tickets",
    "model_registry",
    "scheduled_rechecks",
    "v_shelf_status",
    "v_sku",
    "v_snapshots",
    "v_events",
}

FORBIDDEN_COLUMNS: Set[str] = {
    "password_hash",
    "url_enc",
    "path",
    "annotated_path",
    "artifact_path",
    "class_map_path",
    "sha256",
}

# Tables that carry no store-specific data; every other table requires a :store_id filter.
STORE_NEUTRAL_TABLES: Set[str] = {"skus", "v_sku", "model_registry"}

FORBIDDEN_FUNCTIONS: Set[str] = {
    "pg_sleep",
    "pg_read_file",
    "pg_read_binary_file",
    "pg_ls_dir",
    "pg_stat_file",
    "dblink",
    "lo_import",
    "lo_export",
    "inet_server_addr",
}


def validate_sql(sql: str, max_rows: int | None = None, dialect: str = "postgres") -> SQLValidationResult:
    """
    Validate LLM-generated SQL using AST parsing (sqlglot):
    - Single SELECT statement only (no INSERT/UPDATE/DELETE/DROP/ALTER/TRUNCATE/etc.)
    - Only allowlisted tables and non-sensitive columns; no `SELECT *` (which would bypass the
      column restrictions), except inside COUNT(*)
    - Store isolation: queries over store-scoped tables must reference the :store_id parameter
    - No dangerous PostgreSQL system functions or catalog access
    - Enforces a row LIMIT <= max_rows
    The sanitized SQL is rendered for `dialect` (postgres or sqlite).
    """
    if not sql or not sql.strip():
        return SQLValidationResult(valid=False, reason="Empty SQL query.")

    cleaned = sql.strip().rstrip(";").strip()
    limit_cap = max_rows or settings.sql_max_rows

    try:
        statements = sqlglot.parse(cleaned, read="postgres")
    except Exception as exc:
        return SQLValidationResult(valid=False, reason=f"SQL parse error: {exc}")

    if len(statements) != 1 or statements[0] is None:
        return SQLValidationResult(valid=False, reason="Only a single SELECT statement is allowed.")

    ast = statements[0]
    if not isinstance(ast, (exp.Select, exp.Union)):
        return SQLValidationResult(
            valid=False,
            reason=f"Write or DDL operation '{type(ast).__name__}' is forbidden; only SELECT is allowed.",
        )

    # Reject SELECT ... INTO
    if ast.find(exp.Into) is not None:
        return SQLValidationResult(valid=False, reason="SELECT INTO is forbidden.")

    # Reject any write/command sub-nodes
    for forbidden_node in (
        exp.Insert,
        exp.Update,
        exp.Delete,
        exp.Drop,
        exp.Alter,
        exp.Create,
        exp.Command,
    ):
        if ast.find(forbidden_node) is not None:
            return SQLValidationResult(
                valid=False,
                reason=f"Forbidden SQL operation detected: {forbidden_node.__name__}.",
            )

    # Check CTE names so CTE aliases aren't flagged as unknown tables
    cte_names: Set[str] = set()
    for cte in ast.find_all(exp.CTE):
        alias = cte.alias_or_name
        if alias:
            cte_names.add(alias.lower())

    tables_referenced: Set[str] = set()
    for tbl in ast.find_all(exp.Table):
        schema_name = (tbl.db or "").lower()
        tbl_name = (tbl.name or "").lower()
        if schema_name in ("pg_catalog", "information_schema"):
            return SQLValidationResult(
                valid=False,
                reason=f"Access to system schema '{schema_name}' is forbidden.",
            )
        if tbl_name in cte_names:
            continue
        if tbl_name not in ALLOWED_TABLES:
            return SQLValidationResult(
                valid=False,
                reason=f"Table '{tbl_name}' is not in the read-only allowlist.",
            )
        tables_referenced.add(tbl_name)

    for star in ast.find_all(exp.Star):
        if not isinstance(star.parent, exp.Count):
            return SQLValidationResult(
                valid=False,
                reason="SELECT * is not allowed; list the columns explicitly.",
            )

    store_scoped = tables_referenced - STORE_NEUTRAL_TABLES
    placeholders = {(p.name or "").lower() for p in ast.find_all(exp.Placeholder)}
    if store_scoped and "store_id" not in placeholders:
        return SQLValidationResult(
            valid=False,
            reason="Queries over store data must filter by the :store_id parameter.",
        )

    for col in ast.find_all(exp.Column):
        col_name = (col.name or "").lower()
        if col_name in FORBIDDEN_COLUMNS:
            return SQLValidationResult(
                valid=False,
                reason=f"Column '{col_name}' is restricted.",
            )

    for fn in ast.find_all(exp.Anonymous, exp.Func):
        fn_name = (fn.name or "").lower()
        if fn_name in FORBIDDEN_FUNCTIONS:
            return SQLValidationResult(
                valid=False,
                reason=f"Function '{fn_name}' is forbidden.",
            )

    # Enforce LIMIT cap
    existing_limit = ast.args.get("limit")
    if existing_limit is None:
        ast = ast.limit(limit_cap)
    else:
        try:
            limit_expr = existing_limit.expression
            if isinstance(limit_expr, exp.Literal) and limit_expr.is_int:
                if int(limit_expr.this) > limit_cap:
                    ast = ast.limit(limit_cap)
        except Exception:
            ast = ast.limit(limit_cap)

    sanitized_sql = ast.sql(dialect="sqlite" if dialect == "sqlite" else "postgres")
    return SQLValidationResult(
        valid=True,
        sanitized_sql=sanitized_sql,
        tables_referenced=sorted(tables_referenced),
    )
