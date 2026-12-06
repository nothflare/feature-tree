# feature_tree/embeddings.py
"""Semantic search: embeddings from an OpenRouter model, stored in the project's SQLite file."""

import hashlib
import json
import os
import shutil
import sqlite3
import time
import threading
from datetime import datetime, timedelta, UTC
from pathlib import Path
from typing import Optional, Callable, TYPE_CHECKING

import httpx
import numpy as np

if TYPE_CHECKING:
    from feature_tree.db import FeatureDB

# Background embedding worker
_embed_worker: threading.Thread = None
_embed_worker_stop = threading.Event()
_db_path_for_worker: Path = None

DEFAULT_MODEL = "mongodb/voyage-4-large"

# Retry configuration
MAX_RETRY_ATTEMPTS = 3
RETRY_BACKOFF_BASE = 2  # seconds, doubles each attempt: 2, 4, 8
POLL_INTERVAL = 2.0  # seconds between queue checks


def _get_worker_db():
    """Get a fresh DB connection for the worker thread."""
    from feature_tree.db import FeatureDB
    if _db_path_for_worker is None:
        return None
    db_file = _db_path_for_worker / "features.db"
    return FeatureDB(str(db_file))


def _embedding_worker(status_callback: Callable[[str, str, dict], None]):
    """Background worker that processes embedding jobs from DB queue with auto-retry.

    Polls DB for ready jobs, processes them, handles retries with backoff.
    Survives restarts - pending jobs are persisted in SQLite.
    """
    db = _get_worker_db()
    if db is not None:
        try:
            db.reset_embed_queue_for_startup()
            sync_index(db, _db_path_for_worker)
        except Exception:
            pass
        finally:
            db.close()

    while not _embed_worker_stop.is_set():
        db = _get_worker_db()
        if db is None:
            time.sleep(POLL_INTERVAL)
            continue

        try:
            job = db.get_next_embed_job()
            if job is None:
                db.close()
                time.sleep(POLL_INTERVAL)
                continue

            item_type = job["item_type"]
            item_id = job["item_id"]
            attempt = job["attempt"]

            # Fetch actual item data
            if item_type == "feature":
                item_data = db.get_feature(item_id)
            else:
                item_data = db.get_workflow(item_id)

            if item_data is None:
                # Item was deleted, remove from queue
                db.delete_embed_job(item_type, item_id)
                db.close()
                continue

            # Try embedding
            try:
                if item_type == "feature":
                    success = embed_feature(item_data, _db_path_for_worker)
                else:
                    success = embed_workflow(item_data, _db_path_for_worker)

                if success:
                    # Success - remove from queue, update status
                    db.delete_embed_job(item_type, item_id)
                    status = {"status": "success", "at": datetime.now(UTC).isoformat()}
                    status_callback(item_type, item_id, status)
                else:
                    # Failed - retry or give up
                    _handle_failure(db, item_type, item_id, attempt, "embedding_unavailable", status_callback)

            except Exception as e:
                _handle_failure(db, item_type, item_id, attempt, str(e), status_callback)

        except Exception:
            pass  # DB error, will retry next poll
        finally:
            try:
                db.close()
            except Exception:
                pass

        # Small sleep to prevent tight loop
        time.sleep(0.1)


def _handle_failure(db, item_type: str, item_id: str, attempt: int, error: str,
                    status_callback: Callable[[str, str, dict], None]):
    """Handle embedding failure - retry with backoff or wait for restart."""
    if attempt < MAX_RETRY_ATTEMPTS:
        backoff = RETRY_BACKOFF_BASE * (2 ** (attempt - 1))
        next_retry = (datetime.now(UTC) + timedelta(seconds=backoff)).isoformat()
        db.update_embed_job_retry(item_type, item_id, attempt + 1, next_retry)
        status = {
            "status": "retrying",
            "attempt": attempt + 1,
            "error": error,
            "next_retry_in": backoff,
            "at": datetime.now(UTC).isoformat()
        }
        status_callback(item_type, item_id, status)
    else:
        # Max retries exceeded - keep in queue for next startup (likely network issue)
        # Set next_retry_at to far future so it won't be picked up this session
        # On next startup, reset_stale_jobs() will clear this
        far_future = (datetime.now(UTC) + timedelta(days=365)).isoformat()
        db.update_embed_job_retry(item_type, item_id, attempt, far_future)
        status = {
            "status": "failed_will_retry",
            "error": error,
            "attempts": attempt,
            "message": "will retry on next startup",
            "at": datetime.now(UTC).isoformat()
        }
        status_callback(item_type, item_id, status)


