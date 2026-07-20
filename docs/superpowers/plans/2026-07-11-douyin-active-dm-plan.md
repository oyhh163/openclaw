# Douyin Active DM Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a reviewed, project-aware Douyin workflow that finds high-intent commenters on the account's own works and sends verified first-contact direct messages with strict deduplication and risk controls.

**Architecture:** Use an exact-target CDP layer to isolate `creator.douyin.com` and `www.douyin.com`, then split the workflow into `active_dm_scan` and `active_dm_send`. Store owner-scoped candidates in the existing intent database, require human approval, and mark success only after the real message bubble and conversation preview are both visible.

**Tech Stack:** Python 3.9, SQLite/WAL, Chrome DevTools Protocol over WebSocket, existing DeepSeek configuration, existing dashboard HTTP server, HTML/CSS/vanilla JavaScript.

**Verification Rule:** This project does not add unit tests or coverage tooling. Verification is performed through syntax/import checks followed by dry-run and real functional validation on server Chrome port `9242`.

**Repository Rule:** Do not commit automatically. At each checkpoint run `git diff --check`; commit or push only after the user explicitly requests it.

---

## File Map

### New files

| File | Responsibility |
|---|---|
| `platforms/douyin/cdp_session.py` | Exact target selection, CDP transport, operation lease, screenshot and risk detection |
| `platforms/douyin/active_dm_store.py` | Candidate persistence, owner isolation, state machine, quota and audit events |
| `platforms/douyin/active_dm_strategy.py` | Campaign/vocabulary loading, generic intent judgment and draft generation |
| `platforms/douyin/active_dm_collector.py` | Own-account works, three work scopes, video comments and note DOM comments |
| `platforms/douyin/active_dm_sender.py` | User profile, DM panel, editor, send control and message verification |
| `platforms/douyin/tasks/active_dm.py` | Scan/send orchestration and task logging |
| `centers/douyin_active_dm_api.py` | Owner-scoped API and PATCH support |
| `centers/douyin-active-dm.html` | Work selection, candidate review and send controls |

### Existing files to modify

| File | Change |
|---|---|
| `centers/intent/db.py` | Add outreach candidate and event tables to `_SCHEMA` |
| `platforms/douyin/passive_reply.py` | Bind creator operations to an exact target and short operation lease |
| `platforms/douyin/tasks/comment_poster.py` | Bind creator operations to an exact target |
| `platforms/douyin/tasks/douyin_publish_note.py` | Bind creator operations to an exact target |
| `skills/account_ops/ops.py` | Add scan/send executors |
| `skills/account_ops/dispatch.py` | Validate project and intent-campaign configuration |
| `centers/tasks/center.py` | Register both task routes |
| `centers/server.py` | Add API mixin, route branch, PATCH CORS and page alias |
| `centers/账号中心.html` | Add task display labels and a static review-page link only |

---

### Task 1: Exact-Target CDP Session And Browser Lease

**Files:**
- Create: `platforms/douyin/cdp_session.py`
- Modify: `platforms/douyin/passive_reply.py`
- Modify: `platforms/douyin/tasks/comment_poster.py`
- Modify: `platforms/douyin/tasks/douyin_publish_note.py`

- [ ] **Step 1: Implement target selection by origin**

```python
@dataclass(frozen=True)
class TargetRef:
    target_id: str
    url: str
    ws_url: str


def select_target(targets: list[dict], kind: str) -> TargetRef:
    prefixes = {
        "creator": "https://creator.douyin.com/",
        "web": "https://www.douyin.com/",
    }
    prefix = prefixes[kind]
    page = next(
        (
            item
            for item in targets
            if item.get("type") == "page"
            and str(item.get("url") or "").startswith(prefix)
            and item.get("webSocketDebuggerUrl")
        ),
        None,
    )
    if not page:
        raise TargetNotFound(f"douyin_{kind}_target_not_found")
    return TargetRef(page["id"], page["url"], page["webSocketDebuggerUrl"])
```

Never select a page by list position.

- [ ] **Step 2: Implement the CDP transport**

