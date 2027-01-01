import asyncio
from collections.abc import Generator
from contextlib import asynccontextmanager
import gc
import json
import os
from typing import Literal
from urllib.parse import quote
import json
from fastapi.middleware.gzip import GZipMiddleware

from fastapi import Depends, FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.backtest.simulator import BacktestConfig, run_walk_forward_backtest
from app.data.parquet_cache import restore_parquet_snapshot, save_parquet_snapshot
from app.data.sync_service import is_nse_market_hours, run_incremental_sync, sync_state
from app.engine.funnel import funnel_analyzer
from app.engine.moneyflow import moneyflow_analyzer
from app.feeds.fyers_auth import exchange_auth_code, get_auth_url, is_token_valid_today
from app.journal import service as journal_service
from app.journal.database import SessionLocal, init_db
from app.services.stream_manager import StreamManager

manager = StreamManager()
_sync_task: asyncio.Task | None = None


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


async def _run_sync_background(days: int) -> None:
    try:
        await asyncio.to_thread(
            run_incremental_sync, list(manager.symbols), max(1, min(days, 85))
        )
        gc.collect()
        saved = await asyncio.to_thread(save_parquet_snapshot)
        print(f"[SYNC CACHE] {saved}")
        gc.collect()
        await asyncio.to_thread(manager.engine.warmup_from_parquet)
    except Exception as exc:
        sync_state["last_error"] = str(exc)
        print(f"[SYNC ERROR] {exc}")
    finally:
        gc.collect()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    try:
        res = await asyncio.to_thread(restore_parquet_snapshot)
        print(f"[STARTUP CACHE] {res}")
    except Exception as exc:
        print(f"[STARTUP CACHE WARN] {exc}")

    if is_nse_market_hours() and is_token_valid_today():
        default_mode: Literal["replay", "live"] = "live"
    else:
        env_mode = os.getenv("DEFAULT_FEED_MODE", "replay")
        default_mode = "live" if env_mode == "live" else "replay"

    try:
        await manager.start(mode=default_mode, speed=30.0)
    except Exception as exc:
        print(f"[STARTUP WARN] Could not start default feed: {exc}")
    yield
    await manager.stop()


app = FastAPI(
    title="OrderBlock Quant Terminal API",
    version="0.2.0",
    lifespan=lifespan,
)

