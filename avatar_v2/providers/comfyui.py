from __future__ import annotations

import hashlib
import inspect
import ipaddress
import json
import mimetypes
import re
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

import httpx

from ..models import ProviderConfig, RenderJob
from ..workflows_builder import BUILTIN_BUILDERS, with_tiled_vae, with_wan_end_frame


def _canonicalize_comfy_value(value: Any) -> Any:
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if value.is_integer():
            return int(value)
        return round(value, 6)
    if isinstance(value, (list, tuple)):
        if (
            len(value) == 2
            and isinstance(value[0], (str, int))
            and not isinstance(value[0], bool)
            and isinstance(value[1], int)
            and not isinstance(value[1], bool)
        ):
            return [str(value[0]), int(value[1])]
        return [_canonicalize_comfy_value(item) for item in value]
    if isinstance(value, dict):
        return {
            str(k): _canonicalize_comfy_value(v)
            for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))
        }
    return value


def canonicalize_comfy_graph(graph: Any) -> dict[str, Any] | None:
    """Canonicalize a ComfyUI API workflow graph for deterministic provenance comparison (F13)."""
    if not isinstance(graph, dict) or not graph:
        return None
    canonical: dict[str, Any] = {}
    for raw_nid, raw_node in sorted(graph.items(), key=lambda kv: str(kv[0])):
        if not isinstance(raw_node, dict):
            return None
        node_out: dict[str, Any] = {}
        for k, v in sorted(raw_node.items(), key=lambda kv: str(kv[0])):
            sk = str(k)
            if sk == "_meta":
                continue
            node_out[sk] = _canonicalize_comfy_value(v)
        canonical[str(raw_nid)] = node_out
    return canonical


def _canonical_comfy_json(graph: Any) -> str:
    """Serialize a canonical ComfyUI graph to type-preserving JSON (bool != int)."""
    canon = canonicalize_comfy_graph(graph)
    if canon is None:
        return ""
    try:
        return json.dumps(canon, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError):
        return ""


def comfy_graph_sha256(graph: Any) -> str:
    blob = _canonical_comfy_json(graph)
    if not blob:
        return ""
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def comfy_graphs_equivalent(submitted: Any, echoed: Any) -> bool:
    """Compare two ComfyUI graphs using type-preserving canonical JSON so true != 1 and false != 0 (F13)."""
    sub_json = _canonical_comfy_json(submitted)
    echo_json = _canonical_comfy_json(echoed)
    if not sub_json or not echo_json:
        return False
    return sub_json == echo_json