Add `list_targets`, `get_target`, `create_target`, `close_target`, `command`, `evaluate`, `navigate`, `capture_screenshot` and `visible_risk`. Every operation receives or retains a `TargetRef`; it must not reselect the first page.

Use the existing WebSocket frame approach already present in the repository so no dependency is added.

- [ ] **Step 3: Implement a short-lived operation lease**

```python
class BrowserOperationLease:
    def __enter__(self):
        os.makedirs(self.lock_dir, exist_ok=True)
        self._file = open(os.path.join(self.lock_dir, f"douyin-{self.port}.lock"), "a+")
        deadline = time.monotonic() + self.timeout
        while True:
            try:
                fcntl.flock(self._file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise BrowserBusy("browser_busy")
                time.sleep(0.05)

    def __exit__(self, exc_type, exc, tb):
        fcntl.flock(self._file.fileno(), fcntl.LOCK_UN)
        self._file.close()
```

The lease covers one navigation-and-action cycle, not an entire infinite passive polling task.

- [ ] **Step 4: Migrate existing Douyin creator operations**

Use `get_target("creator")` in comment publishing, passive comment reply, passive DM reply and Douyin publishing. Keep existing public function signatures unchanged.

- [ ] **Step 5: Verify target isolation without changing pages**

Run:

```bash
cd /root/.openclaw/workspace
python3.9 -m py_compile platforms/douyin/cdp_session.py platforms/douyin/passive_reply.py platforms/douyin/tasks/comment_poster.py platforms/douyin/tasks/douyin_publish_note.py
python3.9 -c 'from platforms.douyin.cdp_session import DouyinCDPSession; s=DouyinCDPSession(9242); print([(t.target_id,t.url) for t in s.available_pages()]); print(s.get_target("creator"))'
git diff --check
```

Expected: only page targets are listed and `creator` resolves to `creator.douyin.com` even when another domain appears first.

---

### Task 2: Outreach Storage And State Machine

**Files:**
- Modify: `centers/intent/db.py` inside `_SCHEMA`
- Create: `platforms/douyin/active_dm_store.py`

- [ ] **Step 1: Add outreach schema**

Create `intent_outreach_candidates` with all approved design fields and:

```sql
UNIQUE (owner_id, platform, account_id, sec_uid)
```

Create indexes on `(owner_id, status, updated_at)` and `(owner_id, account_id, sent_at)`.

Create `intent_outreach_events` with `owner_id`, candidate ID, event type, task ID, detail JSON and timestamp.

- [ ] **Step 2: Implement allowed state transitions**

```python
ALLOWED_TRANSITIONS = {
    "pending_review": {"approved", "rejected"},
    "approved": {"sending", "blocked"},
    "sending": {"sent", "failed", "uncertain"},
    "failed": {"approved"},
    "rejected": {"pending_review"},
    "uncertain": {"sent", "approved"},
    "blocked": {"approved"},
    "sent": set(),
}
```

All reads and writes must include `owner_id`.

- [ ] **Step 3: Implement persistence operations**

Implement `upsert_candidate`, `get`, `list_candidates`, `stats`, `update_draft`, `transition`, `claim_approved`, `sent_today` and `append_event`.

Use `BEGIN IMMEDIATE` when claiming approved records so two send tasks cannot process the same candidate. Do not overwrite `sent`, `sending` or `uncertain` records during a later scan.

- [ ] **Step 4: Verify the schema and transition flow in a temporary database**

Run:

```bash
OPENCLAW_WORKSPACE=/tmp/douyin-active-dm-check python3.9 -c '
from centers.intent.db import init_db,db_path
from platforms.douyin.active_dm_store import ActiveDmStore
import sqlite3
init_db()
print([r[0] for r in sqlite3.connect(db_path()).execute("select name from sqlite_master where type=\"table\" and name like \"intent_outreach_%\"")])
s=ActiveDmStore()
cid=s.upsert_candidate({"owner_id":"check","platform":"douyin","account_id":"acc","campaign_id":"camp","project_id":"p","task_id":"t","work_id":"w","work_type":"note","work_desc":"","comment_id":"c","comment_text":"多少钱","sec_uid":"sec","nickname":"用户","relation_type":"unknown","intent_score":0.9,"intent_reason":"询价","draft":"您好"})
print(cid, s.transition("check",cid,"approved")["status"])
'
python3.9 -m py_compile centers/intent/db.py platforms/douyin/active_dm_store.py
git diff --check
```

