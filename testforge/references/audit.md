# Auditoria, qualidade e duplicidades

Os scripts produzem **sinais e candidatos**. Nenhum achado vira decisão sem revisão semântica do teste e da regra que ele protege.

## 1. Fluxo da auditoria (somente leitura)

1. `python3 scripts/audit.py <raiz> --out-dir <dir fora do conteúdo versionado>` — descoberta, qualidade, duplicidades, fronteiras e cobertura existente, com verificação de integridade por hash.
2. Opcional, se o ambiente permitir executar: linha de base com `run.py` e sonda de fronteiras com `probe_mutations.py` (ambos não alteram o projeto: a sonda usa cópia temporária). Não rode integração/E2E sem ambiente de teste identificado.
3. Revise cada achado (seções 2–3), ajuste severidade e status, descarte falsos positivos **registrando o motivo**.
4. Relatório final com `report.py` (contrato em `references/report.md`).

Nunca, em auditoria: editar testes, fixtures, configuração, produção; gerar arquivos dentro de diretórios versionados; apagar caches do usuário.

## 2. Sinais de qualidade (`scripts/quality.py`)

| Sinal | Como confirmar | Ação recomendada |
|---|---|---|
| `assercao_constante` | `assert True`, `assertTrue(true)`, `x == x`, literais dos dois lados | Verificar resultado produzido pela aplicação |
| `excecao_engolida` | try/except (ou catch) amplo sem relançar nem verificar — inclui `except AssertionError` | Remover o try; usar `pytest.raises`/`assertThrows` com exceção específica |
| `excecao_sem_garantia` | Verificação só no except; sem `fail()` após a ação | `pytest.raises`/`assertThrows` |
| `verificacao_inalcancavel` | Assert após `return`, em `if False`, em laço sobre coleção vazia | Tornar alcançável e provar que falha |
| `mock_testa_mock` | Nenhuma chamada a código da aplicação; o assert lê o valor configurado no próprio mock | Chamar o componente real; simular só a fronteira |
| `sem_verificacao` | Nenhum assert, verificador auxiliar, expectativa de exceção ou verificação de interação | Exigir resultado observável. **Atenção:** helpers do projeto que contêm asserts contam como verificação; confirme antes de reportar |
| `verificacao_apenas_status` | POST/PUT/PATCH/DELETE e só o status é verificado | Comparar estado persistido antes/depois quando o contrato exigir |
| `excecao_generica` | `raises(Exception)`, `assertThrows(Exception.class…)` | Exceção específica e, se relevante, mensagem |
| `espera_fixa` | `sleep`, `wait_for_timeout`, `Thread.sleep` | Esperar condição observável com prazo |
| `ignorado_sem_justificativa` / `ignorado` | skip/xfail/@Disabled sem motivo; com motivo, conferir validade | Informar a lacuna sem ocultar a falha |
| `relogio_nao_controlado` | `now()`/`today()` sem congelar o tempo | Relógio injetado ou congelado |

Sinais que exigem execução: **instabilidade** (`run.py --repeat N`, ordens diferentes, registrar ambiente e semente; isolar estado, tempo e concorrência) e **asserção insuficiente** em geral (comparar o objetivo declarado no nome/docstring com o que o teste realmente observa).

A ausência literal de `assert` é só um sinal. Verificadores auxiliares, `verify(...)`, `andExpect(...)`, `expect(...)` e `pytest.raises` também provam contratos. Se o projeto usa prefixo próprio, passe `--helpers prefixo1,prefixo2`.

## 3. Duplicidades (`scripts/duplicates.py`)

Candidatos vêm da AST normalizada (Python) ou de tokens normalizados (Java): nome do teste, docstring, `@DisplayName` e nomes de variáveis locais são ignorados; **constantes, operadores, chamadas, fixtures, decoradores e contexto de classe são preservados**. Similaridade textual ou cobertura idêntica **não comprovam equivalência**.

A revisão semântica compara, para cada par: intenção, camada, perfil/usuário, dados, fixtures (inclusive `autouse` e `conftest.py` de cada diretório), parâmetros, ação, resultado verificado e efeitos persistidos.

