import asyncio
import json
import websockets


async def main() -> None:
    uri = "ws://127.0.0.1:8000/ws/scanner"
    async with websockets.connect(uri) as ws:
        print(f"Connected to {uri}. Listening for 4 live broadcasts...")
        for i in range(1, 5):
            raw = await ws.recv()
            msg = json.loads(raw)
            meta = msg["meta"]
            data = msg["data"]
            tel = data["telemetry"]
            top_bull = data["bullish"][0]["symbol"] if data["bullish"] else "None"
            top_bear = data["bearish"][0]["symbol"] if data["bearish"] else "None"
            print(
                f"[{i}] Mode: {meta['mode'].upper()} | Ticks: {tel['ticks']} | "
                f"p50: {tel['p50_us']} us | p99: {tel['p99_us']} us | "
                f"Top Bull: {top_bull} | Top Bear: {top_bear}"
            )


if __name__ == "__main__":
    asyncio.run(main())