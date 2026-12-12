import asyncio
from typing import Protocol

from ddgs import DDGS
from ddgs.exceptions import DDGSException
from pydantic import BaseModel


class SearchResult(BaseModel):
    title: str
    url: str
    snippet: str


class SearchProvider(Protocol):
    async def search(self, query: str, max_results: int = 5) -> list[SearchResult]: ...


class DuckDuckGoSearchProvider:
    async def search(self, query: str, max_results: int = 5) -> list[SearchResult]:
        raw_results = await asyncio.to_thread(self._sync_search, query, max_results)
        normalized: list[SearchResult] = []
        for item in raw_results or []:
            title = str(item.get("title") or "").strip()
            url = str(item.get("href") or item.get("url") or "").strip()
            snippet = str(item.get("body") or item.get("snippet") or "").strip()
            if not (title or url or snippet):
                continue
            normalized.append(SearchResult(title=title, url=url, snippet=snippet))
        return normalized

    @staticmethod
    def _sync_search(query: str, max_results: int) -> list[dict]:
        try:
            return list(DDGS().text(query, max_results=max_results) or [])
        except DDGSException as exc:
            if "no results" in str(exc).lower():
                return []
            raise
