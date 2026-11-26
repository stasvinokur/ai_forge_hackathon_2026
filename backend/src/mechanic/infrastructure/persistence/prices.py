"""Прайс парка и его аудит в SQLite."""

import sqlite3
from datetime import UTC, datetime

from mechanic.domain.prices import FleetPrice, FleetPriceInput
from mechanic.infrastructure.persistence.database import Database, append_audit


class SQLiteFleetPriceStore:
    def __init__(self, database: Database) -> None:
        self._database = database

    def list_prices(self) -> tuple[FleetPrice, ...]:
        with self._database.connect() as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("SELECT * FROM fleet_prices").fetchall()
        return tuple(FleetPrice.model_validate(dict(row)) for row in rows)

    def save_price(
        self, designation: str, price: FleetPriceInput, *, login: str
    ) -> FleetPrice:
        now = datetime.now(UTC)
        with self._database.connect() as conn:
            conn.execute(
                """
                INSERT INTO fleet_prices (
                    designation, price_rub, supplier, source, source_url, updated_by, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (designation) DO UPDATE SET
                    price_rub = excluded.price_rub, supplier = excluded.supplier,
                    source = excluded.source, source_url = excluded.source_url,
                    updated_by = excluded.updated_by, updated_at = excluded.updated_at
                """,
                (
                    designation,
                    price.price_rub,
                    price.supplier,
                    price.source,
                    price.source_url,
                    login,
                    now.isoformat(),
                ),
            )
            append_audit(
                conn,
                now.isoformat(),
                login,
                "fleet_price_saved",
                {
                    "designation": designation,
                    "source": price.source,
                    "price_rub": price.price_rub,
                },
            )
        return FleetPrice(
            **price.model_dump(),
            designation=designation,
            updated_by=login,
            updated_at=now,
        )

    def delete_price(self, designation: str, *, login: str) -> None:
        with self._database.connect() as conn:
            removed = conn.execute(
                "DELETE FROM fleet_prices WHERE designation = ? RETURNING price_rub, source",
                (designation,),
            ).fetchone()
            if removed is not None:
                price_rub, source = removed
                append_audit(
                    conn,
                    datetime.now(UTC).isoformat(),
                    login,
                    "fleet_price_deleted",
                    {
                        "designation": designation,
                        "price_rub": price_rub,
                        "source": source,
                    },
                )
