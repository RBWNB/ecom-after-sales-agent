package edu.demo.aftersales.service.portal;

import java.sql.Timestamp;
import java.time.Instant;
import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.time.temporal.ChronoUnit;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;

import edu.demo.aftersales.entity.PortalAccount;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.util.MultiValueMap;
import org.springframework.web.server.ResponseStatusException;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/03
 * @Description 在 MySQL 中按受限字段查询审计及运行数据，并对敏感详情查阅留痕。
 */
@Service
@ConditionalOnProperty(name = "after-sales.auth.mode", havingValue = "sa-token")
public class AdminLogs {
    private static final String RUN_METRICS = """
            SELECT turn_id, agent_thread_id, COUNT(*) call_count, SUM(status='SUCCESS') successful_calls,
                   SUM(input_tokens) input_tokens, SUM(output_tokens) output_tokens,
                   SUM(input_tokens IS NULL OR (output_tokens IS NULL
                       AND call_type NOT IN ('QUERY_EMBEDDING','INDEX_EMBEDDING'))) unknown_usage
            FROM log_llm_call WHERE turn_id IS NOT NULL AND call_type<>'INDEX_EMBEDDING' GROUP BY turn_id, agent_thread_id
            """;
    private final JdbcTemplate jdbc;

    public AdminLogs(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    public Map<String, Object> page(String category, MultiValueMap<String, String> params) {
        Query query = filter(Source.from(category), params);
        int limit = number(params, "limit", 20, 1, 100);
        int offset = number(params, "offset", 0, 0, 1_000_000);
        List<Object> args = new ArrayList<>(query.args());
        args.add(limit + 1);
        args.add(offset);
        var rows = rows(query.sql() + " ORDER BY logged_at DESC, id DESC LIMIT ? OFFSET ?", args.toArray());
        return Map.of("items", rows.stream().limit(limit).toList(), "has_more", rows.size() > limit);
    }

    public Map<String, Object> summary(String category, MultiValueMap<String, String> params) {
        Source source = Source.from(category);
        Query query = filter(source, params);
        String aggregate = switch (source) {
            case RUNS -> """
                    COUNT(*) AS total, COALESCE(SUM(result='IDLE'),0) AS successes,
                    COALESCE(SUM(result IN ('REJECTED','INTERRUPTED','FAILED','ERROR')),0) AS failures,
                    COALESCE(SUM(call_count),0) AS call_count,
                    COALESCE(SUM(successful_calls),0) AS successful_calls,
                    SUM(input_tokens) AS input_tokens, SUM(output_tokens) AS output_tokens,
                    COALESCE(SUM(unknown_usage),0) AS unknown_usage,
                    COALESCE(SUM(log_state NOT IN ('MATCHED','NO_CALLS')),0) AS unresolved_runs
                    """;
            case CALLS -> """
                    COUNT(*) AS total, COUNT(*) AS call_count, COALESCE(SUM(result='SUCCESS'),0) AS successful_calls,
                    SUM(input_tokens) AS input_tokens, SUM(output_tokens) AS output_tokens,
                    COALESCE(SUM(unknown_usage),0) AS unknown_usage
                    """;
            default -> "COUNT(*) AS total, COALESCE(SUM(result='FAILED'),0) AS failures";
        };
        return jdbc.queryForMap("SELECT " + aggregate + " FROM (" + query.sql() + ") filtered", query.args().toArray());
    }

    public Map<String, Object> detail(PortalAccount actor, String category, UUID id) {
        Source source = Source.from(category);
        Map<String, Object> row = find(source, id);
        auditRead(actor, source, id, row);
        return row;
    }

    public Map<String, Object> runForTimeline(UUID id) {
        return find(Source.RUNS, id);
    }

    public void auditTimeline(PortalAccount actor, UUID id, Map<String, Object> row) {
        auditRead(actor, Source.RUNS, id, row);
    }

    public Map<String, Object> runCalls(PortalAccount actor, UUID id, int offset) {
        if (offset < 0 || offset > 1_000_000) throw invalid();
        var run = find(Source.RUNS, id);
        var calls = run.get("turn_id") == null ? List.<Map<String, Object>>of()
                : rows("SELECT * FROM (" + Source.CALLS.select + """
                        ) entries WHERE run_id=? ORDER BY logged_at DESC, id DESC LIMIT 21 OFFSET ?
                        """, id.toString(), offset);
        auditRead(actor, Source.RUNS, id, run);
        return Map.of("items", calls.stream().limit(20).toList(), "has_more", calls.size() > 20);
    }

    private void auditRead(PortalAccount actor, Source source, UUID id, Map<String, Object> row) {
        PortalAudit.operation(jdbc, actor.id(), (String) row.get("customer_id"), "READ_LOG_DETAIL",
                source.auditModule, id.toString(), (String) row.get("thread_id"), null);
    }

    private Map<String, Object> find(Source source, UUID id) {
        return rows("SELECT * FROM (" + source.select + ") entries WHERE id=?", id.toString())
                .stream().findFirst().orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "记录不存在"));
    }

    private List<Map<String, Object>> rows(String sql, Object... args) {
        var result = jdbc.queryForList(sql, args);
        for (var row : result) {
            row.replaceAll((column, value) -> {
                if (value instanceof Timestamp timestamp) return timestamp.toInstant().toString();
                if (value instanceof LocalDateTime time) return time.toInstant(ZoneOffset.UTC).toString();
                return value;
            });
        }
        return result;
    }

    private static Query filter(Source source, MultiValueMap<String, String> params) {
        var sql = new StringBuilder("SELECT * FROM (" + source.select + ") entries WHERE logged_at >= ? AND logged_at < ?");
        var args = new ArrayList<Object>();
        Instant to = time(params, "to", Instant.now());
        Instant from = time(params, "from", to.minus(7, ChronoUnit.DAYS));
        if (!from.isBefore(to) || from.isBefore(Instant.parse("2000-01-01T00:00:00Z"))
                || to.isAfter(Instant.parse("2101-01-01T00:00:00Z"))) throw invalid();
        args.add(LocalDateTime.ofInstant(from, ZoneOffset.UTC));
        args.add(LocalDateTime.ofInstant(to, ZoneOffset.UTC));
        for (var entry : params.entrySet()) {
            String key = entry.getKey();
            String value = parameter(params, key);
            if (Set.of("from", "to", "offset", "limit").contains(key)) continue;
            if (!source.filters.contains(key)) throw invalid();
            if (value == null) continue;
            if (source == Source.RUNS && "model_name".equals(key)) {
                sql.append("""
                         AND EXISTS (SELECT 1 FROM log_llm_call filter_call
                            WHERE filter_call.turn_id=entries.turn_id AND filter_call.agent_thread_id=entries.thread_id
                            AND filter_call.model_name=?)
                        """);
            } else {
                sql.append(" AND ").append(key).append("=?");
            }
            args.add(value);
        }
        return new Query(sql.toString(), args);
    }

    private static String parameter(MultiValueMap<String, String> params, String key) {
        List<String> values = params.get(key);
        if (values == null) return null;
        if (values.size() != 1 || values.getFirst().length() > 128) throw invalid();
        String value = values.getFirst().strip();
        if (value.chars().anyMatch(Character::isISOControl)) throw invalid();
        return value.isEmpty() ? null : value;
    }

    private static Instant time(MultiValueMap<String, String> params, String key, Instant fallback) {
        String value = parameter(params, key);
        try {
            return value == null ? fallback : Instant.parse(value);
        } catch (java.time.format.DateTimeParseException failure) {
            throw invalid();
        }
    }

    private static int number(MultiValueMap<String, String> params, String key, int fallback, int min, int max) {
        String value = parameter(params, key);
        try {
            int number = value == null ? fallback : Integer.parseInt(value);
            if (number < min || number > max) throw invalid();
            return number;
        } catch (NumberFormatException failure) {
            throw invalid();
        }
    }

    private static ResponseStatusException invalid() {
        return new ResponseStatusException(HttpStatus.BAD_REQUEST, "日志筛选参数无效");
    }

    /** 固定查询投影和允许使用的筛选列，使用绑定参数处理用户输入。 */
    private enum Source {
        LOGINS("logins", "LOGIN_LOG", Set.of("username", "role", "action", "result"), """
                SELECT id, account_id, username, role, action, result, fail_code, ip_address, browser, user_agent,
                       created_at AS logged_at FROM log_login
                """),
        OPERATIONS("operations", "OPERATION_LOG", Set.of("username", "role", "module", "result", "biz_id", "thread_id"), """
                SELECT o.id, o.customer_id, actor.account_id, actor.username, o.actor_id,
                    CASE WHEN o.operation_type = 'EXPIRE_REFUND_PREVIEW' AND o.actor_id IS NULL
                         THEN 'SYSTEM' ELSE actor.role END AS role,
                    o.biz_type AS module, o.operation_type AS action, o.biz_id,
                    o.result, o.request_id, o.agent_thread_id AS thread_id, o.fail_code, o.created_at AS logged_at
                FROM log_operation o
                LEFT JOIN user_account actor ON actor.account_id=CASE
                    WHEN o.actor_id IS NOT NULL THEN o.actor_id
                    ELSE (SELECT p.account_id FROM user_account p
                          WHERE p.customer_id=o.customer_id AND p.created_at<=o.created_at
                            AND o.operation_type IN ('QUERY_ORDER','QUERY_LOGISTICS','PREVIEW_REFUND','CANCEL_REFUND_PREVIEW',
                                'INVALIDATE_REFUND_PREVIEW','SUBMIT_REFUND','REFUND_ALREADY_EXISTS','REQUEST_HANDOFF',
                                'CREATE_TICKET','CREATE_FOLLOW_UP_TICKET','REUSE_TICKET')) END
                """),
        RUNS("agent-runs", "AGENT_RUN_LOG", Set.of("username", "thread_id", "result", "model_name", "kind"), """
                SELECT r.id, r.account_id, r.username, r.customer_id, r.kind, r.thread_id, r.turn_id, r.task_id, r.provider,
                    CASE WHEN r.status='PENDING' THEN
                       CASE WHEN r.transport IS NOT NULL OR r.created_at<UTC_TIMESTAMP(6)-INTERVAL 2 MINUTE
                            THEN 'UNKNOWN' ELSE 'PENDING' END
                       ELSE r.status END AS result,
                    r.transport,r.error_code,r.created_at AS logged_at,r.started_at,r.finished_at,r.duration_ms,r.proxy_ms,
                    r.expected_calls, COALESCE(m.call_count,0) AS call_count, m.successful_calls,
                    m.input_tokens,m.output_tokens, COALESCE(m.unknown_usage,0) AS unknown_usage,
                    CASE WHEN r.expected_calls IS NULL THEN 'UNKNOWN'
                         WHEN r.expected_calls=0 AND m.call_count IS NULL THEN 'NO_CALLS'
                         WHEN r.expected_calls=m.call_count THEN 'MATCHED' ELSE 'INCOMPLETE' END AS log_state
                FROM log_agent_run r LEFT JOIN (
                """ + RUN_METRICS + ") m ON m.turn_id=r.turn_id AND m.agent_thread_id=r.thread_id"),
        CALLS("model-calls", "MODEL_CALL_LOG", Set.of("username", "thread_id", "result", "model_name", "call_type"), """
                SELECT c.id,c.call_id,c.agent_thread_id AS thread_id,c.turn_id,c.node_name,c.provider,c.model_name,
                    c.call_type,c.input_tokens,c.output_tokens,c.duration_ms,c.status AS result,c.error_code,
                    c.started_at AS logged_at,c.finished_at,r.id AS run_id,r.customer_id,r.username,
                    CASE WHEN c.call_type='INDEX_EMBEDDING' THEN 'SYSTEM'
                         WHEN r.id IS NULL THEN 'UNLINKED' ELSE 'CHAT' END AS source,
                    (c.input_tokens IS NULL OR (c.output_tokens IS NULL AND
                        c.call_type NOT IN ('QUERY_EMBEDDING','INDEX_EMBEDDING'))) AS unknown_usage
                FROM log_llm_call c LEFT JOIN log_agent_run r
                    ON r.turn_id=c.turn_id AND r.thread_id=c.agent_thread_id AND c.call_type<>'INDEX_EMBEDDING'
                """);

        private final String path;
        private final String auditModule;
        private final Set<String> filters;
        private final String select;

        Source(String path, String auditModule, Set<String> filters, String select) {
            this.path = path;
            this.auditModule = auditModule;
            this.filters = filters;
            this.select = select;
        }

        private static Source from(String path) {
            for (Source source : values()) {
                if (source.path.equals(path)) return source;
            }
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, "日志分类不存在");
        }
    }

    private record Query(String sql, List<Object> args) {}
}
