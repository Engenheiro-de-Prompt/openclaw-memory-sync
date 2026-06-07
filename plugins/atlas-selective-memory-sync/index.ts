import { execFile } from "node:child_process";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";

import { definePluginEntry } from "openclaw/plugin-sdk/plugin-entry";

const execFileAsync = promisify(execFile);
const PLUGIN_DIR = dirname(fileURLToPath(import.meta.url));
const HELPER = join(PLUGIN_DIR, "selective_memory.py");

type PluginConfig = {
  enabled?: boolean;
  currentAgent?: string;
  ledgerPath?: string;
  namespace?: string;
  topK?: number;
  tokenLimit?: number;
  captureEnabled?: boolean;
};

const DEFAULTS: Required<PluginConfig> = {
  enabled: true,
  currentAgent: "atlas",
  ledgerPath: "/home/ubuntu/.openclaw-shared/atlas-selective-memory/ledger.sqlite3",
  namespace: "user:demo/project:atlas-selective-memory",
  topK: 3,
  tokenLimit: 100,
  captureEnabled: true,
};

type EventWithConfig = {
  context?: { pluginConfig?: PluginConfig };
};

type MessageEvent = {
  content?: string;
  sessionKey?: string;
  from?: string;
  messageId?: string;
};

type PromptEvent = {
  prompt?: string;
  sessionKey?: string;
};

type HookContext = {
  sessionKey?: string;
  runId?: string;
  jobId?: string;
};

function configFor(event: unknown, startupConfig: PluginConfig): Required<PluginConfig> {
  const eventConfig = (event as EventWithConfig).context?.pluginConfig ?? {};
  return { ...DEFAULTS, ...startupConfig, ...eventConfig };
}

function safeLogValue(error: unknown): string {
  return String(error instanceof Error ? error.message : error).replace(/\s+/g, " ").slice(0, 300);
}

function sessionId(eventSession?: string, ctxSession?: string): string {
  return eventSession || ctxSession || "unknown-session";
}

export default definePluginEntry({
  id: "atlas-selective-memory-sync",
  name: "Atlas Selective Memory Sync",
  description: "Capture current messages into a shared ledger and inject only bounded relevant facts.",
  register(api) {
    const startupConfig = (api.pluginConfig ?? {}) as PluginConfig;

    api.on(
      "message_received",
      async (event: MessageEvent, ctx: HookContext) => {
        const config = configFor(event, startupConfig);
        if (!config.enabled || !config.captureEnabled || !event.content?.trim()) {
          return;
        }
        try {
          const { stdout } = await execFileAsync(
            "python3",
            [
              HELPER,
              "--db",
              config.ledgerPath,
              "--namespace",
              config.namespace,
              "capture",
              "--agent-id",
              config.currentAgent,
              "--session-id",
              sessionId(event.sessionKey, ctx.sessionKey),
              "--text",
              event.content.slice(0, 4000),
            ],
            { timeout: 900, maxBuffer: 512 * 1024 },
          );
          const payload = JSON.parse(stdout) as { status?: string; stored?: number };
          api.logger.debug?.(
            `atlas-selective-memory-sync: capture ${payload.status ?? "unknown"} stored=${payload.stored ?? 0}`,
          );
        } catch (error) {
          api.logger.warn?.(
            `atlas-selective-memory-sync: capture failed open; ${safeLogValue(error)}`,
          );
        }
      },
      { priority: 20, timeoutMs: 1200 },
    );

    api.on(
      "before_prompt_build",
      async (event: PromptEvent, ctx: HookContext) => {
        const config = configFor(event, startupConfig);
        if (!config.enabled || ctx.jobId || !event.prompt?.trim()) {
          return;
        }
        try {
          const { stdout } = await execFileAsync(
            "python3",
            [
              HELPER,
              "--db",
              config.ledgerPath,
              "--namespace",
              config.namespace,
              "recall",
              "--agent-id",
              config.currentAgent,
              "--session-id",
              sessionId(event.sessionKey, ctx.sessionKey),
              "--query",
              event.prompt.slice(0, 1200),
              "--top-k",
              String(config.topK),
              "--token-limit",
              String(config.tokenLimit),
            ],
            { timeout: 1200, maxBuffer: 1024 * 1024 },
          );
          const payload = JSON.parse(stdout) as {
            retrieved_context?: string;
            prompt_context_to_prepend?: string;
            final_prompt_sent_to_llm?: string;
            tokens_injected?: number;
            raw_history_injected?: boolean;
            conversation_access_used?: boolean;
          };
          if (!payload.retrieved_context?.trim()) {
            return;
          }
          if (payload.raw_history_injected || payload.conversation_access_used) {
            api.logger.warn?.("atlas-selective-memory-sync: refusing unsafe context payload");
            return;
          }
          api.logger.debug?.(
            `atlas-selective-memory-sync: injected ${payload.tokens_injected ?? "?"} bounded tokens`,
          );
          return { prependContext: payload.prompt_context_to_prepend };
        } catch (error) {
          api.logger.warn?.(
            `atlas-selective-memory-sync: recall failed open; ${safeLogValue(error)}`,
          );
          return;
        }
      },
      { priority: 30, timeoutMs: 1500 },
    );
  },
});
