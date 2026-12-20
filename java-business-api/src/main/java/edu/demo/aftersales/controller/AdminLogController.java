package edu.demo.aftersales.controller;

import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import com.fasterxml.jackson.databind.JsonNode;
import edu.demo.aftersales.config.PortalAccessFilter;
import edu.demo.aftersales.entity.PortalAccount;
import edu.demo.aftersales.service.portal.AdminLogs;
import edu.demo.aftersales.service.telemetry.AgentRunLogs;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.HttpStatus;
import org.springframework.util.MultiValueMap;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestAttribute;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.ResponseStatus;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.reactive.function.client.WebClient;
import org.springframework.web.server.ResponseStatusException;
import reactor.core.publisher.Mono;
import reactor.core.scheduler.Scheduler;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/03
 * @Description 提供管理员专用日志查询和受服务凭据保护的运行状态上报入口。
 */
@RestController
@ConditionalOnProperty(name = "after-sales.auth.mode", havingValue = "sa-token")
public class AdminLogController {
    private final AdminLogs logs;
    private final AgentRunLogs runs;
    private final Scheduler scheduler;
    private final WebClient agent;

    public AdminLogController(AdminLogs logs, AgentRunLogs runs, Scheduler jdbcBlockingScheduler, WebClient agentWebClient) {
        this.logs = logs;
        this.runs = runs;
        this.scheduler = jdbcBlockingScheduler;
        this.agent = agentWebClient;
    }

    @GetMapping("/api/admin/logs/{category}")
    public Mono<Map<String, Object>> list(@PathVariable String category, @RequestParam MultiValueMap<String, String> filters) {
        var result = Mono.fromCallable(() -> logs.page(category, filters)).subscribeOn(scheduler);
        if (!"agent-runs".equals(category)) return result;
        // 只发送本页的关联键。Agent 不可用时仍可查看 MySQL 运行记录。
        return result.flatMap(page -> {
            var keys = new ArrayList<Map<String, Object>>();
            if (page.get("items") instanceof List<?> items) {
                for (var item : items) {
                    if (item instanceof Map<?, ?> row && row.get("thread_id") != null
                            && row.get("turn_id") != null && row.get("customer_id") != null) {
                        keys.add(Map.of("id", row.get("id"), "thread_id", row.get("thread_id"),
                                "turn_id", row.get("turn_id"), "customer_id", row.get("customer_id")));
                    }
                }
            }
            if (keys.isEmpty()) return Mono.just(page);
            return agent.post().uri("/internal/admin/run-summaries").bodyValue(keys).retrieve()
                    .bodyToMono(JsonNode.class).timeout(Duration.ofSeconds(2))
                    .map(traces -> Map.of("items", page.get("items"), "has_more", page.get("has_more"), "traces", traces))
                    .defaultIfEmpty(page).onErrorReturn(page);
        });
    }

    @GetMapping("/api/admin/logs/{category}/summary")
    public Mono<Map<String, Object>> summary(@PathVariable String category, @RequestParam MultiValueMap<String, String> filters) {
        return Mono.fromCallable(() -> logs.summary(category, filters)).subscribeOn(scheduler);
    }

    @GetMapping("/api/admin/logs/{category}/{id}")
    public Mono<Map<String, Object>> detail(@PathVariable String category, @PathVariable UUID id,
                                            @RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor) {
        return Mono.fromCallable(() -> logs.detail(actor, category, id)).subscribeOn(scheduler);
    }

    @GetMapping("/api/admin/logs/agent-runs/{id}/calls")
    public Mono<Map<String, Object>> runCalls(@PathVariable UUID id, @RequestParam(defaultValue = "0") int offset,
                                              @RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor) {
        return Mono.fromCallable(() -> logs.runCalls(actor, id, offset)).subscribeOn(scheduler);
    }

    @GetMapping("/api/admin/logs/agent-runs/{id}/events")
    public Mono<JsonNode> timeline(@PathVariable UUID id, @RequestParam(defaultValue = "0") long after_sequence,
                                   @RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor) {
        if (after_sequence < 0) throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "事件分页位置无效");
        return Mono.fromCallable(() -> logs.runForTimeline(id)).subscribeOn(scheduler).flatMap(run -> {
            if (run.get("turn_id") == null || run.get("thread_id") == null) {
                return Mono.error(new ResponseStatusException(HttpStatus.NOT_FOUND, "执行过程未记录"));
            }
            return agent.get().uri(uri -> uri.path("/internal/admin/sessions/{thread}/run-events")
                        .queryParam("user_id", run.get("customer_id")).queryParam("turn_id", run.get("turn_id"))
                        .queryParam("after_sequence", after_sequence).build(run.get("thread_id")))
                    .retrieve().onStatus(status -> status.isError(),
                            response -> Mono.just(new ResponseStatusException(response.statusCode().value() == 404
                                    ? HttpStatus.NOT_FOUND : HttpStatus.BAD_GATEWAY, "执行过程暂不可查看")))
                    .bodyToMono(JsonNode.class).flatMap(page ->
                            Mono.fromCallable(() -> {
                                logs.auditTimeline(actor, id, run);
                                return page;
                            }).subscribeOn(scheduler));
        });
    }

    @PostMapping("/internal/telemetry/agent-runs/{id}")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public Mono<Void> outcome(@PathVariable UUID id, @RequestBody AgentRunLogs.Outcome outcome) {
        return Mono.fromRunnable(() -> runs.accept(id, outcome)).subscribeOn(scheduler).then();
    }
}
