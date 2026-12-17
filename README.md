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

- **Neste repositório:** já vinculada em `.claude/skills/testforge`.
- **Para todos os projetos do usuário:** `ln -s "$PWD/testforge" ~/.claude/skills/testforge`
- **Em outro repositório da equipe:** copie `testforge/` para `.claude/skills/testforge/` desse repositório.

Uso: `$testforge audit`, `$testforge plan processos`, `$testforge diff develop`… ou em linguagem natural.

## Scripts

| Script | Função |
|---|---|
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
