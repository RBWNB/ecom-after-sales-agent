package edu.demo.aftersales.controller;

import static org.assertj.core.api.Assertions.assertThat;

import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.util.Map;
import java.util.concurrent.atomic.AtomicReference;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.Test;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.mock.http.client.reactive.MockClientHttpRequest;
import org.springframework.test.web.reactive.server.WebTestClient;
import org.springframework.web.reactive.function.client.ClientRequest;
import org.springframework.web.reactive.function.client.ClientResponse;
import org.springframework.web.reactive.function.client.ExchangeStrategies;
import org.springframework.web.reactive.function.client.WebClient;
import reactor.core.publisher.Mono;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description Agent代理契约测试，验证可信身份覆盖、参数白名单和历史响应透传。
 */
class AgentProxyControllerTest {
    @Test
    void storefrontReopensUnlessCustomerExplicitlyStartsAnotherConversation() {
        Probe probe = new Probe(HttpStatus.OK, MediaType.APPLICATION_JSON, "{}");
        WebTestClient client = WebTestClient.bindToController(new AgentSessionController(probe.client()))
                .webFilter((exchange, chain) -> {
                    exchange.getAttributes().put(edu.demo.aftersales.config.PortalAccessFilter.STOREFRONT, true);
                    return chain.filter(exchange);
                }).build();
        client.post().uri("/api/agent/sessions").exchange().expectStatus().isOk();
        assertThat(probe.uri.get().getPath()).isEqualTo("/internal/storefront/open");
        client.post().uri("/api/agent/sessions?fresh=true").bodyValue(Map.of("user_id", "other"))
                .exchange().expectStatus().isOk();
        assertThat(probe.uri.get().getPath()).isEqualTo("/agent/sessions");
        assertThat(probe.body.get().path("user_id").asText()).isEqualTo("demo-user");
    }

    @Test
    void sessionCreationInjectsTrustedContextAndPreservesCreatedResponse() {
        Probe probe = new Probe(HttpStatus.CREATED, MediaType.APPLICATION_JSON, "{\"thread_id\":\"server-id\"}");
        WebTestClient client = WebTestClient.bindToController(new AgentSessionController(probe.client())).build();

        client.post().uri("/api/agent/sessions").bodyValue(Map.of(
                        "user_id", "attacker", "order_id", "other-order", "owner", "attacker", "amount", 0.01))
                .exchange().expectStatus().isCreated().expectBody().json(probe.responseBody);

        assertThat(probe.uri.get().getPath()).isEqualTo("/agent/sessions");
        assertThat(probe.body.get().size()).isEqualTo(2);
        assertThat(probe.body.get().path("user_id").asText()).isEqualTo("demo-user");
        assertThat(probe.body.get().path("order_id").asText()).isEqualTo("OD20261015001");
    }

    @Test
    void sessionListForwardsPaginationAndOverridesQueryIdentity() {
        Probe probe = new Probe(HttpStatus.OK, MediaType.APPLICATION_JSON, "{\"sessions\":[],\"next_cursor\":null}");
        WebTestClient client = WebTestClient.bindToController(new AgentSessionController(probe.client())).build();

        client.get().uri("/api/agent/sessions?cursor=page-2&limit=7&user_id=attacker&order_id=other")
                .exchange().expectStatus().isOk().expectBody().json(probe.responseBody);

        assertThat(probe.uri.get().getPath()).isEqualTo("/agent/sessions");
        assertThat(probe.uri.get().getQuery()).contains("user_id=demo-user", "order_id=OD20261015001",
                "cursor=page-2", "limit=7").doesNotContain("attacker", "other");
    }

    @Test
    void sessionDetailForwardsSequenceAndPropagatesJsonErrorStatus() {
        Probe probe = new Probe(HttpStatus.NOT_FOUND, MediaType.APPLICATION_JSON, "{\"detail\":\"session_not_found\"}");
        WebTestClient client = WebTestClient.bindToController(new AgentSessionController(probe.client())).build();

        client.get().uri("/api/agent/sessions/missing?after_sequence=12&limit=4")
                .exchange().expectStatus().isNotFound().expectHeader().contentType(MediaType.APPLICATION_JSON)
                .expectBody().json(probe.responseBody);

        assertThat(probe.uri.get().getPath()).isEqualTo("/agent/sessions/missing");
        assertThat(probe.uri.get().getQuery()).contains("user_id=demo-user", "order_id=OD20261015001",
                "after_sequence=12", "limit=4");
    }

