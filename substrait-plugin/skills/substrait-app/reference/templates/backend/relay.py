"""Send a message to people through Substrait Relay — the same code locally and deployed.

Declare each message type first; the manifest is the only trigger:

    # substrait.yaml
    relay:
      publishes:
        - type: shipment.delayed
          title: A shipment is running late
          description: >-
            For hub supervisors: a shipment at your hub is more than two hours late.
          kind: alert                      # alert | update
          who_can_follow: org              # app_people | org
          summary: "Shipment {shipment_id} is {minutes_late} min late"
          link: "/shipments/{shipment_id}"
          fields:
            shipment_id:  { type: string,  label: Shipment, example: SG-4412 }
            minutes_late: { type: integer, label: Late by,  unit: min, example: 135 }

Then publish one of them:

    import relay
    message_id = relay.publish("shipment.delayed",
                               {"shipment_id": "SG-4412", "minutes_late": 135},
                               dedupe_key="SG-4412:late")

Deployed: the platform injects SUBSTRAIT_RELAY_URL and SUBSTRAIT_RELAY_TOKEN (this
environment's own key) once a build that declares a type is deployed. People choose to
follow a type in the portal; the app never names who receives a message.
Locally:  neither variable is set, so `publish` writes one log line and returns None —
          the app carries on. Nothing is sent.

The two variables are read at each call, never at import. Never log the token.

`publish` is SYNCHRONOUS and blocking — it makes an HTTP call, and after a network error or
a 5xx it waits a moment and tries again. Call it from a plain `def` handler (FastAPI already
runs those in a threadpool), or, from an `async def` one, hop out of the event loop:

    from starlette.concurrency import run_in_threadpool
    await run_in_threadpool(relay.publish, "shipment.delayed", data, dedupe_key=key)

A refusal raises `RelayError` with the platform's `code`, its `detail` (one sentence that
says what to correct) and the code's extra keys in `extra`. Catch it where a message that
was not sent must not fail the request. The codes are in the skill's `reference/relay.md`.

A refusal that is the app's own to explain keeps its two new codes in mind: `unknown_cause`
(the `caused_by` names a message that was not delivered to this environment) and
`too_many_hops` (the chain of messages caused by messages is already as long as it may be).

Receiving. An app that declares `relay.receives` in substrait.yaml gets signed HTTP calls
from Relay. Check each one with `relay.receive`, which returns the call's body and raises
`RelayRefused` (an HTTP 401) for anything it cannot prove came from Relay for THIS environment:

    import relay
    from fastapi import FastAPI, Request

    app = FastAPI()

    @app.post("/relay/in")
    async def relay_in(request: Request):
        message = await relay.receive(request)     # 401 for any call it cannot check
        # message["id"] (text), ["type"], ["source"], ["time"], ["hops"], ["data"], ["test"]
        if message["test"]:
            return {"ok": True}                    # a sample: do nothing with it
        # A message can arrive more than once. Make a second arrival harmless: keep the id
        # under a UNIQUE key and do the work only when the insert is the first.
        #   INSERT IGNORE INTO handled_messages (message_id) VALUES (%s)   -- 0 rows = repeat
        await do_the_work(message["data"])
        return {"ok": True}

`receive` checks, all of them: one `v2a` signature (Ed25519 over the SHA-256 of
"<receiver id>.<webhook-id>.<webhook-timestamp>.<body>") verifies with a published key; the
timestamp is within 5 minutes of this machine's clock; the body's `to` is this
environment's receiver id; and the body's `call` is one of `calls` (default "message" and
"test"). It never accepts a call it cannot check: a missing header, a body that is not
JSON, keys that could not be fetched, no variables and no `cryptography` all refuse.
Locally (no variables) every call is refused with one log line.

The public keys come from `<SUBSTRAIT_RELAY_URL>/signing-keys` and are kept in the process.
They are read again, at most once in 60 seconds, only when no kept key verifies a call that
names a key id it does not have (a rotation).

Inside a handler that called `receive`, `publish` carries `caused_by` = the id of the message
being handled, so Relay can stop a chain of messages that loops. Pass `caused_by=` to name
another cause, or `caused_by=None` for a message that answers nothing (an event of the app's
own, seen while handling a call); a publish outside such a handler sends none.

`publish` stays standard library only. `receive` needs `cryptography`, imported at its first
call: remove the comment mark from the `cryptography` line of backend/requirements.txt.
"""
import asyncio
import base64
import binascii
import contextvars
import hashlib
import http.client
import json
import logging
import os
import threading
import time
import urllib.error
import urllib.request
import uuid

log = logging.getLogger("relay")

