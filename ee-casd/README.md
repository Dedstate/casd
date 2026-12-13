# EE-CASD

EE-CASD extends [CASD](../README.md) with repeatable local measurements and a history of harness interventions. Use it when a one-off audit is not enough and you want to track the same questions across successive audits.

The agent still investigates the full eligible history on every audit. The monitor provides a narrower, verified sample for repeatable measurements; it does not determine what the agent investigates or automatically apply changes.

## Getting started

Install EE-CASD separately:

```sh
npx skills add Dedstate/casd --skill ee-casd --agent codex
```

Invoke `$ee-casd` from the project you want to audit. Ask for measurements explicitly when you need them.

The local monitor requires Python 3.10 or later on POSIX with file locking. It uses only the Python standard library and requires no separate model, API key, network connection, background process, or cache. Run the commands below from the EE-CASD directory or use the absolute path to the script. The default project is the current working directory.

## Define and run a measurement

### 1. Propose a monitor

Save a private JSON proposal outside the checkout. This example tests whether the primary rollout for a task contains at least two recorded task starts. Choose a threshold that answers a specific question.

```json
{
  "monitors": {
    "starts@1.0.0": {
      "event": "event_msg.task_started",
      "minimum": 2,
      "active": true
    }
  },
  "interventions": []
}
```

After the user explicitly approves the entire proposal, save it using the first command. The second command displays the approved configuration.

```sh
python3 -I scripts/monitor.py --project "$PROJECT" --approve-config "$PRIVATE/proposal.json"
python3 -I scripts/monitor.py --project "$PROJECT" --show-config
```

Here and below, set `PROJECT` to the canonical project directory, `PRIVATE` to a private directory outside the checkout, and `LOGS` to an authorized log directory.

### 2. Establish the verified sample

Create a private JSON object mapping primary rollout thread UUIDs to verified independent task UUIDs. Establish the correspondence locally from trusted project records, not creator metadata or the assumption that one thread equals one task.

Include only ordinary primary roots. Omit retries, forks, and child sessions. Refresh the map when the evidence changes. Without a map there is no verified sample. The tool checks the map's structure and conflicts, but cannot independently establish task identity. If multiple primary threads map to a task, that task is withheld. Copies of the same thread must agree on their start time and measured counts.

Repeat `--exclude UUID` for the current audit and past audits or retrospectives. A valid `CODEX_THREAD_ID` is excluded automatically. Related rollouts cannot qualify, even if their parent is missing.

### 3. Run the measurement

Run only on explicit request:

```sh
python3 -I scripts/monitor.py --project "$PROJECT" --verified-roots "$PRIVATE/roots.json" --logs "$LOGS" --since 2026-02-01 --before 2026-03-01
```

- Use only authorized local sources. Repeat `--logs` for flat or `YYYY/MM/DD` rollout directories. The defaults are `sessions` and `archived_sessions` under `CODEX_HOME` (or `~/.codex`).
- Use the exact canonical project directory recorded in `session_meta.cwd`. The time window filters session start times, includes `--since`, and excludes `--before`. The default is the last 30 days in UTC.
- Use stable log sources. Detected file changes during a scan invalidate the run.

## Measurement reference

### Supported detectors

Each monitor selects one exact record type and a positive integer threshold. The implementation counts records, including repetitions, in the primary rollout of each verified task.

| Event | What is counted |
| --- | --- |
| `event_msg.task_started` | Recorded task starts |
| `event_msg.user_message` | Recorded user-message events |
| `response_item.function_call` | Recorded function calls |
| `response_item.custom_tool_call` | Recorded custom tool calls |

These counts do not measure unique calls, effort, failure, or independent tasks. Only legacy `starts@1.x.y` monitors may omit the event field, which always means `event_msg.task_started`. The detector implementation is `inventory`, `measure`, and `evaluate` in [monitor.py](scripts/monitor.py), identified in reports as paired events v1.

### Revise a monitor

Start from `--show-config` and propose adding a versioned entry to the existing monitors. For example:

