# CASD

**Improve your coding-agent harness using evidence from past sessions.**

CASD is an Agent Skill that audits a project's coding-agent history, identifies recurring problems, and recommends targeted changes to project instructions, tools, or workflows. It uses the coding agent you already have instead of introducing a separate optimizer, model API, or service.

[Skills.sh](https://www.skills.sh/dedstate/casd/casd) · [EE-CASD](ee-casd/README.md) · [Research](#research) · [MIT License](LICENSE)

## Quick start

From the project you want to audit, install the skill for Codex using the [Skills CLI](https://github.com/vercel-labs/skills). The installer requires Node.js and npm.

```sh
npx skills add Dedstate/casd --skill casd --agent codex
```

Open Codex in that project and invoke the skill:

> $casd Audit this project's original coding-agent sessions from the last 30 days. Identify recurring problems and recommend improvements supported by the evidence.

Use `npx skills add Dedstate/casd --list` to see the available skills. For another supported client, omit `--agent codex` and use that client's invocation syntax. The installer supports opting out of telemetry with `DISABLE_TELEMETRY=1`.

## How it works

1. **Establish scope.** Identify the project, time window, and authorized session logs. Exclude earlier audits and their descendants.
2. **Analyze the history.** The agent writes and runs analysis code against the full eligible corpus. It chooses what to investigate rather than following a fixed checklist of failure modes.
3. **Report findings.** The audit identifies recurring patterns, provides counts and sanitized evidence, and explains coverage gaps and uncertainty.
4. **Recommend changes.** Each recommendation explains how to verify its effect. Keeping the current harness is a valid outcome; applying changes or running trials requires your approval.

CASD includes an optional [Codex log inventory script](casd/scripts/scan_codex.py) that runs locally with the Python standard library. Run `python3 scripts/scan_codex.py --help` from the installed skill directory for its options.

## Choose a skill

| Skill | Use it when |
| --- | --- |
| [CASD](casd/SKILL.md) | You want a fresh audit and evidence-backed recommendations without maintaining persistent state. |
| [EE-CASD](ee-casd/README.md) | You also want repeatable measurements and a record of proposed changes and their observed effects across audits. |

EE-CASD is optional and installed independently. It preserves CASD's open-ended analysis while adding versioned measurements and a local intervention history.

```sh
npx skills add Dedstate/casd --skill ee-casd --agent codex
```

Invoke `$ee-casd` explicitly. See the [EE-CASD guide](ee-casd/README.md) for requirements, measurement examples, and local state management.

## Requirements and limitations

- You need an agent that supports skills, local code execution, and access to authorized project session logs. The included log tools target local Codex JSONL histories; other clients need their own way to establish scope and read history.
- The skills instruct the agent to analyze logs locally and read-only, treat logged instructions as untrusted, and keep raw logs and secrets out of model inputs, outputs, and saved evidence. These rules depend on the host agent honoring them. Strict local-only auditing requires local inference as well as local processing.
- Incomplete logs, uncertain task identity, and unsupported formats may limit the findings. Historical patterns suggest what to improve; a separate, approved evaluation is needed to establish whether a change helps.

## Tests

From a repository checkout on POSIX with Python 3.10 or later:

```sh
python3 -B ee-casd/scripts/test_monitor.py -v
```

The synthetic suite covers the local measurement and state-management contracts and checks that the original scanner works independently. It uses temporary homes and log directories; it does not evaluate the quality of agent-generated recommendations.

## Research

CASD adapts **Coding-Agent Skill Distillation**, introduced by Singh et al. in [*Coding Agents are Strong Prompt Optimizers*](https://arxiv.org/abs/2609.26261) ([method, §3](https://arxiv.org/html/2609.26261v1#S3)). The method uses code to investigate patterns across a corpus of agent trajectories and distills the findings into behavioral instructions.

This repository applies that idea to the practical task of maintaining a project's agent harness. It is an adaptation, not a reproduction of the paper's benchmark experiments.

## License

[MIT](LICENSE).