# A try, and the wait before each try that follows. Every try sends the SAME dedupe_key,
# so a message the platform accepted before the connection dropped is not made twice.
WAITS_S = (0.5, 1.5)
TIMEOUT_S = 10

# The helper's own code, for a call that never got an answer from the platform.
UNREACHABLE = "unreachable"
# The helper's own code, for an answer that is not the platform's (a proxy's page, a redirect).
UNEXPECTED_ANSWER = "unexpected_answer"


class RelayError(Exception):
    """A publish the platform refused, or one that could not reach it.

    `code` is the platform's (`paused`, `invalid_fields`, …) or one of the helper's own
    (`unreachable`, `unexpected_answer`); `status` is the HTTP status (None when there was no
    answer); `extra` holds the code's extra keys (`reason`, `field`, `retry_at`, …).
    """

    def __init__(self, code: str, detail: str, status: int | None = None,
                 extra: dict | None = None):
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail
        self.status = status
        self.extra = extra or {}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect is never followed: it would send the key to another address."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_opener = urllib.request.build_opener(_NoRedirect)

# `publish`'s default for `caused_by`: the message the current handler is answering, if any.
# A sentinel, not None, so that `caused_by=None` can say "this message has no cause".
_FROM_HANDLER: object = object()


def publish(type: str, data: dict, *, dedupe_key: str | None = None,
            caused_by: str | int | None | object = _FROM_HANDLER) -> str | None:
    """Publish one message of a declared `type` with its field values in `data`.

    Returns the message's id (the same id again for a repeat of the same `type` and
    `dedupe_key`). Returns None, after one log line, when this environment has no key
    (local development). Raises `RelayError` for a refusal, or when the platform could not be
    reached after the tries.

    `dedupe_key` (optional, at most 191 characters): give one that names the event — two
    calls with the same type and key make one message. When you give none, one is made for
    this call so that its own tries cannot make two messages.

    `caused_by` (optional): the id of the message this one answers. Left out, it is the id of
    the message the current handler is answering (one that called `receive`), and nothing
    elsewhere. Give another id to name another cause, or None to send no cause at all — for a
    message that does not answer the one being handled.
    """
    url = os.getenv("SUBSTRAIT_RELAY_URL", "")
    token = os.getenv("SUBSTRAIT_RELAY_TOKEN", "")
    if not url or not token:
        log.warning("relay: not sent (%s): SUBSTRAIT_RELAY_URL / SUBSTRAIT_RELAY_TOKEN are "
                    "not set. That is expected locally; deployed, declare the type in the "
                    "relay block of substrait.yaml and deploy.", type)
        return None

    payload: dict = {"type": type, "data": data, "dedupe_key": dedupe_key or uuid.uuid4().hex}
    cause = _cause.get() if caused_by is _FROM_HANDLER else caused_by
    if cause is not None:
        payload["caused_by"] = str(cause)
    body = json.dumps(payload).encode()
    request = urllib.request.Request(
        url.rstrip("/") + "/messages", data=body, method="POST",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})

    last = "no answer"
    for attempt in range(len(WAITS_S) + 1):
        if attempt:
            time.sleep(WAITS_S[attempt - 1])
        try:
            with _opener.open(request, timeout=TIMEOUT_S) as response:
                return str(json.loads(response.read())["id"])
        except urllib.error.HTTPError as answer:
            if answer.code >= 500:
                last = f"HTTP {answer.code}"
                continue
            raise _refusal(answer) from None
        except (urllib.error.URLError, http.client.HTTPException, OSError) as error:
            last = str(getattr(error, "reason", None) or error)
            continue
        except (ValueError, KeyError, TypeError):
            raise RelayError(UNEXPECTED_ANSWER,
                             "The platform accepted the call but its answer had no message id.",
                             202) from None
    raise RelayError(UNREACHABLE,
                     f"Relay could not be reached after {len(WAITS_S) + 1} tries ({last}). "
                     "Publish again later with the same dedupe_key.")


def _refusal(answer: urllib.error.HTTPError) -> RelayError:
    """The platform's refusal, `{"code", "detail", ...}`, as a RelayError."""
    try:
        payload = json.loads(answer.read())
    except (ValueError, OSError):
        payload = None
    if not isinstance(payload, dict) or not isinstance(payload.get("code"), str):
        return RelayError(UNEXPECTED_ANSWER,
                          f"HTTP {answer.code} with no Relay code. Check SUBSTRAIT_RELAY_URL.",
                          answer.code)
    extra = {k: v for k, v in payload.items() if k not in ("code", "detail")}
    return RelayError(payload["code"], str(payload.get("detail") or ""), answer.code, extra)


