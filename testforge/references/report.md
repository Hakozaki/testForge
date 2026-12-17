# Contrato de saída

Relatório em **Markdown** (revisão humana) e **JSON** (automação), gerados por `scripts/report.py` (ou `audit.py`) em `reports.directory` (padrão `reports/testforge/<ação>-<data>/`). Se esse diretório for versionado, use um temporário e informe o caminho.

## Conteúdo obrigatório

- módulo(s), revisão (`git rev-parse HEAD`) e número de alterações locais;
- modo e escopo (ação pedida, branch de comparação, arquivos);
- comandos executados, duração, resultados **antes e depois** (coletados, aprovados, falhos, erros, ignorados, instáveis);
- arquivos alterados pela Skill;
- bloqueios (ferramenta ausente, ambiente não identificado, tempo esgotado);
- métricas: cobertura de linhas e branches e mutações por módulo — ou **"não medida"**;
- achados e verificações pendentes.

## Achado

```json
{
  "id": "QA-001",
  "kind": "qualidade",
  "module": "servicos/processos",
  "test": "tests/test_encaminhamento.py::test_outro_setor",
  "file": "tests/test_encaminhamento.py",
  "line": 42,
  "scenario": "P03",
  "severity": "alta",
  "evidence": "O teste verifica a resposta HTTP e não consulta as movimentações.",
  "risk": "Uma gravação indevida pode passar despercebida.",
  "action": "Comparar as movimentações antes e depois da requisição.",
  "status": "proposto",
  "validation": "não executada"
}
```

- `kind`: `qualidade`, `duplicidade`, `fronteira`, `mutacao` (prefixos de id QA, DUP, BND, MUT).
- `severity`: `alta`, `média`, `baixa`, `info` (critério em `references/audit.md` §7).
- `scenario`: ID do plano (P01…) quando o achado se liga a uma regra conhecida; preencha manualmente após a revisão.
- `status`: `proposto` → `aplicado` | `descartado` (com motivo em `evidence`) | `bloqueado`.
- `validation`: o que comprova o achado ou a correção — `não executada`, `executada: falhou antes e passa depois`, `confirmada por mutação sobrevivente`, `revisão semântica pendente`…

## Classificação de falhas

Sempre separe:

| Categoria | Significado |
|---|---|
| Falha preexistente | Já falhava na linha de base |
| Regressão nova | Passava na linha de base e falha depois da mudança |
| Defeito da aplicação | O teste está correto e revela comportamento errado (não corrigir produção) |
| Problema do teste | O teste está errado ou frágil |
| Infraestrutura indisponível | Bloqueio: não executou. **Nunca conta como aprovado** |

`scripts/compare.py` faz a separação mecânica entre preexistente, nova, testes novos, removidos e corrigidos; a distinção entre defeito da aplicação e problema do teste é sua, com justificativa.

## Resposta ao usuário

Resumo curto: o que foi feito, o que a evidência mostra, o que ficou bloqueado ou sem validação, próximos passos sugeridos. Aponte o caminho do relatório completo.
