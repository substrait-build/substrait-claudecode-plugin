# Messages to people (Substrait Relay) — full reference

An app can tell people when something happens — "a shipment is more than two hours late",
"the nightly import finished". The app **declares** each kind of message in `substrait.yaml`
and **publishes** one with a single HTTP call. **People choose for themselves** to follow a
message type in the portal (Relay › Following › Browse), optionally with a condition
("Hub is Tuas"); the app never names who receives a message. Relay delivers each message to
the follower's Substrait Mailbox and by email, as each person's own settings say.

An app can also **receive** messages from another app of its organisation: the sending app
opens a type to apps, the receiving app subscribes to it in its own `substrait.yaml`, and
Relay calls an endpoint of the receiving app each time the type is published. See
*Receive messages from other apps* (section 9).

The platform builds every message from the declaration: the app's name, the type's title,
the summary, the fields with their labels and units, and an "Open in ‹app›" link. The app
sends values, never HTML or a layout.

## Before the installation turns app messages on

App messages are switched on per installation by a platform operator. While they are off:

- the `relay:` block is still **checked** at every deploy (a mistake still fails the run),
  and the run's events say "Relay: app messages are not turned on for this installation.
  N message types were checked and not registered.";
- no type is registered, no key is made and no variable is injected;
- `relay.publish` therefore writes one log line and returns `None`, like locally;
- a call that does reach the platform is refused with `not_turned_on`;
- nothing is delivered to a receiving app, and no subscription is registered.

The app needs **no change** when the installation turns them on: its next deploy, promotion
or rollback registers the types and injects the key.

## 1. Declare the message types

A top-level `relay:` block in `substrait.yaml`. An app with no block deploys exactly as
before, and nothing on this page applies to it.

```yaml
relay:
  publishes:
    - type: shipment.delayed
      version: 1                         # optional; 1 is the only value
      title: A shipment is running late
      description: >-                    # optional; what it is for, who should follow it
        For hub supervisors: a shipment at your hub is more than two hours late.
      kind: alert                        # alert | update
      who_can_follow: org                # app_people | org
      apps_can_subscribe: false          # optional; true lets other apps subscribe (section 9)
      summary: "Shipment {shipment_id} is {minutes_late} min late"
      link: "/shipments/{shipment_id}"   # optional; a path inside the app
      fields:                            # sensitivity defaults to internal
        shipment_id:   { type: string,  label: Shipment, example: SG-4412 }
        hub:           { type: string,  label: Hub,      example: Tuas }
        route:         { type: string,  label: Route,    example: Route 18, optional: true }
        minutes_late:  { type: integer, label: Late by,  unit: min, example: 135 }
        customer_name: { type: string,  label: Customer, example: Acme Pte Ltd,
                         sensitivity: restricted }
```

| Key | Required | What it is |
|---|---|---|
| `type` | yes | The name: two or more parts joined by dots, each starting with a lower-case letter, then lower-case letters, digits and `_` (`shipment.delayed`). At most 64 characters, unique in the app. |
| `version` | no | `1`, the only value. |
| `title` | yes | What people see when they choose what to follow. One line, at most 80 characters. |
| `description` | no | What the type is for and who should follow it. At most 200 characters after line breaks become spaces. Shown as written; no field value goes into it. |
| `kind` | yes | `alert` (something needs attention) or `update` (something happened). It decides the Mailbox folder. |
| `who_can_follow` | yes | `org` — anyone in the organisation can find and follow it in Browse; `app_people` — only the app's owner and the people with an active role on the app. |
| `apps_can_subscribe` | no | `true` lets other apps of the organisation subscribe to the type (section 9). Default `false`: no app receives the type until you open it. Only with `who_can_follow: org`. |
| `summary` | yes | One line with field names in braces. At most 200 characters as written. It is the email subject and the Mailbox line. |
| `link` | no | A path inside the app with field names in braces. At most 300 characters. Each value is URL-encoded into it, so the link always opens on the app's own address. |
| `fields` | no | A map of field name → `{type, label, example}` plus optional `unit`, `optional: true`, `sensitivity`. |

Each field:

