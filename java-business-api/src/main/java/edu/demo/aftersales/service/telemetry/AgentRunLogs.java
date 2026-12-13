package edu.demo.aftersales.service.telemetry;

import java.time.Duration;
import java.time.Instant;
import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.time.temporal.ChronoUnit;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.TimeUnit;
import java.util.function.Supplier;

import edu.demo.aftersales.config.PortalAccessFilter;
import edu.demo.aftersales.entity.PortalAccount;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.web.server.ResponseStatusException;
import org.springframework.web.server.ServerWebExchange;
import reactor.core.publisher.Flux;
import reactor.core.publisher.Mono;
import reactor.core.scheduler.Scheduler;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/03
 * @Description 将可信账号绑定到 Agent 运行段，独立记录代理连接和后台执行结果。
 */
@Service
@ConditionalOnProperty(name = "after-sales.auth.mode", havingValue = "sa-token")
public class AgentRunLogs {
    private static final Logger LOG = LoggerFactory.getLogger(AgentRunLogs.class);
    private static final Set<String> OUTCOMES = Set.of("IDLE", "WAITING_APPROVAL", "WAITING_USER",
            "INTERRUPTED", "UNKNOWN");
    private final JdbcTemplate jdbc;
    private final Scheduler scheduler;

    public AgentRunLogs(JdbcTemplate jdbc, Scheduler jdbcBlockingScheduler) {
        this.jdbc = jdbc;
        this.scheduler = jdbcBlockingScheduler;
    }

    public <T> Flux<T> track(ServerWebExchange exchange, Map<String, Object> payload, String kind,
                            Supplier<Flux<T>> upstream) {
        PortalAccount actor = exchange.getAttribute(PortalAccessFilter.ACTOR);
        if (actor == null) return Flux.defer(upstream);
        long start = System.nanoTime();
        Mono<String> registration = Mono.fromCallable(() -> {
            String id = UUID.randomUUID().toString();
            jdbc.update("""
                    INSERT INTO log_agent_run (id, account_id, username, customer_id, kind, status, created_at)
                    VALUES (?, ?, ?, ?, ?, 'PENDING', UTC_TIMESTAMP(6))
                    """, id, actor.id(), actor.username(), actor.customerId(), kind);
            return id;
        }).subscribeOn(scheduler);
        return Flux.usingWhen(registration, id -> {
            payload.put("run_id", id);
            return upstream.get();
        }, id -> transport(id, exchange, start, "ENDED"),
                (id, error) -> transport(id, exchange, start,
                        error instanceof ResponseStatusException failure && failure.getStatusCode().is4xxClientError()
                                ? "REJECTED" : "ERROR"),
                id -> transport(id, exchange, start, "DISCONNECTED"));
    }