# ── Receiving ────────────────────────────────────────────────────────────────────────

# The id of the message the current handler is answering; set by `receive`.
_cause: contextvars.ContextVar[str | None] = contextvars.ContextVar("relay_cause", default=None)

SIGNATURE_VERSION = "v2a"
PUBLIC_KEY_PREFIX = "whpk_"
TOLERANCE_S = 300
REFRESH_S = 60
# How long a caller waits for a key read another caller started, before it goes on without.
WAIT_FOR_READ_S = TIMEOUT_S + 5
KEYS_MAX_BYTES = 65536
REQUIREMENTS_FIX = ("Remove the comment mark from the `cryptography` line in "
                    "backend/requirements.txt, then deploy.")

try:  # the status code and the answer of a refusal, where a web framework is installed
    from starlette.exceptions import (
        HTTPException as _Base,  # type: ignore[import-not-found,unused-ignore]
    )
except ImportError:
    _Base = None  # type: ignore[assignment,misc,unused-ignore]


_REFUSED = "Not accepted."


class RelayRefused(_Base or Exception):  # type: ignore[misc,unused-ignore]
    """A call `receive` would not accept: an HTTP 401 with no reason in the answer (the
    reason is in the log). `status_code` is 401 with or without a web framework."""

    def __init__(self, reason: str):
        if _Base is not None:
            super().__init__(status_code=401, detail=_REFUSED)
        else:
            super().__init__(_REFUSED)
        self.status_code = 401
        self.detail = _REFUSED
        self.reason = reason


_state = threading.Lock()
_keys: dict[str, object] = {}
_keys_url = ""
_fetched_at: float | None = None
_fetching = False


def _clock() -> float:
    """time.monotonic, for the REFRESH_S limit; the tests replace it to move time."""
    return time.monotonic()


def _refuse(reason: str) -> RelayRefused:
    log.warning("relay: call refused: %s", reason)
    return RelayRefused(reason)


def _crypto():
    """(Ed25519PublicKey, InvalidSignature), or None when `cryptography` is not installed."""
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    except ImportError:
        return None
    return Ed25519PublicKey, InvalidSignature


class _FetchError(Exception):
    pass


def _fetch_keys(url: str, public_key_type) -> dict[str, object]:
    """The published keys by id. Runs in a thread; raises `_FetchError` with a short reason."""
    request = urllib.request.Request(url.rstrip("/") + "/signing-keys", method="GET")
    try:
        with _opener.open(request, timeout=TIMEOUT_S) as response:
            raw = response.read(KEYS_MAX_BYTES + 1)
        if len(raw) > KEYS_MAX_BYTES:
            raise _FetchError("the keys answer is too large")
        listed = json.loads(raw)["keys"]
    except urllib.error.HTTPError as answer:
        raise _FetchError(f"the keys route answered HTTP {answer.code}") from None
    except (urllib.error.URLError, http.client.HTTPException, OSError) as error:
        raise _FetchError(f"the keys could not be fetched ({getattr(error, 'reason', error)})"
                          ) from None
    except (ValueError, KeyError, TypeError):
        raise _FetchError("the keys answer is not the expected JSON") from None
    found: dict[str, object] = {}
    for entry in listed if isinstance(listed, list) else []:
        try:
            text = entry["public_key"]
            if (entry.get("algorithm") != "ed25519" or not isinstance(entry["id"], str)
                    or not text.startswith(PUBLIC_KEY_PREFIX)):
                continue
            raw_key = base64.b64decode(text[len(PUBLIC_KEY_PREFIX):], validate=True)
            found[entry["id"]] = public_key_type.from_public_bytes(raw_key)
        except (KeyError, TypeError, ValueError, AttributeError, binascii.Error):
            continue
    if not found:
        raise _FetchError("the keys answer holds no usable key")
    return found


def _snapshot(url: str) -> dict[str, object]:
    """A copy of the kept keys. Keys kept for another SUBSTRAIT_RELAY_URL are forgotten first."""
    global _keys, _keys_url, _fetched_at
    with _state:
        if _keys_url != url:
            _keys, _keys_url, _fetched_at = {}, url, None
        return dict(_keys)