| Key | Required | What it is |
|---|---|---|
| `type` | yes | `string`, `integer`, `number` or `boolean`. |
| `label` | yes | One line, at most 40 characters. |
| `example` | yes | A value of the field's type. The previews and the test message use it. |
| `unit` | no | Shown after the value (`min`). At most 16 characters. |
| `optional` | no | `true` when the app may leave the field out. Default `false`. |
| `sensitivity` | no | `internal` (default) or `restricted` — see *Restricted fields* below. |

A field name starts with a lower-case letter, then lower-case letters, digits and `_`; at most
40 characters.

### The rules the deploy checks

The block is checked before the build (upload and GitHub-connected apps) or where the
agent's output is checked (apps generated on the platform). Each problem is one line that
names the place, the reason and the correction, and the run fails until all are fixed:

- every key and value above, with its limit; **a key the block does not know is refused**
  (it is never accepted and then ignored);
- `summary` and `link` use only declared fields, and only **`internal`** ones — a summary
  goes into an email and onto a lock screen;
- a brace in a summary or link must close a field name (`{name}`);
- `link` starts with one `/`, names no host, and has no `//`, backslash or space;
- type names are unique in the app;
- `apps_can_subscribe` is `true` or `false`, and `true` only with `who_can_follow: org`;
- every field has an example of its own type;
- at most **25 types** in an app and **30 fields** in a type.

### Writing `description` and choosing `who_can_follow`

People pick what to follow from a list of titles and descriptions, so write each description
for them: what the message is about and who should follow it ("For hub supervisors: …").

Choose `app_people` only for a type that is for the app's own team (a failed job, a data
problem): nobody else sees it in Browse. Choose `org` for anything other people in the
organisation would want. You can change it later in `substrait.yaml` — the portal has no
control for it — and the next deploy applies it.

## 2. Publish a message

### Python (the scaffold's helper)

`backend/relay.py` ships in the scaffold (standard library only; it is inert until imported):

```python
import relay

message_id = relay.publish(
    "shipment.delayed",
    {"shipment_id": "SG-4412", "hub": "Tuas", "minutes_late": 135,
     "customer_name": "Acme Pte Ltd"},
    dedupe_key="SG-4412:late",
)
```

- It returns the message's id. The answer comes at once; delivery happens afterwards.
- **`dedupe_key`** (optional, 1–191 characters): name the *event*, so that a repeat — a
  retried job, a second worker — makes no second message. The same type and key from the same
  environment answer with the first message's id (`"duplicate": true`) for at least 30 days.
  With none, the helper makes one per call so its own tries cannot send twice.
- After a network error or a 5xx it waits a moment and tries again with the **same**
  `dedupe_key`; after three tries it raises `RelayError` with code `unreachable`.
- A refusal raises `RelayError` (`code`, `detail`, `status`, and `extra` with the code's
  extra keys). Catch it where a message that was not sent must not fail the request:

  ```python
  try:
      relay.publish("shipment.delayed", values, dedupe_key=f"{shipment_id}:late")
  except relay.RelayError as e:
      log.warning("not sent: %s %s", e.code, e.detail)
  ```

- It is **synchronous**. From an `async def` handler call it through
  `await run_in_threadpool(relay.publish, …)` (`from starlette.concurrency import
  run_in_threadpool`), or the event loop stalls while it waits.
- With no key (locally, or before the installation turns app messages on) it writes one log
  line and returns `None`; the app carries on.

### Any other language

The platform injects two variables into the app's pods once a build that declares a type has
been deployed to the environment:

- `SUBSTRAIT_RELAY_URL` — the address of the publish API (an in-cluster address);
- `SUBSTRAIT_RELAY_TOKEN` — this environment's own key (`sbr_…`). **Never log it.**

Read both at each call. The call:

```
POST $SUBSTRAIT_RELAY_URL/messages
Authorization: Bearer $SUBSTRAIT_RELAY_TOKEN
Content-Type: application/json

{"type": "shipment.delayed",
 "data": {"shipment_id": "SG-4412", "hub": "Tuas", "minutes_late": 135,
          "customer_name": "Acme Pte Ltd"},
 "dedupe_key": "SG-4412:late"}

→ 202 {"id": "1000814", "duplicate": false}
```