| Classificação do script | Decisão possível após revisão |
|---|---|
| `candidata_exata` | **Duplicidade comprovada** se contrato, contexto, ação e verificações forem os mesmos: escolher o caso mais claro e propor a remoção do outro |
| `parametrizacao` | Entradas diferentes para a mesma regra (vazia, malformada, longa; 17 e 18): compartilhar a implementação **preservando cada entrada com identificação própria** (`ids=` no pytest, `@ParameterizedTest(name=…)`). Valores de fronteira nunca são duplicidade |
| `equivalencia_incerta` | Mesmo corpo em contexto diferente (fixture muda perfil ou transação, outro `setUp`, outro `conftest`): **manter** e descrever a dúvida |
| (não agrupado) | Sobreposição intencional entre camadas (regra, API, interface): manter as três proteções |

## 4. Procedimento de limpeza (`$testforge cleanup`)

Em **Audit** e **Assist**: entregue somente o plano (passos 1–2 e a tabela de correspondência). Em **Autonomous**, execute somente se o usuário pediu a limpeza **e** `policy.allow_duplicate_removal: true`:

1. Registre identificadores de origem e destino e a correspondência de **cada cenário** (`origem → destino`, incluindo cada entrada parametrizada).
2. Confirme que os casos passam individualmente e que a linha de base é reproduzível (`run.py` duas vezes com o mesmo resultado).
3. Aplique **uma consolidação por vez**, em alteração reversível, sem tocar em edições locais do desenvolvedor (confira `git status`/`git diff` antes; se o arquivo tiver mudanças não commitadas do usuário, não o altere — proponha).
4. Rode novamente a suíte afetada (`run.py --label depois`, `compare.py`). Compare cenários, branches cobertos (`coverage_report.py`) e mutações detectadas (`probe_mutations.py`), quando disponíveis.
5. Se faltar evidência de equivalência, houver perda de proteção (branch descoberto, mutação que passou a sobreviver, cenário sem correspondente) ou a execução ficar bloqueada: **desfaça apenas a consolidação feita pela Skill** e registre o motivo.

Reduzir a contagem de funções é aceitável quando todos os casos distintos continuam representados. O relatório explica qual teste passa a proteger cada comportamento.

## 5. Fronteiras (`scripts/boundaries.py`)

Para `x >= C` os dois valores decisivos são `C-1` e `C`; para `x > C`, `C` e `C+1` (simétrico para `<`/`<=`). O script procura esses valores (literais, a constante pelo nome ou `NOME ± k`) nos testes do módulo. Ausência → lacuna provável; presença não prova que a fronteira é verificada. Confirme com cobertura de branches ou com a sonda de mutação.

Exemplo: `idade >= 18` mudando para `idade > 18` com a suíte verde → falta o caso de exatamente 18 anos.

## 6. Mutações

| Ecossistema | Ferramenta | Comando típico (somente se já configurada ou autorizada) |
|---|---|---|
| Java | PIT | `mvn org.pitest:pitest-maven:mutationCoverage -DtargetClasses=br.exemplo.processos.*` · Gradle: plugin `info.solidsoft.pitest` |
| Python | mutmut | `mutmut run --paths-to-mutate app/regras.py` e `mutmut results` |
| TypeScript | StrykerJS | `npx stryker run` |

Comece pelas regras críticas alteradas (diff). Para cada mutante sobrevivente: verifique se é **equivalente** (não muda comportamento observável) antes de criar caso; se não for, adicione o menor teste que o mata. `probe_mutations.py` é uma sonda rápida limitada a operadores de fronteira e não substitui essas ferramentas.

## 7. Severidade

- **alta** — teste que nunca falha, ou regra crítica (permissão, dados, transação) sem proteção efetiva.
- **média** — proteção parcial (fronteira sem caso, verificação faltando em parte do contrato, duplicidade que gera falsa sensação de cobertura, skip sem motivo).
- **baixa** — fragilidade ou manutenção (exceção genérica, relógio, parametrização possível).
- **info** — contexto (skip justificado, equivalência incerta mantida).

Ajuste pela criticidade da regra protegida: o mesmo sinal num teste de permissão pesa mais do que num de formatação.
