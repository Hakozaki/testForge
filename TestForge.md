# TestForge — Especificação para criação da Skill de testes

**Versão 0.1 · Proposta para revisão da equipe · 17/12/2026**

A equipe usa Java e Python com FastAPI, Flask e Django. O TestForge deve descobrir como cada módulo é testado, identificar comportamentos sem proteção, escrever testes e justificar quais testes existentes podem ser consolidados. O primeiro piloto deve responder a uma pergunta concreta — **se uma regra importante quebrar, a suíte vai perceber?**

## 1. Escopo e decisões

| Tema | Orientação para implementação |
|---|---|
| Escopo confirmado | Java, FastAPI, Flask e Django. Testes unitários, de integração e E2E. Auditoria de qualidade e duplicidades. |
| Proposta inicial | Uma Skill modular chamada TestForge, com execução sequencial e modo Assist por padrão. |
| E2E web | Preferir Playwright com TypeScript em projetos novos. Preservar suítes Cypress existentes. |
| A confirmar por projeto | Framework e versão Java, frontend, banco, autenticação, provedor de CI e ambiente de IA. |
| Evolução | Agentes especializados, hooks opcionais, análise de mutações e distribuição como plugin. |

A primeira versão deve funcionar em um único repositório com vários módulos e em projetos separados. Não deve exigir migração de framework, instalação de agentes ou mudança no código de produção.

## 2. Interface de uso

As expressões abaixo são convenções propostas para o agente interpretar. Não são comandos de terminal instalados. Aceitar também pedidos em linguagem natural.

| Solicitação | Resultado esperado |
|---|---|
| `$testforge init` | Inventário dos módulos e proposta de configuração |
| `$testforge plan processos` | Matriz de regras, riscos, testes existentes e lacunas |
| `$testforge audit` | Diagnóstico sem alterar a suíte |
| `$testforge unit`, `integration` ou `e2e` | Testes da camada solicitada e evidências da execução |
| `$testforge diff develop` | Comparação com o ancestral comum da branch indicada e análise das regras afetadas |
| `$testforge regression` | Reprodução do defeito e teste que detecta a regressão |
| `$testforge duplicates` ou `quality` | Achados específicos com arquivo, cenário, evidência e recomendação |
| `$testforge cleanup` | Plano de consolidação ou aplicação conforme o modo |
| `$testforge coverage` ou `mutation` | Lacunas por ramo ou mutações sobreviventes |
| `$testforge full` | Planejamento, escrita, revisão, execução e relatório dentro das permissões do modo |

### Modos de operação

- **Audit** — inspecionar e executar verificações isoladas. Gerar relatório sem editar arquivos versionados.
- **Assist** — criar e melhorar testes e fixtures. Apresentar propostas de exclusão sem aplicá-las.
- **Autonomous** — permitir consolidação com exclusão somente quando solicitada, habilitada na configuração e validada conforme a seção 6.

Uma solicitação de auditoria permanece somente leitura em qualquer modo. Nenhum modo autoriza alterar produção, expor segredos, publicar alterações ou descartar trabalho prévio do desenvolvedor.

## 3. Estrutura e responsabilidades

| Caminho proposto | Conteúdo |
|---|---|
| `testforge/SKILL.md` | Gatilhos, seleção do modo, fluxo principal e limites |
| `testforge/references/strategy.md` | Critérios para escolher a camada e priorizar riscos |
| `testforge/references/audit.md` | Regras de qualidade, duplicidade e preservação de cenários |
| `testforge/references/java.md` | Descoberta de build e padrões Java |
| `testforge/references/python.md` | Fixtures, parametrização, isolamento e execução |
| `testforge/references/{fastapi,flask,django}.md` | Um guia por framework, carregado conforme a descoberta |
| `testforge/references/e2e.md` | Jornadas, isolamento e diagnóstico no navegador |
| `testforge/scripts/` | Descoberta, inventário, comparação estrutural, execução e relatórios |
| `testforge/assets/testforge.example.yml` | Configuração comentada para copiar no repositório |
| `evals/` | Projetos de referência, defeitos intencionais e resultados esperados |

### Rascunho do arquivo SKILL.md