    private Mono<Void> transport(String id, ServerWebExchange exchange, long start, String signal) {
        long elapsed = TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - start);
        var code = exchange.getResponse().getStatusCode();
        String result = "ENDED".equals(signal) && code != null
                ? code.is4xxClientError() ? "REJECTED" : code.is5xxServerError() ? "ERROR" : signal
                : signal;
        return Mono.fromRunnable(() -> jdbc.update("""
                UPDATE log_agent_run SET transport=?, proxy_ms=CASE WHEN kind='FORM_PREPARE' THEN NULL ELSE ? END,
                    status=CASE WHEN status='PENDING' AND ?='REJECTED' THEN 'REJECTED' ELSE status END
                    WHERE id=?
                """, result, elapsed, result, id)).subscribeOn(scheduler).onErrorResume(error -> {
            LOG.warn("代理运行日志未更新: {}", error.getClass().getSimpleName());
            return Mono.empty();
        }).then();
    }

    public Mono<Void> markFormWithoutRun(Object id, String status) {
        String outcome = switch (status) {
            case "existing_confirmation" -> "EXISTING_CONFIRMATION";
            case "unavailable" -> "NOT_ELIGIBLE";
            default -> null;
        };
        if (id == null || outcome == null) return Mono.empty();
        return Mono.fromRunnable(() -> jdbc.update("""
                UPDATE log_agent_run SET status=?, expected_calls=0
                    WHERE id=? AND kind='FORM_PREPARE' AND status='PENDING' AND turn_id IS NULL
                """, outcome, id)).subscribeOn(scheduler).onErrorResume(error -> {
            LOG.warn("退款表单运行日志未更新: {}", error.getClass().getSimpleName());
            return Mono.empty();
        }).then();
    }

    public void accept(UUID id, Outcome value) {
        if (value == null || value.turn_id() == null || value.started_at() == null
                || !identifier(value.customer_id(), 64) || !identifier(value.thread_id(), 80)
                || value.task_id() != null && !identifier(value.task_id(), 80)
                || !identifier(value.provider(), 48)) {
            throw badReport();
        }
        boolean terminal = value.status() != null;
        if (terminal && (!OUTCOMES.contains(value.status()) || value.finished_at() == null
                || value.finished_at().isBefore(value.started_at()) || value.duration_ms() == null
                || value.duration_ms() < 0 || value.duration_ms() > Duration.ofHours(1).toMillis())
                || value.expected_calls() != null && value.expected_calls() < 0) {
            throw badReport();
        }
        String turn = value.turn_id().toString();
        LocalDateTime started = utc(value.started_at());
        int updated;
        if (terminal) {
            updated = jdbc.update("""
                    UPDATE log_agent_run SET thread_id=?, turn_id=?, task_id=?, provider=?, status=?,
                        started_at=?, finished_at=?, duration_ms=?, expected_calls=?,
                        error_code=CASE WHEN ?='INTERRUPTED' THEN 'EXECUTION_INTERRUPTED' ELSE NULL END
                    WHERE id=? AND customer_id=? AND status='PENDING'
                        AND (turn_id IS NULL OR (turn_id=? AND thread_id=?))
                    """, value.thread_id(), turn, value.task_id(), value.provider(), value.status(),
                    started, utc(value.finished_at()), value.duration_ms(), value.expected_calls(), value.status(),
                    id.toString(), value.customer_id(), turn, value.thread_id());
        } else {
            updated = jdbc.update("""
                    UPDATE log_agent_run SET thread_id=?, turn_id=?, task_id=?, provider=?, started_at=?
                    WHERE id=? AND customer_id=? AND status='PENDING'
                        AND (turn_id IS NULL OR (turn_id=? AND thread_id=?))
                    """, value.thread_id(), turn, value.task_id(), value.provider(), started, id.toString(),
                    value.customer_id(), turn, value.thread_id());
        }
        if (updated == 0) {
            // A retried completion may only replay the same metadata.
            var rows = jdbc.queryForList("""
                    SELECT 1 FROM log_agent_run WHERE id=? AND customer_id=? AND turn_id=? AND thread_id=?
                        AND provider=? AND task_id <=> ? AND started_at=?
                        AND (? IS NULL OR (status=? AND finished_at=? AND duration_ms=? AND expected_calls <=> ?))
                    """, id.toString(), value.customer_id(), turn, value.thread_id(), value.provider(), value.task_id(),
                    started, value.status(), value.status(), value.finished_at() == null ? null : utc(value.finished_at()),
                    value.duration_ms(), value.expected_calls());
            if (rows.isEmpty()) throw new ResponseStatusException(HttpStatus.CONFLICT, "执行日志关联不一致");
        }
    }

    private static boolean identifier(String value, int maxLength) {
        return value != null && value.length() <= maxLength && value.matches("[A-Za-z0-9_.:/-]+");
    }

    private static LocalDateTime utc(Instant time) {
        return LocalDateTime.ofInstant(time.truncatedTo(ChronoUnit.MICROS), ZoneOffset.UTC);
    }

    private static ResponseStatusException badReport() {
        return new ResponseStatusException(HttpStatus.BAD_REQUEST, "执行日志参数无效");
    }

    /** 只接受服务端产生的运行时间、执行状态和关联编号。 */
    public record Outcome(String customer_id, String thread_id, UUID turn_id, String task_id, String provider,
                          Instant started_at, Instant finished_at, Long duration_ms, Integer expected_calls,
                          String status) {}
}