async def _refresh(url: str, public_key_type) -> str | None:
    """Read the keys again, unless they were read less than `REFRESH_S` seconds ago (a read
    that failed counts). Returns why a read this call made failed, else None.

    Only one read runs at a time. A caller that finds one running waits for it (up to
    `WAIT_FOR_READ_S`) and then uses whatever it left, without reading again: the time of a
    read is stamped when it STARTS, so the waiter finds it recent. The lock is a thread lock,
    polled, not an asyncio.Lock: that would be bound to one event loop, and this module may
    serve several (a threadpool, a test client).
    """
    global _keys, _fetched_at, _fetching
    deadline = time.monotonic() + WAIT_FOR_READ_S
    while True:
        with _state:
            if not _fetching:
                now = _clock()
                if _fetched_at is not None and now - _fetched_at < REFRESH_S:
                    return None
                _fetching, _fetched_at = True, now
                break
        if time.monotonic() > deadline:
            return None
        await asyncio.sleep(0.05)
    try:
        found = await asyncio.to_thread(_fetch_keys, url, public_key_type)
        with _state:
            _keys = found
        return None
    except _FetchError as error:
        return str(error)
    finally:
        with _state:
            _fetching = False


def _verifies(kept: dict[str, object], header: str, digest: bytes, invalid) -> bool:
    for entry in header.split():
        version, _, text = entry.partition(",")
        if version != SIGNATURE_VERSION:
            continue
        try:
            signature = base64.b64decode(text, validate=True)
        except (ValueError, binascii.Error):
            continue
        for key in kept.values():
            try:
                key.verify(signature, digest)  # type: ignore[attr-defined]
                return True
            except invalid:
                continue
    return False


async def _check_signature(url: str, public_key_type, invalid, signatures: str,
                           key_ids: list[str], digest: bytes) -> str | None:
    """None when a signature verifies with a published key; else why not. Reads the keys
    when none are kept, and again when the call names a key id not kept (a rotation)."""
    kept = _snapshot(url)
    problem = None
    if not kept:
        problem = await _refresh(url, public_key_type)
        kept = _snapshot(url)
        if not kept:
            return problem or ("no published key is held (an earlier read failed or is still "
                               f"running); the keys are read again after {REFRESH_S} seconds")
    if _verifies(kept, signatures, digest, invalid):
        return None
    if any(key_id not in kept for key_id in key_ids):
        problem = await _refresh(url, public_key_type)
        kept = _snapshot(url) or kept
        if _verifies(kept, signatures, digest, invalid):
            return None
    return problem or "no signature verifies with a published key"


async def receive(request, *, calls=("message", "test")) -> dict:
    """Check one call from Relay and return its body (a dict). Raises `RelayRefused` (401).

    `request` is a FastAPI/Starlette request: its `headers` and `await request.body()` are
    used. See the module docstring for the checks.
    """
    url = os.getenv("SUBSTRAIT_RELAY_URL", "")
    receiver = os.getenv("SUBSTRAIT_RELAY_RECEIVER", "")
    if not url or not receiver:
        raise _refuse("SUBSTRAIT_RELAY_URL / SUBSTRAIT_RELAY_RECEIVER are not set. That is "
                      "expected locally; deployed, declare relay.receives in substrait.yaml "
                      "and deploy.")
    crypto = _crypto()
    if crypto is None:
        raise _refuse("the cryptography package is not installed. " + REQUIREMENTS_FIX)
    public_key_type, invalid = crypto

    headers = request.headers
    delivery = headers.get("webhook-id") or ""
    stamp = headers.get("webhook-timestamp") or ""
    signatures = headers.get("webhook-signature") or ""
    if not delivery or not signatures or not stamp:
        raise _refuse("a webhook-id, webhook-timestamp or webhook-signature header is missing")
    if not (stamp.isascii() and stamp.isdigit() and len(stamp) <= 12):
        raise _refuse("the webhook-timestamp is not a number of seconds")
    if abs(time.time() - int(stamp)) > TOLERANCE_S:
        raise _refuse(f"the webhook-timestamp is more than {TOLERANCE_S} seconds from "
                      "this machine's clock")

    raw = await request.body()
    try:
        body = json.loads(raw)
    except ValueError:
        raise _refuse("the body is not JSON") from None
    if not isinstance(body, dict):
        raise _refuse("the body is not a JSON object")
    if body.get("to") != receiver:
        raise _refuse("the call is for another receiver")
    call = body.get("call")
    if not isinstance(call, str) or call not in calls:
        raise _refuse("the kind of call is not one this handler takes")

    digest = hashlib.sha256(
        f"{receiver}.{delivery}.{stamp}.".encode() + raw).digest()
    key_ids = (headers.get("Relay-Key-Id") or "").split()
    why = await _check_signature(url, public_key_type, invalid, signatures, key_ids, digest)
    if why:
        raise _refuse(why)

    # The platform judges the form of `caused_by`; the helper only carries the id it was sent.
    message_id = body.get("id")
    if isinstance(message_id, str) and message_id:
        _cause.set(message_id)
    return body