def start_embed_worker(db_path: Path, status_callback: Callable[[str, str, dict], None]):
    """Start the background embedding worker thread.

    db_path: Path to .feat-tree directory containing features.db
    status_callback(item_type, item_id, status_dict) is called when each job completes.
    """
    global _embed_worker, _embed_worker_stop, _db_path_for_worker

    if _embed_worker is not None and _embed_worker.is_alive():
        return  # Already running

    _db_path_for_worker = db_path

    _embed_worker_stop.clear()
    _embed_worker = threading.Thread(
        target=_embedding_worker,
        args=(status_callback,),
        daemon=True,
        name="EmbeddingWorker"
    )
    _embed_worker.start()


def stop_embed_worker():
    """Stop the background embedding worker thread."""
    global _embed_worker

    if _embed_worker is None:
        return

    _embed_worker_stop.set()
    _embed_worker.join(timeout=5.0)
    _embed_worker = None


def queue_embed_feature(db, feature_id: str) -> bool:
    """Queue a feature for background embedding.

    Returns True if queued, False if no API key configured.
    """
    config = get_embedding_config()
    if not config.get("api_key"):
        return False

    return db.queue_embed_job("feature", feature_id)


def queue_embed_workflow(db, workflow_id: str) -> bool:
    """Queue a workflow for background embedding.

    Returns True if queued, False if no API key configured.
    """
    config = get_embedding_config()
    if not config.get("api_key"):
        return False

    return db.queue_embed_job("workflow", workflow_id)


def _get_api_key() -> str:
    """The embedding API key, or "" when none is set.

    FT_EMBEDDING_API_KEY from the user's environment wins. Otherwise the plugin
    setting is used, which plugin.json passes in as FT_PLUGIN_EMBEDDING_API_KEY.
    A value still starting with "${" is a placeholder Claude Code didn't fill in.
    """
    for name in ("FT_EMBEDDING_API_KEY", "FT_PLUGIN_EMBEDDING_API_KEY"):
        value = os.environ.get(name, "").strip()
        if value and not value.startswith("${"):
            return value
    return ""


def get_embedding_config() -> dict:
    """Get embedding configuration from environment or defaults.

    Environment variables:
    - FT_EMBEDDING_ENDPOINT: OpenRouter API endpoint (default: https://openrouter.ai/api/v1/embeddings)
    - FT_EMBEDDING_MODEL: Model to use (default: mongodb/voyage-4-large)
    - FT_EMBEDDING_API_KEY: API key for OpenRouter (or the plugin's embedding_api_key setting)
    """
    return {
        "endpoint": os.environ.get("FT_EMBEDDING_ENDPOINT", "https://openrouter.ai/api/v1/embeddings"),
        "model": os.environ.get("FT_EMBEDDING_MODEL", DEFAULT_MODEL),
        "api_key": _get_api_key(),
    }


ITEM_TABLES = {"feature": "features", "workflow": "workflows"}


def _item_type(kind: str) -> str:
    """Accept "feature", "features", "workflow" or "workflows"."""
    return "feature" if kind.startswith("feature") else "workflow"


def _connect(db_path: Path) -> sqlite3.Connection:
    """A connection to the project's database for reading and writing vectors."""
    conn = sqlite3.connect(str(db_path / "features.db"), timeout=15)
    conn.execute(EMBEDDINGS_TABLE_SQL)
    return conn


EMBEDDINGS_TABLE_SQL = """
    CREATE TABLE IF NOT EXISTS embeddings (
        item_type  TEXT NOT NULL,
        item_id    TEXT NOT NULL,
        model      TEXT NOT NULL,
        text_hash  TEXT NOT NULL,
        vector     BLOB NOT NULL,
        updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (item_type, item_id, model)
    )
"""


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def item_text(item_type: str, item: dict) -> str:
    return feature_to_text(item) if item_type == "feature" else workflow_to_text(item)