~~~markdown
---
name: testforge
description: Planeja, escreve, executa e revisa testes unitários, de integração e E2E. Use para investigar lacunas, regressões, testes frágeis e duplicidades em projetos Java ou Python com FastAPI, Flask ou Django.
---

1. Determine a intenção, o modo e os módulos envolvidos.
2. Leia as orientações locais e identifique como o projeto executa os testes.
3. Consulte apenas os guias das tecnologias detectadas e da tarefa solicitada.
4. Registre a situação inicial e associe cada cenário à regra que protege.
5. Aplique somente as mudanças permitidas. Consulte references/audit.md antes de consolidar casos.
6. Execute a seleção afetada e amplie a validação conforme o risco.
7. Informe alterações, evidências, falhas anteriores, dúvidas e verificações pendentes.
~~~

## 4. Descoberta e seleção das ferramentas

Examinar manifestos, arquivos de versão, dependências, comandos da CI e testes reais por diretório. Um arquivo de build isolado não determina o framework. Priorizar os comandos já usados pela equipe e os wrappers do repositório. Se houver conflito, registrar as evidências e evitar instalar dependências por suposição.

| Módulo | Evidência a procurar | Estratégia recomendada |
|---|---|---|
| Java | pom.xml, build.gradle, build.gradle.kts, imports e plugins de teste | Respeitar Maven ou Gradle e a versão de JUnit existente. Usar Mockito para colaboradores externos e JaCoCo para cobertura quando configurado. |
| Spring Boot, se detectado | Dependências Spring e anotações dos testes | Usar MockMvc para contratos MVC e contexto completo quando a integração exigir. Não aplicar essas convenções a outro framework Java. |
| Python comum | pyproject.toml, requirements, configuração pytest e fixtures | Preferir pytest em projetos novos. Manter unittest quando adotado. Considerar pytest-cov e Hypothesis conforme a necessidade. |
| FastAPI | Instância FastAPI, rotas e dependências | TestClient ou HTTPX assíncrono. Respeitar o ciclo de vida da aplicação e restaurar substituições de dependências após cada caso. |
| Flask | Fábrica da aplicação, blueprints e configuração | Criar aplicação de teste, usar cliente e contextos locais. Verificar sessão e isolamento entre requisições. |
| Django | manage.py, settings, modelos e dependências | Usar TestCase ou pytest-django. Reservar TransactionTestCase para observar transações reais. Usar APIClient se houver Django REST Framework. |
| React, se detectado | package.json, imports e configuração | Preservar o executor atual. Para projetos novos, considerar Vitest, Testing Library e MSW. |
| E2E | Configurações Playwright ou Cypress, URLs e serviços de teste | Exercitar o fluxo real. Para projetos apenas com API, definir o fluxo HTTP completo e dispensar o navegador. |

### Exemplo de configuração proposta

O arquivo abaixo ilustra um monorepositório fictício. Os caminhos devem ser resolvidos a partir da raiz do projeto.

~~~yaml
version: 1
mode: assist
modules:
  - path: servicos/processos
    language: java
    framework: auto
  - path: servicos/documentos
    language: python
    framework: fastapi
  - path: servicos/cadastro
    language: python
    framework: flask
  - path: servicos/portal
    language: python
    framework: django
e2e:
  runner: playwright
  base_url_env: TEST_BASE_URL
  browsers: [chromium]
policy:
  allow_duplicate_removal: false
  allow_production_edits: false
  require_isolated_environment: true
reports:
  directory: reports/testforge
  formats: [markdown, json]
~~~

Validar versão, campos e caminhos. Se a configuração estiver ausente, descobrir os módulos e manter exclusões desativadas. Se for inválida, explicar o erro antes de operar em modo de escrita. Nunca incluir credenciais no arquivo.

## 5. Fluxo para escrever testes