`data` holds one value per field, by field name: every field that is not `optional`, each of
its declared type, and no field the type does not declare (a `null` on an optional field is
the same as leaving it out; a whole-number decimal such as `135.0` is read as an integer). The
body is at most 16 KB. Try again after a network error or a 5xx with the same `dedupe_key`;
never try again after a 4xx without correcting what it names. Do not follow a redirect.

The app, the environment and the organisation come from the key, never from the body: the
Dev key can only publish Dev's types.

## 3. The answers

A refused call answers JSON `{"code", "detail", …}`. `detail` is one sentence that says what
to correct. The checks run in this order:

| `code` | Status | Extra keys | What to correct |
|---|---|---|---|
| `not_authenticated` | 401 | — | The key is missing, unknown, rotated or removed. Read `SUBSTRAIT_RELAY_TOKEN` at each call (after a rotation the pods restart with the new key). |
| `not_turned_on` | 409 | — | App messages are off for the installation. Nothing to fix in the app; ask a platform operator. |
| `paused` | 409 | `reason` | A person paused this environment's messages, with `reason`. Nothing is kept for later. It is resumed on Relay › Publishing. |
| `invalid_request` | 400 | — | The body is not a JSON object with a `type` (text) and a `data` object, or `dedupe_key` is not text of 1–191 characters. |
| `too_large` | 413 | — | The message is over 16 KB. Send fewer or shorter values. |
| `too_many_messages` | 429 | `limit` (`minute`, `day` or `copies`), `retry_at` | Over a limit (below). Publish again at `retry_at` (UTC). |
| `type_not_registered` | 422 | `type`, `environment` | The type is not registered for this environment: declare it and deploy *this* environment (a type only in Dev cannot be published from Production until it goes live). Also the answer when the environment's last deploy could not register its types. |
| `invalid_fields` | 422 | `field`, `problem` (`missing`, `wrong_type` or `not_declared`) | Send `field` with a value of its declared type, or remove a field the type does not declare. |
| `unknown_cause` | 422 | — | `caused_by` does not name a message this environment received in the last 90 days. Send the id of the message your handler is answering, or leave `caused_by` out. |
| `too_many_hops` | 422 | — | The message would be more than 3 hops from the first one in a chain of messages between apps. Publish without `caused_by` if it does not answer another message. |

`unknown_cause` and `too_many_hops` come after `invalid_fields`; see section 9. A duplicate is
found after `paused` and before the limits, so a retry is never refused for a
limit and counts in none. The helper adds two codes of its own, which no answer of the
platform carries: `unreachable` (no answer after its tries; `status` is `None`) and
`unexpected_answer` (an answer that is not Relay's — check `SUBSTRAIT_RELAY_URL`).

## 4. Limits

Each environment of an app is one **sender**. By default (an installation can change them):

| Limit | Production | Dev |
|---|---|---|
| Messages in the last 60 seconds | 60 | 60 |
| Messages in a UTC day | 1,000 | 200 |
| Copies in a UTC day (one message to one follower) | 10,000 | 1,000 |

A message counts when it is accepted; a refused call and a duplicate count in none. A message
to 500 followers is 500 copies. The first time in a day an environment reaches a daily limit,
the app's owner and its Deploy role holders get one Alert. An app in a loop is the usual cause:
publish on a change of state, not on every poll.

## 5. Dev and Production

- **Each environment has its own types and its own key.** A Dev deploy registers the block of
  that build for Dev; Go live registers it for Production from the promoted build. A rollback
  registers the block of the build it returns to. A run that fails changes nothing.
- The run's events say what happened: "Relay: 1 message type registered for dev",
  "Relay: 2 follows ended".
- **Dev messages reach only the app's people** who follow the type in Dev ("Include Dev" when
  they follow). Nobody else in the organisation sees Dev's types.
- **Relay › Publishing** shows each environment's types, followers, previews of the Mailbox
  item and the email, and **Send a test message** — it goes only to the person who pressed,
  labelled "Test", with the example values. A Deploy role holder can pause and resume the
  environment's messages there; a Secrets holder can rotate its key (the pods restart with the
  new one).
- Deleting an environment withdraws its types, revokes its key and ends its follows; the other
  environments are not changed. Tearing the app down does the same for all of them.

## 6. What a follower sees

