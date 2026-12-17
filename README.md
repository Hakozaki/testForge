# TestForge

[![skills.sh](https://skills.sh/b/Hakozaki/testForge)](https://skills.sh/Hakozaki/testForge)

```bash
npx skills add Hakozaki/testForge
```

Skill de testes para Java e Python (FastAPI, Flask, Django), conforme a
especificação em [`TestForge.md`](TestForge.md).

```
testforge/            ← a Skill (copiar ou vincular)
  SKILL.md            gatilhos, modos, fluxo e limites
  references/         guias carregados sob demanda
  scripts/            descoberta, auditoria, execução e relatórios (Python 3.10+, só biblioteca padrão)
  assets/             testforge.example.yml
evals/                projetos de referência, resultados esperados e run_evals.py
```

## Instalação

Na raiz do projeto (requer Node.js 22.20+; os scripts usam Python 3.10+):

```bash
npx skills add Hakozaki/testForge -a claude-code          # última versão
npx skills add Hakozaki/testForge@v0.1.0 -a claude-code   # versão fixa
```

A Skill fica em `.claude/skills/testforge/`; faça commit dessa pasta para a equipe recebê-la junto com o código. Abra uma nova sessão do Claude Code para carregá-la.

Neste repositório ela já está vinculada em `.claude/skills/testforge` (atalho para `testforge/`).

## Uso

No Claude Code, o fluxo principal tem dois comandos:

```
/testforge                 # check-up: config, linha de base, cobertura, auditoria, mutação e painel
/testforge fix backend     # corrige as prioridades do check-up, verificando cada correção
```

O check-up grava `reports/testforge/checkup-<data>/checkup.md` (painel com as próximas ações) e
`fix-plan.json` (consumido pelo `fix`). Cada correção só é aceita se a suíte continuar sem falhas
novas **e** o problema tiver sumido de fato (ex.: a mutação da fronteira passa a ser detectada).
Rode `/testforge` de novo para ver o que foi resolvido desde o último check-up.

Vale para backend e frontend: Python, Java e TypeScript/JavaScript (Vitest/Jest) têm execução,
auditoria, fronteiras confirmadas por mutação e correção verificada. Sem `node_modules` instalado,
o módulo JS fica *bloqueado* com o comando de instalação — a Skill nunca instala nada sozinha.

### Testes junto com o código

```
/testforge novo            # escreve e verifica testes para o que você mudou e ainda não tem teste
/testforge hook on         # a cada tarefa do Claude Code que mude regra de negócio, os testes vêm junto
```

`novo` olha as alterações locais (ou `--base main`), encontra funções com lógica e fronteiras
alteradas sem teste e percorre os itens com a mesma verificação do `fix`. Com o hook ligado, quando
o Claude termina uma tarefa que mudou regra sem teste, ele é instruído a escrever e verificar os
testes antes de entregar. Mudanças só de texto, estilo ou configuração são ignoradas, e o trabalho
que já estava alterado antes da tarefa não é cobrado. Desligue com `/testforge hook off`.

Ações avulsas continuam disponíveis: `/testforge init`, `audit`, `plan <área>`, `diff <branch>`,
`unit`, `integration`, `e2e`, `regression`, `duplicates`, `quality`, `cleanup`, `coverage`, `mutation`.

Também funciona com pedidos em linguagem natural ("audita os testes do cadastro"). A convenção `$testforge <ação>` da especificação é aceita como alternativa.

## Scripts

| Script | Função |
|---|---|
| `checkup.py` | Check-up completo em um comando: painel, prioridades e plano de correção |
| `fix_plan.py` | Próximo item, verificação automática (suíte + mutação/qualidade) e status das correções |
| `changes.py` | O que mudou e está sem teste: funções com lógica, fronteiras e qualidade dos testes alterados |
| `hook.py` / `hook_install.py` | Hooks do Claude Code que pedem os testes ao fim de cada tarefa; liga/desliga |
| `config_init.py` | Gera `testforge.yml` pela descoberta e protege `reports/` no `.gitignore` |
| `config_check.py` | Valida `testforge.yml` (versão, campos, caminhos, credenciais) |
| `discover.py` | Inventário de módulos, frameworks, executores, comandos e CI com evidências |
| `audit.py` | Auditoria somente leitura com verificação de integridade por hash |
| `quality.py` | Sinais de qualidade (sempre verde, mock que testa mock, só status, skip…) |
| `duplicates.py` | Candidatos a duplicidade por AST/tokens normalizados |
| `boundaries.py` | Fronteiras numéricas sem evidência nos testes |
| `run.py` | Execução com linha de base, bloqueios, ambiente de teste e instabilidade |
| `compare.py` | Antes × depois: regressões novas, preexistentes, removidos |
| `probe_mutations.py` | Mutações de fronteira em cópia temporária |
| `coverage_report.py` | Resumo de Cobertura/JaCoCo XML |
| `diff_scope.py` | Arquivos, módulos e testes afetados desde o merge-base |
| `report.py` | Relatório Markdown + JSON (contrato da seção 9) |

## Evals

```bash
python3 evals/run_evals.py                                  # estático
python3 evals/run_evals.py --python /caminho/venv/bin/python # + execução, mutações e defeitos
```

Detalhes em [`evals/README.md`](evals/README.md).