cors_origins = os.getenv(
    "CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
).split(",")
FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:5173").rstrip("/")
allowed_origins = sorted(
    {o.strip() for o in cors_origins if o.strip()} | {FRONTEND_URL}
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(GZipMiddleware, minimum_size=500)

class ModeSwitchRequest(BaseModel):
    mode: Literal["replay", "live"]
    session_date: str | None = None
    speed: float = Field(default=30.0, ge=0.0, le=500.0)


class BacktestRequest(BaseModel):
    symbols: list[str] | None = None
    equities_only: bool = True
    train_ratio: float = Field(default=0.70, ge=0.40, le=0.90)
    risk_reward: float = Field(default=2.0, ge=0.5, le=6.0)
    sl_atr_buffer: float = Field(default=0.75, ge=0.0, le=2.0)
    require_mtf: bool = False
    require_fvg: bool = True
    require_vwap: bool = True
    require_sweep: bool = False
    breakeven_at_1r: bool = True
    allow_overnight: bool = True
    min_impulse_rvol: float = Field(default=1.0, ge=0.0, le=5.0)
    use_chop_filter: bool = True
    chop_max: float = Field(default=61.8, ge=40.0, le=85.0)
    adx_min: float = Field(default=18.0, ge=5.0, le=40.0)
    slippage_bps: float = Field(default=2.5, ge=0.0, le=50.0)
    risk_per_trade_pct: float = Field(default=1.0, ge=0.25, le=5.0)
    initial_capital: float = Field(default=100000.0, ge=10000.0, le=10000000.0)
    monte_carlo_runs: int = Field(default=1000, ge=100, le=5000)


class PositionSizeRequest(BaseModel):
    capital: float = Field(gt=0)
    risk_pct: float = Field(default=1.0, gt=0, le=10.0)
    entry_price: float = Field(gt=0)
    stop_price: float = Field(gt=0)
    target_price: float = Field(gt=0)
    direction: Literal["LONG", "SHORT"]
    lot_size: int = Field(default=1, ge=1)


class CreateTradeRequest(BaseModel):
    symbol: str
    direction: Literal["LONG", "SHORT"]
    entry_price: float = Field(gt=0)
    stop_price: float = Field(gt=0)
    target_price: float = Field(gt=0)
    quantity: int = Field(gt=0)
    fees_inr: float = Field(default=0.0, ge=0.0)
    regime: str = "TRENDING"
    setup_tags: list[str] = Field(default_factory=list)
    notes: str = ""


class CloseTradeRequest(BaseModel):
    exit_price: float = Field(gt=0)
    fees_inr: float | None = Field(default=None, ge=0.0)
    notes: str | None = None


@app.get("/api/health")
async def health() -> dict:
    return {"ok": True}


@app.get("/api/auth/status")
async def auth_status() -> dict:
    try:
        login_url = get_auth_url()
    except Exception:
        login_url = None
    return {
        "valid_today": is_token_valid_today(),
        "login_url": login_url,
        "market_open": is_nse_market_hours(),
        "sync": sync_state,
    }


@app.get("/api/auth/callback")
async def auth_callback(auth_code: str | None = None) -> RedirectResponse:
    if not auth_code:
        return RedirectResponse(url=f"{FRONTEND_URL}/?auth=missing_code")
    try:
        await asyncio.to_thread(exchange_auth_code, auth_code)
        if is_nse_market_hours():
            await manager.start(mode="live")
        return RedirectResponse(url=f"{FRONTEND_URL}/?auth=ok")
    except Exception as exc:
        return RedirectResponse(
            url=f"{FRONTEND_URL}/?auth=error&msg={quote(str(exc))}"
        )


@app.post("/api/data/sync")
async def sync_market_data(days: int = 3) -> dict:
    global _sync_task
    if not is_token_valid_today():
        raise HTTPException(
            status_code=401,
            detail="FYERS token expired for today. Click CONNECT FYERS first.",
        )
    if sync_state["running"] or (_sync_task is not None and not _sync_task.done()):
        return {"ok": True, "status": "already_running", "sync": sync_state}

    _sync_task = asyncio.create_task(_run_sync_background(days))
    return {"ok": True, "status": "started", "sync": sync_state}


@app.get("/api/symbols")
async def get_symbols() -> dict:
    return {"symbols": manager.symbols}


@app.get("/api/sessions")
async def get_sessions() -> dict:
    return {"sessions": manager.list_available_sessions()}


@app.get("/api/leaderboard")
async def get_leaderboard() -> dict:
    return {
        "meta": manager.get_state_summary(),
        "data": manager.engine.get_leaderboard(),
    }


@app.get("/api/moneyflow")
async def get_moneyflow() -> dict:
    return {
        "meta": manager.get_state_summary(),
        "data": await asyncio.to_thread(moneyflow_analyzer.compute, manager.engine),
    }


@app.get("/api/funnel")
async def get_funnel() -> dict:
    return {
        "meta": manager.get_state_summary(),
        "data": await asyncio.to_thread(funnel_analyzer.compute, manager.engine),
    }


@app.get("/api/chart/{symbol:path}")
async def get_chart_snapshot(symbol: str, max_bars: int = 180) -> dict:
    snap = manager.engine.get_symbol_snapshot(symbol, max_bars=max_bars)
    if snap is None:
        raise HTTPException(status_code=404, detail=f"Symbol '{symbol}' not tracked.")
    return {
        "meta": manager.get_state_summary(),
        "data": snap,
    }


@app.post("/api/mode")
async def switch_mode(req: ModeSwitchRequest) -> dict:
    try:
        summary = await manager.start(
            mode=req.mode,
            session_date=req.session_date,
            speed=req.speed,
        )
        return {"ok": True, "meta": summary}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/backtest/run")
async def run_backtest(req: BacktestRequest) -> dict:
    try:
        cfg = BacktestConfig(**req.model_dump())
        result = await asyncio.to_thread(run_walk_forward_backtest, cfg)
        return {"ok": True, "data": result}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/journal/position-size")
def calc_position_size(req: PositionSizeRequest) -> dict:
    try:
        return {
            "ok": True,
            "data": journal_service.calculate_position_size(**req.model_dump()),
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/journal/trades")
def get_journal_trades(
    status: str | None = None, db: Session = Depends(get_db)
) -> dict:
    return {"ok": True, "data": journal_service.list_trades(db, status=status)}


@app.post("/api/journal/trades")
def create_journal_trade(
    req: CreateTradeRequest, db: Session = Depends(get_db)
) -> dict:
    try:
        row = journal_service.create_trade(db, req.model_dump())
        return {"ok": True, "data": row}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.patch("/api/journal/trades/{trade_id}/close")
def close_journal_trade(
    trade_id: int, req: CloseTradeRequest, db: Session = Depends(get_db)
) -> dict:
    try:
        row = journal_service.close_trade(
            db, trade_id, req.exit_price, fees_inr=req.fees_inr, notes=req.notes
        )
        return {"ok": True, "data": row}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.delete("/api/journal/trades/{trade_id}")
def delete_journal_trade(trade_id: int, db: Session = Depends(get_db)) -> dict:
    deleted = journal_service.delete_trade(db, trade_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Trade #{trade_id} not found.")
    return {"ok": True}


@app.get("/api/journal/analytics")
def get_journal_analytics(db: Session = Depends(get_db)) -> dict:
    return {"ok": True, "data": journal_service.compute_journal_analytics(db)}


@app.websocket("/ws/scanner")
async def ws_scanner(websocket: WebSocket) -> None:
    await websocket.accept()
    manager.register_scanner(websocket)
    try:
        await websocket.send_json(
            {
                "type": "leaderboard",
                "meta": manager.get_state_summary(),
                "data": manager.engine.get_leaderboard(),
            }
        )
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.unregister_scanner(websocket)
    except Exception:
        manager.unregister_scanner(websocket)


@app.websocket("/ws/chart/{symbol:path}")
async def ws_chart(websocket: WebSocket, symbol: str) -> None:
    await websocket.accept()
    manager.register_chart(symbol, websocket)
    try:
        snap = manager.engine.get_symbol_snapshot(symbol, max_bars=120)
        if snap is not None:
            await websocket.send_text(
                json.dumps(
                    {
                        "type": "chart_snapshot",
                        "meta": manager.get_state_summary(),
                        "data": snap,
                    },
                    separators=(",", ":"),
                )
            )
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.unregister_chart(symbol, websocket)
    except Exception:
        manager.unregister_chart(symbol, websocket)


@app.websocket("/ws/moneyflow")
async def ws_moneyflow(websocket: WebSocket) -> None:
    await websocket.accept()
    last_data: str | None = None
    try:
        while True:
            data = await asyncio.to_thread(moneyflow_analyzer.compute, manager.engine)
            data_key = json.dumps(data, separators=(",", ":"))
            if data_key != last_data:
                last_data = data_key
                meta_json = json.dumps(
                    manager.get_state_summary(), separators=(",", ":")
                )
                await websocket.send_text(
                    f'{{"type":"moneyflow","meta":{meta_json},"data":{data_key}}}'
                )
            await asyncio.sleep(5.0)
    except WebSocketDisconnect:
        return
    except Exception:
        return


@app.websocket("/ws/funnel")
async def ws_funnel(websocket: WebSocket) -> None:
    await websocket.accept()
    last_data: str | None = None
    try:
        while True:
            data = await asyncio.to_thread(funnel_analyzer.compute, manager.engine)
            data_key = json.dumps(data, separators=(",", ":"))
            if data_key != last_data:
                last_data = data_key
                meta_json = json.dumps(
                    manager.get_state_summary(), separators=(",", ":")
                )
                await websocket.send_text(
                    f'{{"type":"funnel","meta":{meta_json},"data":{data_key}}}'
                )
            await asyncio.sleep(5.0)
    except WebSocketDisconnect:
        return
    except Exception:
        return