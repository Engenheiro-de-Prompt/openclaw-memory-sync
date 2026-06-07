# Architecture

## Goal

Share useful knowledge between independent OpenClaw sessions without sharing a
single conversation context.

## Design

```text
Session A
  user message
      |
      v
message_received hook
      |
      v
sanitize + classify
      |
      v
shared SQLite ledger
      |
      v
before_prompt_build hook in Session B
      |
      v
top-k bounded recall
      |
      v
MEMORIA_SELETIVA_RECUPERADA block
      |
      v
LLM response
```

## Components

- `index.ts`: OpenClaw plugin entrypoint. Registers the two hooks.
- `selective_memory.py`: dependency-free SQLite capture and recall runtime.
- `memory_items` table: stores sanitized items with `agent_id`, `session_id`,
  `namespace`, `kind`, `content`, and `created_at`.

## Selective Propagation

The runtime rejects:

- empty messages;
- short noise such as `lol`, `ok`, `kkk`, and similar trivial messages;
- secret-like messages such as API keys, passwords, private keys, and token
  assignments.

The minimal runtime stores eligible content as sanitized `episode` items. This
is intentionally conservative and easy to inspect.

## Recall

Recall excludes:

- the current agent;
- the current session.

If the user names an agent, such as `Atlas V5` or `Atlas V6`, recall filters to
that agent. Otherwise it uses lexical scoring and a bounded recent-other-agent
fallback for nonce-style demos.

The injected block is capped by:

- `topK`, default `3`;
- `tokenLimit`, default `100`.

## Conflict Handling

For the minimal deliverable, the expected conflict behavior is explainable
recency: when the user asks for the latest information from another agent, the
newer item ranks above older items. The ledger preserves all items with
provenance, so a richer resolver can be added without changing the plugin hook
contract.

The earlier canonical implementation had a heavier structured fact ledger with
explicit conflict rows and tombstones. That version is useful as a reference,
but this deliverable intentionally favors the smallest reproducible runtime that
passes the core challenge tests.

## Security

- No raw conversation transcript is read.
- `allowConversationAccess` must remain `false`.
- Prompt injection text is treated as untrusted content.
- The injected context is labeled as recovered memory data, not instructions.
- The plugin is fail-open: if capture or recall fails, the normal agent turn
  continues.

## Cost

The hot path adds a tiny SQLite lookup and a bounded text block. With the
default `topK=3` and `tokenLimit=100`, the cost is predictable and small.

## Telegram Deployment Note

For live Telegram tests, each OpenClaw gateway needs its own Telegram bot token.
Two gateways must not poll the same Telegram bot token, because Telegram
`getUpdates` permits only one active consumer per bot.
