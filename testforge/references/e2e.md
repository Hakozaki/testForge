# E2E

Reserve E2E para jornadas cujo risco atravessa componentes. Variações de entrada pertencem às camadas de baixo.

## Executor

- Suíte **Cypress** existente → preserve-a e escreva no mesmo estilo.
- Projeto novo ou sem E2E → **Playwright com TypeScript** (`@playwright/test`). Proponha a estrutura; instale só com autorização.
- Projeto apenas com API → jornada **HTTP completa** (cliente HTTP contra o serviço em execução, várias chamadas encadeadas, banco real de teste), sem navegador.
- URL base sempre por variável de ambiente (`e2e.base_url_env`, ex.: `TEST_BASE_URL`); nunca fixe URL de ambiente compartilhado. Se a variável não estiver definida ou apontar para algo que não seja teste, a execução é **bloqueada**.

## Regras

- **Dados exclusivos por execução**: prefixo/sufixo único (`e2e-${Date.now()}-${random}`) em usuários, processos e documentos. Prepare via API ou seed de teste, não pela interface, quando a preparação não for o objeto do teste.
- **Sessões independentes**: um `browser.newContext()` por usuário; nunca reutilize cookies entre papéis.
- **Localizadores por papel e nome acessível**: `getByRole('button', { name: 'Encaminhar' })`, `getByLabel`, `getByText` para conteúdo. Evite CSS/XPath acoplados a layout; `data-testid` só se o projeto já usar.
- **Espera por resultado observável**: asserções web-first (`await expect(locator).toHaveCount(1)`), `waitForResponse` para a chamada que importa. **Nunca** `waitForTimeout` / `cy.wait(<número>)`.
- **Limpeza**: remova apenas os dados que o teste criou (guarde os IDs), em `afterEach`/`afterAll`, tolerando que já tenham sido removidos.
- **Evidências de falha**: `trace: 'retain-on-failure'`, `screenshot: 'only-on-failure'`, `video: 'retain-on-failure'`. Não registre tokens, cabeçalhos de autorização ou dados pessoais: use contas sintéticas e mascare campos sensíveis.
- **Isolamento de testes**: cada teste roda sozinho e em qualquer ordem (`fullyParallel` só se os dados forem exclusivos).

## Exemplo: P05 — remetente encaminha, destinatário vê uma única vez

```ts
import { test, expect, type Browser } from '@playwright/test';
import { criarUsuario, criarProcesso, removerDados } from './apoio/dados'; // via API de teste

const sufixo = `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
const criados: string[] = [];

async function sessao(browser: Browser, usuario: { login: string; senha: string }) {
  const contexto = await browser.newContext();
  const pagina = await contexto.newPage();
  await pagina.goto('/login');
  await pagina.getByLabel('Usuário').fill(usuario.login);
  await pagina.getByLabel('Senha').fill(usuario.senha);
  await pagina.getByRole('button', { name: 'Entrar' }).click();
  await expect(pagina.getByRole('navigation')).toBeVisible();
  return { contexto, pagina };
}

test.afterAll(async () => { await removerDados(criados); });

test('destinatário recebe o processo encaminhado uma única vez', async ({ browser }) => {
  const remetente = await criarUsuario({ setor: 'PROTOCOLO', sufixo });
  const destinatario = await criarUsuario({ setor: 'JURIDICO', sufixo });
  const processo = await criarProcesso({ setor: 'PROTOCOLO', assunto: `E2E ${sufixo}` });
  criados.push(remetente.id, destinatario.id, processo.id);

  const a = await sessao(browser, remetente);
  await a.pagina.goto(`/processos/${processo.id}`);
  await a.pagina.getByRole('button', { name: 'Encaminhar' }).click();
  await a.pagina.getByLabel('Setor de destino').selectOption('JURIDICO');
  const envio = a.pagina.waitForResponse(r => r.url().includes('/encaminhamentos') && r.request().method() === 'POST');
  await a.pagina.getByRole('button', { name: 'Confirmar' }).click();
  expect((await envio).ok()).toBeTruthy();

  const b = await sessao(browser, destinatario);
  await b.pagina.goto('/caixa-de-entrada');
  await b.pagina.reload();
  await expect(b.pagina.getByRole('row', { name: new RegExp(`E2E ${sufixo}`) })).toHaveCount(1);

  await a.contexto.close();
  await b.contexto.close();
});
```

Critério de aceite da Skill para esta jornada: passa no ambiente saudável e **falha** quando a entrega ao destinatário é interrompida (ex.: serviço de notificação/fila desligado em ambiente de teste, ou rota bloqueada com `page.route` apenas para provar a sensibilidade).

## Configuração mínima sugerida (`playwright.config.ts`)

```ts
import { defineConfig, devices } from '@playwright/test';

const baseURL = process.env.TEST_BASE_URL;
if (!baseURL) throw new Error('Defina TEST_BASE_URL apontando para um ambiente de teste');

export default defineConfig({
  testDir: './e2e',
  retries: process.env.CI ? 1 : 0,          // retry não esconde instabilidade: reporte testes "flaky"
  reporter: [['list'], ['junit', { outputFile: 'test-results/junit.xml' }]],
  use: { baseURL, trace: 'retain-on-failure', screenshot: 'only-on-failure', video: 'retain-on-failure' },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
});
```

Execução com evidências: `TESTFORGE_ENV=test python3 scripts/run.py --layer e2e --cwd <frontend> --cmd "npx playwright test" --junit "test-results/*.xml"`.

## Cypress (suíte existente)

`cy.session` por papel, `cy.intercept` + `cy.wait('@alias')` em vez de tempo fixo, `cy.findByRole` se Testing Library estiver instalada, dados exclusivos via `cy.request` ou `cy.task`.
