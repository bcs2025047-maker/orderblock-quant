from contextlib import asynccontextmanager
import asyncio
from app.backtest.simulator import BacktestConfig, run_walk_forward_backtest
import os
from typing import Literal

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from app.services.stream_manager import StreamManager

manager = StreamManager()


@asynccontextmanager
async def lifespan(app: FastAPI):
    default_mode = os.getenv("DEFAULT_FEED_MODE", "replay")
    if default_mode not in ("replay", "live"):
        default_mode = "replay"
    try:
        await manager.start(mode=default_mode, speed=30.0)
    except Exception as exc:
        print(f"[STARTUP WARN] Could not start default feed: {exc}")
    yield
    await manager.stop()


app = FastAPI(
    title="OrderBlock Quant Terminal API",
    version="0.1.0",
    lifespan=lifespan,
)

cors_origins = os.getenv(
    "CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
).split(",")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in cors_origins if o.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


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
    require_mtf: bool = True
    require_fvg: bool = False
    require_vwap: bool = True
    min_impulse_rvol: float = Field(default=1.5, ge=0.0, le=5.0)
    use_chop_filter: bool = True
    chop_max: float = Field(default=61.8, ge=40.0, le=85.0)
    adx_min: float = Field(default=18.0, ge=5.0, le=40.0)
    slippage_bps: float = Field(default=2.5, ge=0.0, le=50.0)
    risk_per_trade_pct: float = Field(default=1.0, ge=0.25, le=5.0)
    initial_capital: float = Field(default=100000.0, ge=10000.0, le=10000000.0)
    monte_carlo_runs: int = Field(default=1000, ge=100, le=5000)


@app.get("/api/health")
async def health() -> dict:
    return {
        "ok": True,
        "meta": manager.get_state_summary(),
        "telemetry": manager.engine.get_telemetry(),
    }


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
        snap = manager.engine.get_symbol_snapshot(symbol)
        if snap is not None:
            await websocket.send_json(
                {
                    "type": "chart_snapshot",
                    "meta": manager.get_state_summary(),
                    "data": snap,
                }
            )
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.unregister_chart(symbol, websocket)
    except Exception:
        manager.unregister_chart(symbol, websocket)