# feature_tree/embeddings.py
"""Semantic search using ChromaDB + OpenRouter API for embeddings."""

import hashlib
import json
import os
import time
import threading
from datetime import datetime, timedelta, UTC
from pathlib import Path
from typing import Optional, Callable, TYPE_CHECKING

import httpx

if TYPE_CHECKING:
    from feature_tree.db import FeatureDB

# Lazy imports for optional dependencies
_chroma_client = None
_chroma_available = None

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


def _check_chroma_available() -> bool:
    """Check if chromadb is available."""
    global _chroma_available
    if _chroma_available is None:
        try:
            import chromadb
            _chroma_available = True
        except ImportError:
            _chroma_available = False
    return _chroma_available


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


def get_chroma_client(db_path: Path):
    """Get or create ChromaDB client for the given path."""
    global _chroma_client

    if not _check_chroma_available():
        return None

    import chromadb

    chroma_path = db_path / "chroma"
    chroma_path.mkdir(exist_ok=True)

    # Create new client if path changed or not initialized
    if _chroma_client is None:
        _chroma_client = chromadb.PersistentClient(path=str(chroma_path))

    return _chroma_client


def collection_name(kind: str, model: str) -> str:
    """The Chroma collection for one kind of item ("features" or "workflows") and one model.

    Vectors from different models can't be compared, and usually differ in size,
    so each model gets its own collection.
    """
    digest = hashlib.sha1(model.encode("utf-8")).hexdigest()[:12]
    return f"{kind}-{digest}"


def get_collection(client, kind: str, model: str):
    return client.get_or_create_collection(
        collection_name(kind, model), metadata={"model": model}, embedding_function=None
    )


def drop_other_collections(client, model: str) -> list[str]:
    """Delete collections built with other models, including the unversioned v3 ones."""
    keep = {collection_name("features", model), collection_name("workflows", model)}
    dropped = []
    for collection in client.list_collections():
        name = getattr(collection, "name", collection)
        is_ours = name in ("features", "workflows") or name.startswith(("features-", "workflows-"))
        if is_ours and name not in keep:
            client.delete_collection(name)
            dropped.append(name)
    return dropped


def sync_index(db, db_path: Path) -> int:
    """Queue every active item that the current model's index doesn't have yet.

    This rebuilds the index after a model change, and embeds items that were
    added while no API key was set. Returns the number of items queued.
    """
    config = get_embedding_config()
    if not config.get("api_key"):
        return 0
    client = get_chroma_client(db_path)
    if client is None:
        return 0

    drop_other_collections(client, config["model"])
    queued = 0
    for item_type, kind in (("feature", "features"), ("workflow", "workflows")):
        indexed = set(get_collection(client, kind, config["model"]).get(include=[])["ids"])
        for item_id in db.list_active_ids(item_type):
            if item_id not in indexed and db.queue_embed_job(item_type, item_id):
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
    """How many items the current model's index holds, or None if it can't be read."""
    config = get_embedding_config()
    if not config.get("api_key"):
        return None
    client = get_chroma_client(db_path)
    if client is None:
        return None
    try:
        return get_collection(client, kind, config["model"]).count()
    except Exception:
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


def embed_feature(feature: dict, db_path: Path) -> bool:
    """Add or update feature embedding in ChromaDB.

    Returns True if successful, False if embeddings not available.
    """
    # Check API key FIRST - skip ChromaDB entirely if no key
    config = get_embedding_config()
    if not config.get("api_key"):
        return False

    text = feature_to_text(feature)
    embedding = request_embedding(text, config)

    # Only NOW touch ChromaDB
    client = get_chroma_client(db_path)
    if client is None:
        return False

    collection = get_collection(client, "features", config["model"])

    collection.upsert(
        ids=[feature["id"]],
        embeddings=[embedding],
        documents=[text],
        metadatas=[{
            "status": feature.get("status", "planned"),
            "being_modified": feature.get("being_modified", "none"),
        }],
    )

    return True


def embed_workflow(workflow: dict, db_path: Path) -> bool:
    """Add or update workflow embedding in ChromaDB."""
    # Check API key FIRST - skip ChromaDB entirely if no key
    config = get_embedding_config()
    if not config.get("api_key"):
        return False

    text = workflow_to_text(workflow)
    embedding = request_embedding(text, config)

    # Only NOW touch ChromaDB
    client = get_chroma_client(db_path)
    if client is None:
        return False

    collection = get_collection(client, "workflows", config["model"])

    collection.upsert(
        ids=[workflow["id"]],
        embeddings=[embedding],
        documents=[text],
        metadatas=[{
            "status": workflow.get("status", "planned"),
        }],
    )

    return True


def _semantic_search(kind: str, query: str, db_path: Path, n_results: int) -> list[str]:
    """IDs of the closest active items. [] when no key is set or the index is empty.

    Raises SemanticSearchUnavailable when a key is set but the search can't run.
    """
    config = get_embedding_config()
    if not config.get("api_key"):
        return []

    client = get_chroma_client(db_path)
    if client is None:
        raise SemanticSearchUnavailable("chromadb isn't installed")
    try:
        collection = get_collection(client, kind, config["model"])
        if collection.count() == 0:
            return []
    except Exception as e:
        raise SemanticSearchUnavailable(f"the search index couldn't be opened ({type(e).__name__})") from e

    embedding = request_embedding(query, config, input_type="query")
    try:
        results = collection.query(
            query_embeddings=[embedding],
            n_results=n_results,
            where={"status": {"$ne": "archived"}},
        )
    except Exception as e:
        raise SemanticSearchUnavailable(f"the search index failed ({type(e).__name__}: {str(e)[:100]})") from e
    return results["ids"][0] if results["ids"] else []


def search_features_semantic(query: str, db_path: Path, n_results: int = 10) -> list[str]:
    """Semantic search for features. Returns feature IDs. See _semantic_search."""
    return _semantic_search("features", query, db_path, n_results)


def search_workflows_semantic(query: str, db_path: Path, n_results: int = 10) -> list[str]:
    """Semantic search for workflows. Returns workflow IDs. See _semantic_search."""
    return _semantic_search("workflows", query, db_path, n_results)


def delete_feature_embedding(feature_id: str, db_path: Path) -> bool:
    """Remove feature from ChromaDB."""
    # Check API key FIRST - skip ChromaDB entirely if no key
    config = get_embedding_config()
    if not config.get("api_key"):
        return False

    client = get_chroma_client(db_path)
    if client is None:
        return False

    try:
        collection = get_collection(client, "features", config["model"])
        collection.delete(ids=[feature_id])
        return True
    except Exception:
        return False


def delete_workflow_embedding(workflow_id: str, db_path: Path) -> bool:
    """Remove workflow from ChromaDB."""
    # Check API key FIRST - skip ChromaDB entirely if no key
    config = get_embedding_config()
    if not config.get("api_key"):
        return False

    client = get_chroma_client(db_path)
    if client is None:
        return False

    try:
        collection = get_collection(client, "workflows", config["model"])
        collection.delete(ids=[workflow_id])
        return True
    except Exception:
        return False