1. **Estabelecer a referência inicial.** Registrar revisão, alterações locais, comando, testes coletados, falhas e duração antes de editar.
2. **Identificar o contrato.** Consultar critérios de aceite, documentação, exemplos de uso e histórico do defeito. Se a implementação divergir da especificação, registrar a divergência. Não transformar uma hipótese em regra definitiva.
3. **Mapear riscos.** Priorizar permissões, perda de dados, transações e jornadas essenciais. Considerar sucesso, erro, limite e efeito colateral.
4. **Escolher a camada.** Isolar regras puras em testes unitários, verificar fronteiras reais em integração e reservar E2E para jornadas cujo risco atravessa componentes.
5. **Escrever o menor conjunto útil.** Nomear pelo comportamento, separar preparação, ação e verificação, controlar relógio e dados e evitar dependência de ordem.
6. **Verificar a sensibilidade ao defeito.** Para regressões, demonstrar a falha na versão afetada quando disponível e o sucesso na versão corrigida. Se a correção ainda não existir, reportar o teste falhando.
7. **Executar e revisar.** Rodar primeiro os casos afetados e depois a suíte relevante. Comparar com o estado inicial e registrar o que ficou sem validação.

### Exemplo de plano para encaminhamento de processos

Regra ilustrativa a validar com o responsável pelo sistema. Apenas o setor responsável pode encaminhar um processo aberto. O destinatário deve recebê-lo uma única vez.

| ID | Cenário | Camada | Evidência esperada |
|---|---|---|---|
| P01 | Responsável encaminha processo aberto | Unitário | A regra aceita a transição |
| P02 | Processo encerrado | Unitário | A regra recusa e preserva o estado |
| P03 | Usuário de outro setor chama a API | Integração | Resposta de acesso negado e ausência de movimentação no banco |
| P04 | Falha ao gravar o histórico | Integração | Transação revertida, setor original preservado |
| P05 | Remetente encaminha e destinatário consulta | E2E | Em sessões independentes, o destinatário vê uma única ocorrência após recarregar |

Para P05, preparar usuários e dados exclusivos por execução. Localizar controles por papel e nome acessível. Aguardar um resultado observável em vez de pausar por tempo fixo. Limpar somente dados criados pelo teste. Guardar evidências de falha sem tokens ou dados pessoais.

## 6. Auditoria e remoção de duplicidades

O script identifica candidatos por árvore sintática normalizada (AST). A revisão semântica compara intenção, camada, perfil, dados, fixtures, parâmetros, ação, resultado e efeitos persistidos. Preservar valores de fronteira e operadores durante a comparação. Similaridade textual ou cobertura idêntica não comprovam equivalência.

| Achado | Exemplo | Decisão |
|---|---|---|
| Duplicidade comprovada | Mesmo contrato, contexto, ação e verificações com nomes diferentes | Escolher o caso mais claro e propor remoção do outro |
| Parametrização | Entradas vazia, malformada e longa para a mesma regra | Compartilhar implementação e preservar cada entrada com identificação própria |
| Sobreposição intencional | Regra de permissão, resposta HTTP e visibilidade do botão | Manter as proteções das três camadas |
| Equivalência incerta | Fixture dinâmica muda o perfil ou a transação | Manter e descrever a dúvida |

### Procedimento de limpeza

1. Registrar os identificadores de origem e destino e a correspondência de cada cenário.
2. Confirmar que os casos passam individualmente e que a referência inicial é reproduzível.
3. Aplicar uma consolidação por vez em alteração reversível, preservando edições locais.
4. Executar novamente a suíte afetada. Comparar cenários, branches cobertos e mutações detectadas quando disponíveis.
5. Se faltar evidência de equivalência, houver perda de proteção ou a execução ficar bloqueada, desfazer apenas a consolidação feita pela Skill e registrar o motivo.

A redução da contagem de funções é aceitável quando todos os casos distintos continuam representados. O relatório deve explicar qual teste passa a proteger cada comportamento.

## 7. Qualidade e métricas

| Sinal | Como confirmar | Ação |
|---|---|---|
| Teste sempre verde | Verificar exceções engolidas, condições constantes e caminhos sem verificação | Exigir resultado observável ou exceção específica |
| Mock testa a si mesmo | Identificar se algum código da aplicação foi exercitado | Chamar o componente real e simular apenas a fronteira necessária |
| Asserção insuficiente | Comparar o objetivo declarado com o que o teste observa | Verificar dados ou efeito persistido quando o contrato exigir |
| Instabilidade | Repetir isoladamente e em ordens diferentes, registrando ambiente e semente | Isolar estado, tempo e concorrência |
| Teste ignorado | Conferir justificativa, condição de execução e histórico | Informar lacuna sem ocultar a falha |