def sync_index(db, db_path: Path) -> int:
    """Queue every active item whose vector for the current model is missing or out of date.

    This rebuilds the index after a model change, embeds items that were added
    while no API key was set, and catches text that changed while no worker ran.
    Vectors from other models are deleted. Returns the number of items queued.
    """
    config = get_embedding_config()
    if not config.get("api_key"):
        return 0

    # ChromaDB held the vectors before v5; its folder is a cache nothing reads any more.
    shutil.rmtree(db_path / "chroma", ignore_errors=True)

    conn = _connect(db_path)
    try:
        with conn:
            conn.execute("DELETE FROM embeddings WHERE model != ?", (config["model"],))
            for item_type, table in ITEM_TABLES.items():
                conn.execute(
                    f"DELETE FROM embeddings WHERE item_type = ? AND item_id NOT IN (SELECT id FROM {table})",
                    (item_type,),
                )
        stored = {
            (row[0], row[1]): row[2]
            for row in conn.execute(
                "SELECT item_type, item_id, text_hash FROM embeddings WHERE model = ?", (config["model"],)
            )
        }
    finally:
        conn.close()

    queued = 0
    for item_type, table in ITEM_TABLES.items():
        rows = db.conn.execute(f"SELECT * FROM {table} WHERE status != 'archived'").fetchall()
        for row in rows:
            item = dict(row)
            if stored.get((item_type, item["id"])) != text_hash(item_text(item_type, item)):
                if db.queue_embed_job(item_type, item["id"]):
                    queued += 1
    return queued


class SemanticSearchUnavailable(Exception):
    """Semantic search or embedding couldn't run. The message says why, for the agent."""


def _api_error_message(response) -> str:
    try:
        message = response.json().get("error", {}).get("message", "")
    except Exception:
        message = response.text
    message = " ".join(str(message).split())
    return message[:150] or "no details"


def request_embedding(text: str, config: dict, input_type: str = "document") -> list[float]:
    """Embed text with the configured model. Raises SemanticSearchUnavailable on failure.

    input_type is "document" for stored items and "query" for searches. Models
    such as Voyage use it to embed short queries differently from documents,
    which matters a lot for one-word queries like "auth". OpenRouter accepts it
    for every model, and models without the distinction ignore it.
    """
    try:
        response = httpx.post(
            config["endpoint"],
            headers={
                "Authorization": f"Bearer {config['api_key']}",
                "Content-Type": "application/json",
            },
            json={
                "model": config["model"],
                "input": text,
                "input_type": input_type,
            },
            timeout=30.0,
        )
    except httpx.HTTPError as e:
        raise SemanticSearchUnavailable(f"the embedding request failed ({type(e).__name__})") from e

    if response.status_code != 200:
        raise SemanticSearchUnavailable(
            f"the embedding API returned HTTP {response.status_code}: {_api_error_message(response)}"
        )
    try:
        return response.json()["data"][0]["embedding"]
    except (ValueError, KeyError, IndexError, TypeError) as e:
        raise SemanticSearchUnavailable(
            f"the embedding API returned an unexpected response: {_api_error_message(response)}"
        ) from e


def get_embedding(text: str, config: dict = None, input_type: str = "document") -> Optional[list[float]]:
    """Embedding vector for text, or None if no API key is set or the request fails."""
    if config is None:
        config = get_embedding_config()
    if not config.get("api_key"):
        return None
    try:
        return request_embedding(text, config, input_type)
    except SemanticSearchUnavailable:
        return None


def index_count(kind: str, db_path: Path) -> Optional[int]:
    """How many active items have a vector for the current model, or None if unknown."""
    config = get_embedding_config()
    if not config.get("api_key"):
        return None
    item_type = _item_type(kind)
    try:
        conn = _connect(db_path)
        try:
            return conn.execute(
                f"SELECT COUNT(*) FROM embeddings e JOIN {ITEM_TABLES[item_type]} t ON t.id = e.item_id "
                "WHERE e.item_type = ? AND e.model = ? AND t.status != 'archived'",
                (item_type, config["model"]),
            ).fetchone()[0]
        finally:
            conn.close()
    except sqlite3.Error:
        return None


def feature_to_text(feature: dict) -> str:
    """Convert feature to searchable text for embedding."""
    parts = [
        feature.get("id", ""),
        feature.get("name", ""),
        feature.get("description", "") or "",
        feature.get("technical_notes", "") or "",
    ]

    # Add files
    files = feature.get("files")
    if files:
        if isinstance(files, str):
            files = json.loads(files)
        parts.extend(files)

    # Add code symbols (handle both old and new format)
    symbols = feature.get("code_symbols")
    if symbols:
        if isinstance(symbols, str):
            symbols = json.loads(symbols)
        for sym in symbols:
            if isinstance(sym, dict):
                parts.append(sym.get("name", ""))
            else:
                parts.append(str(sym))

    # Add uses (dependencies) - searching "database" finds features using INFRA.database
    uses = feature.get("uses")
    if uses:
        if isinstance(uses, str):
            uses = json.loads(uses)
        parts.extend(uses)

    return " ".join(filter(None, parts))


