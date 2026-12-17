---
name: testforge
argument-hint: "[fix|novo|hook|init|plan|audit|unit|integration|e2e|diff|regression|duplicates|quality|cleanup|coverage|mutation|full] [alvo]"
description: Planeja, escreve, executa e revisa testes unitários, de integração e E2E em projetos Java (Maven/Gradle, JUnit, Spring), Python (FastAPI, Flask, Django, pytest/unittest) e TypeScript/JavaScript (React, Vitest, Jest, Testing Library, Playwright). Use para inventariar como cada módulo é testado, auditar a suíte (testes sempre verdes, mocks que testam a si mesmos, asserções insuficientes, instabilidade, testes ignorados), encontrar e justificar duplicidades, achar fronteiras sem cobertura, escrever testes para lacunas ou regressões, analisar o impacto de um diff e medir cobertura ou mutações. Acione com "/testforge" sozinho (check-up completo do projeto), "/testforge fix" (corrige as prioridades do check-up), "/testforge novo" (testa o que acabou de mudar no código), "/testforge hook" (testes automáticos a cada tarefa) ou seguido de init, plan, audit, unit, integration, e2e, diff, regression, duplicates, quality, cleanup, coverage, mutation ou full, e com pedidos em linguagem natural como "a suíte pega se essa regra quebrar?".
---

# TestForge

Pergunta central: **se uma regra importante quebrar, a suíte vai perceber?** Toda ação deve produzir evidência para responder a ela.

Caminhos de `scripts/`, `references/` e `assets/` são relativos ao diretório desta Skill. Os scripts usam só a biblioteca padrão do Python 3.10+, não instalam nada e escrevem JSON em stdout (ou em `--out`).

## 1. Intenção, modo e módulos

Interprete o pedido: `/testforge <ação> [alvo]` (forma do Claude Code; os argumentos chegam junto com a invocação), `$testforge <ação>` (convenção da especificação, aceita como equivalente) ou linguagem natural. **`/testforge` sem argumentos executa o check-up (seção 1.1).** Com texto livre, deduza a ação pela intenção; na dúvida entre ler e editar, comece pelo check-up.

| Ação | Faz | Edita testes? |
|---|---|---|
| *(nenhuma)* | **Check-up**: configuração, linha de base, cobertura, auditoria, mutação e painel com prioridades (§1.1) | Não |
| `fix [módulo]` | Corrige em sequência os itens do último check-up, verificando cada um (§1.2) | Sim, conforme o modo |
| `novo [--base <branch>]` | Escreve e verifica testes para o que mudou e ainda não tem teste (§1.3) | Sim, conforme o modo |
| `hook on\|off` | Liga/desliga os testes automáticos ao fim de cada tarefa do Claude Code (§1.4) | Não (configuração) |
| `init` | Inventário e `testforge.yml` (`scripts/config_init.py`; grava com confirmação) | Não |
| `plan <área>` | Matriz regra × risco × camada × teste existente × lacuna | Não |
| `audit` | Diagnóstico completo, somente leitura | **Nunca** |
| `unit` / `integration` / `e2e` | Testes da camada pedida + evidências de execução | Sim, conforme o modo |
| `diff <branch>` | Regras afetadas desde o ancestral comum | Não, salvo pedido |
| `regression` | Reproduz o defeito e cria o teste que o detecta | Sim, conforme o modo |
| `duplicates` / `quality` | Achados com arquivo, cenário, evidência e recomendação | Não |
| `cleanup` | Plano de consolidação; aplica só em Autonomous habilitado | Conforme o modo |
| `coverage` / `mutation` | Lacunas por branch ou mutações sobreviventes | Não |
| `full` | Planejar → escrever → revisar → executar → relatar | Conforme o modo |

### 1.1 Check-up (`/testforge`)

