---
name: testforge
argument-hint: "[init|plan|audit|unit|integration|e2e|diff|regression|duplicates|quality|cleanup|coverage|mutation|full] [alvo]"
description: Planeja, escreve, executa e revisa testes unitários, de integração e E2E em projetos Java (Maven/Gradle, JUnit, Spring) e Python (FastAPI, Flask, Django, pytest/unittest). Use para inventariar como cada módulo é testado, auditar a suíte (testes sempre verdes, mocks que testam a si mesmos, asserções insuficientes, instabilidade, testes ignorados), encontrar e justificar duplicidades, achar fronteiras sem cobertura, escrever testes para lacunas ou regressões, analisar o impacto de um diff e medir cobertura ou mutações. Acione com "/testforge" (ou "$testforge") seguido de init, plan, audit, unit, integration, e2e, diff, regression, duplicates, quality, cleanup, coverage, mutation ou full, e com pedidos em linguagem natural como "a suíte pega se essa regra quebrar?".
---

# TestForge

Pergunta central: **se uma regra importante quebrar, a suíte vai perceber?** Toda ação deve produzir evidência para responder a ela.

Caminhos de `scripts/`, `references/` e `assets/` são relativos ao diretório desta Skill. Os scripts usam só a biblioteca padrão do Python 3.10+, não instalam nada e escrevem JSON em stdout (ou em `--out`).

## 1. Intenção, modo e módulos

Interprete o pedido: `/testforge <ação> [alvo]` (forma do Claude Code; os argumentos chegam junto com a invocação), `$testforge <ação>` (convenção da especificação, aceita como equivalente) ou linguagem natural. Sem ação explícita, deduza pela intenção; na dúvida entre ler e editar, comece por `audit`.

| Ação | Faz | Edita testes? |
|---|---|---|
| `init` | Inventário dos módulos e proposta de `testforge.yml` | Não (propõe o arquivo) |
| `plan <área>` | Matriz regra × risco × camada × teste existente × lacuna | Não |
| `audit` | Diagnóstico completo, somente leitura | **Nunca** |
| `unit` / `integration` / `e2e` | Testes da camada pedida + evidências de execução | Sim, conforme o modo |
| `diff <branch>` | Regras afetadas desde o ancestral comum | Não, salvo pedido |
| `regression` | Reproduz o defeito e cria o teste que o detecta | Sim, conforme o modo |
| `duplicates` / `quality` | Achados com arquivo, cenário, evidência e recomendação | Não |
| `cleanup` | Plano de consolidação; aplica só em Autonomous habilitado | Conforme o modo |
| `coverage` / `mutation` | Lacunas por branch ou mutações sobreviventes | Não |
| `full` | Planejar → escrever → revisar → executar → relatar | Conforme o modo |

**Modo** (precedência: pedido explícito do usuário > `mode` do `testforge.yml` > `assist`):

- **Audit** — inspecionar e executar verificações isoladas. Nenhuma edição em arquivo versionado. Relatório só fora de caminhos versionados.
- **Assist** (padrão) — criar e melhorar testes e fixtures. Exclusões e consolidações são apenas **propostas**.
- **Autonomous** — consolidação com exclusão somente se o usuário pediu, `policy.allow_duplicate_removal: true` e o procedimento de `references/audit.md` §4 for cumprido.

Uma solicitação de auditoria é somente leitura em qualquer modo.

**Limites que nenhum modo suspende:** não alterar código de produção (registre o defeito e reporte o teste falhando); não expor segredos, tokens ou dados pessoais em testes, logs ou relatórios; não fazer commit, push, publicação ou abrir PR sem pedido explícito; não descartar, sobrescrever ou reverter trabalho do desenvolvedor (verifique `git status` antes e preserve edições locais); não instalar dependências por suposição; não rodar escrita contra ambiente que não seja identificável como teste.

## 2. Orientações locais e descoberta

1. Leia `CLAUDE.md`, `AGENTS.md`, `CONTRIBUTING.md`, README e docs de teste do repositório. Orientações locais prevalecem sobre os padrões desta Skill.
2. Valide a configuração: `python3 scripts/config_check.py <raiz>`. Ausente → descubra módulos e mantenha exclusões desativadas. Inválida → explique cada erro e **não opere em modo de escrita** até corrigir.
3. Inventário: `python3 scripts/discover.py <raiz> --format markdown` (JSON sem `--format`). Ele cruza manifestos, dependências, código, testes e CI e atribui confiança. Confiança "média"/"baixa" ou item em "Conflitos" → confirme lendo os arquivos citados antes de agir; um arquivo de build isolado não determina o framework.
4. Prefira, nesta ordem, o comando usado pela CI, o wrapper do repositório (`./mvnw`, `./gradlew`, `make test`, `uv run`, `poetry run`) e só então o padrão sugerido.

## 3. Guias: carregue apenas o necessário

| Situação | Leia |
|---|---|
| Escolher camada, priorizar riscos, montar plano | `references/strategy.md` |
| Auditoria, duplicidade, qualidade, consolidação | `references/audit.md` |
| Módulo Java (Maven/Gradle, JUnit, Mockito, Spring) | `references/java.md` |
| Módulo Python (pytest/unittest, fixtures, isolamento) | `references/python.md` |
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