def workflow_to_text(workflow: dict) -> str:
    """Convert workflow to searchable text for embedding."""
    parts = [
        workflow.get("id", ""),
        workflow.get("name", ""),
        workflow.get("description", "") or "",
        workflow.get("purpose", "") or "",
    ]

    depends = workflow.get("depends_on")
    if depends:
        if isinstance(depends, str):
            depends = json.loads(depends)
        parts.extend(depends)

    # Add steps - searching "verify conversation" finds workflows with that step
    steps = workflow.get("steps")
    if steps:
        if isinstance(steps, str):
            steps = json.loads(steps)
        parts.extend(steps)

    return " ".join(filter(None, parts))


def embed_item(item_type: str, item: dict, db_path: Path) -> bool:
    """Store the item's vector for the current model. False if no API key is set.

    Skips the API call when the stored vector was made from the same text.
    Raises SemanticSearchUnavailable when the embedding request fails.
    """
    config = get_embedding_config()
    if not config.get("api_key"):
        return False

    text = item_text(item_type, item)
    digest = text_hash(text)
    conn = _connect(db_path)
    try:
        row = conn.execute(
            "SELECT text_hash FROM embeddings WHERE item_type = ? AND item_id = ? AND model = ?",
            (item_type, item["id"], config["model"]),
        ).fetchone()
        if row and row[0] == digest:
            return True
        vector = np.asarray(request_embedding(text, config, input_type="document"), dtype=np.float32)
        with conn:
            conn.execute(
                """INSERT INTO embeddings (item_type, item_id, model, text_hash, vector, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT (item_type, item_id, model) DO UPDATE SET
                       text_hash = excluded.text_hash, vector = excluded.vector,
                       updated_at = excluded.updated_at""",
                (item_type, item["id"], config["model"], digest, vector.tobytes(),
                 datetime.now(UTC).isoformat()),
            )
        return True
    finally:
        conn.close()


def embed_feature(feature: dict, db_path: Path) -> bool:
    return embed_item("feature", feature, db_path)


def embed_workflow(workflow: dict, db_path: Path) -> bool:
    return embed_item("workflow", workflow, db_path)


def _semantic_search(kind: str, query: str, db_path: Path, n_results: int) -> list[str]:
    """IDs of the closest active items. [] when no key is set or nothing is indexed yet.

    Raises SemanticSearchUnavailable when a key is set but the search can't run.
    """
    config = get_embedding_config()
    if not config.get("api_key"):
        return []

    item_type = _item_type(kind)
    try:
        conn = _connect(db_path)
        try:
            rows = conn.execute(
                f"SELECT e.item_id, e.vector FROM embeddings e "
                f"JOIN {ITEM_TABLES[item_type]} t ON t.id = e.item_id "
                "WHERE e.item_type = ? AND e.model = ? AND t.status != 'archived'",
                (item_type, config["model"]),
            ).fetchall()
        finally:
            conn.close()
    except sqlite3.Error as e:
        raise SemanticSearchUnavailable(f"the vector table couldn't be read ({e})") from e
    if not rows:
        return []

    query_vector = np.asarray(request_embedding(query, config, input_type="query"), dtype=np.float32)
    vectors = [np.frombuffer(blob, dtype=np.float32) for _, blob in rows]
    keep = [i for i, v in enumerate(vectors) if v.shape == query_vector.shape]
    if not keep:
        raise SemanticSearchUnavailable("the stored vectors don't match the model's vector size")
    matrix = np.vstack([vectors[i] for i in keep])
    scores = matrix @ query_vector / (np.linalg.norm(matrix, axis=1) * np.linalg.norm(query_vector) + 1e-12)
    return [rows[keep[i]][0] for i in np.argsort(-scores)[:n_results]]


def search_features_semantic(query: str, db_path: Path, n_results: int = 10) -> list[str]:
    """Semantic search for features. Returns feature IDs. See _semantic_search."""
    return _semantic_search("features", query, db_path, n_results)


def search_workflows_semantic(query: str, db_path: Path, n_results: int = 10) -> list[str]:
    """Semantic search for workflows. Returns workflow IDs. See _semantic_search."""
    return _semantic_search("workflows", query, db_path, n_results)


def delete_embedding(item_type: str, item_id: str, db_path: Path) -> bool:
    """Remove an item's vectors for every model."""
    if not (db_path / "features.db").exists():
        return False
    conn = _connect(db_path)
    try:
        with conn:
            conn.execute("DELETE FROM embeddings WHERE item_type = ? AND item_id = ?", (item_type, item_id))
        return True
    finally:
        conn.close()


def delete_feature_embedding(feature_id: str, db_path: Path) -> bool:
    return delete_embedding("feature", feature_id, db_path)


def delete_workflow_embedding(workflow_id: str, db_path: Path) -> bool:
    return delete_embedding("workflow", workflow_id, db_path)
