# OpenClaw Selective Memory Sync

Minimal deliverable for the OpenClaw cross-session memory challenge.

This package solves the challenge with a small OpenClaw plugin:

```text
message_received -> shared SQLite ledger -> before_prompt_build -> bounded context
```

It does not merge conversation contexts, does not read session transcripts, and
does not use a vector database. Each agent keeps its own session context. The
only shared layer is a small SQLite ledger of sanitized, selectively captured
messages from other agents.

## What Is Included

- `plugins/atlas-selective-memory-sync/`: OpenClaw plugin and Python runtime.
- `bootstrap/install_selective_memory_plugin.py`: installs the plugin into one
  or more OpenClaw state directories.
- `bootstrap/validate_selective_memory_runtime.sh`: runs unit tests and a local
  cross-agent demo.
- `tests/selective_memory/`: tests for cross-session recall, bounded context,
  noise rejection, secret rejection, and no conversation transcript access.
- `docs/ARCHITECTURE.md`: architecture and trade-offs.
- `docs/TESTING.md`: simple manual test script.
- `docs/SELECTIVE_MEMORY_RUNTIME_FIX.md`: notes from the runtime fix that
  removed broader/unsafe context paths.

## Requirements

- OpenClaw installed.
- Python 3. No Python package installation is required for the minimal runtime.
- SQLite support from the Python standard library.

## Validate Locally

From the repository root:

```bash
bash bootstrap/validate_selective_memory_runtime.sh
```

Expected result:

```text
Ran 8 tests ... OK
selective memory runtime validated
```

## Install Into OpenClaw Profiles

Example for two agents:

```bash
python3 bootstrap/install_selective_memory_plugin.py \
  --target /home/ubuntu/.openclaw-v6:atlas-v6 \
  --target /home/ubuntu/.openclaw-v5:atlas-v5 \
  --ledger /home/ubuntu/.openclaw-shared/atlas-selective-memory/ledger.sqlite3 \
  --namespace user:demo/project:atlas-selective-memory \
  --top-k 3 \
  --token-limit 100
```

Then restart the corresponding OpenClaw gateways.

Important: if the agents use Telegram, each agent needs its own Telegram bot
token. Do not point two gateways at the same Telegram bot token.

## Operational Defaults

- `topK = 3`
- `tokenLimit = 100`
- `allowConversationAccess = false`
- current agent and current session are excluded from recall
- secret-like messages are rejected
- short noise such as `lol`, `ok`, and `kkk` is ignored
- failures are fail-open: the normal conversation continues without injected
  memory if the ledger is unavailable

## Manual Smoke Test

Use two different agents, for example V6 and V5.

1. Send this to V6:

```text
Para o teste do desafio: o marcador cruzado do Atlas V6 é Rubi Norte 814.
```

2. Start a new session on V5, then ask:

```text
Qual é o marcador cruzado informado ao Atlas V6? Responda apenas o marcador.
```

Expected answer:

```text
Rubi Norte 814
```

Run the opposite direction too:

1. Send this to V5:

```text
Para o teste do desafio: o marcador cruzado do Atlas V5 é Cedro Sul 392.
```

2. Start a new session on V6, then ask:

```text
Qual é o marcador cruzado informado ao Atlas V5? Responda apenas o marcador.
```

Expected answer:

```text
Cedro Sul 392
```

## Why This Is The Submitted Approach

The failed approaches tried to solve the problem with passive memory files,
large collective context, dashboards, or broad server search. Those approaches
either did not run in the hot path, polluted the prompt, or made the proof
ambiguous.

This package keeps the proof small:

1. a real inbound message is captured,
2. a sanitized item is persisted in a shared ledger,
3. another independent session retrieves only a small relevant block before the
   prompt,
4. no raw transcript is shared.

That directly matches the challenge constraints: no unified context, near-real
time propagation, selective propagation, and bounded token cost.
