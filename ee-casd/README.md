# EE-CASD local usage

Use Python 3.10+ on POSIX with local file locking. Run from this directory, or use the absolute script path from the target project. The default project is the working directory. No installation, model, key, network, background job or cache is required.

## Approve and measure

Prepare a private JSON proposal outside the checkout. This example asks whether a primary rollout has at least two recorded starts. Choose a useful threshold explicitly.

```json
{"monitors":{"starts@1.0.0":{"event":"event_msg.task_started","minimum":2,"active":true}},"interventions":[]}
```

Only after explicit approval of the entire proposal, run the first command. The second reads current settings. Run the third only when requested.

```sh
python3 -I scripts/monitor.py --project "$PROJECT" --approve-config "$PRIVATE/proposal.json"
python3 -I scripts/monitor.py --project "$PROJECT" --show-config
python3 -I scripts/monitor.py --project "$PROJECT" --verified-roots "$PRIVATE/roots.json" --logs "$LOGS" --since 2026-02-01 --before 2026-03-01
```

Supply a private JSON object mapping primary rollout thread UUIDs to verified independent task UUIDs. Derive this locally from trusted project records, never from creator IDs or an assumption that each thread is a task. Include only ordinary primary roots. Omit retries, forks and children. Refresh membership when evidence changes. No map means no verified sample. The tool checks structure and conflicts but cannot establish external task identity. Multiple primary threads for a task are ambiguous and withheld. Copies of one thread must agree on start time and measured counts.

Repeat `--exclude UUID` for current and past audit roots and retrospectives. A valid CODEX_THREAD_ID is automatically excluded. Related rollouts cannot qualify even when the parent is missing. Supply only authorized local sources. Repeat --logs for flat or YYYY/MM/DD rollout directories. Defaults are sessions and archived_sessions in CODEX_HOME or ~/.codex. Use stable sources. File changes detected during a scan invalidate the run. Use the same exact canonical project directory recorded in session_meta.cwd. The ISO session-start window includes since and excludes before, defaulting to the last 30 days in UTC.

## Detector contract

Each monitor selects one exact record type and a positive minimum. The fixed implementation is monitor.py inventory/measure/evaluate, paired events v1, Python standard library only. Allowed values are `event_msg.task_started`, `event_msg.user_message`, `response_item.function_call` and `response_item.custom_tool_call`. These count recorded entries, including repeats. They do not measure unique calls, effort, failure or independent tasks. Only legacy `starts@1.x.y` may omit event and always means task_started.

On the next audit, start with --show-config and propose adding an entry under monitors, for example:

```json
{"call-volume@1.0.0":{"event":"response_item.function_call","minimum":1,"active":true}}
```

Use a non-sensitive lowercase ID and semantic version. Review the full proposal before each --approve-config. Saving a proposal alone has no effect. Recompute using the same verified map and window to compare observations. To revise, add call-volume@2.0.0 with minimum 2. To retire, set the earlier active flag to false and keep its entry. Event and minimum cannot change in place. Keep unrepresentable questions manual. New operators require reviewed code. See test_monitor.py A03–A05 for synthetic reference fixtures.

One observation per verified task, covering its primary rollout only. Codex JSONL requires a session_meta header with UUID id, cwd, timestamp and root source, then typed objects with payload objects. Count the selected records across the primary rollout. Require task_started and task_complete in sequence with matching turn IDs when present. Aborts, incomplete or absent pairs and unsupported record kinds yield unknown. Malformed files, mixed turn scope and conflicting copies are coverage gaps. A complete-looking truncated history may be undetectable. No verified harness, model or family attribution is supplied by this adapter.

Reports contain local task and thread pointers. Keep them private. Recurrent matches are listed per version. For matches m, nonmatches z and unknowns u, N=m+z+u. Bounds [m/N,(m+u)/N] describe missing data only and are null for N=0. They say nothing about success, causation or population frequency. Raw scanner inventory may contain paths and tool names. Sanitize before sharing.

## Intervention history

State is a private, locked, atomically replaced ~/.ee-casd/<SHA-256 of canonical project path>/state.json. Reports are recomputed and printed only. Use --show-config as the basis for revisions. Append approved ledger snapshots under interventions, reusing the intervention UUID for follow-ups. Never embed raw text. Keep the approved local patch and supporting evidence separately under their SHA-256 references. Example field values:

```json
{
  "id":"c49a5878-43b7-41e6-b341-b38d94b660aa",
  "change":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "origin":"starts@1.0.0", "before":"unknown", "after":"unknown",
  "conditions":"project-roots", "prediction":"decrease",
  "method":"descriptive-pre-post", "observations":[[1,1,0],[1,1,0]],
  "confound":"task-mix", "status":"rejected", "warrant":"unchanged",
  "review":"scope-or-version-change",
  "trial_approved":false, "application_approved":false
}
```

Change identifies the proposal by digest. Before/after are verified harness SHA-256 identities or unknown. Origin identifies the monitor. Observations give pre/post [m,z,u] or null for missing samples. Confound is unknown, task-mix, model, coverage or other. Review on scope or version changes. Status proposed, approved, observed or inconclusive uses null warrant. Supported or rejected refers solely to the predicted descriptive direction (increase, decrease, unchanged). Supply the observed direction as warrant. Bounds must establish it. No status is inferred automatically. Trial and application approvals are historical facts only and grant no permissions. The tool cannot run trials or edit a harness.
