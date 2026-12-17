# Estratégia: camada, riscos e plano

## 1. Prioridade de riscos

Ordene o trabalho pelo dano que um defeito causaria e pela chance de ele passar despercebido:

1. **Permissões e autorização** — quem pode executar cada ação; vazamento entre perfis, setores ou inquilinos.
2. **Perda ou corrupção de dados** — gravação indevida, ausente ou duplicada; exclusão; migração.
3. **Transações e consistência** — rollback em falha parcial, concorrência, idempotência, entrega única.
4. **Jornadas essenciais** — fluxos sem os quais o sistema não cumpre sua função.
5. **Regras de negócio com fronteira** — limites, prazos, faixas, arredondamento.
6. Formatação, mensagens, comportamento cosmético.

Para cada regra, considere quatro classes de cenário: **sucesso**, **erro**, **limite** (os dois lados de cada fronteira) e **efeito colateral** (o que foi gravado, enviado, publicado ou *não* deveria ter sido).

## 2. Escolha da camada

| Camada | Use quando | Evite quando |
|---|---|---|
| Unitário | A regra é pura ou isolável (cálculo, validação, transição de estado). Rápido, preciso, muitas entradas. | O risco está na fronteira real (SQL, serialização, HTTP, transação). |
| Integração | O risco depende de componente real: banco, constraints, transação, contrato HTTP, autenticação, fila, serialização. | A regra pode ser verificada sem a infraestrutura. |
| E2E | O risco atravessa componentes e só aparece na jornada (navegador + API + banco, duas sessões). | Para variar entradas de uma regra: faça isso na camada de baixo. |

Regras práticas:

- Teste cada entrada da regra na camada mais barata que a observa; na camada de cima, um ou dois casos que provem a ligação.
- **Sobreposição entre camadas é intencional** quando cada camada protege algo diferente (regra de permissão no domínio, resposta 403 na API, botão oculto na interface). Não é duplicidade.
- Simule apenas fronteiras externas (rede, relógio, serviços de terceiros, e-mail). Não simule o componente sob teste nem a camada que o risco atravessa.
- Quando o comportamento depender de SQL, constraints ou transações, use banco descartável **compatível com o mecanismo real** (Testcontainers, serviço da CI), não SQLite no lugar de PostgreSQL.

## 3. Como escrever

- Nome descreve o comportamento: `outro_setor_recebe_acesso_negado_e_nada_e_gravado`, não `test_encaminhar_2`.
- Estrutura preparação → ação → verificação, visualmente separadas.
- Verifique o **resultado observável** do contrato: retorno, estado persistido, evento emitido, resposta HTTP *e* efeito colateral quando o contrato exigir. Status HTTP sozinho raramente basta para operações que gravam.
- Para exceções, espere o **tipo específico** (e mensagem/código quando relevante).
- Controle tempo (relógio injetado, freezegun/time-machine, `Clock` em Java), aleatoriedade (semente) e dados (fábricas, dados exclusivos por execução).
- Nada de dependência de ordem: cada teste prepara e limpa o que usa. Limpe só o que o teste criou.
- Siga as convenções do módulo: executor, estilo de asserção, fixtures, fábricas, diretório e nomes. Não introduza biblioteca nova sem necessidade clara e sem registrar a proposta.
- Sem tempo fixo de espera; aguarde condição observável com prazo.
- Nunca inclua credenciais reais, tokens ou dados pessoais em testes, fixtures ou artefatos.

## 4. Sensibilidade ao defeito

Um teste novo só conta se **falha quando a regra quebra**:

- regressão com correção disponível: demonstre a falha na versão afetada e o sucesso na corrigida;
- regressão sem correção: entregue o teste falhando, marcado e reportado como defeito da aplicação (não altere produção);
- teste para lacuna: aplique o defeito em **cópia** (ou use `scripts/probe_mutations.py`) e confirme que o teste falha pelo motivo esperado — a mensagem de falha deve apontar a regra, não um erro acidental.

## 5. Ambiente isolado

`scripts/run.py --layer integration|e2e` bloqueia a execução quando o ambiente não é identificável como teste. Ele aceita, entre outros: `TESTFORGE_ENV=test`, `CI=true`, `APP_ENV`/`ENV`/`SPRING_PROFILES_ACTIVE` com valor de teste, `DJANGO_SETTINGS_MODULE` contendo `test`; e recusa `DATABASE_URL`/`JDBC_URL` apontando para host que não seja local, de serviço da CI, contêiner ou com "test" no nome. Se bloquear, **não contorne**: explique ao usuário e peça um ambiente isolado.

## 6. Formato do plano (`$testforge plan`)

| ID | Regra | Cenário | Camada | Teste existente | Evidência esperada | Lacuna / ação |
|---|---|---|---|---|---|---|
| P01 | Só o setor responsável encaminha processo aberto | Responsável encaminha processo aberto | Unitário | `EncaminhamentoServiceTest::responsavelEncaminha…` | A regra aceita a transição | — |
| P03 | idem | Usuário de outro setor chama a API | Integração | `…::outroSetorNaoEncaminha` (sempre verde) | 403 e nenhuma movimentação no banco | Reescrever: verificar resposta e contagem de movimentações |
| P05 | Destinatário recebe uma única vez | Remetente encaminha, destinatário consulta | E2E | — | Em sessões independentes, uma ocorrência após recarregar | Criar jornada (`references/e2e.md`) |

Inclua no plano: origem de cada regra (documento, critério de aceite, código), regras ilustrativas ou não confirmadas (marcar "a validar com o responsável"), fronteiras de `boundaries.py`, riscos priorizados e o que ficará sem validação.
