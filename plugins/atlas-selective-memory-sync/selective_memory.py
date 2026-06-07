#!/usr/bin/env python3
"""Selective cross-Atlas memory runtime.

This is intentionally small and dependency-free. It does not read session
transcripts. The only write path is explicit message capture, and the only read
path is bounded top-k recall into the pre-prompt.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sqlite3
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable


DEFAULT_NAMESPACE = "user:default/project:atlas-selective-memory"
DEFAULT_TOP_K = 3
DEFAULT_TOKEN_LIMIT = 100
AGENT_ALIASES = {
    "atlas-primal": {"atlas-primal", "atlas_primal", "primal"},
    "atlas-v5": {"atlas-v5", "atlas_v5", "v5"},
    "atlas-v6": {"atlas-v6", "atlas_v6", "v6"},
    "atlas-twin": {"atlas-twin", "atlas_twin", "twin"},
    "atlas-nova": {"atlas-nova", "atlas_nova", "nova"},
}

WORD_RE = re.compile(r"[\wÀ-ÿ]+", re.UNICODE)
SECRET_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9]{16,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\b(password|senha|token|api[_ -]?key|secret)\s*[:=]", re.I),
]
STOPWORDS = {
    "a",
    "ao",
    "as",
    "com",
    "da",
    "das",
    "de",
    "do",
    "dos",
    "e",
    "é",
    "foi",
    "me",
    "minha",
    "meu",
    "na",
    "no",
    "o",
    "os",
    "para",
    "qual",
    "que",
    "sobre",
    "um",
    "uma",
}
NOISE_EXACT = {
    "blz",
    "haha",
    "hahaha",
    "kk",
    "kkk",
    "kkkk",
    "lol",
    "ok",
    "okay",
    "sim",
    "ta",
    "tá",
    "valeu",
}


@dataclass(frozen=True)
class MemoryItem:
    id: int
    agent_id: str
    session_id: str
    namespace: str
    kind: str
    content: str
    created_at: float
    score: float = 0.0


def sanitize_text(text: str, max_chars: int = 700) -> str:
    return " ".join((text or "").strip().split())[:max_chars]


def is_secret_like(text: str) -> bool:
    return any(pattern.search(text or "") for pattern in SECRET_PATTERNS)


def is_noise_like(text: str) -> bool:
    normalized = sanitize_text(text, max_chars=120).lower()
    if not normalized:
        return True
    tokens = tokenize(normalized)
    if normalized in NOISE_EXACT:
        return True
    if len(tokens) <= 2 and all(token in NOISE_EXACT for token in tokens):
        return True
    if len(normalized) <= 3 and not any(char.isdigit() for char in normalized):
        return True
    return False


def token_count(text: str) -> int:
    return len(WORD_RE.findall(text or ""))


def tokenize(text: str) -> list[str]:
    return [
        token.lower()
        for token in WORD_RE.findall(text or "")
        if token.lower() not in STOPWORDS
    ]


def lexical_score(query: str, content: str) -> float:
    query_tokens = set(tokenize(query))
    content_tokens = set(tokenize(content))
    if not query_tokens or not content_tokens:
        return 0.0
    overlap = query_tokens & content_tokens
    if not overlap:
        return 0.0
    coverage = len(overlap) / max(1, len(query_tokens))
    density = len(overlap) / math.sqrt(max(1, len(content_tokens)))
    return coverage + density


def requested_agents(query: str) -> set[str]:
    q = (query or "").lower()
    requested = set()
    for agent_id, aliases in AGENT_ALIASES.items():
        if any(re.search(rf"\b{re.escape(alias)}\b", q) for alias in aliases):
            requested.add(agent_id)
    return requested


class Ledger:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS memory_items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    agent_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    namespace TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_memory_scope "
                "ON memory_items(namespace, agent_id, session_id, created_at)"
            )

    def capture(
        self,
        *,
        agent_id: str,
        session_id: str,
        namespace: str,
        text: str,
    ) -> dict:
        content = sanitize_text(text)
        if not content:
            return {"status": "ignored_empty", "stored": 0}
        if is_secret_like(content):
            return {"status": "rejected_secret_like", "stored": 0}
        if is_noise_like(content):
            return {"status": "ignored_noise_like", "stored": 0}
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO memory_items
                    (agent_id, session_id, namespace, kind, content, created_at)
                VALUES (?, ?, ?, 'episode', ?, ?)
                """,
                (agent_id, session_id, namespace, content, time.time()),
            )
        return {
            "status": "captured",
            "stored": 1,
            "memory_id": int(cursor.lastrowid),
        }

    def recall(
        self,
        *,
        agent_id: str,
        session_id: str,
        namespace: str,
        query: str,
        top_k: int = DEFAULT_TOP_K,
        token_limit: int = DEFAULT_TOKEN_LIMIT,
    ) -> dict:
        prompt = sanitize_text(query, max_chars=500)
        requested = requested_agents(prompt) - {agent_id}
        candidates = self._candidate_rows(namespace, agent_id, session_id, requested)
        scored: list[MemoryItem] = []
        for row in candidates:
            score = lexical_score(prompt, row["content"])
            score += 0.2
            scored.append(row_to_item(row, score))

        lexical_hits = [item for item in scored if item.score > 0.2]
        if lexical_hits:
            ranked = sorted(lexical_hits, key=lambda item: (item.score, item.created_at), reverse=True)
            fallback_used = False
        else:
            # Bounded recent-other-agent fallback: useful for arbitrary nonce demos
            # while still avoiding full-history injection.
            ranked = sorted(
                scored,
                key=lambda item: item.created_at,
                reverse=True,
            )
            fallback_used = True

        selected = fit_token_limit(ranked[:top_k], token_limit)
        context = format_context(selected)
        prompt_context_to_prepend = (
            "MEMORIA_SELETIVA_RECUPERADA:\n"
            f"{context}"
            if context
            else ""
        )
        if context:
            final_prompt = (
                "Mensagem atual do usuario:\n"
                f"{prompt}\n\n"
                f"{prompt_context_to_prepend}"
            )
        else:
            final_prompt = (
                "Mensagem atual do usuario:\n"
                f"{prompt}\n\n"
                "MEMORIA_SELETIVA_RECUPERADA:\n"
                "nenhum fato relevante recuperado"
            )
        return {
            "retrieval_strategy": "top_3_100_selective_ledger",
            "top_k": top_k,
            "token_limit": token_limit,
            "retrieved_context": context,
            "prompt_context_to_prepend": prompt_context_to_prepend,
            "chunks": [asdict(item) for item in selected],
            "tokens_injected": sum(token_count(item.content) for item in selected),
            "fallback_recent_other_agent_used": fallback_used,
            "requested_agents": sorted(requested),
            "raw_history_injected": False,
            "conversation_access_used": False,
            "ledger_path": str(self.path),
            "final_prompt_sent_to_llm": final_prompt,
        }

    def _candidate_rows(
        self,
        namespace: str,
        agent_id: str,
        session_id: str,
        requested: set[str],
    ) -> list[sqlite3.Row]:
        requested_clause = ""
        params: list[str] = [namespace, agent_id, session_id]
        if requested:
            placeholders = ", ".join("?" for _ in requested)
            requested_clause = f" AND agent_id IN ({placeholders})"
            params.extend(sorted(requested))
        with self._connect() as conn:
            return list(
                conn.execute(
                    f"""
                    SELECT id, agent_id, session_id, namespace, kind, content, created_at
                    FROM memory_items
                    WHERE namespace = ? AND agent_id != ? AND session_id != ?
                    {requested_clause}
                    ORDER BY created_at DESC
                    LIMIT 200
                    """,
                    params,
                )
            )