1. Se não houver `testforge.yml`, pergunte **uma vez**: "Posso criar o testforge.yml e adicionar reports/ ao .gitignore?". Sim → `--write-config`; não → siga sem ele.
2. Execute a partir da raiz: `python3 scripts/checkup.py <raiz> [--write-config] [--module <caminho>]`. Ele roda a suíte de cada módulo com o comando do projeto, mede cobertura se a ferramenta já estiver instalada, audita, sonda as fronteiras por mutação (cópia temporária, orçamento `--mutation-budget`, padrão 900 s) e grava `checkup.md`, `checkup.json` e `fix-plan.json` em `reports/testforge/checkup-<data>/`. Em modo Audit, use `--no-mutation` se o usuário pedir execução mínima; `--no-run` faz só a análise estática.
3. Revise os itens de maior prioridade (abra os arquivos citados) e descarte falsos positivos evidentes com `python3 scripts/fix_plan.py mark <ID> descartado --note "<motivo>"`.
4. Responda com o painel: situação por módulo, as 3–5 próximas ações com o comando pronto (normalmente `/testforge fix <módulo>`), bloqueios, a comparação com o check-up anterior e o caminho do `checkup.md`. Não liste todos os achados no chat.

### 1.2 Correção (`/testforge fix [módulo]`)

Requer modo Assist ou Autonomous e um check-up recente (se não houver `fix-plan.json`, rode o check-up antes). Repita até não haver pendentes, ou até o usuário interromper:

1. `python3 scripts/fix_plan.py next [--module <m>]` → item com arquivo, linha, evidência, valores de fronteira e comando de teste.
2. Leia o código e os testes do item; siga o guia da tecnologia. Escreva o **menor** teste ou ajuste que resolve, no estilo do módulo. Fronteira: um caso de cada lado (`values`), verificando o resultado esperado. Qualidade: reescreva o teste para verificar resultado observável — corrija também os sinais listados em `also`. Nunca altere produção.
3. `python3 scripts/fix_plan.py verify <ID>` — roda a suíte (sem falhas novas em relação à linha de base), confirma que a mutação da fronteira agora é **morta** ou que o sinal sumiu, e grava o status.
4. `falhou_verificacao` → ajuste e verifique de novo (no máximo 2 tentativas). Se o teste correto **falha porque a aplicação está errada**, não mexa em produção: mantenha o teste, `mark <ID> bloqueado --note "defeito da aplicação: …"` e reporte. Se o item exigir decisão humana ou não fizer sentido, `mark <ID> pulado|descartado --note`.
5. Ao terminar: rode o check-up de novo (mostra resolvidos × novos) e responda com o resumo — itens corrigidos com a evidência, bloqueados/pulados com motivo, `git diff --stat` (somente arquivos de teste) e o que ficou pendente. Não faça commit.

### 1.3 Testes do que mudou (`/testforge novo`)

Também é o fluxo seguido quando o hook do TestForge pede testes antes de encerrar uma tarefa. Requer modo Assist ou Autonomous.

1. `python3 scripts/changes.py <raiz> --run [--base <branch>] [--files <arquivos>]`. Ele compara as alterações locais com o HEAD (ou com o ancestral comum de `--base`), registra a linha de base dos módulos afetados e grava `reports/testforge/changes-<data>/fix-plan.json` com itens: **funcao** (função/método com lógica, novo ou com decisão alterada, que nenhum teste chama), **fronteira** (comparação numérica alterada sem os dois valores nos testes) e **qualidade** (teste alterado com sinal corrigível). Mudanças sem decisão (texto, estilo, JSX sem lógica, configuração) não geram item.
2. Falhas na linha de base podem ter sido **causadas pela alteração** (ela ainda não foi commitada): antes de escrever testes, informe-as ao usuário como possível regressão.
3. Para cada item: `fix_plan.py next` → leia a função e o contrato → escreva os testes no estilo do módulo (caminho principal, inválidos, cada decisão relevante; fronteira com os dois `values`) → `fix_plan.py verify <ID>`. Para **funcao**, o verify exige suíte sem falhas novas, ao menos um teste chamando a função e nenhum sinal de qualidade nesses testes; para **fronteira**, a mutação precisa morrer.
4. Se o teste correto falha porque o código está errado, o código é da tarefa em andamento: **reporte o defeito** ao usuário (ou, se você mesmo acabou de escrever esse código a pedido dele, corrija-o como parte da tarefa e verifique de novo). Item sem sentido (refatoração sem mudança de comportamento, código gerado) → `mark <ID> descartado --note "motivo"`.
5. Responda com: testes criados por item, a evidência do verify e o que ficou pendente. Não faça commit.

