package edu.demo.aftersales.config;

import edu.demo.aftersales.service.BusinessNumber;
import com.fasterxml.jackson.databind.ObjectMapper;
import edu.demo.aftersales.entity.PortalAccount;
import edu.demo.aftersales.service.BusinessService;
import edu.demo.aftersales.service.business.LiveHandoffs;
import edu.demo.aftersales.service.portal.PortalAccounts;
import java.time.Duration;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicLong;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.http.HttpStatus;
import org.springframework.web.reactive.handler.SimpleUrlHandlerMapping;
import org.springframework.web.reactive.socket.CloseStatus;
import org.springframework.web.reactive.socket.WebSocketHandler;
import org.springframework.web.reactive.socket.WebSocketSession;
import org.springframework.web.server.ResponseStatusException;
import org.springframework.web.util.UriComponentsBuilder;
import reactor.core.publisher.Flux;
import reactor.core.publisher.Mono;
import reactor.core.publisher.Sinks;
import reactor.core.scheduler.Scheduler;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/02
 * @Description 认证同源接待连接，按持久游标推送消息；每次读写都复核登录态与参与人。
 */
@Configuration
@ConditionalOnProperty(name = "after-sales.auth.mode", havingValue = "sa-token")
public class HandoffSocket implements WebSocketHandler {
    private final LiveHandoffs store;
    private final PortalAccounts accounts;
    private final BusinessService business;
    private final ObjectMapper json;
    private final Scheduler scheduler;
    public HandoffSocket(LiveHandoffs store, PortalAccounts accounts, BusinessService business, ObjectMapper json,
            Scheduler jdbcBlockingScheduler) {
        this.store = store;
        this.accounts = accounts;
        this.business = business;
        this.json = json;
        this.scheduler = jdbcBlockingScheduler;
    }
    @Bean
    public SimpleUrlHandlerMapping handoffMapping() {
        return new SimpleUrlHandlerMapping(Map.of("/api/handoffs/ws", this), -1);
    }
    private PortalAccount actor(String token) {
        PortalAccount actor = accounts.authenticate(token);
        if (actor == null)
            throw new ResponseStatusException(HttpStatus.UNAUTHORIZED);
        return actor;
    }
    @Override
    public Mono<Void> handle(WebSocketSession session) {
        var info = session.getHandshakeInfo();
        String origin = info.getHeaders().getOrigin();
        var uri = info.getUri();
        if (origin == null
                || !origin.equals(
                        ("wss".equals(uri.getScheme()) || "https".equals(uri.getScheme()) ? "https://" : "http://")
                        + uri.getRawAuthority()))
            return session.close(CloseStatus.POLICY_VIOLATION);
        // HandshakeInfo.cookies is populated only for explicitly selected upgrade cookies in some WebFlux versions.
        String header = info.getHeaders().getFirst("Cookie");
        var match = java.util.regex.Pattern.compile("(?:^|;\\s*)after_sales_session=([A-Za-z0-9]{64})(?:;|$)")
                            .matcher(header == null ? "" : header);
        if (!match.find())
            return session.close(CloseStatus.POLICY_VIOLATION);
        String token = match.group(1);
        var query = UriComponentsBuilder.fromUri(uri).build().getQueryParams();
        String id = query.getFirst("id");
        long initial;
        try {
            if (id != null && !BusinessNumber.matches(id,"H")) return session.close(CloseStatus.BAD_DATA);
            initial = Long.parseLong(query.getFirst("after") == null ? "0" : query.getFirst("after"));
        } catch (IllegalArgumentException error) {
            return session.close(CloseStatus.BAD_DATA);
        }
        AtomicLong cursor = new AtomicLong(Math.max(0, initial));
        Sinks.Many<Map<String, Object>> replies =
                Sinks.many().unicast().onBackpressureBuffer(new java.util.concurrent.ArrayBlockingQueue<>(64));
        // 提交通知降低延迟，周期检查覆盖订阅竞态、最后一条未推送和登录过期。
        var wake = Flux.merge(store.changes().filter(change -> id == null || id.equals(change)),
                               Flux.interval(Duration.ZERO, Duration.ofSeconds(3)).map(tick -> "tick"))
                           .onBackpressureLatest();
        var connection = new java.util.concurrent.atomic.AtomicReference<String>();
        var updates = wake.concatMap(signal
                -> Mono.fromCallable(() -> {
                           PortalAccount current = actor(token);
                           if (PortalAccounts.AGENT.equals(current.role())) connection.set(current.loginId());
                           if (id == null)
                               return Map.<String, Object>of("queue", store.queue(current));
                           var page = store.page(current, id, cursor.get());
                           @SuppressWarnings("unchecked") var events = (List<Map<String, Object>>) page.get("events");
                           if (!events.isEmpty())
                               cursor.set(((Number) events.getLast().get("seq")).longValue());
                           return page;
                       })
                        .subscribeOn(scheduler),
                1);
        var receive = session.receive()
                              .map(frame -> frame.getPayloadAsText())
                              .concatMap(raw
                                      -> Mono.fromCallable(() -> {
                                                 PortalAccount current = actor(token);
                                                 if (id == null || raw.length() > 12000)
                                                     throw new IllegalArgumentException();
                                                 var body = json.readTree(raw);
                                                 UUID client = UUID.fromString(body.path("client_id").asText());
                                                 long seq = store.send(
                                                         current, id, client, body.path("content").asText(), business);
                                                 if (replies.tryEmitNext(Map.of("ack", client, "seq", seq)).isFailure())
                                                     throw new IllegalStateException();
                                                 return seq;
                                             })
                                              .subscribeOn(scheduler),
                                      1)
                              .then();
        var packets = Flux.merge(updates, replies.asFlux()).takeUntil(payload ->
                payload.get("handoff") instanceof Map<?, ?> room
                        && List.of("ENDED", "CANCELLED").contains(room.get("status"))
                        && cursor.get() >= ((Number) room.get("last_seq")).longValue());
        var send = session.send(packets.map(payload -> {
            try {
                return session.textMessage(json.writeValueAsString(payload));
            } catch (com.fasterxml.jackson.core.JsonProcessingException error) {
                throw new IllegalStateException(error);
            }
        }));
        return Mono.firstWithSignal(send, receive)
                .doOnSubscribe(subscription -> accounts.connected(connection))
                .doFinally(signal -> accounts.disconnected(connection))
                .onErrorResume(error -> session.close(CloseStatus.POLICY_VIOLATION));
    }
}
