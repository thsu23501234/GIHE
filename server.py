import os
import json
import httpx
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(title="연구원 시약·표준품·초자 재고관리 서버")

# CORS 허용 설정
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Upstash Redis REST API 환경변수 (Render 대시보드 Environment에서 설정)
UPSTASH_URL = os.getenv("UPSTASH_REDIS_REST_URL", "").rstrip("/")
UPSTASH_TOKEN = os.getenv("UPSTASH_REDIS_REST_TOKEN", "")
REDIS_STATE_KEY = "institute_reagent_inventory_state_v1"

# 환경변수 미설정 시 임시 메모리 폴백
_memory_fallback = None


async def load_from_upstash():
    """Upstash Redis REST API에서 전체 상태 JSON 조회"""
    global _memory_fallback
    if not UPSTASH_URL or not UPSTASH_TOKEN:
        return _memory_fallback, "memory-fallback"

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(
                f"{UPSTASH_URL}/get/{REDIS_STATE_KEY}",
                headers={"Authorization": f"Bearer {UPSTASH_TOKEN}"}
            )
            data = resp.json()
            raw_val = data.get("result")
            if raw_val:
                return json.loads(raw_val), "upstash-redis"
            return None, "upstash-redis"
    except Exception as e:
        print(f"[Upstash Load Error] {e}")
        return _memory_fallback, "error-fallback"


async def save_to_upstash(state_payload: dict):
    """Upstash Redis REST API에 전체 상태 JSON 저장"""
    global _memory_fallback
    _memory_fallback = state_payload

    if not UPSTASH_URL or not UPSTASH_TOKEN:
        return True, "memory-fallback"

    try:
        serialized = json.dumps(state_payload, ensure_ascii=False)
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                f"{UPSTASH_URL}/set/{REDIS_STATE_KEY}",
                headers={
                    "Authorization": f"Bearer {UPSTASH_TOKEN}",
                    "Content-Type": "text/plain; charset=utf-8"
                },
                content=serialized.encode("utf-8")
            )
            resp.raise_for_status()
            return True, "upstash-redis"
    except Exception as e:
        print(f"[Upstash Save Error] {e}")
        return False, str(e)


@app.get("/", response_class=HTMLResponse)
async def serve_frontend():
    """루트 접속 시 index.html 반환"""
    base_dir = os.path.dirname(os.path.abspath(__file__))
    html_path = os.path.join(base_dir, "index.html")
    with open(html_path, "r", encoding="utf-8") as f:
        return HTMLResponse(content=f.read())


@app.get("/api/health")
async def health_check():
    """Render 헬스체크 및 Upstash 연결 상태 확인"""
    configured = bool(UPSTASH_URL and UPSTASH_TOKEN)
    return {
        "status": "ok",
        "storage": "upstash-redis" if configured else "memory-fallback"
    }


@app.get("/api/state")
async def get_state():
    """저장된 재고·입출고·폐기·사용자 데이터 불러오기"""
    data, mode = await load_from_upstash()
    return JSONResponse(content={"ok": True, "mode": mode, "state": data})


@app.post("/api/state")
async def update_state(request: Request):
    """변경된 상태 데이터를 Upstash Redis에 영구 저장"""
    body = await request.json()
    state_data = body.get("state")
    if not isinstance(state_data, dict):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid state payload"})

    ok, mode = await save_to_upstash(state_data)
    return JSONResponse(content={"ok": ok, "mode": mode})