A ausência literal de `assert` é apenas um sinal. Verificadores auxiliares, expectativas de exceção e verificações de interação também podem provar um contrato.

Registrar cobertura de linhas e branches por módulo, testes coletados, aprovados, falhos, ignorados e instáveis. Usar a linha de base do projeto antes de definir limites de CI. Marcar métricas indisponíveis como **não medidas**.

Para mutações, considerar PIT em Java, mutmut em Python e StrykerJS em TypeScript. Começar pelas regras críticas alteradas. Se a condição `idade >= 18` mudar para `idade > 18` e a suíte continuar verde, verificar o cenário de exatamente 18 anos. Investigar mutações equivalentes antes de criar casos adicionais.

## 8. Automação e distribuição

| Etapa | Execução proposta |
|---|---|
| Pre-commit opcional | Validações rápidas e determinísticas dos arquivos afetados |
| Pre-push opcional | Testes unitários relacionados |
| Pull request | Unitários, integração isolada, cobertura e jornadas críticas |
| Agendamento noturno | E2E completo e mutações selecionadas |
| Auditoria periódica | Revisão de duplicidades, instabilidade e lacunas |

O fluxo básico deve funcionar sem hooks. Instalar automações somente quando o projeto optar por elas. Não exigir chamadas de IA para concluir um commit. Usar bancos descartáveis compatíveis com o mecanismo real quando o comportamento depender de SQL, constraints ou transações. Bloquear operações de escrita se o ambiente não puder ser identificado como teste.

Em uma segunda etapa, separar planejamento, escrita, execução e revisão em quatro papéis. Apenas o responsável pela escrita edita testes. O revisor recebe o contrato e as alterações para avaliar a proteção de forma independente. Executar em sequência quando não houver suporte a subagentes. Avaliar um plugin quando houver necessidade de distribuir versões e integrações para toda a equipe.

## 9. Contrato de saída

Gerar relatório Markdown para revisão e JSON para automação. Incluir módulo, revisão, escopo, comandos, duração, resultados antes e depois, arquivos alterados e bloqueios. Cada achado deve indicar evidência, risco, ação e validação. Exemplo fictício de um registro JSON:

~~~json
{
  "id": "QA-001",
  "module": "processos",
  "test": "tests/test_encaminhamento.py::test_outro_setor",
  "scenario": "P03",
  "severity": "alta",
  "evidence": "O teste verifica a resposta HTTP e não consulta as movimentações.",
  "risk": "Uma gravação indevida pode passar despercebida.",
  "action": "Comparar as movimentações antes e depois da requisição.",
  "status": "proposto",
  "validation": "não executada"
}
~~~

Distinguir falhas preexistentes, regressões novas, defeitos da aplicação, problemas do teste e infraestrutura indisponível. Uma execução bloqueada nunca conta como aprovada.

## 10. Plano de implementação e aceite

| Entrega | Critério verificável |
|---|---|
| 1. Descoberta e auditoria | Identifica Java, FastAPI, Flask e Django em projetos de referência, inclusive em um monorepositório. Audit deixa o conteúdo versionado intacto. |
| 2. Escrita de testes | Cada projeto de referência recebe um teste unitário e um de integração executáveis. Um defeito intencional faz o teste correspondente falhar pelo motivo esperado. |
| 3. E2E | Uma jornada com duas sessões passa no ambiente saudável e falha quando a entrega ao destinatário é interrompida. |
| 4. Limpeza | Detecta uma cópia exata, preserva casos de fronteira e mantém a sobreposição entre regra, API e interface. Nenhuma exclusão ocorre em Assist. |
| 5. Confiabilidade | A segunda execução sobre o mesmo estado não cria testes repetidos. Ambiente indisponível gera resultado bloqueado. |
| 6. Adoção | Executar piloto em um módulo Java e um Python. Revisar falsos positivos, duração e custo de manutenção antes de ativar hooks ou distribuir o plugin. |

**Primeira tarefa de desenvolvimento** — criar os projetos de referência e o fluxo de auditoria somente leitura. Incluir uma duplicidade verdadeira, uma falsa duplicidade, um teste que sempre passa e uma fronteira sem cobertura. Registrar os resultados esperados antes de implementar a detecção. Esses exemplos serão a suíte de regressão da própria Skill.
