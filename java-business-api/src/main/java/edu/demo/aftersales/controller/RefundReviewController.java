package edu.demo.aftersales.controller;

import com.fasterxml.jackson.databind.JsonNode;
import edu.demo.aftersales.config.PortalAccessFilter;
import edu.demo.aftersales.entity.PortalAccount;
import edu.demo.aftersales.service.business.RefundReviews;
import edu.demo.aftersales.service.business.StaffRefundForms;
import edu.demo.aftersales.service.telemetry.AgentRunLogs;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.Callable;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestAttribute;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.reactive.function.client.WebClient;
import org.springframework.web.server.ResponseStatusException;
import org.springframework.web.server.ServerWebExchange;
import reactor.core.publisher.Mono;
import reactor.core.scheduler.Scheduler;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/03
 * @Description 分隔顾客表单命令、坐席审核与 Agent 内部预检，公开接口不返回预检凭据。
 */
@RestController
@ConditionalOnProperty(name = "after-sales.auth.mode", havingValue = "sa-token")
public class RefundReviewController {
    private final RefundReviews reviews;
    private final StaffRefundForms forms;
    private final WebClient agent;
    private final Scheduler scheduler;
    private final AgentRunLogs runs;

    public RefundReviewController(RefundReviews reviews, StaffRefundForms forms, WebClient agentWebClient,
                                  Scheduler jdbcBlockingScheduler, AgentRunLogs runs) {
        this.reviews = reviews;
        this.forms = forms;
        this.agent = agentWebClient;
        this.scheduler = jdbcBlockingScheduler;
        this.runs = runs;
    }

    @PostMapping("/api/staff/refund-forms/handoffs/{id}")
    public Mono<Map<String, Object>> send(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
                                          @PathVariable String id, @RequestBody SendForm operation) {
        return db(() -> forms.send(actor, id, operation.request_id(), operation.source_seq(), operation.source_order()));
    }

    @GetMapping("/api/staff/refund-forms/handoffs/{id}")
    public Mono<List<Map<String, Object>>> staffForms(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
                                                       @PathVariable String id) {
        return db(() -> forms.staffListing(actor, id));
    }

    @GetMapping("/api/staff/refund-forms/handoffs/{id}/facts")
    public Mono<Map<String, Object>> handoffFacts(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
                                                   @PathVariable String id) {
        return db(() -> forms.facts(actor, id));
    }

    @PostMapping("/api/staff/refund-forms/handoffs/{id}/{form}/withdraw")
    public Mono<Map<String, Object>> withdraw(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
            @PathVariable String id, @PathVariable String form, @RequestBody Operation operation) {
        return db(() -> forms.withdraw(actor, id, form, operation.version(), operation.request_id()));
    }

    @GetMapping("/api/refund-forms")
    public Mono<Map<String, Object>> forms(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
                                           @RequestParam String thread_id, ServerWebExchange exchange) {
        String order = PortalAccessFilter.customer(exchange).orderId();
        return db(() -> Map.of("forms", forms.listing(actor, thread_id, order), "reviews", reviews.customerList(actor, thread_id, order)));
    }

    @PostMapping("/api/refund-forms/{id}/cancel")
    public Mono<Map<String, Object>> cancel(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
                                            @PathVariable String id, @RequestBody Operation operation, ServerWebExchange exchange) {
        String order = PortalAccessFilter.customer(exchange).orderId();
        return db(() -> forms.cancel(actor, order, id, operation.version(), operation.request_id()));
    }

    @PostMapping("/api/refund-forms/{id}/prepare")
    public Mono<JsonNode> prepare(@PathVariable String id, @RequestBody Prepare request, ServerWebExchange exchange) {
        var scope = PortalAccessFilter.customer(exchange);
        var payload = new LinkedHashMap<String, Object>();
        payload.put("user_id", scope.userId());
        payload.put("order_id", scope.orderId());
        payload.put("thread_id", request.thread_id());
        payload.put("resource_id", id);
        payload.put("revision", request.revision());
        payload.put("version", request.version());
        payload.put("reason", request.reason());
        payload.put("notes", request.notes());
        return runs.track(exchange, payload, "FORM_PREPARE", () -> agent.post().uri("/agent/refund-forms/prepare").bodyValue(payload).retrieve()
                .onStatus(status -> status.isError(),
                        response -> Mono.just(new ResponseStatusException(response.statusCode(), "暂时无法准备退款确认，请刷新核对")))
                .bodyToMono(JsonNode.class)
                .flatMap(result -> runs.markFormWithoutRun(payload.get("run_id"), result.path("status").asText())
                        .thenReturn(result)).flux()).singleOrEmpty();
    }