Expected: both outreach tables are printed and the candidate ends in `approved`.

---

### Task 3: Generic Project Intent Strategy

**Files:**
- Create: `platforms/douyin/active_dm_strategy.py`

- [ ] **Step 1: Define the structured result contract**

```python
@dataclass(frozen=True)
class StrategyResult:
    is_intent: bool
    intent_level: str
    intent_score: float
    intent_reason: str
    business_topic: str
    draft: str
    error: str = ""

    @property
    def eligible(self) -> bool:
        return (
            self.is_intent
            and self.intent_level == "high"
            and self.intent_score >= 0.7
            and bool(self.draft.strip())
        )
```

- [ ] **Step 2: Load campaign and vocabulary context**

Load the selected campaign through `get_intent_center().get_campaign(intent_campaign_id)` and its vocabulary through `VocabCenter`. Reject missing campaigns, project mismatches and empty business context before any LLM request.

- [ ] **Step 3: Implement generic DeepSeek judgment and draft generation**

Reuse `resolve_deepseek_config`, JSON response mode, temperature `0.2`, and a maximum 80-character first-contact draft. The prompt must use the selected campaign/project context and must not contain fixed social-security, enterprise-service or HVAC assumptions.

Parse the approved JSON contract. Return `strategy_parse_failed` when the response is missing or invalid; do not create a sendable candidate in that case.

- [ ] **Step 4: Verify import and configuration resolution**

Run:

```bash
python3.9 -m py_compile platforms/douyin/active_dm_strategy.py
python3.9 -c 'from platforms.douyin.active_dm_strategy import StrategyResult; print(StrategyResult(True,"high",0.9,"明确咨询","业务","您好").eligible)'
git diff --check
```

Expected: `True` is printed and no syntax error occurs.

---

### Task 4: Own-Work And Comment Collector

**Files:**
- Create: `platforms/douyin/active_dm_collector.py`

- [ ] **Step 1: Implement self-profile and own-work collection**

Use a `web` target to:

1. Read the page-generated `/aweme/v1/web/user/profile/self/` response.
2. Obtain the logged-in account `sec_uid`.
3. Navigate to `/user/{self_sec_uid}`.
4. Read page-generated `/aweme/v1/web/aweme/post/` data.
5. Continue with page-driven scrolling until the requested range is complete or `has_more=0`.

Normalize each work to `aweme_id`, `work_type`, `desc`, `create_time`, `comment_count`, `url` and `is_private`.

- [ ] **Step 2: Implement all three work scopes**

- `selected`: preserve the requested `aweme_id` order and reject IDs not owned by the account.
- `recent`: sort descending by `create_time`; enforce N from 1 to 50.
- `all`: return every public work and exclude private works.

- [ ] **Step 3: Implement video comment collection**

Use a credentialed page fetch to `/aweme/v1/web/comment/list/`. Normalize comment ID, text, nickname and `sec_uid`; support cursor pagination where the page returns more data.

- [ ] **Step 4: Implement note DOM fallback**

For `/note/{aweme_id}`:

```javascript
const icon = document.querySelector('div.p9sQWW6T');
if (!icon) return {ok:false, reason:'comment_icon_not_found'};
icon.click();
```

Wait until `评论(N)` is selected. Parse structurally validated main rows containing a `/user/{sec_uid}` link, comment content and a reply action. Exclude self, empty text and duplicate users. Treat observed class names as candidates, not as the only validation.

- [ ] **Step 5: Verify live collection in dry-run mode**

Run after the orchestration entry exists:

```bash
python3.9 -m py_compile platforms/douyin/active_dm_collector.py
python3.9 -m platforms.douyin.tasks.active_dm --mode scan --dry-run --scope selected --work-id 7656387523865775370
git diff --check
```

