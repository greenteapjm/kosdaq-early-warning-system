"""OpenDART API client with disk cache, retry and daily-quota tracking.

Design goals
- 같은 요청은 두 번 호출하지 않는다: 모든 응답(정상 000, 데이터 없음 013)을 디스크에 캐시.
  수집 스크립트가 중간에 끊겨도 다시 실행하면 캐시된 부분은 건너뛰고 이어서 받는다.
- 일일 호출 한도(약 20,000건)를 넘기기 전에 스스로 멈춘다 (status 020 이전에 방어).
- 일시 오류(네트워크, 800 점검, 900 미정의 오류)는 지수 백오프로 재시도한다.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

from .config import CACHE

BASE = "https://opendart.fss.or.kr/api/"
KST = timezone(timedelta(hours=9))
OK_STATUSES = {"000", "013"}  # 000 정상, 013 조회된 데이터 없음
RETRY_STATUSES = {"800", "900"}


class DartError(RuntimeError):
    def __init__(self, status: str, message: str, endpoint: str):
        super().__init__(f"[{status}] {message} ({endpoint})")
        self.status = status


class QuotaExceeded(DartError):
    pass


def _cache_key(endpoint: str, params: dict) -> str:
    items = sorted((k, str(v)) for k, v in params.items() if k != "crtfc_key")
    raw = endpoint + "?" + "&".join(f"{k}={v}" for k, v in items)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


class DartClient:
    def __init__(
        self,
        api_key: str,
        cache_dir: Path = CACHE / "dart",
        min_interval: float = 0.15,
        daily_budget: int = 19000,
        offline: bool = False,
    ):
        self.api_key = api_key
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.min_interval = min_interval
        self.daily_budget = daily_budget
        self.offline = offline  # True면 캐시에 없는 요청은 실패 (재현성 확인용)
        self.session = requests.Session()
        self.session.headers["User-Agent"] = "cews-research/0.1"
        self._last_call = 0.0
        self._lock = threading.Lock()  # 여러 스레드가 한 클라이언트를 같이 쓸 때 호출 간격·사용량 기록 보호
        self.calls_this_run = 0
        self.cache_hits = 0

    # ---------- quota bookkeeping ----------
    def _usage_path(self) -> Path:
        return self.cache_dir / "_usage.json"

    def _today(self) -> str:
        return datetime.now(KST).strftime("%Y-%m-%d")

    def _read_usage(self) -> dict:
        p = self._usage_path()
        for _ in range(5):
            if not p.exists():
                return {}
            try:
                return json.loads(p.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                time.sleep(0.05)  # 다른 프로세스가 쓰는 중
        return {}

    def usage_today(self) -> int:
        with self._lock:
            return int(self._read_usage().get(self._today(), 0))

    def _bump_usage(self) -> None:
        """호출 수 +1. 락 안에서만 부른다. 임시 파일에 쓴 뒤 교체해 읽는 쪽이 빈 파일을 보지 않게 한다."""
        p = self._usage_path()
        data = self._read_usage()
        today = self._today()
        data[today] = int(data.get(today, 0)) + 1
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=0), encoding="utf-8")
        for _ in range(5):
            try:
                os.replace(tmp, p)
                return
            except PermissionError:
                time.sleep(0.05)

    def _throttle(self) -> None:
        with self._lock:
            wait = self.min_interval - (time.monotonic() - self._last_call)
            if wait > 0:
                time.sleep(wait)
            self._last_call = time.monotonic()

    # ---------- public API ----------
    def get(self, endpoint: str, _attempts: int = 6, **params) -> dict:
        """GET a JSON endpoint (e.g. 'list.json'); returns the parsed body.

        _attempts: HTML 오류 페이지(PARSE)일 때 시도 횟수. 원인을 쪼개 찾을 때는 작게 준다.
        """
        key = _cache_key(endpoint, params)
        path = self.cache_dir / endpoint.split(".")[0] / f"{key}.json"
        if path.exists():
            self.cache_hits += 1
            return json.loads(path.read_text(encoding="utf-8"))
        if self.offline:
            raise DartError("OFFLINE", "cache miss in offline mode", endpoint)

        body = self._request_json(endpoint, params, _attempts)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
        return body

    def get_binary(self, endpoint: str, **params) -> bytes:
        """GET a binary endpoint (corpCode.xml returns a zip)."""
        key = _cache_key(endpoint, params)
        path = self.cache_dir / endpoint.split(".")[0] / f"{key}.bin"
        if path.exists():
            self.cache_hits += 1
            return path.read_bytes()
        if self.offline:
            raise DartError("OFFLINE", "cache miss in offline mode", endpoint)
        resp = self._send(endpoint, params)
        content = resp.content
        if content[:2] != b"PK":  # not a zip: an error body
            try:
                body = resp.json()
                raise DartError(body.get("status", "?"), body.get("message", ""), endpoint)
            except ValueError:
                raise DartError("?", content[:200].decode("utf-8", "replace"), endpoint)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return content

    # ---------- internals ----------
    def _send(self, endpoint: str, params: dict) -> requests.Response:
        if self.usage_today() >= self.daily_budget:
            raise QuotaExceeded("LOCAL", f"daily budget {self.daily_budget} reached", endpoint)
        delay = 1.0
        for attempt in range(6):
            self._throttle()
            try:
                resp = self.session.get(
                    BASE + endpoint, params={**params, "crtfc_key": self.api_key}, timeout=40
                )
                with self._lock:
                    self._bump_usage()
                    self.calls_this_run += 1
                resp.raise_for_status()
                return resp
            except requests.RequestException:
                if attempt == 5:
                    raise
                time.sleep(delay)
                delay *= 2
        raise RuntimeError("unreachable")

    def _request_json(self, endpoint: str, params: dict, attempts: int = 6) -> dict:
        # JSON 대신 HTML 오류 페이지가 오는 일시 장애(예: 자정 무렵)는 길게 기다렸다 재시도: 5+10+20+40+80초
        delay = 5.0
        for attempt in range(attempts):
            resp = self._send(endpoint, params)
            try:
                body = resp.json()
            except ValueError:
                if attempt == attempts - 1:
                    raise DartError("PARSE", resp.text[:200], endpoint)
                time.sleep(delay)
                delay *= 2
                continue
            status = str(body.get("status", ""))
            if status in OK_STATUSES:
                return body
            if status == "020":
                raise QuotaExceeded(status, body.get("message", ""), endpoint)
            if status in RETRY_STATUSES and attempt < 5:
                time.sleep(delay)
                delay *= 2
                continue
            raise DartError(status, body.get("message", ""), endpoint)
        raise RuntimeError("unreachable")

    # ---------- helpers for paged endpoints ----------
    def list_all(self, **params) -> list[dict]:
        """공시검색(list.json) 전 페이지를 모아 반환."""
        params = {**params, "page_count": 100}
        rows: list[dict] = []
        page = 1
        while True:
            body = self.get("list.json", page_no=page, **params)
            if body.get("status") == "013":
                break
            rows.extend(body.get("list", []))
            total_page = int(body.get("total_page", 1) or 1)
            if page >= total_page:
                break
            page += 1
        return rows