    @PostMapping("/internal/handoffs/refund-prepare")
    public Mono<Map<String, Object>> internalPrepare(@RequestParam String customer, @RequestParam String thread,
            @RequestParam String orderId, @RequestParam String id, @RequestParam boolean revision,
            @RequestParam long version, @RequestBody Draft draft) {
        return db(() -> forms.prepare(customer, thread, orderId, id, revision, version, draft.reason(), draft.notes()));
    }

    @GetMapping("/api/staff/refund-reviews")
    public Mono<List<Map<String, Object>>> queue(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
                                                 @RequestParam(required = false) String before) {
        return db(() -> reviews.queue(actor, before));
    }

    @GetMapping("/api/staff/refund-reviews/{id}")
    public Mono<Map<String, Object>> detail(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
                                            @PathVariable String id) {
        return db(() -> reviews.detail(actor, id));
    }

    @PostMapping("/api/staff/refund-reviews/{id}/claim")
    public Mono<Map<String, Object>> claim(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
                                           @PathVariable String id, @RequestBody Operation operation) {
        return db(() -> reviews.claim(actor, id, operation.version(), operation.request_id()));
    }

    @PostMapping("/api/staff/refund-reviews/{id}/decisions")
    public Mono<Map<String, Object>> decide(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor,
                                            @PathVariable String id, @RequestBody Decision decision) {
        return db(() -> {
            try {
                return reviews.decide(actor, id, decision.version(), decision.request_id(),
                        decision.action(), decision.opinion(), decision.fingerprint());
            } catch (RuntimeException failure) {
                reviews.recordDecisionFailure(actor, id, failure);
                throw failure;
            }
        });
    }

    @PostMapping("/api/staff/refund-reviews/{id}/assistance")
    public Mono<JsonNode> assistance(@RequestAttribute(PortalAccessFilter.ACTOR) PortalAccount actor, @PathVariable String id) {
        return detail(actor, id).flatMap(review -> {
            var input = Map.of("refund_id", id, "version", review.get("version"),
                    "revision", review.get("revision"), "checks", review.get("checks"));
            return agent.post().uri("/internal/refund-review/assistance").bodyValue(input).retrieve().bodyToMono(JsonNode.class)
                    .onErrorMap(error -> new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "辅助建议暂不可用"))
                    .flatMap(response -> detail(actor, id).map(current -> {
                        if (!java.util.Objects.equals(current.get("version"), review.get("version"))
                                || !java.util.Objects.equals(((Map<?, ?>) current.get("checks")).get("fingerprint"),
                                    ((Map<?, ?>) review.get("checks")).get("fingerprint"))) {
                            throw new ResponseStatusException(HttpStatus.CONFLICT, "审核依据已变化，请刷新");
                        }
                        return response;
                    }));
        });
    }

    @ExceptionHandler(ResponseStatusException.class)
    ResponseEntity<Map<String, Object>> domainError(ResponseStatusException failure) {
        return ResponseEntity.status(failure.getStatusCode()).body(Map.of("message",
                failure.getReason() == null ? "当前请求不可执行" : failure.getReason()));
    }

    @ExceptionHandler(IllegalArgumentException.class)
    ResponseEntity<Map<String, Object>> invalid(IllegalArgumentException failure) {
        return ResponseEntity.badRequest().body(Map.of("message", "请检查输入资料"));
    }

    @ExceptionHandler(IllegalStateException.class)
    ResponseEntity<Map<String, Object>> conflict(IllegalStateException failure) {
        return ResponseEntity.status(HttpStatus.CONFLICT).body(Map.of("message", "操作状态或编号已变化，请刷新"));
    }

    private <T> Mono<T> db(Callable<T> work) { return Mono.fromCallable(work).subscribeOn(scheduler); }

    /** 快捷发送携带来源，手动发单保留旧协议。 */
    public record SendForm(UUID request_id, Long source_seq, String source_order) {}

    /** 客户与坐席的持久操作编号及预期版本。 */
    public record Operation(long version, UUID request_id) {}
    /** 顾客请求预检时携带会话、资源版本与可编辑文本。 */
    public record Prepare(String thread_id, boolean revision, long version, String reason, String notes) {}
    /** 内部预检正文不接收金额。 */
    public record Draft(String reason, String notes) {}
    /** 裁决须绑定申请版本，批准还绑定本次规则核验指纹。 */
    public record Decision(long version, UUID request_id, String action, String opinion, String fingerprint) {}
}
