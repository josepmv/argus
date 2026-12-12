import httpx

from argus.config import settings


async def api_request(method: str, path: str, *, timeout: float = 10.0, **kwargs):
    base_url = settings.api_base_url.rstrip("/")
    async with httpx.AsyncClient(base_url=base_url, timeout=httpx.Timeout(timeout, connect=10.0)) as client:
        resp = await client.request(method, path, **kwargs)
    if not resp.is_success:
        detail = resp.text
        if resp.headers.get("content-type", "").lower().startswith("application/json"):
            try:
                body = resp.json()
                if isinstance(body, dict) and "detail" in body:
                    detail = body["detail"]
            except ValueError:
                pass
        raise RuntimeError(f"HTTP {resp.status_code}: {detail}")
    if resp.status_code == 204 or not resp.content:
        return None
    return resp.json()
