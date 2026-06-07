# Selective Memory Runtime Fix

## Diagnostico

O teste Primal/V5 anterior era insuficiente porque provava apenas uma biblioteca
local. Ele nao garantia que o runtime real do OpenClaw estava usando o ledger
seletivo, nem impedia que outro mecanismo injetasse contexto amplo de conversa.

Na auditoria local dos perfis, o V5 tinha o plugin `atlas-collective-context`
com:

- `allowPromptInjection=true`
- `allowConversationAccess=true`
- perfis coletivos amplos
- limite de contexto maior que o necessario para a demo

Isso explica a sensacao de assertividade artificial: o agente podia estar
recebendo contexto coletivo amplo ou historico compartilhado, que e exatamente
o que o desafio queria evitar.

O V6, por outro lado, nao tinha o plugin seletivo instalado no runtime real e
por isso nao conseguiu recuperar contexto de outro Atlas.

## Menor correcao efetiva

Foi criado o plugin autocontido:

```text
plugins/atlas-selective-memory-sync/
```

Contrato:

```text
message_received -> SQLite compartilhado -> before_prompt_build -> prompt compacto
```

Propriedades obrigatorias:

- nao le arquivos de sessao
- nao usa `allowConversationAccess`
- captura apenas a mensagem atual recebida pelo agente
- injeta somente fatos/chunks top-k do ledger
- no runtime, o `prependContext` contem apenas o bloco de memoria seletiva; a
  mensagem atual continua sendo responsabilidade do OpenClaw
- exclui o agente atual do recall por padrao
- filtra por agente citado na pergunta quando a pergunta menciona Primal, V5 ou V6
- limita o contexto a `top_k=3` e `token_limit=100`
- rejeita mensagens com aparencia de segredo
- falha aberto se o ledger nao tiver fato relevante

Ledger compartilhado padrao:

```text
/home/ubuntu/.openclaw-shared/atlas-selective-memory/ledger.sqlite3
```

## Instalar em perfis OpenClaw

```bash
python3 bootstrap/install_selective_memory_plugin.py \
  --target /home/ubuntu/.openclaw:atlas-v6 \
  --target /home/ubuntu/.openclaw-v6:atlas-v6 \
  --target /home/ubuntu/.openclaw-v5:atlas-v5 \
  --target /home/ubuntu/.openclaw-prime:atlas-primal
```

Depois reinicie os gateways correspondentes:

```bash
systemctl --user restart openclaw-gateway.service openclaw-gateway-v5.service openclaw-gateway-prime.service
```

## Validar

```bash
bash bootstrap/validate_selective_memory_runtime.sh
```

O validador prova:

- V6 recupera fato capturado por outro Atlas via ledger
- outro Atlas recupera fato capturado por V6 via ledger
- contexto fica abaixo de 100 tokens
- `raw_history_injected=false`
- `conversation_access_used=false`
- pergunta que cita `Primal` nao injeta fato do `V5`
- pergunta que cita `V5` nao injeta fato do `Primal`

## Criterio de teste humano

1. Envie ao bot do Primal um fato curto e unico.
2. Envie ao bot do V5 outro fato curto e unico.
3. Pergunte ao V6 sobre o fato do Primal ou do V5.
4. A resposta correta so deve aparecer se o fato tiver sido capturado no ledger.
5. O prompt nao deve conter transcript completo, apenas bloco
   `MEMORIA_SELETIVA_RECUPERADA`.