### 1.4 Testes automáticos (`/testforge hook on|off`)

- `on`: pergunte se vale só para o usuário (padrão, `.claude/settings.local.json`) ou para a equipe (`--shared`, `.claude/settings.json`, entra no repositório). Depois `python3 scripts/hook_install.py <raiz> [--shared]`.
- `off`: `python3 scripts/hook_install.py <raiz> --remove`. Status: `--status`.
- Como funciona: no início de cada pedido o hook registra os arquivos de código já alterados; ao fim da tarefa, se **esta tarefa** mudou regra sem teste, o Claude é instruído a seguir §1.3 antes de encerrar (uma vez por tarefa). Não interfere em modo Audit, com `TESTFORGE_HOOK=off`, fora de um repositório git ou se algo falhar internamente (registra em `.git/testforge-hook/erro.log`).

**Modo** (precedência: pedido explícito do usuário > `mode` do `testforge.yml` > `assist`):

- **Audit** — inspecionar e executar verificações isoladas. Nenhuma edição em arquivo versionado. Relatório só fora de caminhos versionados.
- **Assist** (padrão) — criar e melhorar testes e fixtures. Exclusões e consolidações são apenas **propostas**.
- **Autonomous** — consolidação com exclusão somente se o usuário pediu, `policy.allow_duplicate_removal: true` e o procedimento de `references/audit.md` §4 for cumprido.

Uma solicitação de auditoria é somente leitura em qualquer modo.

**Limites que nenhum modo suspende:** não alterar código de produção (registre o defeito e reporte o teste falhando); não expor segredos, tokens ou dados pessoais em testes, logs ou relatórios; não fazer commit, push, publicação ou abrir PR sem pedido explícito; não descartar, sobrescrever ou reverter trabalho do desenvolvedor (verifique `git status` antes e preserve edições locais); não instalar dependências por suposição; não rodar escrita contra ambiente que não seja identificável como teste.

## 2. Orientações locais e descoberta

1. Leia `CLAUDE.md`, `AGENTS.md`, `CONTRIBUTING.md`, README e docs de teste do repositório. Orientações locais prevalecem sobre os padrões desta Skill.
2. Valide a configuração: `python3 scripts/config_check.py <raiz>`. Ausente → descubra módulos e mantenha exclusões desativadas; para criá-la, `python3 scripts/config_init.py <raiz>` (mostra) e `--write` (grava, após confirmação). Inválida → explique cada erro e **não opere em modo de escrita** até corrigir.
3. Inventário: `python3 scripts/discover.py <raiz> --format markdown` (JSON sem `--format`). Ele cruza manifestos, dependências, código, testes e CI e atribui confiança. Confiança "média"/"baixa" ou item em "Conflitos" → confirme lendo os arquivos citados antes de agir; um arquivo de build isolado não determina o framework.
4. Prefira, nesta ordem, o comando usado pela CI, o wrapper do repositório (`./mvnw`, `./gradlew`, `make test`, `uv run`, `poetry run`) e só então o padrão sugerido.

## 3. Guias: carregue apenas o necessário

| Situação | Leia |
|---|---|
| Escolher camada, priorizar riscos, montar plano | `references/strategy.md` |
| Auditoria, duplicidade, qualidade, consolidação | `references/audit.md` |
| Módulo Java (Maven/Gradle, JUnit, Mockito, Spring) | `references/java.md` |
| Módulo Python (pytest/unittest, fixtures, isolamento) | `references/python.md` |
| Frontend TypeScript/JavaScript (Vitest, Jest, Testing Library) | `references/frontend.md` |
| FastAPI / Flask / Django detectado | `references/fastapi.md` / `flask.md` / `django.md` (além de `python.md`) |
| Jornada E2E (Playwright, Cypress ou HTTP) | `references/e2e.md` |
| Montar relatório final | `references/report.md` |

## 4. Referência inicial e contrato

Antes de editar qualquer coisa:

