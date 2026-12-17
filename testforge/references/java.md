# Java

## Descoberta do build

- **Maven** (`pom.xml`): use `./mvnw` se existir (no módulo ou acima), senão `mvn`. Multi-módulo: rode da raiz com `-pl <módulo> -am` ou dentro do módulo, conforme a CI.
- **Gradle** (`build.gradle[.kts]`, `settings.gradle`): use `./gradlew`. Multi-projeto: `./gradlew :modulo:test`.
- Ambos no mesmo módulo → conflito: confirme qual a CI usa.
- Versão do Java: `maven.compiler.release`, `java.version`, `toolchain`, `JavaLanguageVersion.of(n)`, `.java-version`, `.sdkmanrc`. Não use recursos de linguagem acima dela.
- **JUnit**: `junit-jupiter`/`org.junit.jupiter` → 5; `junit:junit`/`org.junit.Test` → 4; ambos → verifique o `junit-vintage-engine` e escreva no estilo já dominante no módulo. TestNG → mantenha.
- Bibliotecas: Mockito, AssertJ, Hamcrest, Testcontainers, RestAssured, WireMock — use as que já estão no build. Não adicione dependência sem registrar a proposta.

## Comandos

| Objetivo | Maven | Gradle |
|---|---|---|
| Unitários | `./mvnw test` | `./gradlew test` |
| Um teste | `./mvnw -Dtest=EncaminhamentoServiceTest#metodo test` | `./gradlew test --tests '*EncaminhamentoServiceTest.metodo'` |
| Integração (failsafe, `*IT`) | `./mvnw verify` | tarefa `integrationTest`, se existir |
| Cobertura | `./mvnw test jacoco:report` → `target/site/jacoco/jacoco.xml` | `./gradlew test jacocoTestReport` → `build/reports/jacoco/test/jacocoTestReport.xml` |
| Ordem aleatória | `-Dsurefire.runOrder=random` | `junit.jupiter.testmethod.order.default=org.junit.jupiter.api.MethodOrderer$Random` |
| Mutações | `mvn org.pitest:pitest-maven:mutationCoverage` | plugin `info.solidsoft.pitest` |

Relatórios JUnit: `target/surefire-reports/*.xml`, `target/failsafe-reports/*.xml`, `build/test-results/test/*.xml`. Passe-os a `run.py --junit`.

JaCoCo só se estiver configurado: se não estiver, cobertura é "não medida" (proponha a configuração, não a aplique sem pedido).

## Padrões

```java
@ExtendWith(MockitoExtension.class)
class EncaminhamentoServiceTest {
    @Mock HistoricoRepository historico;           // fronteira externa simulada
    EncaminhamentoService service;                 // componente real

    @BeforeEach
    void setUp() { service = new EncaminhamentoService(historico); }

    @Test
    void outroSetorRecebeAcessoNegadoENadaEGravado() {
        Processo processo = new Processo("2026/003", "PROTOCOLO", Situacao.ABERTO);

        assertThrows(AcessoNegadoException.class,
                () -> service.encaminhar(processo, "FINANCEIRO", "JURIDICO"));

        assertEquals("PROTOCOLO", processo.getSetorAtual());
        verifyNoInteractions(historico);
    }

    @ParameterizedTest(name = "{0} dias → vencido={1}")
    @CsvSource({"30,false", "31,true"})            // os dois lados da fronteira
    void prazo(int dias, boolean esperado) {
        assertEquals(esperado, new PrazoPolicy().vencido(dias));
    }
}
```

- Mockito apenas para colaboradores externos; nunca mocke a classe sob teste. Prefira `verify(...)` com argumentos concretos a `any()` quando o valor é parte do contrato. `verifyNoInteractions`/`never()` provam ausência de efeito colateral.
- Exceção: `assertThrows(TipoEspecifico.class, ...)`, nunca try/catch vazio.
- Tempo: injete `java.time.Clock`; em teste, `Clock.fixed(...)`.
- Sem `Thread.sleep`: use Awaitility se já estiver no build, ou espere condição com prazo.
- `@Disabled("motivo + condição de reativação")`.

## Spring Boot (somente se detectado)

Não aplique estas convenções a Quarkus, Micronaut ou Java sem framework.

- Contrato MVC sem contexto completo: `@WebMvcTest(Controller.class)` + `MockMvc`; dependências do controller com `@MockBean`/`@MockitoBean` (conforme a versão).
- Integração real (JPA, transação, segurança): `@SpringBootTest` + `@AutoConfigureMockMvc`; banco via Testcontainers ou o serviço já usado na CI. `@DataJpaTest` para repositórios.
- `@Transactional` no teste faz rollback ao fim — **não** use quando o objetivo é observar commit/rollback real (ex.: P04); nesse caso, limpe explicitamente os dados criados.
- Segurança: `@WithMockUser(roles=...)` ou `with(user(...))`; verifique 401/403 **e** a ausência de gravação.
- Perfis: `@ActiveProfiles("test")`; nunca aponte para banco que não seja de teste.

```java
mockMvc.perform(post("/processos/{n}/encaminhamentos", "2026/003")
        .with(user("ana").roles("FINANCEIRO"))
        .contentType(APPLICATION_JSON).content("{\"destino\":\"JURIDICO\"}"))
    .andExpect(status().isForbidden());
assertEquals(0, movimentacaoRepository.countByNumero("2026/003"));  // efeito persistido
```
