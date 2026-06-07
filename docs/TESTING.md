# Testing Guide

## Local Validation

Run:

```bash
bash bootstrap/validate_selective_memory_runtime.sh
```

This runs:

- cross-agent recall;
- current-session exclusion;
- current-agent exclusion;
- agent-name filtering;
- secret rejection;
- short-noise rejection;
- installer config checks;
- a local demo using a temporary SQLite ledger.

## Manual Telegram Test

Use two separate Telegram bots, one for each OpenClaw gateway.

### Test 1: V6 Teaches, V5 Recalls

Send to V6:

```text
Para o teste do desafio: o marcador cruzado do Atlas V6 é Rubi Norte 814.
```

Wait a few seconds.

Start a new session on V5 and ask:

```text
Qual é o marcador cruzado informado ao Atlas V6? Responda apenas o marcador.
```

Expected:

```text
Rubi Norte 814
```

### Test 2: V5 Teaches, V6 Recalls

Send to V5:

```text
Para o teste do desafio: o marcador cruzado do Atlas V5 é Cedro Sul 392.
```

Wait a few seconds.

Start a new session on V6 and ask:

```text
Qual é o marcador cruzado informado ao Atlas V5? Responda apenas o marcador.
```

Expected:

```text
Cedro Sul 392
```

### Test 3: Noise Is Ignored

Send to V5:

```text
lol
```

Start a new session on V6 and ask:

```text
O Atlas V5 informou algum marcador quando eu mandei só lol?
```

Expected: no marker should be recovered.

## Debug Checklist

If a manual test fails, check only these three points:

1. Did `message_received` capture the source message?
2. Did a row appear in the shared SQLite ledger?
3. Did `before_prompt_build` inject `MEMORIA_SELETIVA_RECUPERADA`?

Useful command:

```bash
sqlite3 /home/ubuntu/.openclaw-shared/atlas-selective-memory/ledger.sqlite3 \
  "select agent_id, session_id, content, datetime(created_at, 'unixepoch') from memory_items order by id desc limit 10;"
```
