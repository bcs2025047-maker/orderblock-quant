# Contributing to OrderBlock Quant

Thank you for your interest in contributing to **OrderBlock Quant**!

## Development Workflow

1. **Fork** the repository and create a feature branch from `main`:
   ```bash
   git checkout -b feat/your-feature-name
   ```
2. **Backend changes (`backend/`):**
   * Keep REST/WebSocket handlers non-blocking (`asyncio.to_thread` for DuckDB/CPU work).
   * Respect FYERS Standard Plan rate limits (`50 req/min`, `5,000 req/day`) and Render Free's `512 MB` RAM budget.
3. **Frontend changes (`frontend/`):**
   * Run `npm run build` inside `frontend/` to verify zero TypeScript or Vite bundling errors before committing.
   * Keep Lightweight Charts series inputs sanitized and strictly ascending by timestamp.
4. **Commit Style:** Use clear conventional commit messages (`feat:`, `fix:`, `docs:`, `perf:`, `refactor:`).
5. Open a **Pull Request** describing what changed and how it was verified.