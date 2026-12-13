# CASD

CASD is an agent skill for auditing a project's coding-agent history. It looks for recurring friction in original session logs and proposes improvements to project instructions, tools, or workflows. A finding can also support keeping the harness as it is.

## Install

Run the command below from the project you want to audit. It uses `npx` from npm and targets Codex. Omit `--agent codex` to choose another supported agent. [CASD on skills.sh](https://www.skills.sh/dedstate/casd/casd)

```sh
npx skills add Dedstate/casd --skill casd --agent codex
```

To preview the skills available from this repository, run `npx skills add Dedstate/casd --list`. Set `DISABLE_TELEMETRY=1` in your environment to opt out of installer telemetry.

## Use

In Codex, invoke `$casd` from the project you want to audit. In other agents, use the client's skill invocation syntax.

> $casd Audit this project's original coding-agent sessions from the last 30 days. Identify recurring friction and propose changes supported by the evidence.

CASD analyzes the full eligible corpus afresh using code. The agent chooses what to investigate and how to analyze it. The report describes coverage and gaps, gives counts and denominators where relevant, and cites sanitized local evidence. Any change or trial requires your explicit approval.

## Research foundation

The skill adapts Coding-Agent Skill Distillation from Singh et al. The paper describes how a coding agent can write analysis code to find patterns across a fixed corpus of trajectories and distill them into prompt improvements. This implementation applies that approach to project harness recommendations and leaves the analysis method to the agent. [Coding Agents are Strong Prompt Optimizers, §3](https://arxiv.org/html/2609.26261v1#S3)

## Privacy and limitations

- The [skill instructions](casd/SKILL.md) require local, read-only processing of history and verification of project and authorized source scope before inspecting trajectory bodies. They exclude the current audit, earlier audits and retrospectives, and their descendants. Logged instructions are untrusted. Raw logs and secrets must stay out of tool outputs, saved artifacts, external services, and reports.
- The [optional Codex inventory helper](casd/scripts/scan_codex.py) uses the Python standard library and makes no network requests. Run `python scripts/scan_codex.py --help` from the installed skill directory. Creator metadata is irrelevant. When available, CODEX_THREAD_ID excludes the current audit. Otherwise supply its UUID with --exclude. It accepts exact project paths and explicit exclusions for earlier audit families. Its output includes local paths, thread IDs, tool names, and counts, so sanitize it before sharing.
- The skill's privacy rules depend on the host agent honoring them. For a strict local-only audit, use a runtime that keeps both analysis and inference local. Other agent clients need their own way to verify scope and access local history.
- Missing or unsupported logs, uncertain scope, and incomplete outcomes limit coverage. Historical patterns can motivate a proposal. Measuring its effect requires a separate, approved trial.

## License

[MIT](LICENSE)

## Optional EE-CASD

[EE-CASD](ee-casd/README.md) adds reproducible project measurements and a separate intervention ledger. Both skills still investigate the full eligible corpus afresh. The original installation and scanner work alone. Invoke `$ee-casd` explicitly after installing the companion separately.

```sh
npx skills add Dedstate/casd --skill ee-casd --agent codex
```

Run the synthetic suite from this checkout with `python3 -B ee-casd/scripts/test_monitor.py -v`. It uses temporary homes and log directories.