- **Mailbox**: the app's name, the type's title, the summary, the fields with their labels and
  units, and "Open in ‹app›" to the `link` on the environment's own address. A Dev message
  carries "Dev".
- **Email** (now, or in the person's daily summary — their choice): the subject is
  "‹app›: ‹summary›" ("‹app› (Dev): …" for Dev), the first line says the app sent it through
  Substrait Relay, then the fields.
- Every value is shown as plain text everywhere: no value becomes HTML or a link. A summary
  longer than 300 characters with its values is cut at 300.
- A message shows as its type was declared when it was accepted; a later deploy changes no
  message people already have. The field values are kept for 30 days, then the message shows
  its summary only.

### Restricted fields

Mark a field `sensitivity: restricted` when its value should stay inside the portal (a
customer's name, an amount). Its value is shown only to the app's own people, in the portal;
every other follower sees "Open the app" in its place, and **every email shows "Open the
app"**. It can never be in the `summary` or the `link`, and a follow's condition cannot use
it. A value that must not leave the app at all is not put in a message: there is no level
above `restricted`.

## 7. Changing a type later

A later build may change a type in any way; no deploy is refused for it. When it goes live:

- a follow whose condition uses a field that is gone, changed type or became `restricted`
  ends;
- a type changed to `app_people` ends the follows of people who are not app people;
- a type removed from the block (or renamed: a new name is a new type) is withdrawn, and its
  follows end.

Each person whose follow ends gets one Update that says why; every other follow continues.
Changing only a title, description, label, unit or example ends nothing.

Another app's subscription to the type is not ended: it is kept and gets nothing while it does
not match (see section 9). A type has **no versions**. To change a type in a way that would
break receivers, see *Changing a type with no break* in section 9.

## 8. Locally

Nothing to run: with no `SUBSTRAIT_RELAY_URL` / `SUBSTRAIT_RELAY_TOKEN`, `relay.publish` logs
"relay: not sent (‹type›) …" and returns `None`. To see a real message, deploy to Dev and use
**Send a test message** on Relay › Publishing, or publish from the Dev app and follow the type
in Dev.

## 9. Receive messages from other apps

An app can subscribe to a type that another app of the **same organisation** publishes. Nobody
approves it: the sending app opens the type, the receiving app subscribes, and Relay calls the
receiving app each time the type is published. A subscription is code, so it goes through your
review and deploy like any other change.

Messages of another app are delivered to the receiving app's **Production** environment. A
Dev environment that subscribes receives **samples** only (below).

### Declare it on both sides

The **sending** app opens the type with `apps_can_subscribe: true` (only with
`who_can_follow: org`). Its other keys are the ones of section 1.

```yaml
relay:
  publishes:
    - type: shipment.delayed
      title: A shipment is running late
      kind: alert
      who_can_follow: org
      apps_can_subscribe: true           # other apps of the organisation may subscribe
      summary: "Shipment {shipment_id} is {minutes_late} min late"
      fields:
        shipment_id:   { type: string,  label: Shipment, example: SG-4412 }
        hub:           { type: string,  label: Hub,      example: Tuas }
        minutes_late:  { type: integer, label: Late by,  unit: min, example: 135 }
        customer_name: { type: string,  label: Customer, example: Acme Pte Ltd,
                         sensitivity: restricted }
```

The **receiving** app declares where Relay calls it and what it subscribes to:

```yaml
relay:
  receives:
    path: /_substrait/relay              # a path inside the app
    subscribes:
      - app: orders-app                  # the slug of the sending app
        type: shipment.delayed
        fields: [shipment_id, hub, minutes_late]
```

| Key | Required | What it is |
|---|---|---|
| `receives.path` | yes | The path inside the app that Relay calls with `POST`. Starts with one `/`, at most 200 characters, no host, no `//`, braces, `?`, `#`, backslash, space or control character. |
| `receives.subscribes` | no | A list of subscriptions, at most **50**. |
| `app` | yes | The slug of another app of the organisation (lower-case letters, digits and `-`, at most 63 characters). Not this app's own slug. |
| `type` | yes | A type name that app publishes. |
| `fields` | yes | A non-empty list of field names you want, each once. Only these reach you. |

One entry for each `app` and `type` pair. There are no conditions: ignore the messages you do
not want. The deploy checks the shape of the block and reads no other app; whether a
subscription matches is decided after the deploy.

A subscription **matches** when the sending app has a Production environment whose live build
registers the type with `apps_can_subscribe: true`, declares every field you list, and none of
them is `restricted`. A `restricted` field **never** goes to another app. A subscription that
does not match is kept, gets nothing, and its Receiving tab says why. When a later build of
either app makes it match, it gets the messages published from then on; a message published
earlier is never delivered to it.

Each time a build of the sending app goes live, Relay decides again. A sending app that
removes a field, a type or `apps_can_subscribe` stops what its subscribers get: its run warns,
and the receiving people get one Alert. The sending app's Publishing tab lists the subscribers
of each type.

**The data stays in the receiving app.** After a delivery the field values are in the app that
received them, and Relay cannot delete them there. Open a type to apps only for data you are
content to have kept elsewhere, and keep only what your app needs.

### Changing a type with no break

A type keeps one declaration, and `version` accepts only `1`. To change a type in a way that
would break its receivers, declare a **new type name** next to the old one (for example
`shipment.delayed.v2`), publish each event to both while the receivers move, and remove the
old type when the Publishing tab shows no subscriber.

### The call

Relay sends one `POST` to the receiving app's backend, from inside the cluster, to the path of
the live build. It does not go through the sign-in proxy, so the path may be one the public
address never reaches. The body is JSON:

```json
{"call": "message",
 "to": "<this environment's receiver id>",
 "id": "1000814",
 "type": "shipment.delayed",
 "source": {"app": "orders-app", "environment": "production"},
 "time": "2026-12-15T01:12:00Z",
 "hops": 0,
 "test": false,
 "data": {"shipment_id": "SG-4412", "hub": "Tuas", "minutes_late": 135}}
```

- `call` is `message`, or `test` for a sample; `to` is the receiver id, the same as the
  variable `SUBSTRAIT_RELAY_RECEIVER` in your pods; `id` is the message id as text; `time` is
  when the message was made; `test` is `true` for a sample.
- `data` holds only the fields you listed. A listed field with no value in the message is not
  there. There is no summary and no link.
- The headers are `webhook-id` (the delivery id; the same in every attempt), `webhook-timestamp`
  (Unix seconds of this attempt), `webhook-signature`, `Relay-Key-Id`, `Relay-Call` (`message`
  or `test`), `Relay-Attempt` (from 1) and `Content-Type: application/json`.

Relay promises no order: a delivery waiting for a retry does not hold back the next one. Use
`time` to order. Relay makes at most 4 calls at a time to one receiving environment.

### The answer, and the retries

Answer with any **2xx status within 10 seconds**: that is "delivered". Any other status, no
answer, or an answer that takes longer is a failed attempt. Do the slow work after you answer.

A failed attempt is tried again after 1, 5, 15, 30 and 60 minutes, so a delivery has **6
attempts** in all (the first, then 5 retries), over about 1 hour 51 minutes. If the sixth fails
the delivery is **Failed** and Relay stops. Each attempt is signed again. On the app's
**Relay › Receiving** tab a person with the Deploy role can press **Send again** on a Failed
delivery (or **Send all failed again**) while its field values are kept (30 days); that makes a
new attempt and, if it fails, a new series of retries. A delivered message is never sent
again. When one environment has 10 failed attempts within 15 minutes, its people get one Alert.

### A message can arrive twice

Delivery is **at least once**: a lost answer, or Send again, can bring the same message more
than once, with the same `id` and the same `webhook-id`. Make a second arrival harmless by
storing the message `id` under a unique key and doing the work only when the insert is the
first:

```sql
-- migration
CREATE TABLE handled_messages (
  message_id VARCHAR(40) NOT NULL PRIMARY KEY
);
-- in the handler: 0 rows inserted = a repeat, so do nothing and answer 200
INSERT IGNORE INTO handled_messages (message_id) VALUES (%s);
```

### Samples

On **Relay › Receiving**, **Send a sample** sends one delivery for a subscription, in any
environment of the receiving app (Dev included) while the type is registered in the sending
app's Production, made from the type's example values, with
`"test": true` and `Relay-Call: test`. It holds no real data. A receiver does nothing with it
except answer 2xx. At most 20 samples a day for each receiving environment. A sample is the
way to try a handler in Dev.

### Check every call

The path is **not protected by the network**: a pod of another app can call it. Check **every**
call before you trust it. The Python helper does all four checks; any other backend must do
them itself.

**Python (the scaffold's helper).** Remove the comment mark from the `cryptography` line of
`backend/requirements.txt` (the helper imports it only when the first call arrives). Without it
`relay.receive` refuses every call, and the deploy warns "relay.receives is declared, but
backend/requirements.txt has no cryptography".

```python
import relay
from fastapi import FastAPI, Request

app = FastAPI()

@app.post("/_substrait/relay")
async def relay_in(request: Request):
    message = await relay.receive(request)   # raises RelayRefused (HTTP 401) if any check fails
    if message["test"]:
        return {"ok": True}                  # a sample: do nothing
    # message["id"], ["type"], ["source"], ["time"], ["hops"], ["data"]
    await handle_once(message["id"], message["data"])   # store the id once, as above
    return {"ok": True}
```

`relay.receive(request)` is `async`: call it in an `async def` handler. Pass
`calls=("message",)` if the handler must not take samples. Locally the Relay variables are not
set, so every call is refused with one log line; try the handler on Dev with a sample.

Inside a handler that called `receive`, `relay.publish` sends `caused_by` by itself (below).

**Any other language.** Accept a call only when **all four** are true:

1. **The signature.** `webhook-signature` holds one or more `v2a,<base64>` entries separated
   by spaces. One of them must verify with a published key. Use a Standard Webhooks library
   that supports asymmetric `v2a`, with the **endpoint id = the value of
   `SUBSTRAIT_RELAY_RECEIVER`** (it is not sent in a header). The signed text is
   `<endpoint id>.<webhook-id>.<webhook-timestamp>.<raw body>`; Ed25519 signs its SHA-256
   digest. Check against the raw bytes of the body, before parsing it.
2. **The time.** `webhook-timestamp` is within 5 minutes (300 seconds) of your clock.
3. **The receiver.** The body's `to` equals `SUBSTRAIT_RELAY_RECEIVER`. A call signed for
   another environment or app is refused.
4. **The kind.** The body's `call` is one you take (`message`, and `test` if you take samples).

Get the public keys from `GET $SUBSTRAIT_RELAY_URL/signing-keys` (no credential):

```json
{"keys": [{"id": "k7ex2…", "state": "active", "algorithm": "ed25519",
           "public_key": "whpk_<base64 of the 32-byte key>"}]}
```

Keep them in the process. Read them again, at most once a minute, only when a call names a
`Relay-Key-Id` you do not have (a key rotation). More than one key can be published at a time;
a call then carries one signature for each, and one valid signature is enough. Refuse anything
you cannot check; answer 401 and keep the reason in your log, not in the answer.

### Answering a message with a message (the hop guard)

Two apps that each publish when they receive could answer each other for ever. Relay stops it.
A message has `hops`: 0 when an app publishes it with no cause. When your handler publishes
because of a message it received, pass that message's `id` as `caused_by`: the new message has
the hops of its cause plus one, and Relay refuses a message of more than **3 hops** (a chain of
at most 4 messages) with `too_many_hops`. The owner and Deploy role holders of the publishing
app get one Alert a day for it. A `caused_by` that is not a message this environment received
in the last 90 days is refused with `unknown_cause`.

- Python: `relay.publish` inside a handler that called `relay.receive` sets `caused_by` for
  you. Pass `caused_by=` to name another message, or `caused_by=None` for a message that does
  not answer the one being handled (an event of your app's own, seen while handling it — it
  would otherwise count as one more hop); outside such a handler none is sent.
- Any other language: send `{"type", "data", "dedupe_key", "caused_by": "<id>"}` to
  `POST $SUBSTRAIT_RELAY_URL/messages`, where `caused_by` is the message's `id` as text of 1 to
  20 digits.

The guard needs your help: an app that publishes with **no** `caused_by` makes a message with
`hops: 0`, and only the sender limits of section 4 (60 messages in a minute) stop a loop.

A delivery to an app is not a copy in the sender's copies limit, so a subscriber cannot use up
the sender's daily copies; the sender's message limits still apply to each publish.
