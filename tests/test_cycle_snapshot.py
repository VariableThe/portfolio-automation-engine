from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from portfolio_automation.broker.models import Balance, Holding
from portfolio_automation.execution.cycle import CycleContext, save_cycle_snapshot
from portfolio_automation.persistence.models import Base
from portfolio_automation.persistence.repository import Repository


@pytest.fixture
async def sessions(tmp_path: Path) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    # A file database gives the reader its own SQLite connection.
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'fixtures.db'}")
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        yield async_sessionmaker(engine, expire_on_commit=False)
    finally:
        await engine.dispose()


def _fixture_cycle(cycle_id: str, symbols: list[str], cash: float) -> CycleContext:
    return CycleContext(
        cycle_id=cycle_id,
        holdings=[
            Holding(symbol=symbol, quantity=2, avg_price=10.0) for symbol in symbols
        ],
        balance=Balance(available_cash=cash, total_cash=cash),
    )


async def test_reader_sees_complete_holdings_and_cash_at_each_commit(
    sessions: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    async with sessions() as writer:
        repo = Repository(writer)
        await save_cycle_snapshot(
            repo, _fixture_cycle("first", ["FIXTURE-OLD"], 100.0), {}
        )

        real_commit = writer.commit
        observations: list[tuple[list[str], float]] = []

        async def observe_each_commit() -> None:
            await real_commit()
            async with sessions() as reader:
                read_repo = Repository(reader)
                holdings = await read_repo.get_latest_holdings()
                observed_cash = await read_repo.get_cash_balance_history(limit=2)
                observations.append(
                    (
                        sorted(row.symbol for row in holdings),
                        max(row.total_cash for row in observed_cash),
                    )
                )

        monkeypatch.setattr(writer, "commit", observe_each_commit)
        await save_cycle_snapshot(
            repo, _fixture_cycle("next", ["FIXTURE-A", "FIXTURE-B"], 200.0), {}
        )
        assert observations == [(["FIXTURE-A", "FIXTURE-B"], 200.0)]


async def test_failed_snapshot_write_does_not_leak_into_next_commit(
    sessions: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    async with sessions() as writer:
        repo = Repository(writer)
        await save_cycle_snapshot(
            repo, _fixture_cycle("first", ["FIXTURE-OLD"], 100.0), {}
        )
        real_commit = writer.commit

        async def fail_after_flush() -> None:
            await writer.flush()
            raise RuntimeError("synthetic commit failure")

        with monkeypatch.context() as patch:
            patch.setattr(writer, "commit", fail_after_flush)
            with pytest.raises(RuntimeError, match="synthetic commit failure"):
                await save_cycle_snapshot(
                    repo, _fixture_cycle("aborted", ["FIXTURE-ABORTED"], 200.0), {}
                )

        assert writer.commit == real_commit
        await repo.record_cash_balance(
            available_cash=300.0, used_cash=0.0, total_cash=300.0
        )
        async with sessions() as reader:
            read_repo = Repository(reader)
            assert [row.symbol for row in await read_repo.get_latest_holdings()] == [
                "FIXTURE-OLD"
            ]
            assert not await read_repo.get_latest_holdings(cycle_id="aborted")
            assert {
                row.total_cash for row in await read_repo.get_cash_balance_history()
            } == {
                100.0,
                300.0,
            }


async def test_unscoped_legacy_history_yields_one_latest_row_per_symbol(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    async with sessions() as writer:
        repo = Repository(writer)
        await repo.save_holdings_snapshot(symbol="FIXTURE-A", quantity=2, avg_price=10)
        await repo.save_holdings_snapshot(symbol="FIXTURE-A", quantity=4, avg_price=10)
        await repo.save_holdings_snapshot(symbol="FIXTURE-B", quantity=1, avg_price=20)

        results = await repo.get_latest_holdings()
        assert {row.symbol: row.quantity for row in results} == {
            "FIXTURE-A": 4,
            "FIXTURE-B": 1,
        }
        assert len(results) == 2