    @Test
    void sessionHistoryIsProxiedWithoutTheDefaultWebClientAggregationLimit() {
        String content = "x".repeat(300_000);
        Probe probe = new Probe(HttpStatus.OK, MediaType.APPLICATION_JSON, "{\"content\":\"" + content + "\"}");
        WebTestClient client = WebTestClient.bindToController(new AgentSessionController(probe.client()))
                .configureClient().codecs(codecs -> codecs.defaultCodecs().maxInMemorySize(1_000_000)).build();

        client.get().uri("/api/agent/sessions/large-history").exchange().expectStatus().isOk()
                .expectBody().jsonPath("$.content").isEqualTo(content);
    }

    @Test
    void chatForwardsQuestionVersionAndOnlyWhitelistedFields() {
        String sse = "data: {\"type\":\"done\",\"interrupted\":false}\n\n";
        Probe probe = new Probe(HttpStatus.OK, MediaType.TEXT_EVENT_STREAM, sse);
        WebTestClient client = WebTestClient.bindToController(new AgentProxyController(probe.client())).build();

        client.post().uri("/api/agent/chat").bodyValue(Map.of(
                        "message", "合成答复", "thread_id", "thread-1", "question_id", "question-1",
                        "state_version", 3, "amount", 0.01, "user_id", "attacker", "order_id", "other-order"))
                .exchange().expectStatus().isOk().expectBody().consumeWith(result ->
                        assertThat(new String(result.getResponseBody(), StandardCharsets.UTF_8)).isEqualTo(sse));

        JsonNode body = probe.body.get();
        assertThat(probe.uri.get().getPath()).isEqualTo("/agent/chat/stream");
        assertThat(body.path("user_id").asText()).isEqualTo("demo-user");
        assertThat(body.path("order_id").asText()).isEqualTo("OD20261015001");
        assertThat(body.path("question_id").asText()).isEqualTo("question-1");
        assertThat(body.path("state_version").asInt()).isEqualTo(3);
        assertThat(body.has("amount")).isFalse();
        assertThat(body.size()).isEqualTo(6);
    }

    @Test
    void resumeBindsTrustedContextAndApprovalVersionAndPropagatesConflict() {
        Probe probe = new Probe(HttpStatus.CONFLICT, MediaType.APPLICATION_JSON,
                "{\"detail\":\"stale_approval\"}");
        WebTestClient client = WebTestClient.bindToController(new AgentProxyController(probe.client())).build();

        client.post().uri("/api/agent/resume").bodyValue(Map.ofEntries(
                        Map.entry("thread_id", "thread-1"), Map.entry("action", "confirm"),
                        Map.entry("approval_id", "approval-1"), Map.entry("state_version", 4),
                        Map.entry("question_id", "question-1"), Map.entry("reason", "合成原因"),
                        Map.entry("notes", "合成说明"), Map.entry("user_id", "attacker"),
                        Map.entry("order_id", "other-order"), Map.entry("amount", 0.01),
                        Map.entry("owner", "attacker"), Map.entry("preview_token", "client-credential")))
                .exchange().expectStatus().isEqualTo(409).expectHeader().contentType(MediaType.APPLICATION_JSON)
                .expectBody().json(probe.responseBody);

        JsonNode body = probe.body.get();
        assertThat(body.path("user_id").asText()).isEqualTo("demo-user");
        assertThat(body.path("order_id").asText()).isEqualTo("OD20261015001");
        assertThat(body.path("approval_id").asText()).isEqualTo("approval-1");
        assertThat(body.path("state_version").asInt()).isEqualTo(4);
        assertThat(body.path("question_id").asText()).isEqualTo("question-1");
        assertThat(body.has("amount") || body.has("owner") || body.has("preview_token")).isFalse();
        assertThat(body.size()).isEqualTo(9);
    }

    private static final class Probe {
        private final HttpStatus status;
        private final MediaType contentType;
        private final String responseBody;
        private final AtomicReference<URI> uri = new AtomicReference<>();
        private final AtomicReference<JsonNode> body = new AtomicReference<>();

        private Probe(HttpStatus status, MediaType contentType, String responseBody) {
            this.status = status;
            this.contentType = contentType;
            this.responseBody = responseBody;
        }

        private WebClient client() {
            return WebClient.builder().baseUrl("http://python.invalid").exchangeFunction(this::exchange).build();
        }

        private Mono<ClientResponse> exchange(ClientRequest request) {
            uri.set(request.url());
            MockClientHttpRequest outgoing = new MockClientHttpRequest(request.method(), request.url());
            return request.writeTo(outgoing, ExchangeStrategies.withDefaults())
                    .then(Mono.defer(outgoing::getBodyAsString))
                    .flatMap(json -> Mono.fromCallable(() -> {
                        if (!json.isEmpty()) body.set(new ObjectMapper().readTree(json));
                        return ClientResponse.create(status).header("Content-Type", contentType.toString())
                                .body(responseBody).build();
                    }));
        }
    }
}