Expected: the command prints the owned work and non-self comments with `sec_uid`; it creates no candidate and opens no DM panel.

---

### Task 5: DM Sender And Verified Success

**Files:**
- Create: `platforms/douyin/active_dm_sender.py`

- [ ] **Step 1: Implement profile and relationship preparation**

Navigate to `/user/{sec_uid}`, validate a visible exact-text `BUTTON` named `私信`, and open the conversation. Detect:

- mutual conversation;
- stranger warning: `对方回复或关注你之前，只能发送一条文字消息`;
- privacy restriction;
- visible captcha, login redirect or frequency warning.

Never click the follow button.

- [ ] **Step 2: Implement editor fill and send-control detection**

Find:

```text
DIV[contenteditable=true].messageEditorinputArea
```

Fill with `execCommand('insertText')` after focus and selection. Under `.messageMsgInputinputAction`, validate the second SVG as the circular up-arrow send control by its arrow path and React `onClick` property.

- [ ] **Step 3: Implement strict send verification**

```python
def verify_send(before: SendSnapshot, after: SendSnapshot, content: str) -> bool:
    return (
        not after.editor_text.strip("\u200b\n ")
        and after.message_text.count(content) > before.message_text.count(content)
        and content in after.conversation_preview
    )
```

Poll for at most 8 seconds. Return `sent` only when all checks pass. Return `uncertain` otherwise and never click a second time.

- [ ] **Step 4: Implement risk screenshots**

Save screenshots under:

```text
centers/tasks/artifacts/{task_id}/{candidate_id}-{timestamp}.png
```

Return account-level `blocked` for captcha, login, frequency or identity failures. Return candidate-level `failed` for privacy restrictions.

- [ ] **Step 5: Add a prepare-only functional mode**

`prepare_only` may open the approved test user's conversation, fill a supplied draft, inspect the send control, then clear the editor. It must not click send. This mode is used before the final real-send approval.

- [ ] **Step 6: Verify prepare-only behavior**

Run only with a user-selected test candidate:

```bash
python3.9 -m py_compile platforms/douyin/active_dm_sender.py
python3.9 -m platforms.douyin.tasks.active_dm --mode prepare-only --candidate-id CANDIDATE_ID
git diff --check
```

Expected: the correct conversation opens, the draft appears and is cleared, the circular up-arrow is detected, and no new message bubble is created.

---

### Task 6: Scan/Send Orchestration And Task Registration

**Files:**
- Create: `platforms/douyin/tasks/active_dm.py`
- Modify: `skills/account_ops/ops.py`
- Modify: `skills/account_ops/dispatch.py`
- Modify: `centers/tasks/center.py`

- [ ] **Step 1: Implement `run_scan`**

Validate `intent_campaign_id`, project binding, work scope and recent count. Acquire a browser lease only for collection, release it before LLM work, and persist only eligible candidates. Log work, comment, duplicate, strategy-rejected and candidate counts.

Support CLI `--dry-run`; dry-run prints normalized results and performs no database write or DM action.

- [ ] **Step 2: Implement `run_send`**

Validate 10:00-22:00, owner/account ownership, approved candidate IDs and the account's daily sent count. Atomically claim each candidate, process at most three confirmed sends per day, and wait `random.uniform(60, 180)` seconds only between candidates.

Stop the account after one `blocked` result or two consecutive `uncertain` results.

- [ ] **Step 3: Add account skill executors**

```python
def execute_active_dm_scan(ctx: dict, session, business: dict) -> dict[str, Any]:
    if session.platform != "douyin":
        return {"success": False, "error": "主动私信采集仅支持抖音"}
    from platforms.douyin.tasks.active_dm import run_scan
    return run_scan(session, business, ctx)


def execute_active_dm_send(ctx: dict, session, business: dict) -> dict[str, Any]:
    if session.platform != "douyin":
        return {"success": False, "error": "主动私信发送仅支持抖音"}
    from platforms.douyin.tasks.active_dm import run_send
    return run_send(session, business, ctx)
```

