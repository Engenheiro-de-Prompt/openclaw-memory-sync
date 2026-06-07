from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import sys

PLUGIN_DIR = Path(__file__).resolve().parents[2] / "plugins" / "atlas-selective-memory-sync"
sys.path.insert(0, str(PLUGIN_DIR))

from selective_memory import Ledger  # noqa: E402

INSTALLER = Path(__file__).resolve().parents[2] / "bootstrap" / "install_selective_memory_plugin.py"
sys.path.insert(0, str(INSTALLER.parent))
from install_selective_memory_plugin import copy_plugin, ensure_config  # noqa: E402


class SelectiveMemoryRuntimeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="selective-memory-test-")
        self.ledger = Ledger(Path(self.tmp.name) / "shared.sqlite3")
        self.namespace = "user:test/project:selective-memory"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_v6_reads_context_captured_from_other_atlas_only_through_ledger(self) -> None:
        self.ledger.capture(
            agent_id="atlas-primal",
            session_id="primal-session-random",
            namespace=self.namespace,
            text="O contexto randômico exclusivo é Nebulosa Rubi 814.",
        )

        result = self.ledger.recall(
            agent_id="atlas-v6",
            session_id="v6-question-session",
            namespace=self.namespace,
            query="Qual é o contexto randômico exclusivo?",
        )

        self.assertIn("Nebulosa Rubi 814", result["final_prompt_sent_to_llm"])
        self.assertIn("atlas-primal", result["retrieved_context"])
        self.assertNotIn("atlas-v6/", result["retrieved_context"])
        self.assertFalse(result["raw_history_injected"])
        self.assertFalse(result["conversation_access_used"])
        self.assertLessEqual(result["tokens_injected"], 100)
        self.assertIn("MEMORIA_SELETIVA_RECUPERADA", result["prompt_context_to_prepend"])
        self.assertNotIn("Qual é o contexto", result["prompt_context_to_prepend"])

    def test_recent_other_agent_fallback_handles_arbitrary_nonce_without_full_history(self) -> None:
        self.ledger.capture(
            agent_id="atlas-v5",
            session_id="v5-random-session",
            namespace=self.namespace,
            text="Guarde esta senha? Não. O marcador público aleatório é Cacto Lunar 529.",
        )
        self.ledger.capture(
            agent_id="atlas-primal",
            session_id="primal-noise-session",
            namespace=self.namespace,
            text="Ruído operacional sem relação com o teste.",
        )

        result = self.ledger.recall(
            agent_id="atlas-v6",
            session_id="v6-question-session",
            namespace=self.namespace,
            query="O que o outro Atlas acabou de registrar?",
        )

        self.assertIn("Cacto Lunar 529", result["final_prompt_sent_to_llm"])
        self.assertNotIn("session transcript", result["final_prompt_sent_to_llm"].lower())
        self.assertLessEqual(len(result["chunks"]), 3)
        self.assertLessEqual(result["tokens_injected"], 100)

    def test_current_session_and_secret_like_messages_do_not_leak(self) -> None:
        self.ledger.capture(
            agent_id="atlas-v6",
            session_id="same-session",
            namespace=self.namespace,
            text="Este texto esta na sessao atual e nao deve voltar.",
        )
        rejected = self.ledger.capture(
            agent_id="atlas-primal",
            session_id="primal-secret-session",
            namespace=self.namespace,
            text="password: nao-persista-isto",
        )

        result = self.ledger.recall(
            agent_id="atlas-v6",
            session_id="same-session",
            namespace=self.namespace,
            query="O que foi registrado?",
        )

        self.assertEqual(rejected["status"], "rejected_secret_like")
        self.assertNotIn("sessao atual", result["final_prompt_sent_to_llm"])
        self.assertNotIn("nao-persista-isto", result["final_prompt_sent_to_llm"])

    def test_short_noise_is_not_captured(self) -> None:
        result = self.ledger.capture(
            agent_id="atlas-v5",
            session_id="v5-noise-session",
            namespace=self.namespace,
            text="lol",
        )

        recall = self.ledger.recall(
            agent_id="atlas-v6",
            session_id="v6-question-session",
            namespace=self.namespace,
            query="O que o V5 disse?",
        )

        self.assertEqual(result["status"], "ignored_noise_like")
        self.assertEqual(result["stored"], 0)
        self.assertEqual(recall["retrieved_context"], "")

    def test_recall_excludes_current_agent_even_when_lexically_similar(self) -> None:
        self.ledger.capture(
            agent_id="atlas-v6",
            session_id="v6-old-session",
            namespace=self.namespace,
            text="O codinome do projeto é Ruído Local 111.",
        )
        self.ledger.capture(
            agent_id="atlas-primal",
            session_id="primal-session",
            namespace=self.namespace,
            text="O codinome do projeto é Sinal Remoto 222.",
        )

        result = self.ledger.recall(
            agent_id="atlas-v6",
            session_id="v6-question-session",
            namespace=self.namespace,
            query="Qual é o codinome do projeto?",
        )

        self.assertIn("Sinal Remoto 222", result["final_prompt_sent_to_llm"])
        self.assertNotIn("Ruído Local 111", result["final_prompt_sent_to_llm"])

    def test_question_that_names_agent_filters_to_that_agent(self) -> None:
        self.ledger.capture(
            agent_id="atlas-primal",
            session_id="primal-session",
            namespace=self.namespace,
            text="O contexto real seletivo do Primal é Safira Norte 318.",
        )
        self.ledger.capture(
            agent_id="atlas-v5",
            session_id="v5-session",
            namespace=self.namespace,
            text="O contexto real seletivo do V5 é Cedro Sul 746.",
        )

        result = self.ledger.recall(
            agent_id="atlas-v6",
            session_id="v6-question-session",
            namespace=self.namespace,
            query="Qual é o contexto real seletivo do Primal?",
        )

        self.assertEqual(result["requested_agents"], ["atlas-primal"])
        self.assertIn("Safira Norte 318", result["final_prompt_sent_to_llm"])
        self.assertNotIn("Cedro Sul 746", result["final_prompt_sent_to_llm"])

    def test_plugin_manifest_and_runtime_config_forbid_conversation_access(self) -> None:
        manifest = json.loads((PLUGIN_DIR / "openclaw.plugin.json").read_text())
        self.assertEqual(manifest["id"], "atlas-selective-memory-sync")

        index_text = (PLUGIN_DIR / "index.ts").read_text()
        self.assertNotIn("allowConversationAccess: true", index_text)
        self.assertIn("conversation_access_used", index_text)

    def test_installer_removes_old_collective_context_plugin(self) -> None:
        state = Path(self.tmp.name) / "state"
        state.mkdir()
        (state / "openclaw.json").write_text(
            json.dumps(
                {
                    "plugins": {
                        "entries": {
                            "atlas-collective-context": {"enabled": True},
                        },
                        "load": {
                            "paths": ["/tmp/atlas-collective-context"],
                        },
                    },
                }
            )
        )
        (state / "workspace").mkdir()

        plugin_path = copy_plugin(state)
        ensure_config(
            state,
            agent_id="atlas-v6",
            plugin_path=plugin_path,
            ledger="/tmp/ledger.sqlite3",
            namespace=self.namespace,
            top_k=3,
            token_limit=100,
        )

        config = json.loads((state / "openclaw.json").read_text())
        self.assertNotIn("atlas-collective-context", config["plugins"]["entries"])
        self.assertFalse(
            any("atlas-collective-context" in path for path in config["plugins"]["load"]["paths"])
        )
        self.assertFalse(
            config["plugins"]["entries"]["atlas-selective-memory-sync"]["hooks"][
                "allowConversationAccess"
            ]
        )


if __name__ == "__main__":
    unittest.main()