1. Registre a linha de base: `python3 scripts/run.py --cwd <módulo> --cmd "<comando>" --label baseline --layer <unit|integration|e2e> --out <dir>/baseline.json`. Para Maven/Gradle, informe `--junit` (ex.: `target/surefire-reports/*.xml`). Isso guarda revisão, alterações locais, comando, coletados, falhas e duração. Integração/E2E são bloqueadas se o ambiente não for identificável como teste (veja `references/strategy.md` §5).
2. Falhas já existentes na linha de base são **preexistentes**: não as corrija por conta própria nem as atribua às suas mudanças.
3. Identifique o contrato (critérios de aceite, docs, exemplos, histórico do defeito). Associe cada cenário à regra que protege (IDs P01, P02…). Se a implementação divergir da especificação, registre a divergência; não transforme hipótese em regra.

Grave artefatos de trabalho em `reports.directory` (padrão `reports/testforge/`) se não for versionado, ou em diretório temporário.

## 5. Executar a ação

**audit / quality / duplicates** — `python3 scripts/audit.py <raiz> [--module <caminho>] --out-dir <dir>` (somente leitura; verifica a integridade por hash e sai com código 3 se algo mudar). Para um módulo só: `quality.py`, `duplicates.py`, `boundaries.py`. Depois **revise cada achado** conforme `references/audit.md`: os scripts dão sinais e candidatos; a decisão é semântica.

**plan** — combine inventário, `boundaries.py`, testes existentes e o contrato numa matriz (formato em `references/strategy.md` §6). Não escreva testes.

**unit / integration / e2e / regression / full** — siga `references/strategy.md` §2–§4:
- escolha a camada mais barata que observa o risco;
- antes de criar um teste, procure caso equivalente (`duplicates.py` no arquivo-alvo) para não repetir cenários — uma segunda execução sobre o mesmo estado não deve criar testes repetidos;
- escreva o menor conjunto útil, no estilo e com as fixtures já adotados pelo módulo;
- **verifique a sensibilidade ao defeito**: o teste novo precisa falhar quando a regra quebra (versão afetada, mutação manual em cópia, ou `probe_mutations.py`). Para regressão sem correção disponível, entregue o teste falhando e reporte-o como defeito da aplicação.

**diff <branch>** — `python3 scripts/diff_scope.py <branch> --root <raiz>` (merge-base, arquivos, módulos, testes relacionados). Rode os relacionados e analise as regras alteradas sem teste.

**coverage** — gere o relatório com o comando do projeto (`references/java.md`/`python.md`) e resuma com `scripts/coverage_report.py <xml> [--only <arquivos do diff>]`. Sem relatório, a métrica é "não medida".

**mutation** — comece pelas regras críticas alteradas. Sonda rápida de fronteiras: `python3 scripts/probe_mutations.py --module <módulo> --cmd "<comando>"` (trabalha numa cópia temporária). Para análise completa, PIT/mutmut/StrykerJS (`references/audit.md` §6). Investigue mutações equivalentes antes de criar casos.

**cleanup** — `references/audit.md` §4. Em Audit/Assist, entregue apenas o plano.

## 6. Executar e comparar

1. Rode primeiro os casos afetados, depois a suíte relevante do módulo; amplie (integração, módulos dependentes, E2E crítico) conforme o risco.
2. Salve como `--label depois` e compare: `python3 scripts/compare.py baseline.json depois.json`. Separe regressões novas, falhas preexistentes, falhas em testes novos, removidos e corrigidos.
3. Instabilidade suspeita: `run.py --repeat 5` (e ordem aleatória, se o executor suportar). Registre ambiente e semente.
4. Execução bloqueada (ferramenta ausente, ambiente indisponível, tempo esgotado) **nunca** conta como aprovada: reporte como bloqueio.

## 7. Relatar

Gere o relatório com `scripts/report.py` (Markdown + JSON; contrato em `references/report.md`) e resuma na resposta:

- o que mudou (arquivos) e qual regra cada teste novo protege;
- evidências: comandos, resultados antes/depois, duração, sensibilidade ao defeito;
- falhas preexistentes, regressões novas, defeitos da aplicação, problemas de teste e infraestrutura indisponível — sempre separados;
- dúvidas (divergência implementação × especificação, equivalência incerta) e verificações pendentes, incluindo métricas "não medidas".

Não declare sucesso sem execução que o comprove; diga explicitamente o que ficou sem validação.
