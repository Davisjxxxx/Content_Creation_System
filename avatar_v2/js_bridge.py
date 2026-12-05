"""The only object handed to pywebview as ``js_api``.

pywebview exposes every public method of the ``js_api`` object to page JavaScript, and it also
recurses into public non-callable attributes. Passing ``DesktopAPI`` directly therefore exposed
its internals (the render queue, the avatar library and their ``Path`` objects, for example
``queue.work_dir.unlink``). This facade exposes exactly the operations the desktop UI calls,
listed explicitly below, holds the real API in a private slot that pywebview skips, and
enforces page-boundary authority on settings and file arguments (Astra RC-03).

When the UI needs a new operation, add it to ``JS_API_METHODS``; the test suite checks that the
UI's calls and this list stay in sync.

Page submissions are two-phase (F10 / R-1). The window sends every request that can queue work
with a trailing ``{"__submission__": <32 hex>}`` argument it chose before sending. The bridge runs the
request under that identity: a repeat of the identity returns the first outcome instead of queuing
again, and nothing it queued can start (now or after a restart) until the window calls
``confirm_submission`` with the receipt that only the accepted result carried. A lost response
therefore leaves the work held and visible, never running unseen.
"""

from __future__ import annotations

import threading
from typing import Any, Callable

from .render_queue import AdmissionIndeterminate, RenderQueue

JS_API_METHODS: tuple[str, ...] = (
    # The simple Studio app (Make / My stuff / Settings) calls exactly these.
    "cancel_queue_item", "character_profiles", "choose_files", "clip_to_scene", "comfyui_start", "comfyui_stop", "engine_status", "forge_go", "plan_video_shots", "video_scene",
    "confirm_submission", "reconcile_submissions", "submission_status",
    "forge_price", "forge_state", "get_state", "open_output_dir",
    "open_path", "pick_local_images", "runway_check", "runway_save_key", "save_settings",
    "script_control", "script_select",
    "studio_avatar_delete", "studio_avatars", "studio_delete", "studio_go", "studio_image", "studio_library",
    "studio_pick", "studio_presenter_add", "studio_price", "studio_state",
    "studio_talker_status", "studio_thumb", "studio_video", "ui_test_report",
)

SUBMISSION_MARKER = "__submission__"


def _queues_work(name: str, args: tuple[Any, ...]) -> bool:
    """Page requests that can admit work into the render queue (they must carry a submission ID)."""
    if name in {"studio_go", "forge_go"}:
        return True
    if name in {"video_scene", "clip_to_scene"}:
        payload = args[0] if args and isinstance(args[0], dict) else {}
        return payload.get("operation") == "submit"
    return False


def _split_submission(args: tuple[Any, ...]) -> tuple[tuple[Any, ...], Any]:
    if args and isinstance(args[-1], dict) and set(args[-1]) == {SUBMISSION_MARKER}:
        return args[:-1], args[-1][SUBMISSION_MARKER]
    return args, None

# Settings keys that page JavaScript is permitted to modify via JsBridge.save_settings().
# Privileged engine paths/executables/args (comfyui_dir, comfyui_python, comfyui_args,
# comfyui_url, workflow_*, archive_dir, etc.) are NEVER writable from page JS!
JS_UI_EDITABLE_SETTINGS: frozenset[str] = frozenset(
    {
        "runway_job_limit",
        "runway_batch_limit",
        "runway_daily_limit",
        "runway_monthly_limit",
        "studio_look",
        "studio_extra",
        "gpu_autoclean",
        "gpu_threshold",
        "gpu_check_interval_s",
        "local_vlm_inspection",
        "local_auto_correct",
        "offline_mode",
    }
)

_BRIDGE_CTX = threading.local()


def in_js_bridge() -> bool:
    """True while executing a call dispatched from the page-facing JsBridge."""
    return bool(getattr(_BRIDGE_CTX, "active", False))


class JsBridge:
    """Explicit allowlist facade over DesktopAPI (no public attributes, only listed methods)."""

    __slots__ = ("_api",)

    def __init__(self, api: Any) -> None:
        missing = [name for name in JS_API_METHODS if not callable(getattr(api, name, None))]
        if missing:
            raise AttributeError(f"Desktop API is missing bridged operations: {', '.join(missing)}")
        self._api = api


def _proxy(name: str) -> Callable[..., Any]:
    def call(self: JsBridge, *args: Any) -> Any:
        if name == "save_settings":
            raw = args[0] if args else {}
            if not isinstance(raw, dict):
                return {"ok": False, "error": "Settings payload must be a JSON object."}
            disallowed = sorted(str(k) for k in raw.keys() if str(k) not in JS_UI_EDITABLE_SETTINGS)
            if disallowed:
                return {
                    "ok": False,
                    "error": (
                        "Privileged engine or path settings cannot be changed from the page bridge: "
                        + ", ".join(disallowed)
                    ),
                }
        args, submission_id = _split_submission(args)
        prev = getattr(_BRIDGE_CTX, "active", False)
        _BRIDGE_CTX.active = True
        try:
            if _queues_work(name, args):
                return _submit(self._api, name, args, submission_id)
            return getattr(self._api, name)(*args)
        except AdmissionIndeterminate as exc:
            return exc.public()
        finally:
            _BRIDGE_CTX.active = prev

    call.__name__ = name
    call.__qualname__ = f"JsBridge.{name}"
    call.__doc__ = f"Forwards to DesktopAPI.{name}."
    return call


def _submit(api: Any, name: str, args: tuple[Any, ...], submission_id: Any) -> Any:
    queue = getattr(api, "queue", None)
    if not isinstance(queue, RenderQueue):
        return getattr(api, name)(*args)  # an API without a render queue cannot admit work
    if RenderQueue.valid_submission_id(submission_id) is None:
        return {"ok": False, "code": "submission_id_required",
                "error": "This window is out of date and nothing was queued. Close and reopen Avatar V2, then try again."}
    with queue.client_submission(submission_id) as prior:
        if prior is not None:
            # The same request again (a retry after a lost reply): report the first outcome, queue nothing.
            return {"ok": prior.get("state") in {"accepted", "awaiting_receipt"}, "replayed": True,
                    "error": None, "submission": prior}
        try:
            result = getattr(api, name)(*args)
        except AdmissionIndeterminate as exc:
            result = exc.public()
        except Exception as exc:  # the submission state below is still authoritative
            result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    status = queue.submission_status(submission_id)
    if isinstance(result, dict):
        return {**result, "submission": status}
    return {"ok": False, "error": "Unexpected reply", "submission": status}


for _name in JS_API_METHODS:
    setattr(JsBridge, _name, _proxy(_name))
del _name
