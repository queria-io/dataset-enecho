"""閉じた年度の電力調査統計を、公開中のバージョンから読み直す。

資源エネルギー庁のサイトはほぼ全ファイルで WAF の challenge を返し、1 ファイルの取得に
5 分ほど待つ。電力調査統計は統計表ごと・年度ごとに 1 ファイルで、1 回のビルドで 90 件を超えて
取得するため、取得だけで約 4 時間かかり、GitHub Actions の実行時間の上限（6 時間）に近い。
年度が 1 つ増えるたびに 10 件ほど増える。

そこで、年度が閉じてから 2 年たった年度（REUSE_AFTER_YEARS）は取り直さず、公開中のバージョン
（FDL_WORKING）の mart の行を CSV の行に戻して使う。同じファイル名のまま中身が差し替わる訂正を
拾うため、各年度は年に 1 回、年度ごとに決まった月（refetch_month）に取り直す。
SYNC_MODE が full の実行は、すべての年度を取り直す。

FDL_WORKING が無い実行、公開中のバージョンに表や列が無いとき、その年度の行が無いときは取得する。
"""

import logging
import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

logger = logging.getLogger("pipelines")

# 年度が閉じてから何年たてば取り直さないか。前年度分は翌年度にも直ることがあるので 2 年
REUSE_AFTER_YEARS = 2

# CSV の名前 → 公開している mart の表。CSV の列は、RENAMES のほかは同じ名前で mart にある。
# 単位を換えて載せている自家用発電所等実績（power_captive_halfyear）は戻せないので入れない
TABLES = {
    "power_demand": "electric_power.power_demand_by_prefecture_monthly",
    "power_generation": "electric_power.power_generation_by_prefecture_monthly",
    "power_demand_operator": "electric_power.power_demand_by_operator_monthly",
    "power_generation_operator": "electric_power.power_generation_by_operator_monthly",
    "power_demand_municipality": "electric_power.power_demand_by_municipality_monthly",
    "reverse_power_flow_municipality": "electric_power.reverse_power_flow_by_municipality_monthly",
    "power_plants": "electric_power.power_plants_by_prefecture_monthly",
    "power_thermal_fuel": "electric_power.power_thermal_fuel_by_type_monthly",
    "power_plants_operator": "electric_power.power_plants_by_operator_monthly",
    "power_plants_captive": "electric_power.captive_power_plants_by_area",
    "power_generation_captive": "electric_power.captive_power_generation_by_area_monthly",
}

# stg で付け替えている列名（CSV の列 → mart の列）
RENAMES = {
    "pref_code": "prefecture_code",
    "pref_name": "prefecture",
    "municipality_name": "city_and_county",
}

JST = timezone(timedelta(hours=9))

_connection = None


def current_fiscal_year(today: date) -> int:
    return today.year if today.month >= 4 else today.year - 1


def refetch_month(fiscal_year: int) -> int:
    """閉じた年度を取り直す月。年度ごとにずらし、1 回の実行で取り直す年度を 1 つほどにする。"""
    return fiscal_year % 12 + 1


def should_reuse(fiscal_year: int, today: date, full: bool) -> bool:
    if full:
        return False
    if fiscal_year > current_fiscal_year(today) - REUSE_AFTER_YEARS:
        return False
    return today.month != refetch_month(fiscal_year)


def _connect():
    """公開中のバージョンを previous として開く。FDL_WORKING が無ければ None。"""
    global _connection
    if _connection is not None:
        return _connection
    working = os.environ.get("FDL_WORKING")
    if not working:
        return None
    import sys

    import duckdb

    sys.path.append(str(Path(__file__).parent / "shared" / "scripts"))
    import fdl_read

    con = duckdb.connect(
        config={"custom_user_agent": os.environ.get("QUERIA_USER_AGENT", "")}
    )
    con.execute(
        "INSTALL ducklake; LOAD ducklake; INSTALL sqlite; LOAD sqlite; INSTALL httpfs; LOAD httpfs;"
    )
    fdl_read.refresh(con)
    con.execute(
        f"ATTACH 'ducklake:{working.replace(chr(39), chr(39) * 2)}' AS previous (READ_ONLY, META_TYPE 'sqlite')"
    )
    _connection = (con, fdl_read)
    return _connection


def previous_rows(
    name: str, fiscal_year: int, columns: list[str], today: date | None = None
) -> list[tuple] | None:
    """取り直さない年度なら、公開中のバージョンの行を CSV の列の順で返す。取得するなら None。"""
    table = TABLES.get(name)
    if table is None:
        return None
    today = today or datetime.now(JST).date()
    if not should_reuse(fiscal_year, today, os.environ.get("SYNC_MODE") == "full"):
        return None
    connected = _connect()
    if connected is None:
        return None
    con, fdl_read = connected
    fdl_read.refresh(con)
    schema, table_name = table.split(".")
    published = {
        column
        for (column,) in con.execute(
            "SELECT column_name FROM duckdb_columns()"
            " WHERE database_name = 'previous' AND schema_name = ? AND table_name = ?",
            [schema, table_name],
        ).fetchall()
    }
    wanted = [RENAMES.get(column, column) for column in columns]
    missing = [column for column in wanted + ["fiscal_year"] if column not in published]
    if missing:
        logger.info(f"  {fiscal_year}年度: 公開中の {table} に列 {missing} が無いので取得する")
        return None
    select = ", ".join(f'"{column}"' for column in wanted)
    rows = con.execute(
        f'SELECT {select} FROM previous."{schema}"."{table_name}" WHERE fiscal_year = ?',
        [fiscal_year],
    ).fetchall()
    if not rows:
        return None
    return rows