```json
{
  "call-volume@1.0.0": {
    "event": "response_item.function_call",
    "minimum": 1,
    "active": true
  }
}
```

Use a non-sensitive lowercase identifier and semantic version. Review and approve the full configuration before calling `--approve-config`; saving a proposal alone has no effect.

To change the threshold, add a new version such as `call-volume@2.0.0` with a minimum of 2. To retire a version, set its active flag to false and retain its entry. An existing version's event and minimum cannot change. Use the same verified map and window when recomputing measurements for comparison. Investigate questions outside the supported detector contract manually; new operators require reviewed code. Synthetic fixtures A03–A05 in [test_monitor.py](scripts/test_monitor.py) illustrate the measurement contract.

### Interpret a report

The adapter produces one observation per verified task, covering its primary rollout only. It expects a Codex JSONL `session_meta` header with a UUID, working directory, timestamp, and root source, followed by typed records with payload objects.

The rollout must contain paired `task_started` and `task_complete` events in order, with matching turn IDs when present. Aborted or incomplete turns, absent pairs, and unsupported record kinds yield unknown observations. Malformed files, mixed project scope, and conflicting copies are coverage gaps. Truncation that leaves apparently complete records may be undetectable. The adapter does not establish harness, model, or task-family attribution.

For each active monitor, the report includes:

| Field | Meaning |
| --- | --- |
| `m` | Matches |
| `z` | Nonmatches |
| `u` | Unknown observations |
| `N` | Verified sample size: m + z + u |

The bounds `[m/N, (m+u)/N]` describe the range of match proportions under missing observations. They are null when N is zero. They are not confidence intervals and do not establish success, causation, or population frequency. Tasks excluded from the sample are reported separately as coverage gaps.

Reports contain local task and thread pointers; keep them private. The original scanner's inventory may also contain paths and tool names. Sanitize any evidence before sharing it.

## Intervention history

EE-CASD stores approved monitor definitions and intervention records in a private local file:

```text
~/.ee-casd/<SHA-256 of canonical project path>/state.json
```

The state file is locked and atomically replaced. Measurement reports are recomputed from the source logs and printed rather than saved.

Use `--show-config` as the starting point for revisions. Append approved snapshots under `interventions`, reusing the intervention UUID for follow-up records. Do not embed raw text. Store the approved local patch and supporting evidence separately under their SHA-256 references.

Example intervention record:

```json
{
  "id": "c49a5878-43b7-41e6-b341-b38d94b660aa",
  "change": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "origin": "starts@1.0.0",
  "before": "unknown",
  "after": "unknown",
  "conditions": "project-roots",
  "prediction": "decrease",
  "method": "descriptive-pre-post",
  "observations": [[1, 1, 0], [1, 1, 0]],
  "confound": "task-mix",
  "status": "rejected",
  "warrant": "unchanged",
  "review": "scope-or-version-change",
  "trial_approved": false,
  "application_approved": false
}
```

- `change` identifies the proposal by digest. `origin` identifies the monitor version. `before` and `after` contain verified harness SHA-256 identities, or `unknown`.
- `observations` contains pre/post arrays of `[m, z, u]`, or null for a missing sample. The confound is one of `unknown`, `task-mix`, `model`, `coverage`, or `other`. Review the record when scope or version changes.
- Use a null warrant for `proposed`, `approved`, `observed`, or `inconclusive` status. For `supported` or `rejected`, record the observed descriptive direction (`increase`, `decrease`, or `unchanged`) as the warrant. The missing-data bounds must establish that direction.
- No status is inferred automatically. Trial and application approvals record historical facts only; they grant no permissions. The monitor cannot run trials or edit a harness.

A supported prediction means that the recorded descriptive direction agrees with the prediction. It does not show that the intervention caused the change.

## Tests

From the repository root:

```sh
python3 -B ee-casd/scripts/test_monitor.py -v
```

The suite uses synthetic histories and temporary directories. It covers the monitor's scope, measurement, configuration, state, and approval contracts, not the effectiveness of the harness recommendations.
