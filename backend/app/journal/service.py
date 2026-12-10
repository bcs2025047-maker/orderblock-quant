from datetime import datetime, timezone
import math
from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.journal.models import TradeJournalEntry


def calculate_position_size(
    capital: float,
    risk_pct: float,
    entry_price: float,
    stop_price: float,
    target_price: float,
    direction: str,
    lot_size: int = 1,
) -> dict:
    """Compute exact NSE share/lot quantity, ₹ risk, R:R, and capital deployed."""
    if direction == "LONG":
        risk_per_unit = entry_price - stop_price
        reward_per_unit = target_price - entry_price
    else:
        risk_per_unit = stop_price - entry_price
        reward_per_unit = entry_price - target_price

    if risk_per_unit <= 0:
        raise ValueError("Stop price must be below entry for LONG or above entry for SHORT.")

    max_risk_inr = capital * (risk_pct / 100.0)
    raw_qty = math.floor(max_risk_inr / risk_per_unit)
    step = max(1, int(lot_size))
    qty = max(0, (raw_qty // step) * step)

    actual_risk_inr = qty * risk_per_unit
    position_value = qty * entry_price
    planned_rr = (reward_per_unit / risk_per_unit) if reward_per_unit > 0 else 0.0
    leverage_used = (position_value / capital) if capital > 0 else 0.0

    return {
        "quantity": qty,
        "lots": qty // step if step > 1 else qty,
        "risk_per_unit": round(risk_per_unit, 2),
        "max_risk_inr": round(max_risk_inr, 2),
        "actual_risk_inr": round(actual_risk_inr, 2),
        "planned_rr": round(planned_rr, 2),
        "position_value_inr": round(position_value, 2),
        "leverage_used": round(leverage_used, 2),
    }


def create_trade(db: Session, payload: dict) -> dict:
    entry = float(payload["entry_price"])
    stop = float(payload["stop_price"])
    target = float(payload["target_price"])
    qty = int(payload["quantity"])
    direction = payload["direction"]

    risk_per_unit = (entry - stop) if direction == "LONG" else (stop - entry)
    if risk_per_unit <= 0:
        raise ValueError("Invalid stop-loss relative to entry and direction.")

    reward_per_unit = (target - entry) if direction == "LONG" else (entry - target)
    planned_rr = max(0.0, reward_per_unit / risk_per_unit)
    risk_amount = risk_per_unit * qty

    tags_csv = ",".join(
        sorted({t.strip().upper() for t in payload.get("setup_tags", []) if t.strip()})
    )

    row = TradeJournalEntry(
        symbol=payload["symbol"],
        direction=direction,
        status="OPEN",
        entry_price=entry,
        stop_price=stop,
        target_price=target,
        quantity=qty,
        risk_amount=risk_amount,
        planned_rr=planned_rr,
        fees_inr=float(payload.get("fees_inr", 0.0)),
        regime=payload.get("regime", "TRENDING"),
        setup_tags=tags_csv,
        notes=payload.get("notes", ""),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row.to_dict()


def close_trade(
    db: Session, trade_id: int, exit_price: float, fees_inr: float | None = None, notes: str | None = None
) -> dict:
    row = db.query(TradeJournalEntry).filter(TradeJournalEntry.id == trade_id).first()
    if not row:
        raise KeyError(f"Trade #{trade_id} not found.")

    if fees_inr is not None:
        row.fees_inr = float(fees_inr)
    if notes is not None:
        row.notes = notes

    diff = (exit_price - row.entry_price) if row.direction == "LONG" else (row.entry_price - exit_price)
    gross_pnl = diff * row.quantity
    net_pnl = gross_pnl - row.fees_inr
    realized_r = (net_pnl / row.risk_amount) if row.risk_amount > 1e-9 else 0.0

    row.exit_price = float(exit_price)
    row.realized_pnl = net_pnl
    row.realized_r = realized_r
    row.status = "CLOSED"
    row.closed_at = datetime.now(timezone.utc)

    db.commit()
    db.refresh(row)
    return row.to_dict()


def delete_trade(db: Session, trade_id: int) -> bool:
    row = db.query(TradeJournalEntry).filter(TradeJournalEntry.id == trade_id).first()
    if not row:
        return False
    db.delete(row)
    db.commit()
    return True


def list_trades(db: Session, status: str | None = None, limit: int = 200) -> list[dict]:
    q = db.query(TradeJournalEntry)
    if status in ("OPEN", "CLOSED"):
        q = q.filter(TradeJournalEntry.status == status)
    rows = q.order_by(desc(TradeJournalEntry.opened_at)).limit(limit).all()
    return [r.to_dict() for r in rows]


def compute_journal_analytics(db: Session) -> dict:
    all_rows = db.query(TradeJournalEntry).order_by(TradeJournalEntry.opened_at.asc()).all()
    open_rows = [r for r in all_rows if r.status == "OPEN"]
    closed = [r for r in all_rows if r.status == "CLOSED" and r.realized_pnl is not None]

    open_risk_inr = sum(r.risk_amount for r in open_rows)

    if not closed:
        return {
            "total_trades": len(all_rows),
            "open_trades": len(open_rows),
            "closed_trades": 0,
            "open_risk_inr": round(open_risk_inr, 2),
            "total_pnl_inr": 0.0,
            "total_r": 0.0,
            "win_rate_pct": 0.0,
            "profit_factor": 0.0,
            "expectancy_r": 0.0,
            "avg_win_r": 0.0,
            "avg_loss_r": 0.0,
            "max_drawdown_r": 0.0,
            "equity_curve": [],
            "tag_attribution": [],
        }

    wins = [r for r in closed if (r.realized_pnl or 0.0) > 0]
    losses = [r for r in closed if (r.realized_pnl or 0.0) <= 0]

    total_pnl = sum(r.realized_pnl or 0.0 for r in closed)
    total_r = sum(r.realized_r or 0.0 for r in closed)
    gross_win = sum(r.realized_pnl or 0.0 for r in wins)
    gross_loss = abs(sum(r.realized_pnl or 0.0 for r in losses))
    pf = (gross_win / gross_loss) if gross_loss > 1e-9 else (99.9 if gross_win > 0 else 0.0)

    cum_r = 0.0
    cum_pnl = 0.0
    peak_r = 0.0
    max_dd_r = 0.0
    curve = []
    tag_stats: dict[str, list[float]] = {}

    for idx, r in enumerate(closed, start=1):
        r_val = float(r.realized_r or 0.0)
        pnl_val = float(r.realized_pnl or 0.0)
        cum_r += r_val
        cum_pnl += pnl_val
        if cum_r > peak_r:
            peak_r = cum_r
        dd = peak_r - cum_r
        if dd > max_dd_r:
            max_dd_r = dd

        curve.append(
            {
                "trade_idx": idx,
                "symbol": r.symbol,
                "cum_r": round(cum_r, 3),
                "cum_pnl_inr": round(cum_pnl, 2),
            }
        )

        tags = [t.strip() for t in (r.setup_tags or "").split(",") if t.strip()]
        if not tags:
            tags = ["UNTAGGED"]
        for tag in tags:
            tag_stats.setdefault(tag, []).append(r_val)

    attribution = []
    for tag, vals in sorted(tag_stats.items(), key=lambda kv: len(kv[1]), reverse=True):
        w = sum(1 for v in vals if v > 0)
        attribution.append(
            {
                "tag": tag,
                "trades": len(vals),
                "win_rate_pct": round(w / len(vals) * 100.0, 1),
                "expectancy_r": round(sum(vals) / len(vals), 3),
                "total_r": round(sum(vals), 2),
            }
        )

    return {
        "total_trades": len(all_rows),
        "open_trades": len(open_rows),
        "closed_trades": len(closed),
        "open_risk_inr": round(open_risk_inr, 2),
        "total_pnl_inr": round(total_pnl, 2),
        "total_r": round(total_r, 2),
        "win_rate_pct": round(len(wins) / len(closed) * 100.0, 1),
        "profit_factor": round(min(pf, 99.9), 2),
        "expectancy_r": round(total_r / len(closed), 3),
        "avg_win_r": round(sum(r.realized_r or 0.0 for r in wins) / len(wins), 3) if wins else 0.0,
        "avg_loss_r": round(sum(r.realized_r or 0.0 for r in losses) / len(losses), 3) if losses else 0.0,
        "max_drawdown_r": round(max_dd_r, 2),
        "equity_curve": curve,
        "tag_attribution": attribution,
    }