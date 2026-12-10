"""Real HTTP client and isolated Uvicorn test-server launcher for TruthGuard benchmarks."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any

import httpx

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen(1)
        return int(sock.getsockname()[1])


class IsolatedServerManager(AbstractContextManager["IsolatedServerManager"]):
    """Launch an isolated TruthGuard FastAPI/Uvicorn server backed by a temporary DB."""

    def __init__(
        self,
        *,
        llm_mode: str = "deterministic",
        llm_base_url: str | None = None,
        llm_model: str | None = None,
        llm_api_key: str | None = None,
        startup_timeout: float = 45.0,
    ) -> None:
        self.llm_mode = llm_mode
        self.llm_base_url = llm_base_url
        self.llm_model = llm_model
        self.llm_api_key = llm_api_key
        self.startup_timeout = startup_timeout
        self._temp_dir: tempfile.TemporaryDirectory[str] | None = None
        self._proc: subprocess.Popen[str] | None = None
        self.port: int = 0
        self.base_url: str = ""
        self.temp_path: Path | None = None
        self._stdout_fh: Any = None
        self._stderr_fh: Any = None

    def __enter__(self) -> IsolatedServerManager:
        self._temp_dir = tempfile.TemporaryDirectory(
            prefix="truthguard_bench_",
            ignore_cleanup_errors=True,
        )
        root = Path(self._temp_dir.name)
        self.temp_path = root
        data_dir = root / "data"
        (data_dir / "uploads").mkdir(parents=True, exist_ok=True)
        (data_dir / "processed" / "reports").mkdir(parents=True, exist_ok=True)
        (data_dir / "chroma").mkdir(parents=True, exist_ok=True)

        db_path = (data_dir / "benchmark.db").resolve()
        db_url = f"sqlite:///{db_path.as_posix()}"
        self.port = _find_free_port()
        self.base_url = f"http://127.0.0.1:{self.port}"

        env = os.environ.copy()
        env.update(
            {
                "APP_ENV": "testing",
                "APP_HOST": "127.0.0.1",
                "APP_PORT": str(self.port),
                "LOG_LEVEL": "WARNING",
                "DATABASE_URL": db_url,
                "CHROMA_PERSIST_DIR": str((data_dir / "chroma").resolve()),
                "GRAPH_PERSIST_PATH": str((data_dir / "processed" / "knowledge_graph.json").resolve()),
                "UPLOAD_DIR": str((data_dir / "uploads").resolve()),
                "PROCESSED_DIR": str((data_dir / "processed").resolve()),
                "REPORTS_DIR": str((data_dir / "processed" / "reports").resolve()),
                "AUTH_REQUIRED": "true",
                "AUTH_SECRET_KEY": "truthguard-benchmark-ephemeral-secret-key-min-32-chars",
                "ALLOW_PUBLIC_REGISTRATION": "true",
                "RATE_LIMIT_ENABLED": "false",
                "LLM_MODE": self.llm_mode,
                "WORKFLOW_MAX_WORKERS": "4",
                "PYTHONUNBUFFERED": "1",
            }
        )
        if self.llm_base_url:
            env["LLM_BASE_URL"] = self.llm_base_url
        if self.llm_model:
            env["LLM_MODEL"] = self.llm_model
        if self.llm_api_key:
            env["LLM_API_KEY"] = self.llm_api_key

        alembic_cmd = [sys.executable, "-m", "alembic", "upgrade", "head"]
        mig = subprocess.run(
            alembic_cmd,
            cwd=str(BACKEND_DIR),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        if mig.returncode != 0:
            raise RuntimeError(
                f"Isolated Alembic migration failed ({mig.returncode}):\n"
                f"STDOUT: {mig.stdout}\nSTDERR: {mig.stderr}"
            )

        uvicorn_cmd = [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(self.port),
            "--log-level",
            "warning",
        ]
        stdout_log = root / "uvicorn_stdout.log"
        stderr_log = root / "uvicorn_stderr.log"
        self._stdout_fh = stdout_log.open("w", encoding="utf-8")
        self._stderr_fh = stderr_log.open("w", encoding="utf-8")
        self._proc = subprocess.Popen(
            uvicorn_cmd,
            cwd=str(BACKEND_DIR),
            env=env,
            stdout=self._stdout_fh,
            stderr=self._stderr_fh,
            text=True,
        )

        deadline = time.perf_counter() + self.startup_timeout
        last_err = ""
        with httpx.Client(base_url=self.base_url, timeout=2.0) as probe:
            while time.perf_counter() < deadline:
                if self._proc.poll() is not None:
                    self._stdout_fh.close()
                    self._stderr_fh.close()
                    out = stdout_log.read_text(encoding="utf-8", errors="replace")
                    err = stderr_log.read_text(encoding="utf-8", errors="replace")
                    raise RuntimeError(
                        f"Isolated Uvicorn exited prematurely ({self._proc.returncode}):\n"
                        f"STDOUT: {out}\nSTDERR: {err}"
                    )
                try:
                    resp = probe.get("/api/v1/health/ready")
                    if resp.status_code == 200 and resp.json().get("ready"):
                        return self
                except Exception as exc:  # noqa: BLE001
                    last_err = str(exc)
                time.sleep(0.25)

        self.__exit__(None, None, None)
        raise TimeoutError(
            f"Isolated TruthGuard server failed readiness within {self.startup_timeout}s: {last_err}"
        )

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if self._proc is not None:
            if self._proc.poll() is None:
                self._proc.terminate()
                try:
                    self._proc.wait(timeout=8.0)
                except subprocess.TimeoutExpired:
                    self._proc.kill()
                    self._proc.wait(timeout=5.0)
            self._proc = None
        for fh in (self._stdout_fh, self._stderr_fh):
            if fh is not None:
                try:
                    fh.close()
                except Exception:  # noqa: BLE001
                    pass
        self._stdout_fh = None
        self._stderr_fh = None
        if self._temp_dir is not None:
            try:
                self._temp_dir.cleanup()
            except Exception:  # noqa: BLE001
                pass
            self._temp_dir = None


class TruthGuardBenchmarkClient:
    """Thread-safe authenticated HTTP client wrapping real TruthGuard endpoints."""

    def __init__(self, base_url: str, *, timeout: float = 120.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._local = threading.local()
        self._clients_lock = threading.Lock()
        self._auth_lock = threading.Lock()
        self._clients: list[httpx.Client] = []
        self.access_token: str | None = None
        self._auth_username: str | None = None
        self._auth_password: str | None = None
        self.uploaded_doc_ids: list[str] = []

    def _client(self) -> httpx.Client:
        client = getattr(self._local, "client", None)
        if client is None:
            client = httpx.Client(base_url=self.base_url, timeout=self.timeout)
            self._local.client = client
            with self._clients_lock:
                self._clients.append(client)
        return client

    def close(self) -> None:
        with self._clients_lock:
            for client in self._clients:
                try:
                    client.close()
                except Exception:  # noqa: BLE001
                    pass
            self._clients.clear()

    def _headers(self) -> dict[str, str]:
        if self.access_token:
            return {"Authorization": f"Bearer {self.access_token}"}
        return {}

    def _refresh_access_token(self, stale_token: str | None) -> bool:
        """Re-authenticate thread-safely when a long benchmark run exceeds JWT TTL."""
        if not self._auth_username or not self._auth_password:
            return False
        with self._auth_lock:
            if self.access_token and self.access_token != stale_token:
                return True
            resp = self._client().request(
                "POST",
                "/api/v1/auth/login",
                json={"identifier": self._auth_username, "password": self._auth_password},
            )
            if resp.status_code >= 400:
                return False
            self.access_token = resp.json()["access_token"]
            return True

    def _request(self, method: str, path: str, **kwargs: Any) -> tuple[dict[str, Any], float]:
        req_headers = dict(kwargs.pop("headers", {}) or {})
        stale_token = self.access_token
        headers = {**req_headers, **self._headers()}
        start = time.perf_counter()
        resp = self._client().request(method, path, headers=headers, **kwargs)
        latency_ms = (time.perf_counter() - start) * 1000.0
        if (
            resp.status_code == 401
            and not path.startswith("/api/v1/auth/")
            and self._refresh_access_token(stale_token)
        ):
            retry_headers = {**req_headers, **self._headers()}
            start = time.perf_counter()
            resp = self._client().request(method, path, headers=retry_headers, **kwargs)
            latency_ms = (time.perf_counter() - start) * 1000.0
        if resp.status_code >= 400:
            raise RuntimeError(
                f"{method} {path} failed with HTTP {resp.status_code}: {resp.text[:800]}"
            )
        return resp.json(), latency_ms

    def get_health_ready(self) -> dict[str, Any]:
        data, _ = self._request("GET", "/api/v1/health/ready")
        return data

    def get_settings(self) -> dict[str, Any]:
        data, _ = self._request("GET", "/api/v1/settings")
        return data

    def authenticate(
        self,
        *,
        email: str = "benchadmin@truthguard.local",
        username: str = "benchadmin",
        full_name: str = "Benchmark Admin",
        password: str = "TruthGuardBench!2026",
    ) -> dict[str, Any]:
        """Bootstrap first admin if uninitialized; otherwise log in."""
        self._auth_username = username
        self._auth_password = password
        status, _ = self._request("GET", "/api/v1/auth/bootstrap-status")
        if not status.get("auth_required", True):
            return {"auth_required": False}
        if not status.get("initialized", False):
            data, _ = self._request(
                "POST",
                "/api/v1/auth/bootstrap",
                json={
                    "email": email,
                    "username": username,
                    "full_name": full_name,
                    "password": password,
                },
            )
            self.access_token = data["access_token"]
            return data
        data, _ = self._request(
            "POST",
            "/api/v1/auth/login",
            json={"identifier": username, "password": password},
        )
        self.access_token = data["access_token"]
        return data

    def upload_document(self, file_path: Path, *, auto_process: bool = False) -> tuple[dict[str, Any], float]:
        content = file_path.read_bytes()
        files = [("files", (file_path.name, content, "application/octet-stream"))]
        data, latency_ms = self._request(
            "POST",
            "/api/v1/documents/upload",
            params={"auto_process": str(auto_process).lower()},
            files=files,
        )
        items = data.get("items") or []
        if not items:
            raise RuntimeError(f"Empty upload response for {file_path.name}")
        item = items[0]
        if item.get("document_id"):
            with self._clients_lock:
                self.uploaded_doc_ids.append(item["document_id"])
        return item, latency_ms

    def get_document(self, document_id: str) -> tuple[dict[str, Any], float]:
        return self._request("GET", f"/api/v1/documents/{document_id}")

    def archive_document(self, document_id: str, *, archived: bool = True) -> dict[str, Any]:
        data, _ = self._request(
            "PATCH",
            f"/api/v1/documents/{document_id}/archive",
            json={"archived": archived},
        )
        return data

    def extract_evidence(self, document_id: str) -> tuple[dict[str, Any], float]:
        return self._request("POST", f"/api/v1/documents/{document_id}/evidence/extract")

    def get_evidence(self, document_id: str) -> tuple[list[dict[str, Any]], float]:
        items: list[dict[str, Any]] = []
        offset = 0
        total_ms = 0.0
        while True:
            page, ms = self._request(
                "GET",
                f"/api/v1/documents/{document_id}/evidence",
                params={"offset": offset, "limit": 100},
            )
            total_ms += ms
            batch = page.get("items") or []
            items.extend(batch)
            if len(items) >= int(page.get("total", len(items))) or not batch:
                break
            offset += len(batch)
        return items, total_ms

    def extract_claims(self, document_id: str, *, use_llm: bool = False) -> tuple[dict[str, Any], float]:
        return self._request(
            "POST",
            f"/api/v1/documents/{document_id}/claims/extract",
            json={"use_llm": use_llm},
        )

    def get_claims(self, document_id: str) -> tuple[list[dict[str, Any]], float]:
        items: list[dict[str, Any]] = []
        offset = 0
        total_ms = 0.0
        while True:
            page, ms = self._request(
                "GET",
                f"/api/v1/documents/{document_id}/claims",
                params={"offset": offset, "limit": 100},
            )
            total_ms += ms
            batch = page.get("items") or []
            items.extend(batch)
            if len(items) >= int(page.get("total", len(items))) or not batch:
                break
            offset += len(batch)
        return items, total_ms

    def extract_amendments(self, document_id: str) -> tuple[dict[str, Any], float]:
        return self._request(
            "POST",
            f"/api/v1/documents/{document_id}/amendments/extract",
            json={"create_relationships": True},
        )

    def get_document_lineage(self, document_id: str) -> tuple[dict[str, Any], float]:
        return self._request("GET", f"/api/v1/amendments/documents/{document_id}/lineage")

    def resolve_temporal_policy(
        self,
        *,
        entity: str,
        attribute: str,
        as_of_date: str,
        target_document_id: str | None = None,
        clause_id: str | None = None,
    ) -> tuple[dict[str, Any], float]:
        params = {"clause_id": clause_id} if clause_id else None
        payload: dict[str, Any] = {
            "entity": entity,
            "attribute": attribute,
            "as_of_date": as_of_date,
            "target_document_id": target_document_id,
        }
        return self._request("POST", "/api/v1/amendments/resolve", params=params, json=payload)

    def compare_claims(
        self,
        *,
        claim_ids: list[str],
        as_of_date: str | None = None,
    ) -> tuple[dict[str, Any], float]:
        return self._request(
            "POST",
            "/api/v1/claims/compare",
            json={"claim_ids": claim_ids, "as_of_date": as_of_date},
        )

    def run_verification(
        self,
        *,
        query: str,
        document_ids: list[str],
        claim_ids: list[str],
        evidence_ids: list[str] | None = None,
        as_of_date: str | None = None,
        entity: str | None = None,
        attribute: str | None = None,
        clause_id: str | None = None,
    ) -> tuple[dict[str, Any], float]:
        payload: dict[str, Any] = {
            "query": query,
            "document_ids": document_ids,
            "claim_ids": claim_ids,
            "evidence_ids": evidence_ids or [],
            "as_of_date": as_of_date,
        }
        if entity:
            payload["entity"] = entity
        if attribute:
            payload["attribute"] = attribute
        if clause_id:
            payload["clause_id"] = clause_id
        return self._request("POST", "/api/v1/verification/run", json=payload)

    def run_reasoning(
        self,
        *,
        query: str,
        document_ids: list[str],
        claim_ids: list[str],
        verification_id: str | None = None,
        as_of_date: str | None = None,
        entity: str | None = None,
        attribute: str | None = None,
        clause_id: str | None = None,
    ) -> tuple[dict[str, Any], float]:
        payload: dict[str, Any] = {
            "query": query,
            "document_ids": document_ids,
            "claim_ids": claim_ids,
            "verification_id": verification_id,
            "as_of_date": as_of_date,
        }
        if entity:
            payload["entity"] = entity
        if attribute:
            payload["attribute"] = attribute
        if clause_id:
            payload["clause_id"] = clause_id
        return self._request("POST", "/api/v1/reasoning/run", json=payload)

    def rebuild_graph(self) -> tuple[dict[str, Any], float]:
        return self._request("POST", "/api/v1/graph/rebuild")

    def get_graph(self, *, refresh: bool = False) -> tuple[dict[str, Any], float]:
        return self._request(
            "GET",
            "/api/v1/graph",
            params={"refresh": str(refresh).lower()},
        )

    def get_graph_lineage(self, document_id: str) -> tuple[dict[str, Any], float]:
        return self._request("GET", f"/api/v1/graph/lineage/{document_id}")

    def list_reviews(self) -> tuple[list[dict[str, Any]], float]:
        items: list[dict[str, Any]] = []
        offset = 0
        total_ms = 0.0
        while True:
            page, ms = self._request(
                "GET",
                "/api/v1/reviews",
                params={"offset": offset, "limit": 100},
            )
            total_ms += ms
            batch = page.get("items") or []
            items.extend(batch)
            if len(items) >= int(page.get("total", len(items))) or not batch:
                break
            offset += len(batch)
        return items, total_ms

    def run_document_workflow(
        self, document_id: str, *, async_mode: bool = False
    ) -> tuple[dict[str, Any], float]:
        return self._request(
            "POST",
            f"/api/v1/workflows/documents/{document_id}/process",
            params={"async_mode": str(async_mode).lower()},
        )

    def cleanup_uploaded_documents(self, *, confirm_delete: bool) -> int:
        """Soft-archive benchmark documents on external servers only when explicitly confirmed."""
        if not confirm_delete:
            return 0
        archived_count = 0
        for doc_id in list(self.uploaded_doc_ids):
            try:
                self.archive_document(doc_id, archived=True)
                archived_count += 1
            except Exception:  # noqa: BLE001
                pass
        return archived_count