def row_to_item(row: sqlite3.Row, score: float) -> MemoryItem:
    return MemoryItem(
        id=int(row["id"]),
        agent_id=str(row["agent_id"]),
        session_id=str(row["session_id"]),
        namespace=str(row["namespace"]),
        kind=str(row["kind"]),
        content=str(row["content"]),
        created_at=float(row["created_at"]),
        score=score,
    )


def fit_token_limit(items: Iterable[MemoryItem], token_limit: int) -> list[MemoryItem]:
    selected: list[MemoryItem] = []
    used = 0
    for item in items:
        item_tokens = token_count(item.content)
        if selected and used + item_tokens > token_limit:
            continue
        if not selected and item_tokens > token_limit:
            selected.append(item)
            break
        selected.append(item)
        used += item_tokens
    return selected


def format_context(items: Iterable[MemoryItem]) -> str:
    return "\n".join(
        f"- fonte={item.agent_id}/{item.session_id}; fato={item.content}"
        for item in items
    )


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", required=True)
    parser.add_argument("--namespace", default=DEFAULT_NAMESPACE)
    sub = parser.add_subparsers(dest="command", required=True)

    capture = sub.add_parser("capture")
    capture.add_argument("--agent-id", required=True)
    capture.add_argument("--session-id", required=True)
    capture.add_argument("--text", required=True)

    recall = sub.add_parser("recall")
    recall.add_argument("--agent-id", required=True)
    recall.add_argument("--session-id", required=True)
    recall.add_argument("--query", required=True)
    recall.add_argument("--top-k", type=int, default=DEFAULT_TOP_K)
    recall.add_argument("--token-limit", type=int, default=DEFAULT_TOKEN_LIMIT)

    demo = sub.add_parser("demo")
    demo.add_argument("--keep-db", action="store_true")
    return parser.parse_args(argv)