class ComfyUIExecutionError(RuntimeError):
    """A ComfyUI workflow executed but one of its nodes failed."""

    def __init__(
        self,
        message: str,
        *,
        partial_outputs: list[str] | None = None,
        history_item: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.partial_outputs: list[str] = list(partial_outputs or [])
        self.history_item: dict[str, Any] | None = history_item


class ComfyUICancelledError(RuntimeError):
    """A ComfyUI job was cancelled or interrupted before completion."""

    def __init__(self, message: str = "ComfyUI job cancelled", *, partial_outputs: list[str] | None = None) -> None:
        super().__init__(message)
        self.partial_outputs: list[str] = list(partial_outputs or [])


class ComfyUINotReadyError(RuntimeError):
    """ComfyUI is unreachable at the configured base URL."""


class RendererSubmissionError(OSError):
    """The renderer request cannot be associated with a verified submission."""


class RendererOwnershipError(PermissionError):
    """Raised when a global renderer operation (/free or global /interrupt) lacks proven ownership (F01 / RC-01)."""


def replace_placeholders(value: Any, mapping: dict[str, Any]) -> Any:
    if isinstance(value, dict):
        return {k: replace_placeholders(v, mapping) for k, v in value.items()}
    if isinstance(value, list):
        return [replace_placeholders(v, mapping) for v in value]
    if not isinstance(value, str):
        return value

    for key, replacement in mapping.items():
        token = "${" + key + "}"
        if value == token:
            return replacement
        if token in value and replacement is not None:
            value = value.replace(token, str(replacement))
    return value


_DYNAMIC_ASSET = re.compile(r"^(REF_IMAGE|IDENTITY_REF|BODY_REF|HAIR_REF|WARDROBE_REF|H3_PICTURE|H3_VIDEO|H3_AUDIO)_\d+$")


def _is_asset_key(key: str) -> bool:
    fixed = {
        "INIT_IMAGE",
        "LAST_FRAME",
        "MOTION_VIDEO",
        "SCENE_IMAGE",
        "AUDIO",
        "SOURCE_VIDEO",
        "SOURCE_IMAGE",
        "MASK_IMAGE",
    }
    return key in fixed or bool(_DYNAMIC_ASSET.match(key))


def _combo_options(spec: Any) -> list[str]:
    if not isinstance(spec, list) or not spec:
        return []
    head = spec[0]
    if isinstance(head, list):
        return [str(item) for item in head]
    if len(spec) > 1 and isinstance(spec[1], dict):
        options = spec[1].get("options", [])
        return [str(item) for item in options]
    return []


class ComfyUIProvider:
    def __init__(
        self,
        config: ProviderConfig,
        *,
        ownership_authorizer: Callable[[str, str], tuple[bool, str, str]] | None = None,
    ):
        self.config = config
        self.base_url = config.base_url.rstrip("/")
        self._ownership_authorizer = ownership_authorizer
        self._submission_lock = threading.RLock()
        self.submission_endpoint: str | None = None
        self.submission_client_id: str | None = None

    def _authorize_global_target(self, operation: str) -> str:
        """Authorize a global renderer operation and return the concrete pinned base URL (F01 / RC-01)."""
        if self._ownership_authorizer is None:
            raise RendererOwnershipError(f"Missing renderer ownership authorization for {operation}")
        ok, pinned_url, reason = self._ownership_authorizer(self.base_url, operation)
        if not ok or not str(pinned_url or "").strip():
            raise RendererOwnershipError(
                f"Refusing {operation} on unverified/unowned renderer {self.base_url} ({reason})."
            )
        from ..ownership import parse_endpoint_identity
        origin = parse_endpoint_identity(self.base_url)
        pinned = parse_endpoint_identity(pinned_url)
        if (not origin or not pinned or pinned[1] not in {"127.0.0.1", "::1"}
                or (origin[0], origin[2]) != (pinned[0], pinned[2])
                or origin[1] not in {"localhost", pinned[1]}):
            raise RendererOwnershipError("Renderer authorization did not pin the requested loopback endpoint")
        host = "[::1]" if pinned[1] == "::1" else pinned[1]
        return f"{pinned[0]}://{host}:{pinned[2]}"

    def _post_global(self, operation: str, route: str, payload: dict) -> None:
        target = self._authorize_global_target(operation)
        authorizer = self._ownership_authorizer
        connection = None

        def check_connection(event: str, info: dict) -> None:
            nonlocal connection
            if event == "connection.connect_tcp.complete":
                stream = info["return_value"]
                connection = (stream.get_extra_info("client_addr"), stream.get_extra_info("server_addr"))
            if event == "http11.send_request_headers.started":
                if connection is None or self._authorize_global_target(operation) != target:
                    raise RendererOwnershipError("Renderer connection ownership changed")
                if "connection" in inspect.signature(authorizer).parameters:
                    ok, pinned, reason = authorizer(self.base_url, operation, connection=connection)
                    if not ok or pinned != target:
                        raise RendererOwnershipError(f"Refusing connected renderer operation: {reason}")

        with httpx.Client(timeout=10, follow_redirects=False, trust_env=False) as client:
            response = client.post(f"{target}/{route}", json=payload, extensions={"trace": check_connection})
            if 300 <= getattr(response, "status_code", 200) < 400:
                raise RendererOwnershipError(f"Refusing HTTP redirect ({response.status_code}) on /{route}")
            response.raise_for_status()

    def health(self) -> dict[str, Any]:
        with httpx.Client(timeout=10) as client:
            response = client.get(f"{self.base_url}/system_stats")
            response.raise_for_status()
            return response.json()

    def system_stats(self, timeout: float = 3.0) -> dict[str, Any]:
        """Query ComfyUI /system_stats safely on loopback without redirects or proxy env (F14)."""
        with httpx.Client(timeout=timeout, follow_redirects=False, trust_env=False) as client:
            response = client.get(f"{self.base_url}/system_stats")
            response.raise_for_status()
            data = response.json()
            return data if isinstance(data, dict) else {}

    def latest_history_prompt_id(self, timeout: float = 2.0) -> str | None:
        """Return the most recently executed prompt_id from ComfyUI /history, '' if empty, or None if unavailable."""
        try:
            with httpx.Client(timeout=timeout, follow_redirects=False, trust_env=False) as client:
                response = client.get(f"{self.base_url}/history", params={"max_items": 5})
                response.raise_for_status()
                data = response.json()
        except Exception:
            return None
        if not isinstance(data, dict):
            return None
        if not data:
            return ""
        best_pid = ""
        best_seq = -1
        for pid, entry in data.items():
            seq = -1
            if isinstance(entry, dict):
                prompt_tuple = entry.get("prompt")
                if isinstance(prompt_tuple, list) and prompt_tuple and isinstance(prompt_tuple[0], (int, float)):
                    seq = int(prompt_tuple[0])
            if seq >= best_seq:
                best_seq = seq
                best_pid = str(pid)
        return best_pid

    def object_info(self, node_name: str | None = None) -> dict[str, Any]:
        suffix = f"/{node_name}" if node_name else ""
        with httpx.Client(timeout=20) as client:
            response = client.get(f"{self.base_url}/object_info{suffix}")
            response.raise_for_status()
            return response.json()

    def list_models(self) -> dict[str, list[str]]:
        result = {"diffusion_models": [], "text_encoders": [], "vae": []}
        queries = (
            ("UNETLoader", "unet_name", "diffusion_models"),
            ("CLIPLoader", "clip_name", "text_encoders"),
            ("VAELoader", "vae_name", "vae"),
        )
        for node_name, input_name, category in queries:
            try:
                info = self.object_info(node_name)
                spec = info[node_name]["input"]["required"][input_name]
                result[category] = _combo_options(spec)
            except (KeyError, httpx.HTTPError):
                continue
        return result

    def capabilities(self) -> dict[str, Any]:
        info = self.object_info()
        h3_nodes = sorted(
            name for name in info.keys()
            if "minimaxh3" in name.lower() or "minimax h3" in name.lower()
        )
        models = self.list_models()
        h3_diffusion = [name for name in models["diffusion_models"] if "minimax_h3" in name.lower()]
        h3_encoders = [name for name in models["text_encoders"] if "minimax" in name.lower() or "qwen3vl" in name.lower()]
        h3_vaes = [name for name in models["vae"] if "minimax_h3" in name.lower()]
        return {
            "h3_available": bool(h3_nodes),
            "h3_nodes": h3_nodes[:50],
            "node_count": len(info),
            "models": models,
            "h3_models": {
                "diffusion_models": h3_diffusion,
                "text_encoders": h3_encoders,
                "vae": h3_vaes,
            },
        }

    def upload_file(self, path: str | Path, *, subfolder: str = "avatar_v2", expected_sha256: str = "") -> str:
        src = Path(path).expanduser().resolve()
        if not src.is_file():
            raise FileNotFoundError(src)
        mime = mimetypes.guess_type(src.name)[0] or "application/octet-stream"
        with src.open("rb") as handle, httpx.Client(timeout=max(60, self.config.timeout_s)) as client:
            upload = handle
            if expected_sha256:
                import hashlib
                upload = handle.read()
                if hashlib.sha256(upload).hexdigest() != expected_sha256:
                    raise ValueError("Reference changed before upload")
            response = client.post(
                f"{self.base_url}/upload/image",
                data={"type": "input", "subfolder": subfolder, "overwrite": "false"},
                files={"image": (src.name, upload, mime)},
            )
            response.raise_for_status()
            data = response.json()
        name = data.get("name") or src.name
        returned_subfolder = data.get("subfolder") or subfolder
        return str(Path(returned_subfolder) / name) if returned_subfolder else str(name)

    def _copy_to_input(self, src: Path, job_id: str, key: str) -> str:
        from ..ownership import copy_file_exclusive

        if not self.config.input_dir:
            raise RuntimeError("input_dir not configured")
        input_dir = Path(self.config.input_dir).expanduser().resolve()
        input_dir.mkdir(parents=True, exist_ok=True)
        dest_name = f"avatar_v2_{job_id}_{key.lower()}_{src.name}"
        dest = input_dir / dest_name
        if src == dest:
            return dest_name
        created = copy_file_exclusive(src, input_dir, dest_name)
        return created.name

    def _stage_assets(self, job: RenderJob) -> dict[str, Any]:
        mapping = dict(job.asset_map)
        staged_by_path: dict[str, str] = {}
        for key, raw in list(mapping.items()):
            if not _is_asset_key(key) or not raw:
                continue
            src = Path(str(raw)).expanduser().resolve()
            if not src.exists():
                raise FileNotFoundError(f"{key} asset does not exist: {src}")
            expected = mapping.get(key + "_SHA256")
            if expected:
                from ..integrity import sha256_file
                if sha256_file(src) != expected:
                    raise ValueError(f"Selected {key} picture changed since admission")
            path_key = str(src)
            if path_key in staged_by_path:
                mapping[key] = staged_by_path[path_key]
                continue

            if self.config.input_dir:
                staged = self._copy_to_input(src, job.job_id, key)
                if expected and sha256_file(Path(self.config.input_dir) / staged) != expected:
                    raise ValueError(f"Staged {key} picture changed during copy")
            else:
                # Separate each logical reference on the ComfyUI server. Distinct
                # local files frequently share names such as body.png; a shared
                # overwrite subfolder would silently replace the earlier image.
                safe_job_id = re.sub(r"[^a-zA-Z0-9_.-]+", "_", job.job_id)
                safe_key = re.sub(r"[^a-zA-Z0-9_.-]+", "_", key.lower())
                staged = self.upload_file(src, subfolder=f"avatar_v2/{safe_job_id}/{safe_key}",
                                          **({"expected_sha256": expected} if expected else {}))
            staged_by_path[path_key] = staged
            mapping[key] = staged
        return mapping

    def resolve_workflow(
        self,
        workflow_path: str | Path,
        job: RenderJob,
        *,
        stage_assets: bool = True,
    ) -> dict[str, Any]:
        raw = str(workflow_path)
        if raw.startswith("builtin:"):
            engine = raw.split(":", 1)[1]
            builder = BUILTIN_BUILDERS.get(engine)
            if builder is None:
                raise RuntimeError(f"No builtin workflow builder for engine '{engine}'.")
            mapping = self._stage_assets(job) if stage_assets else dict(job.asset_map)
            return builder(mapping)
        workflow = json.loads(Path(workflow_path).read_text(encoding="utf-8"))
        mapping = self._stage_assets(job) if stage_assets else dict(job.asset_map)
        resolved = replace_placeholders(workflow, mapping)
        if mapping.get("LAST_FRAME"):
            resolved = with_wan_end_frame(resolved, str(mapping["LAST_FRAME"]))
        if mapping.get("TILED_VAE"):
            resolved = with_tiled_vae(resolved)
        return resolved

    def _submission_trace(self, *, submitting: bool = False):
        """Identify the connected service before HTTP headers leave this client."""
        configured = urlsplit(self.base_url)
        port = configured.port or (443 if configured.scheme == "https" else 80)
        host = (configured.hostname or "").rstrip(".").lower()
        peer = None

        def trace(event: str, info: dict) -> None:
            nonlocal peer
            if event == "connection.connect_tcp.complete":
                peer = info["return_value"].get_extra_info("server_addr")
            if event != "http11.send_request_headers.started":
                return
            if not peer or peer[1] != port:
                raise RendererSubmissionError("Renderer connection did not prove its configured port")
            address = ipaddress.ip_address(peer[0])
            if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
                address = address.ipv4_mapped
            if host == "localhost" and not address.is_loopback:
                raise RendererSubmissionError("localhost renderer resolved outside loopback")
            literal = f"[{address}]" if address.version == 6 else str(address)
            identity = f"{configured.scheme}://{literal}:{port}{configured.path.rstrip('/')}"
            if self.submission_endpoint and identity != self.submission_endpoint:
                raise RendererSubmissionError("Renderer endpoint changed after submission")
            if submitting:
                self.submission_endpoint = identity

        return {"trace": trace} if submitting or self.submission_endpoint else {}

    def queue(self, workflow: dict[str, Any]) -> str:
        with self._submission_lock:
            self.submission_endpoint = None
            self.submission_client_id = uuid.uuid4().hex
            with httpx.Client(timeout=30, trust_env=False, follow_redirects=False) as client:
                try:
                    response = client.post(f"{self.base_url}/prompt",
                                           json={"prompt": workflow, "client_id": self.submission_client_id},
                                           extensions=self._submission_trace(submitting=True))
                    response.raise_for_status()
                    data = response.json()
                except httpx.HTTPStatusError as exc:
                    if 400 <= exc.response.status_code < 500:
                        raise
                    raise RendererSubmissionError("Renderer acknowledgement is uncertain") from exc
                except (httpx.TransportError, ValueError) as exc:
                    raise RendererSubmissionError("Renderer acknowledgement is uncertain") from exc
            if not self.submission_endpoint:
                raise RendererSubmissionError("Renderer acknowledgement has no connected endpoint evidence")
            prompt_id = data.get("prompt_id") if isinstance(data, dict) else None
            if not isinstance(prompt_id, str) or re.fullmatch(r"[a-zA-Z0-9_-]{1,200}", prompt_id) is None:
                raise RendererSubmissionError("ComfyUI did not return a valid prompt ID")
            return prompt_id

    def interrupt(self, prompt_id: str | None = None, *, allow_global: bool = False) -> bool:
        """Cancel a specific ComfyUI prompt without disrupting unrelated work on a shared renderer.

        - If ``prompt_id`` is provided, removes it from ComfyUI's pending queue first; only sends
          a prompt-scoped ``POST /interrupt`` if ``prompt_id`` is currently running.
        - Refuses unscoped global ``POST /interrupt`` unless ``allow_global=True`` AND ownership is proven (F01).
        - Disables HTTP redirects on all ownership-sensitive cancellation requests.
        """
        pid = str(prompt_id or "").strip()
        with httpx.Client(timeout=10, follow_redirects=False, trust_env=False) as client:
            trace = self._submission_trace()
            request_args = {"extensions": trace} if trace else {}
            if pid:
                try:
                    q_resp = client.get(f"{self.base_url}/queue", **request_args)
                    q_resp.raise_for_status()
                    q_data = q_resp.json()
                except Exception:
                    q_data = {}
                pending = q_data.get("queue_pending") or []
                running = q_data.get("queue_running") or []
                pending_ids = {str(entry[1]) for entry in pending if isinstance(entry, list) and len(entry) >= 2}
                running_ids = {str(entry[1]) for entry in running if isinstance(entry, list) and len(entry) >= 2}
                if pid in pending_ids:
                    resp = client.post(f"{self.base_url}/queue", json={"delete": [pid]}, **request_args)
                    if 300 <= getattr(resp, "status_code", 200) < 400:
                        raise RendererOwnershipError(f"Refusing HTTP redirect ({resp.status_code}) on /queue delete")
                    resp.raise_for_status()
                    return True
                if pid in running_ids:
                    resp = client.post(f"{self.base_url}/interrupt", json={"prompt_id": pid}, **request_args)
                    if 300 <= getattr(resp, "status_code", 200) < 400:
                        raise RendererOwnershipError(f"Refusing HTTP redirect ({resp.status_code}) on /interrupt")
                    resp.raise_for_status()
                    return True
                if not allow_global:
                    return False
            if not allow_global:
                return False
            self._post_global("global_interrupt", "interrupt", {})
            return True

    def queue_status(self) -> dict[str, Any]:
        """Return queue occupancy so cache cleanup can stay idle-only."""
        with httpx.Client(timeout=10, follow_redirects=False) as client:
            response = client.get(f"{self.base_url}/queue")
            if 300 <= getattr(response, "status_code", 200) < 400:
                raise RendererOwnershipError(f"Refusing HTTP redirect ({response.status_code}) on /queue")
            response.raise_for_status()
            data = response.json()
        running = len(data.get("queue_running") or [])
        pending = len(data.get("queue_pending") or [])
        return {"running": running, "pending": pending, "busy": bool(running or pending)}

    def free_memory(self, *, unload_models: bool = True, free_memory: bool = True) -> None:
        """Ask an owned ComfyUI endpoint to unload models and release allocator/cache memory (F01 / RC-01).

        Enforces centralized ownership authorization, pins the concrete verified IP-literal endpoint,
        and disables HTTP redirects so transport behavior cannot redirect cleanup to an unrelated service.
        """
        self._post_global("free_memory", "free", {"unload_models": bool(unload_models), "free_memory": bool(free_memory)})

    def get_history_item(self, prompt_id: str) -> dict[str, Any] | None:
        """Fetch a single ComfyUI history record if present, or None if not yet recorded."""
        with httpx.Client(timeout=15) as client:
            response = client.get(f"{self.base_url}/history/{prompt_id}")
            response.raise_for_status()
            data = response.json()
        item = data.get(prompt_id) if isinstance(data, dict) else None
        return item if isinstance(item, dict) else None

    @staticmethod
    def _extract_execution_error(item: dict[str, Any]) -> str | None:
        status = item.get("status") or {}
        if not isinstance(status, dict):
            return None
        messages = status.get("messages") or []
        for message in reversed(messages):
            if isinstance(message, list) and len(message) >= 2 and message[0] == "execution_error":
                detail = message[1] if isinstance(message[1], dict) else {}
                return (
                    f"ComfyUI node {detail.get('node_id')} "
                    f"({detail.get('node_type')}) failed: "
                    f"{str(detail.get('exception_message', 'unknown error')).strip()}"
                )
        if status.get("status_str") == "error":
            return "ComfyUI execution failed without a node-level message"
        return None

    @staticmethod
    def _is_interrupted(item: dict[str, Any]) -> bool:
        status = item.get("status") or {}
        if not isinstance(status, dict):
            return False
        if status.get("status_str") == "interrupted":
            return True
        for message in status.get("messages") or []:
            if isinstance(message, list) and message and message[0] == "execution_interrupted":
                return True
        return False

    def wait(self, prompt_id: str, *, cancel_event: threading.Event | None = None) -> dict[str, Any]:
        deadline = time.monotonic() + self.config.timeout_s
        with httpx.Client(timeout=30, trust_env=False, follow_redirects=False) as client:
            trace = self._submission_trace()
            request_args = {"extensions": trace} if trace else {}
            while time.monotonic() < deadline:
                if cancel_event is not None and cancel_event.is_set():
                    try:
                        self.interrupt(prompt_id, allow_global=False)
                    except Exception:
                        pass
                    raise ComfyUICancelledError(f"ComfyUI job {prompt_id} was cancelled")
                response = client.get(f"{self.base_url}/history/{prompt_id}", **request_args)
                response.raise_for_status()
                data = response.json()
                if prompt_id in data:
                    item = data[prompt_id]
                    # RC-16: Always evaluate execution_error / interrupted BEFORE outputs, so partial
                    # artifacts from earlier nodes are NEVER promoted as a completed render!
                    err_msg = self._extract_execution_error(item)
                    if err_msg is not None:
                        raise ComfyUIExecutionError(
                            err_msg,
                            partial_outputs=self.output_files(item),
                            history_item=item,
                        )
                    if self._is_interrupted(item):
                        raise ComfyUICancelledError(
                            f"ComfyUI job {prompt_id} was interrupted",
                            partial_outputs=self.output_files(item),
                        )
                    status = item.get("status") if isinstance(item.get("status"), dict) else {}
                    status_str = str(status.get("status_str") or "").strip().lower()
                    # RC-16: Require explicit terminal completion from ComfyUI; never promote
                    # intermediate/preview outputs while status has no terminal marker.
                    if status.get("completed") is True and status_str == "success":
                        return item
                    if status.get("completed") is True or status_str == "success":
                        raise ComfyUIExecutionError("Renderer ended without a terminal success status",
                                                    partial_outputs=self.output_files(item), history_item=item)
                if cancel_event is not None:
                    if cancel_event.wait(timeout=1.5):
                        try:
                            self.interrupt(prompt_id, allow_global=False)
                        except Exception:
                            pass
                        raise ComfyUICancelledError(f"ComfyUI job {prompt_id} was cancelled")
                else:
                    time.sleep(1.5)
        raise TimeoutError(f"ComfyUI job {prompt_id} exceeded {self.config.timeout_s}s")

    @staticmethod
    def output_files(history_item: dict[str, Any], *, final_only: bool = False) -> list[str]:
        found: list[str] = []
        for node_output in (history_item.get("outputs") or {}).values():
            if not isinstance(node_output, dict):
                continue
            for key in ("images", "gifs", "videos", "audio"):
                for item in node_output.get(key, []) or []:
                    if not isinstance(item, dict) or (final_only and item.get("type") != "output"):
                        continue
                    filename = item.get("filename")
                    subfolder = item.get("subfolder", "")
                    if not filename:
                        continue
                    rel = Path(str(subfolder)) / str(filename)
                    # RC-16: Refuse absolute paths or parent-directory traversal from renderer output metadata.
                    if rel.is_absolute() or ".." in rel.parts or str(filename).startswith(("/", "\\")):
                        raise ValueError(f"Refusing unsafe ComfyUI output path: {rel!s}")
                    found.append(str(rel))
        return found

    @classmethod
    def canonicalize_graph(cls, graph: Any) -> dict[str, Any] | None:
        return canonicalize_comfy_graph(graph)

    @classmethod
    def graph_sha256(cls, graph: Any) -> str:
        return comfy_graph_sha256(graph)

    @classmethod
    def graphs_equivalent(cls, submitted: Any, echoed: Any) -> bool:
        return comfy_graphs_equivalent(submitted, echoed)

    def render(
        self,
        workflow_path: str | Path,
        job: RenderJob,
        *,
        on_resolved: Callable[[dict[str, Any]], None] | None = None,
        on_submitted: Callable[[str], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> dict[str, Any]:
        with self._submission_lock:
            if cancel_event is not None and cancel_event.is_set():
                raise ComfyUICancelledError("ComfyUI job was cancelled before submission")
            workflow = self.resolve_workflow(workflow_path, job, stage_assets=True)
            self.last_submitted_graph_sha256: str = self.graph_sha256(workflow)
            self.last_echoed_graph_verified: bool | None = None
            self.last_echoed_graph_sha256: str = ""
            if on_resolved is not None:
                on_resolved(workflow)
            if cancel_event is not None and cancel_event.is_set():
                raise ComfyUICancelledError("ComfyUI job was cancelled before submission")
            prompt_id = self.queue(workflow)
            if on_submitted is not None:
                on_submitted(prompt_id)
            if cancel_event is not None:
                history = self.wait(prompt_id, cancel_event=cancel_event)
            else:
                history = self.wait(prompt_id)
            echoed = history.get("prompt")
            if self.submission_client_id is not None:
                if (
                    not isinstance(echoed, list)
                    or len(echoed) < 4
                    or echoed[1] != prompt_id
                    or not isinstance(echoed[3], dict)
                    or echoed[3].get("client_id") != self.submission_client_id
                ):
                    raise RendererSubmissionError("Renderer history does not prove association with this submission")
                if not isinstance(echoed[2], dict) or not self.graphs_equivalent(workflow, echoed[2]):
                    self.last_echoed_graph_verified = False
                    raise RendererSubmissionError(
                        "Renderer echoed execution graph contradicts the submitted workflow"
                    )
                echo_sha = self.graph_sha256(echoed[2])
                if not self.last_submitted_graph_sha256 or not echo_sha or echo_sha != self.last_submitted_graph_sha256:
                    self.last_echoed_graph_verified = False
                    raise RendererSubmissionError(
                        "Renderer echoed execution graph digest disagrees with the submitted workflow"
                    )
                self.last_echoed_graph_verified = True
                self.last_echoed_graph_sha256 = echo_sha
            elif isinstance(echoed, list) and len(echoed) >= 3 and echoed[2] is not None:
                if not isinstance(echoed[2], dict) or not self.graphs_equivalent(workflow, echoed[2]):
                    self.last_echoed_graph_verified = False
                    raise RendererSubmissionError(
                        "Renderer echoed execution graph contradicts the submitted workflow"
                    )
                echo_sha = self.graph_sha256(echoed[2])
                if not self.last_submitted_graph_sha256 or not echo_sha or echo_sha != self.last_submitted_graph_sha256:
                    self.last_echoed_graph_verified = False
                    raise RendererSubmissionError(
                        "Renderer echoed execution graph digest disagrees with the submitted workflow"
                    )
                self.last_echoed_graph_verified = True
                self.last_echoed_graph_sha256 = echo_sha
            outputs = self.output_files(history, final_only=True)
            if not outputs:
                raise ComfyUIExecutionError("Renderer completed without a final output artifact", history_item=history)
            return {"prompt_id": prompt_id, "outputs": outputs, "history": history}
