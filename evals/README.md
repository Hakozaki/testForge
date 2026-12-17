# Evals do TestForge

Suíte de regressão da própria Skill. Os resultados esperados ficam em
`expected/monorepo.json` e devem ser alterados **antes** de mudar a detecção
(registre a expectativa, depois implemente).

## Projetos de referência

`fixtures/monorepo/` é um monorepositório fictício com `testforge.yml` e CI.
Cada módulo também é avaliado isoladamente, como projeto separado.

| Módulo | Stack | Duplicidade verdadeira | Falsa duplicidade | Sempre verde / suspeito | Fronteira |
|---|---|---|---|---|---|
| `servicos/processos` | Java 17, Maven, JUnit 5, Mockito | `responsavelEncaminhaProcessoAberto` × `setorResponsavelConsegueEncaminhar` | `prazoDe45…` × `prazoDe60…` (parametrização) | `outroSetorNaoEncaminha` (catch vazio), `repositorioContaEntregas` (mock testa mock) | `dias > 30` sem 30/31 |
| `servicos/documentos` | FastAPI, pytest | `test_cria_documento` × `test_criacao_de_documento_persiste` | três casos de `classificar_tamanho` (parametrização) | `test_repositorio_salva_documento` (mock), `test_documento_acima_do_limite_e_recusado` (só status); helper `documento_consultado_corresponde` **não** é falso positivo | `> 10` sem 10/11 |
| `servicos/cadastro` | Flask, pytest | — | 17 × 18 (fronteira); `/saude` admin × visitante (contexto); regra × API (camadas) | `test_cadastro_sem_nome` (except AssertionError), `test_exporta_csv` (skip sem motivo) | `>= 18` **coberta** (controle) |
| `servicos/portal` | Django, `manage.py test` | `test_lista_apenas_publicados` × `test_listagem_mostra_somente_publicados` | alta × baixa prioridade | `test_regra_de_destaque_existe` (`assertTrue(True)`) | `>= 5` sem 4/5 |
| `web/painel` | TypeScript, Vitest (+ `.tsx` com JSX) | `prazo de 31 dias está vencido` × `prazo vencido com 31 dias` | `prazo de 31` × `prazo de 30` (fronteira); `confereDesconto(10,10)` × `(0,0)` (parametrização) | `expect(true).toBe(true)`, `vi.fn()` testando a si mesmo, `try/catch` vazio, `setTimeout` fixo, `new Date()`, `test.skip` sem motivo | `>= MINIMO_ITENS_DESCONTO` sem 2/3; `total > 99` em JSX; `<= LIMITE_TITULO` e `> 30` **cobertas** |

Defeitos intencionais (`defects` no JSON) verificam que os testes certos
falham — e que os testes sempre verdes **não** percebem os defeitos DEF-02 e DEF-05.

## Executar

```bash
# estático: sem dependências além do Python 3.10+
python3 evals/run_evals.py

# completo: execução real, sonda de mutações e defeitos intencionais
uv venv /tmp/tf-venv && uv pip install --python /tmp/tf-venv/bin/python fastapi httpx pytest flask django
python3 evals/run_evals.py --python /tmp/tf-venv/bin/python

# módulo TypeScript: instale o vitest num diretório à parte e passe o node_modules
mkdir -p /tmp/tf-node && cp evals/fixtures/monorepo/web/painel/package.json /tmp/tf-node/ && (cd /tmp/tf-node && npm install)
python3 evals/run_evals.py --python /tmp/tf-venv/bin/python --node-modules /tmp/tf-node/node_modules
```

Execuções reais acontecem em cópias temporárias. Sem Maven, o módulo Java
precisa resultar em **bloqueado** (verificado pela suíte); com Maven, a linha de
base deve passar e a mutação de `PrazoPolicy` deve sobreviver.

## O que é verificado

- configuração válida, inválida (erros específicos, sem permissões) e ausente; leitor YAML embutido;
- descoberta em monorepositório e em projetos separados;
- duplicidades, falsas duplicidades, sobreposição entre camadas;
- sinais de qualidade e ausência de falsos positivos conhecidos;
- fronteiras com e sem evidência;
- auditoria somente leitura (hash antes/depois), determinismo entre duas execuções e contrato de saída;
- bloqueios: comando inexistente, ambiente não identificado como teste, banco fora de teste;
- comparação antes/depois (regressão nova × falha preexistente; bloqueio → inconclusivo);
- `config_init`: configuração válida, `.gitignore`, nunca sobrescreve;
- check-up estático e com execução: plano de correção, confirmação por mutação, integridade;
- `fix`: correção ruim rejeitada, correção boa aceita, correção que quebra outro teste rejeitada,
  novo check-up registra o item como resolvido (Python e TypeScript);
- frontend sem `node_modules` resulta em *bloqueado* (nunca instala por conta própria).
- `novo`: aponta funções com lógica e fronteiras alteradas sem teste; ignora texto, estilo e funções sem decisão;
  com Python, rejeita teste que só chama a função e aceita testes que verificam o resultado;
- hook: mudo no início da tarefa, não cobra trabalho anterior, bloqueia uma única vez quando a tarefa muda regra
  sem teste, respeita `TESTFORGE_HOOK=off` e entrada inválida; instalador idempotente, preserva outros hooks,
  remove só o que é dele e recusa JSON inválido.
