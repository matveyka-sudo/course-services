from fastapi import FastAPI, Header, Response

app = FastAPI()
calls: dict[str, int] = {}


@app.post("/check")
async def check(body: dict, idempotency_key: str = Header()):
    assert body["id"] == idempotency_key
    calls[idempotency_key] = calls.get(idempotency_key, 0) + 1
    if calls[idempotency_key] == 1:
        return Response(status_code=503)
    return {"status": "COMPLETED"}


@app.get("/calls")
async def counts():
    return calls
