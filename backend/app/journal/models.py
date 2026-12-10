from datetime import datetime, timezone
from sqlalchemy import DateTime, Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.journal.database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class TradeJournalEntry(Base):
    __tablename__ = "trade_journal"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    symbol: Mapped[str] = mapped_column(String(40), index=True)
    direction: Mapped[str] = mapped_column(String(10))          # LONG | SHORT
    status: Mapped[str] = mapped_column(String(10), default="OPEN", index=True)  # OPEN | CLOSED

    entry_price: Mapped[float] = mapped_column(Float)
    stop_price: Mapped[float] = mapped_column(Float)
    target_price: Mapped[float] = mapped_column(Float)
    exit_price: Mapped[float | None] = mapped_column(Float, nullable=True)

    quantity: Mapped[int] = mapped_column(Integer)
    risk_amount: Mapped[float] = mapped_column(Float)           # Planned ₹ risk
    planned_rr: Mapped[float] = mapped_column(Float)

    realized_pnl: Mapped[float | None] = mapped_column(Float, nullable=True)
    realized_r: Mapped[float | None] = mapped_column(Float, nullable=True)
    fees_inr: Mapped[float] = mapped_column(Float, default=0.0)

    regime: Mapped[str] = mapped_column(String(16), default="TRENDING")
    setup_tags: Mapped[str] = mapped_column(String(120), default="")  # CSV e.g. "MTF,FVG,TRAP"
    notes: Mapped[str] = mapped_column(Text, default="")

    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    def to_dict(self) -> dict:
        tags = [t.strip() for t in (self.setup_tags or "").split(",") if t.strip()]
        return {
            "id": self.id,
            "symbol": self.symbol,
            "direction": self.direction,
            "status": self.status,
            "entry_price": round(self.entry_price, 2),
            "stop_price": round(self.stop_price, 2),
            "target_price": round(self.target_price, 2),
            "exit_price": round(self.exit_price, 2) if self.exit_price is not None else None,
            "quantity": self.quantity,
            "risk_amount": round(self.risk_amount, 2),
            "planned_rr": round(self.planned_rr, 2),
            "realized_pnl": round(self.realized_pnl, 2) if self.realized_pnl is not None else None,
            "realized_r": round(self.realized_r, 3) if self.realized_r is not None else None,
            "fees_inr": round(self.fees_inr, 2),
            "regime": self.regime,
            "setup_tags": tags,
            "notes": self.notes or "",
            "opened_at": self.opened_at.isoformat() if self.opened_at else None,
            "closed_at": self.closed_at.isoformat() if self.closed_at else None,
        }