package edu.demo.aftersales.controller;

import java.time.Duration;
import java.util.List;
import java.util.Map;
import java.util.NoSuchElementException;

import edu.demo.aftersales.config.PortalAccessFilter;
import edu.demo.aftersales.entity.PortalAccount;
import edu.demo.aftersales.service.business.MysqlTicketService;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Profile;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.reactive.function.client.WebClient;
import org.springframework.web.server.ResponseStatusException;
import reactor.core.publisher.Mono;
import reactor.core.scheduler.Scheduler;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/13
 * @Description 坐席按需生成只读工单草稿，生成前后在 JDBC 线程核对所属店铺和工单快照。
 */
@RestController
@Profile("business-mysql")
@ConditionalOnProperty(name = "after-sales.auth.mode", havingValue = "sa-token")
public class TicketDraftController {
    private final MysqlTicketService tickets;
    private final WebClient agent;
    private final Scheduler jdbc;

    public TicketDraftController(MysqlTicketService tickets, WebClient agentWebClient, Scheduler jdbcBlockingScheduler) {
        this.tickets = tickets;
        agent = agentWebClient;
        jdbc = jdbcBlockingScheduler;
    }

    /** 仅返回待核对文本，不带状态操作或审批字段。 */
    public record Draft(String provider, String conclusion, String note) {}

    @PostMapping("/api/tickets/{id}/draft")
    public Mono<Draft> draft(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
                             @PathVariable String id, @RequestParam String updated) {
        if (!"AGENT".equals(actor.role())) throw new ResponseStatusException(HttpStatus.FORBIDDEN);
        return read(actor, id).flatMap(ticket -> {
            if (!"处理中".equals(ticket.get("status")) || !updated.equals(ticket.get("updated_at"))) {
                return Mono.error(new ResponseStatusException(HttpStatus.CONFLICT));
            }
            return agent.post().uri("/internal/tickets/draft").bodyValue(context(ticket))
                    .retrieve().bodyToMono(Draft.class).switchIfEmpty(Mono.error(new IllegalStateException()))
                    .timeout(Duration.ofSeconds(30))
                    .onErrorMap(e -> new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE))
                    .flatMap(result -> read(actor, id).map(current -> {
                        if (!current.equals(ticket)) throw new ResponseStatusException(HttpStatus.CONFLICT);
                        return result;
                    }));
        });
    }

    private Mono<Map<String, Object>> read(PortalAccount actor, String id) {
        return Mono.fromCallable(() -> tickets.assistanceTicket(actor.id(), id)).subscribeOn(jdbc)
                .onErrorMap(NoSuchElementException.class, e -> new ResponseStatusException(HttpStatus.NOT_FOUND));
    }

    // 不转发账号、内部备注、完整对话或图片。只取最近一次补充诉求。
    static Map<String, String> context(Map<String, Object> ticket) {
        var data = new java.util.LinkedHashMap<String, String>();
        for (String key : List.of("customer_goal", "facts", "completed_actions", "unresolved_issues", "next_action")) {
            if (ticket.get(key) instanceof String text) data.put(key, text);
        }
        if (ticket.get("supplements") instanceof List<?> rows && !rows.isEmpty()
                && rows.getLast() instanceof Map<?, ?> last && last.get("customer_goal") instanceof String goal) {
            data.put("supplement", goal);
        }
        return data;
    }
}