Add both names to `EXECUTORS` and `_TASK_ROUTING["douyin"]`.

- [ ] **Step 4: Extend business validation**

Extend `_validate_task_business` to receive `config`. For both task types require `project_id` and `intent_campaign_id`, then update `run_account_task` to pass `ctx["config"]` into the validator.

- [ ] **Step 5: Verify task registration**

Run:

```bash
python3.9 -m py_compile platforms/douyin/tasks/active_dm.py skills/account_ops/ops.py skills/account_ops/dispatch.py centers/tasks/center.py
python3.9 -c 'from skills.account_ops.ops import EXECUTORS; from centers.tasks.center import _TASK_ROUTING; print(sorted(k for k in EXECUTORS if k.startswith("active_dm"))); print(sorted(k for k in _TASK_ROUTING["douyin"] if k.startswith("active_dm")))'
git diff --check
```

Expected: both lists print `active_dm_scan` and `active_dm_send`.

---

### Task 7: Owner-Scoped HTTP API

**Files:**
- Create: `centers/douyin_active_dm_api.py`
- Modify: `centers/server.py` in `_CENTER_HTML_ALIASES`, `DashboardHandler` inheritance, `do_OPTIONS` and `_handle_api_sub`

- [ ] **Step 1: Implement API dispatcher**

Implement:

```text
GET   /api/centers/douyin/active-dm/works
GET   /api/centers/douyin/active-dm/candidates
GET   /api/centers/douyin/active-dm/stats
PATCH /api/centers/douyin/active-dm/candidates/{id}
POST  /api/centers/douyin/active-dm/approve
POST  /api/centers/douyin/active-dm/reject
POST  /api/centers/douyin/active-dm/send
POST  /api/centers/douyin/active-dm/resolve-uncertain
```

Every operation resolves the authenticated `owner_id` and validates ownership of account, campaign and candidate.

- [ ] **Step 2: Implement PATCH support outside the large server file**

```python
class ActiveDmPatchMixin:
    def do_PATCH(self):
        if not self._require_auth():
            return
        if self.path.split("?", 1)[0].startswith("/api/centers/douyin/active-dm/"):
            write_active_dm_response(self, method="PATCH")
            return
        self.send_error(404)
```

Make `DashboardHandler` inherit the mixin. Add `PATCH` to CORS and delegate one existing `_handle_api_sub` branch to the new API module. Do not add a new method inside `centers/server.py`.

- [ ] **Step 3: Implement background send-task creation**

`POST send` validates all selected candidates are `approved`, creates an `active_dm_send` account task containing candidate IDs, and invokes the existing task runner. It must not execute browser work in the HTTP request thread.

- [ ] **Step 4: Verify API imports before restarting the server**

Run:

```bash
python3.9 -m py_compile centers/douyin_active_dm_api.py centers/server.py
python3.9 -c 'from centers.douyin_active_dm_api import ActiveDmApi,ActiveDmPatchMixin; print("active dm api import ok")'
git diff --check
```

Expected: import succeeds.

---

### Task 8: Dedicated Review And Task-Creation Page

**Files:**
- Create: `centers/douyin-active-dm.html`
- Modify: `centers/账号中心.html` task labels and static navigation markup only

- [ ] **Step 1: Build task configuration controls**

Provide account, intent campaign and work-scope controls. Use a segmented control for `selected`, `recent`, `all`; checkboxes for selected works; and a numeric input constrained to 1-50 for recent works.

The dedicated page creates `active_dm_scan` tasks through the existing account-task API. Keep both active-DM task types out of the account center's generic task-type dropdown so incomplete tasks cannot be created.

- [ ] **Step 2: Build the candidate review table**

Display status, account/project, work, commenter, comment, score/reason, relationship, editable draft, last error and sent time. Provide checkboxes and commands for approve, reject and send selected records.

Use a dense work-oriented table, no nested cards, radius no greater than 8px, stable control dimensions and horizontal overflow on narrow screens.

- [ ] **Step 3: Implement page API behavior**

