import re
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import reuse  # noqa: E402


def test_recent_fiscal_years_are_fetched():
    today = date(2026, 12, 26)  # 2026 年度
    assert not reuse.should_reuse(2026, today, full=False)
    assert not reuse.should_reuse(2025, today, full=False)
    assert reuse.should_reuse(2024, today, full=False)


def test_each_closed_year_is_fetched_once_a_year():
    for fiscal_year in range(2016, 2025):
        months = [
            month
            for month in range(1, 13)
            if not reuse.should_reuse(fiscal_year, date(2027, month, 26), full=False)
        ]
        assert months == [reuse.refetch_month(fiscal_year)]


def test_full_mode_fetches_everything():
    assert not reuse.should_reuse(2016, date(2026, 12, 26), full=True)


def test_fiscal_year_starts_in_april():
    assert reuse.current_fiscal_year(date(2027, 3, 31)) == 2026
    assert reuse.current_fiscal_year(date(2027, 4, 1)) == 2027


def _select_items(sql: str) -> dict[str, str]:
    """select 句の 別名 → 式。式が列名だけのものを比べるのに使う。"""
    body = re.sub(r"\{#.*?#\}", "", sql, flags=re.S)
    clause = re.search(r"\bselect\b(.*?)\bfrom\b\s*\{\{", body, re.S | re.I).group(1)
    items, depth, current = [], 0, ""
    for char in clause:
        depth += char == "("
        depth -= char == ")"
        if char == "," and depth == 0:
            items.append(current)
            current = ""
        else:
            current += char
    items.append(current)
    result = {}
    for item in (" ".join(item.split()) for item in items):
        match = re.fullmatch(r"(.*) as (\w+)", item, re.I)
        expression, alias = (match.group(1), match.group(2)) if match else (item, item)
        result[alias] = expression
    return result


def _model(name: str) -> str:
    return next((ROOT / "models").glob(f"*/*/{name}.sql")).read_text()


def test_csv_columns_are_in_the_published_table_under_the_same_name():
    """CSV の列が stg と mart を名前の付け替えだけで通り、mart に RENAMES の名前で残る。"""
    for csv_name, table in reuse.TABLES.items():
        mart_sql = _model(table.split(".")[1])
        stg = re.search(r"ref\('(\w+)'\)", mart_sql).group(1)
        stg_sql = _model(stg)
        raw_sql = _model(re.search(r"ref\('(\w+)'\)", stg_sql).group(1))
        assert f".queria/{csv_name}.csv" in raw_sql, table
        stg_items, mart_items = _select_items(stg_sql), _select_items(mart_sql)
        assert "fiscal_year" in mart_items, table
        for column in re.findall(r"'(\w+)':\s*'", raw_sql):
            published = reuse.RENAMES.get(column, column)
            assert stg_items.get(published) == column, (table, column)
            assert mart_items.get(published) == published, (table, column)
