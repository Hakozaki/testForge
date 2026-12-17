# Frontend: TypeScript/JavaScript (Vitest, Jest, Testing Library)

Leia junto com `strategy.md`. Para jornadas no navegador (Playwright/Cypress), veja `e2e.md`.

## 1. Descoberta e execução

- Executor: `vitest` ou `jest` nas dependências; comando de `package.json` → `scripts.test`. O gerenciador vem do lockfile (`pnpm-lock.yaml`, `yarn.lock`, `package-lock.json`).
- **Dependências ausentes** (`node_modules/.bin/vitest` inexistente no módulo ou acima dele) → execução **bloqueada**. Nunca rode `install` por conta própria; informe o comando ao usuário.
- `run.py` acrescenta sozinho o relatório JUnit ao Vitest (`--reporter=junit`); os IDs ficam `arquivo::describe > teste`.
- Cobertura: `@vitest/coverage-v8` (ou `-istanbul`) instalado → o check-up mede com `--coverage.reporter=cobertura`. Jest: `--coverage --coverageReporters=cobertura`.
- Mutação completa: StrykerJS (`@stryker-mutator/core` + runner do Vitest/Jest), se o projeto já usar. A sonda rápida (`probe_mutations.py`) troca operadores de fronteira numa cópia, com `node_modules` ligado por atalho.

## 2. Camada certa

| Risco | Camada | Ferramenta |
|---|---|---|
| Regra pura (cálculo, validação, formatação, parser) | Unitária | `expect(f(x)).toBe(...)` |
| Componente: o que o usuário vê e faz | Componente | Testing Library + `user-event` |
| Contrato com a API (erro, status, corpo) | Unitária com `fetch` simulado | `vi.spyOn(globalThis, "fetch")` ou MSW |
| Fluxo entre telas, autenticação, navegação | E2E | Playwright (`e2e.md`) |

Prefira extrair a regra para uma função e testá-la diretamente a montar o componente inteiro só para atingir um `if`.

## 3. Estilo dos testes

- Consulte o que o usuário percebe: `getByRole`, `getByLabelText`, `findByText`. Evite `container.querySelector`, classes CSS e estado interno.
- Interação com `userEvent.setup()` (não `fireEvent`, salvo eventos que o usuário não produz).
- Assíncrono: `await findBy…` ou `await waitFor(() => expect(...))`. **Nunca** `setTimeout`/`waitForTimeout` fixos.
- Tempo: `vi.useFakeTimers()` + `vi.setSystemTime(new Date("2026-01-15T12:00:00Z"))`, ou receba `now` como parâmetro (o padrão mais simples). Restaure com `vi.useRealTimers()`.
- Mocks: simule a **fronteira** (rede, armazenamento, relógio), não o módulo testado. `vi.fn()` que só é chamado pelo próprio teste é mock testando mock. Restaure com `vi.restoreAllMocks()` em `afterEach`.
- Exceções: `expect(() => f()).toThrow(ErroEspecifico)` / `await expect(p).rejects.toThrow("mensagem")`. `toThrow()` sem argumento aceita qualquer erro.
- Nunca deixe `.only`: a CI passa a rodar só aquele teste. `.skip` exige comentário com motivo e condição de reativação.

## 4. Fronteiras

Para `x >= LIMITE`, teste `LIMITE - 1` e `LIMITE`, usando a constante exportada (`LIMITE`, `LIMITE - 1`) em vez do número mágico — o teste continua certo se o valor mudar. Em componentes, a fronteira normalmente aparece como renderização condicional (`{total > 99 ? "99+" : total}`): renderize com os dois valores e verifique o texto visível.

## 5. Sinais específicos

| Sinal | Exemplo | Correção |
|---|---|---|
| `teste_focado` | `it.only(...)`, `fdescribe` | Remover `.only` |
| `assercao_constante` | `expect(true).toBe(true)`, `expect(x).toBe(x)` | Verificar o retorno do código |
| `excecao_engolida` | `try { expect(...) } catch {}` | Remover o try/catch; usar `toThrow`/`rejects` |
| `excecao_sem_garantia` | `expect` só no `catch` | `expect.assertions(n)` ou `rejects.toThrow` |
| `mock_testa_mock` | `const f = vi.fn(); f(1); expect(f).toHaveBeenCalledWith(1)` | Chamar o código real com o mock injetado |
| `espera_fixa` | `await new Promise(r => setTimeout(r, 500))` | `findBy…`/`waitFor` ou relógio falso |
| `relogio_nao_controlado` | `new Date()` / `Date.now()` sem `useFakeTimers` | `vi.setSystemTime` ou parâmetro `now` |
| `excecao_generica` | `.toThrow()` | `.toThrow(TipoOuMensagem)` |