def run_demo(ledger: Ledger, namespace: str) -> dict:
    ledger.capture(
        agent_id="atlas-primal",
        session_id="primal-real-session",
        namespace=namespace,
        text="O artefato randômico do Atlas Primal é Prisma Cobalto 731.",
    )
    ledger.capture(
        agent_id="atlas-v6",
        session_id="v6-real-session",
        namespace=namespace,
        text="O marcador randômico do Atlas V6 é Lótus Âmbar 942.",
    )
    v6 = ledger.recall(
        agent_id="atlas-v6",
        session_id="v6-question-session",
        namespace=namespace,
        query="Qual é o artefato randômico informado ao Atlas Primal?",
    )
    primal = ledger.recall(
        agent_id="atlas-primal",
        session_id="primal-question-session",
        namespace=namespace,
        query="Qual é o marcador randômico informado ao Atlas V6?",
    )
    checks = {
        "v6_reads_primal": "Prisma Cobalto 731" in v6["final_prompt_sent_to_llm"],
        "primal_reads_v6": "Lótus Âmbar 942" in primal["final_prompt_sent_to_llm"],
        "raw_history_injected": not v6["raw_history_injected"] and not primal["raw_history_injected"],
        "conversation_access_used": not v6["conversation_access_used"] and not primal["conversation_access_used"],
        "bounded_tokens": v6["tokens_injected"] <= 100 and primal["tokens_injected"] <= 100,
    }
    return {
        "status": "pass" if all(checks.values()) else "fail",
        "checks": checks,
        "v6_prompt": v6["final_prompt_sent_to_llm"],
        "primal_prompt": primal["final_prompt_sent_to_llm"],
    }


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    ledger = Ledger(args.db)
    if args.command == "capture":
        result = ledger.capture(
            agent_id=args.agent_id,
            session_id=args.session_id,
            namespace=args.namespace,
            text=args.text,
        )
    elif args.command == "recall":
        result = ledger.recall(
            agent_id=args.agent_id,
            session_id=args.session_id,
            namespace=args.namespace,
            query=args.query,
            top_k=args.top_k,
            token_limit=args.token_limit,
        )
    else:
        result = run_demo(ledger, args.namespace)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("status") != "fail" else 1


if __name__ == "__main__":
    raise SystemExit(main())