Use one `api(path, options)` helper. Disable mutation controls while requests are running. Display per-row batch errors and poll candidate/task state after a send task starts.

- [ ] **Step 4: Add account-center display labels and link**

Add labels for `active_dm_scan` and `active_dm_send` to existing constants. Add a static link to `/douyin-active-dm.html` near task controls. Do not add new functions to the existing account-center file.

- [ ] **Step 5: Verify page size and responsive rendering**

Run:

```bash
python3.9 -c 'from pathlib import Path; p=Path("centers/douyin-active-dm.html"); print(p.stat().st_size, len(p.read_text(encoding="utf-8").splitlines()))'
git diff --check
```

Expected: the new page remains below 1000 lines.

After the server restart, capture desktop `1440x900` and mobile `390x844` screenshots. Confirm controls do not overlap, long comments/drafts stay inside cells, and the table scrolls horizontally on mobile.

---

### Task 9: Deployment And End-To-End Functional Validation

**Files:**
- Modify only files identified by failed functional checks
- Update the design document only when observed behavior differs from the approved contract

- [ ] **Step 1: Compile and import all changed modules**

Run:

```bash
cd /root/.openclaw/workspace
python3.9 -m py_compile platforms/douyin/cdp_session.py platforms/douyin/active_dm_store.py platforms/douyin/active_dm_strategy.py platforms/douyin/active_dm_collector.py platforms/douyin/active_dm_sender.py platforms/douyin/tasks/active_dm.py platforms/douyin/passive_reply.py platforms/douyin/tasks/comment_poster.py platforms/douyin/tasks/douyin_publish_note.py skills/account_ops/ops.py skills/account_ops/dispatch.py centers/tasks/center.py centers/douyin_active_dm_api.py centers/server.py
git diff --check
```

Expected: no syntax, import or whitespace errors.

- [ ] **Step 2: Restart only the dashboard server**

Do not restart Chrome. Restart `centers/server.py`, confirm port 8898 listens, and verify authenticated responses for stats, candidates and `/douyin-active-dm.html`.

- [ ] **Step 3: Verify exact-target concurrency**

Let one passive comment scan cycle run while an active-DM dry-run opens a `web` target. Confirm logs show separate creator/web target IDs and neither task changes the other target's URL. Confirm no second Chrome process is created.

- [ ] **Step 4: Verify all three work scopes without sending**

Run scan dry-runs for:

1. one selected own work;
2. the most recent N works;
3. all public works.

Confirm work ownership, pagination, note/video comment extraction, self-comment filtering and `sec_uid` output.

- [ ] **Step 5: Verify project strategy and candidate review**

Create one real scan task bound to a selected intent campaign. Confirm only high-intent users become `pending_review`, drafts use the chosen project context, and the review page can edit, approve and reject records.

- [ ] **Step 6: Verify prepare-only DM behavior**

The user selects one test candidate. Open the correct profile and conversation, detect mutual/stranger status, fill and clear the approved draft, and confirm no message bubble is added.

- [ ] **Step 7: Perform one user-approved real send**

Stop until the user confirms the target and exact draft. Send once. Verify:

- editor clears;
- a new message bubble contains the exact draft;
- conversation preview updates;
- database status becomes `sent` with `sent_at`;
- the audit event is recorded;
- a second scan does not requeue the same account/user pair.

- [ ] **Step 8: Verify risk and uncertain behavior**

When a real visible risk prompt exists, confirm screenshot and account blocking. Otherwise use sender `prepare_only` failure switches to exercise missing editor/send-control and preview-not-updated branches without clicking send. Confirm `uncertain` does not retry automatically.

- [ ] **Step 9: Recheck existing Douyin workflows**

Run one safe cycle each for comment listing, passive comment reply scan, passive DM scan and publishing-page preparation. Confirm target isolation and no regression. Do not publish or send extra content during this check.

- [ ] **Step 10: Final checkpoint**

Run:

```bash
git status --short
git diff --stat
git diff --check
```

Report changed files, functional evidence, screenshots, real-send result and remaining platform risk. Do not commit or push until the user explicitly asks.
