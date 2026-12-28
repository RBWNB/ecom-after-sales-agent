package edu.demo.aftersales.service.business;

import static org.springframework.http.HttpStatus.BAD_REQUEST;
import static org.springframework.http.HttpStatus.CONFLICT;
import static org.springframework.http.HttpStatus.FORBIDDEN;
import static org.springframework.http.HttpStatus.NOT_FOUND;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import edu.demo.aftersales.entity.PortalAccount;
import edu.demo.aftersales.entity.RefundApplication;
import edu.demo.aftersales.entity.RefundPreview;
import edu.demo.aftersales.mapper.OrderLogisticsMapper;
import edu.demo.aftersales.mapper.SalesOrderMapper;
import edu.demo.aftersales.service.RefundCommand;
import edu.demo.aftersales.service.RefundPolicy;
import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.UUID;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Propagation;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/03
 * @Description 管理退款审核责任、顾客确认版本与裁决，在订单锁下复核规则并保存审核证据。
 */
@Service
@ConditionalOnProperty(name = "after-sales.auth.mode", havingValue = "sa-token")
public class RefundReviews {
    private static final org.slf4j.Logger LOG = org.slf4j.LoggerFactory.getLogger(RefundReviews.class);
    private static final String VIEW = """
            SELECT r.refund_id,r.review_source as source,r.review_status as status,r.reviewer_id,r.review_version as version,r.revision,r.latest_preview_id,r.customer_message,
                   r.customer_id,r.order_id,r.agent_thread_id,r.application_status,v.reason,v.notes,v.amount,
                   v.confirmed,v.preview_id,p.rule_version,p.confirmation_snapshot,r.review_created_at as created_at
            FROM refund_application r
            JOIN refund_revision v ON v.refund_id=r.refund_id AND v.revision=r.revision
            JOIN refund_preview p ON p.preview_id=v.preview_id
            """;
    private static final String LOCK_REVIEW = "select refund_id from refund_application where review_id=? for update";
    private final JdbcTemplate jdbc;
    private final SalesOrderMapper orders;
    private final OrderLogisticsMapper logistics;
    private final OperationReceipts receipts;
    private final ObjectMapper json;

    public RefundReviews(JdbcTemplate jdbc, SalesOrderMapper orders, OrderLogisticsMapper logistics,
                         OperationReceipts receipts, ObjectMapper json) {
        this.jdbc = jdbc;
        this.orders = orders;
        this.logistics = logistics;
        this.receipts = receipts;
        this.json = json;
    }

    @org.springframework.beans.factory.annotation.Value("${after-sales.customer-orders.enabled:false}")
    private boolean scoped;

    private void requireShop(PortalAccount actor, Map<String,Object> review) {
        if (scoped && jdbc.queryForObject("select count(*) from order_main d join user_account p "
                + "on p.shop_id=d.shop_id where d.order_id=? and p.account_id=? and p.enabled",
                Integer.class, review.get("order_id"), actor.id()) != 1) throw new ResponseStatusException(NOT_FOUND);
    }

    @Transactional
    public Map<String,Object> release(PortalAccount actor, String id, long version, UUID request) {
        lockEnabledAgent(actor);
        var review = read(id,true);
        requireShop(actor,review);
        String key = operationKey(actor,request);
        String hash = hash(List.of(id,version));
        String customer = value(review,"customer_id");
        var prior = receipts.find(customer,"RELEASE_REFUND_REVIEW",key,hash);
        if (prior != null) return prior;
        requireReviewer(actor,review);
        requireVersion(review,version);
        if (!isOpen(review)) throw conflict("审核已结束");
        jdbc.update("update refund_application set reviewer_id=null,review_version=review_version+1,latest_preview_id=null where refund_id=?",id);
        record(review,"RELEASE",value(review,"status"),actor.id(),null,null,key);
        var result = Map.<String,Object>of("refund_id",id,"version",version+1);
        receipts.save(customer,"RELEASE_REFUND_REVIEW",key,hash,result);
        return result;
    }

    public List<Map<String, Object>> customerList(PortalAccount actor, String thread, String order) {
        return jdbc.queryForList("""
                select r.refund_id,r.review_status as status,r.review_version as version,r.revision,r.customer_message,r.order_id,v.amount,
                    coalesce(p.reason,v.reason) as reason,coalesce(p.notes,v.notes) as notes
                from refund_application r
                join refund_revision v on v.refund_id=r.refund_id and v.revision=r.revision
                left join refund_preview p on p.preview_id=r.latest_preview_id and r.review_status='NEEDS_INFO'
                where r.customer_id=? and r.order_id=? and (r.agent_thread_id=?
                    or (r.agent_thread_id is null and r.review_source='LEGACY'))
                order by r.review_created_at desc limit 50
                """, customer(actor), order, thread);
    }

    public List<Map<String, Object>> publicHistory(String customer, String thread, long after) {
        return jdbc.queryForList("""
                select h.event_id,h.created_at,a.refund_id,h.to_status,
                       case h.action
                         when 'WITHDRAW' then '顾客已撤销退款申请。'
                         when 'APPROVE' then concat('模拟退款申请审核通过。',coalesce(h.opinion,''))
                         when 'REJECT' then concat('退款申请已驳回。',coalesce(h.opinion,''))
                         when 'REQUEST_INFO' then concat('退款申请待补充资料。',coalesce(h.opinion,''))
                         when 'SUPPLEMENT' then '退款补充资料已提交，等待客服审核。'
                         else '模拟退款申请已提交，等待客服审核。'
                       end as content
                from refund_review_history h join refund_application a on a.refund_id=h.refund_id
                where a.customer_id=? and a.agent_thread_id=? and h.event_id>?
                    and h.action in ('SUBMIT','SUPPLEMENT','WITHDRAW','APPROVE','REJECT','REQUEST_INFO')
                order by h.event_id limit 100
                """, customer, thread, after);
    }

    @Transactional(readOnly = true, isolation = org.springframework.transaction.annotation.Isolation.REPEATABLE_READ)
    public Map<String, Object> detail(PortalAccount actor, String id) {
        Map<String, Object> review = read(id, false);
        requireReviewer(actor, review);
        Map<String, Object> result = new LinkedHashMap<>(review);
        result.remove("latest_preview_id");
        result.remove("preview_id");
        result.remove("customer_id");
        result.remove("agent_thread_id");
        result.put("checks", checks(review, false));
        result.put("tickets", jdbc.queryForList("select ticket_id from refund_ticket where refund_id=?",
                String.class, id));
        result.put("history", jdbc.queryForList("""
                select revision,actor_id,action,from_status,to_status,opinion,check_snapshot,created_at
                from refund_review_history where refund_id=? order by event_id
                """, id));
        result.put("submissions", jdbc.queryForList("""
                select v.revision,v.amount,v.reason,v.notes,v.confirmed,v.created_at,p.confirmation_snapshot
                from refund_revision v join refund_preview p on p.preview_id=v.preview_id
                where v.refund_id=? order by v.revision
                """, id));
        return result;
    }

    @Transactional
    public Map<String, Object> claim(PortalAccount actor, String id, long version, UUID request) {
        lockEnabledAgent(actor);
        var review = read(id, true);
        requireShop(actor, review);
        String key = operationKey(actor, request);
        String hash = hash(List.of(id, version));
        var prior = receipts.find(value(review, "customer_id"), "CLAIM_REFUND_REVIEW", key, hash);
        if (prior != null) {
            requireReviewer(actor, review);
            return prior;
        }
        requireVersion(review, version);
        if (!isOpen(review) || review.get("reviewer_id") != null && !actor.id().equals(review.get("reviewer_id"))) {
            throw conflict("该审核已领取或已结束");
        }
        jdbc.update("update refund_application set reviewer_id=?,review_version=review_version+1 where refund_id=?", actor.id(), id);
        record(review, "CLAIM", value(review, "status"), actor.id(), null, null, key);
        var result = Map.<String, Object>of("refund_id", id, "version", version + 1);
        receipts.save(value(review, "customer_id"), "CLAIM_REFUND_REVIEW", key, hash, result);
        return result;
    }

    @Transactional
    public Map<String, Object> decide(PortalAccount actor, String id, long version, UUID request,
                                      String action, String opinion, String fingerprint) {
        lockEnabledAgent(actor);
        String note = required(opinion, 500, "请填写审核意见或补充要求");
        String status = switch (Objects.toString(action, "")) {
            case "approve" -> "APPROVED";
            case "reject" -> "REJECTED";
            case "request_info" -> "NEEDS_INFO";
            default -> throw new ResponseStatusException(BAD_REQUEST, "未知审核操作");
        };
        var initial = read(id, false);
        // 与原退款提交共用订单锁，之后才锁申请与审核行。
        orders.selectOwnedOrderForUpdate(value(initial, "order_id"), value(initial, "customer_id"));
        var review = read(id, true);
        requireReviewer(actor, review);
        String key = operationKey(actor, request);
        String hash = hash(List.of(id, version, action, note, Objects.toString(fingerprint, "")));
        String customer = value(review, "customer_id");
        var prior = receipts.find(customer, "DECIDE_REFUND_REVIEW", key, hash);
        if (prior != null) return prior;
        requireVersion(review, version);
        if (!"PENDING_REVIEW".equals(review.get("status"))
                && !("REJECTED".equals(status) && "NEEDS_INFO".equals(review.get("status")))) {
            throw conflict("审核状态已变化");
        }
        var checks = checks(review, true);
        if ("APPROVED".equals(status) && (!Boolean.TRUE.equals(checks.get("eligible"))
                || !Objects.equals(fingerprint, checks.get("fingerprint")))) {
            throw conflict("审核依据已变化或条件未通过，请刷新检查");
        }
        jdbc.update("""
                update refund_application set review_status=?,customer_message=?,review_version=review_version+1,latest_preview_id=null
                where refund_id=?
                """, status, note, id);
        if (!"NEEDS_INFO".equals(status)) {
            jdbc.update("update refund_application set application_status=?,updated_at=utc_timestamp(6) where refund_id=?",
                    status, id);
        }
        if ("APPROVED".equals(status)) {
            returnBalance(value(review, "order_id"), customer);
        }
        record(review, action.toUpperCase(java.util.Locale.ROOT), status, actor.id(), note, checks, key);
        notice(review.get("order_id"),review.get("agent_thread_id"),
                "refund-review:" + jdbc.queryForObject("SELECT MAX(event_id) FROM refund_review_history WHERE refund_id=?",Long.class,id),
                switch(status) {
                    case "APPROVED" -> "模拟退款申请审核通过。";
                    case "REJECTED" -> "退款申请已驳回。";
                    default -> "退款申请待补充资料。";
                } + note);
        var result = Map.<String, Object>of("refund_id", id, "status", status, "version", version + 1);
        receipts.save(customer, "DECIDE_REFUND_REVIEW", key, hash, result);
        return result;
    }

    // 已持有订单锁，入账、终止履约、审核记录及幂等回执必须同事务提交。
    private void returnBalance(String order, String customer) {
        var debit = jdbc.queryForObject("select wallet_debit from order_main where order_id=? for update",
                java.math.BigDecimal.class, order);
        if (debit == null) return;
        if (jdbc.update("""
                update order_main set wallet_returned_at=utc_timestamp(6),shipment_due_at=null,
                    order_status='REFUNDED',updated_at=utc_timestamp(6)
                where order_id=? and customer_id=? and wallet_returned_at is null and wallet_debit=paid_amount
                """, order, customer) != 1) throw conflict("模拟扣款与订单不一致或已退回");
        if (jdbc.update("""
                update user_customer set simulated_balance=simulated_balance+?
                where customer_id=? and simulated_balance<=9999999999.99-?
                """, debit, customer, debit) != 1) throw conflict("余额超出范围，审核未提交");
        jdbc.update("""
                update order_logistics set logistics_status='CANCELLED',last_event_at=utc_timestamp(6),
                    updated_at=utc_timestamp(6),last_event_summary='模拟退款已退回余额，配送已终止' where order_id=?
                """, order);
    }

    Map<String, Object> read(String id, boolean lock) {
        if (lock && jdbc.queryForList(LOCK_REVIEW, id).isEmpty()) throw new ResponseStatusException(NOT_FOUND);
        return jdbc.queryForList(VIEW + " where r.refund_id=?" + (lock ? " for update of r" : ""), id)
                .stream().findFirst().orElseThrow(() -> new ResponseStatusException(NOT_FOUND));
    }

    Map<String, Object> checks(Map<String, Object> review, boolean lock) {
        String orderId = value(review, "order_id");
        String customer = value(review, "customer_id");
        var order = lock ? orders.selectOwnedOrderForUpdate(orderId, customer) : orders.selectById(orderId);
        if (order != null && !customer.equals(order.customerId)) order = null;
        var shipment = lock ? logistics.selectByOrderIdForUpdate(orderId) : logistics.selectById(orderId);
        var decision = RefundPolicy.assess(order, shipment, LocalDateTime.now(ZoneOffset.UTC));
        var facts = new LinkedHashMap<String, Object>();
        facts.put("order_status", order == null ? null : order.orderStatus);
        facts.put("paid_amount", order == null ? null : order.paidAmount);
        facts.put("logistics_status", shipment == null ? null : shipment.logisticsStatus);
        facts.put("last_event_at", shipment == null || shipment.lastEventAt == null ? null : shipment.lastEventAt.toString() + "Z");
        facts.put("rule_version", RefundPolicy.RULE_VERSION);
        facts.put("rule", RefundPolicy.RULE_SUMMARY);
        facts.put("decision_code", decision.name());
        facts.put("decision_message", decision.message());
        boolean amountMatches = order != null && order.paidAmount != null
                && order.paidAmount.compareTo((java.math.BigDecimal) review.get("amount")) == 0;
        boolean ruleMatches = RefundPolicy.RULE_VERSION.equals(review.get("rule_version"));
        boolean confirmed = Boolean.TRUE.equals(review.get("confirmed"));
        facts.put("amount_matches", amountMatches);
        facts.put("rule_matches", ruleMatches);
        facts.put("customer_confirmed", confirmed);
        facts.put("eligible", decision == RefundPolicy.Decision.ELIGIBLE && amountMatches && ruleMatches && confirmed);
        facts.put("fingerprint", hash(List.of(review.get("refund_id"), review.get("version"), facts)));
        facts.put("checked_at", java.time.Instant.now().toString());
        return facts;
    }

    @Transactional(propagation = Propagation.MANDATORY)
    public void created(RefundApplication application, String source, String actor) {
        if (jdbc.update("""
                update refund_application set review_source=?,review_status='PENDING_REVIEW',
                    review_version=1,revision=1,review_created_at=utc_timestamp(6)
                where refund_id=? and review_status is null
                """, source, application.refundId) != 1) {
            throw new IllegalStateException("退款申请不存在或已进入审核");
        }
        jdbc.update("insert into refund_revision values(?,1,?,?,?,?,true,?)",
                application.refundId, application.previewId, application.amount, application.reason,
                application.notes, application.createdAt);
        Map<String, Object> review = read(application.refundId, false);
        record(review, "SUBMIT", "PENDING_REVIEW", actor, null, null, application.idempotencyKey);
    }

    void supplemented(Map<String, Object> review, RefundPreview preview, RefundCommand command) {
        String id = value(review, "refund_id");
        long revision = ((Number) review.get("revision")).longValue() + 1;
        jdbc.update("insert into refund_revision values(?,?,?,?,?,?,true,utc_timestamp(6))",
                id, revision, preview.previewId, preview.amountSnapshot, command.reason(), command.notes());
        jdbc.update("""
                update refund_application set review_status='PENDING_REVIEW',revision=?,review_version=review_version+1,
                    customer_message=null,latest_preview_id=null where refund_id=?
                """, revision, id);
        jdbc.update("""
                update refund_application set updated_at=utc_timestamp(6),agent_thread_id=coalesce(agent_thread_id,?)
                where refund_id=?
                """, preview.agentThreadId, id);
        var event = new LinkedHashMap<>(review);
        event.put("revision", revision);
        event.put("agent_thread_id", preview.agentThreadId);
        record(event, "SUPPLEMENT", "PENDING_REVIEW", customerAccount(preview.customerId), null, null, command.key());
    }

    String customerAccount(String customer) {
        return jdbc.queryForList("select account_id from user_account where role='CUSTOMER' and customer_id=?",
                String.class, customer).stream().findFirst().orElse(null);
    }

    Map<String, Object> binding(RefundPreview preview) {
        var bindings = jdbc.queryForList("select form_id,review_id as refund_id from refund_preview where preview_id=? and binding_version is not null", preview.previewId);
        if (bindings.isEmpty()) return Map.of();
        var binding = bindings.getFirst();
        boolean supplement = binding.get("refund_id") != null;
        var target = supplement ? read(value(binding, "refund_id"), true)
                : form(value(binding, "form_id"), preview.customerId, true);
        String expected = supplement ? "NEEDS_INFO" : "OPEN";
        if (!expected.equals(target.get("status")) || !preview.previewId.equals(target.get("latest_preview_id"))) {
            throw conflict("退款表单已更新或撤销，请刷新");
        }
        return target;
    }

    Map<String, Object> form(String id, String customer, boolean lock) {
        return jdbc.queryForList("select * from refund_staff_form where form_id=? and customer_id=?"
                + (lock ? " for update" : ""), id, customer).stream().findFirst()
                .orElseThrow(() -> new ResponseStatusException(NOT_FOUND));
    }

    void attachForm(RefundApplication application) {
        if (application.agentThreadId == null) return;
        for (var form : jdbc.queryForList("""
                select form_id,handoff_id from refund_staff_form where active_order_id=?
                    and customer_id=? and thread_id=? for update
                """, application.orderId, application.customerId, application.agentThreadId)) {
            jdbc.update("""
                    update refund_staff_form set status='SUBMITTED',version=version+1,refund_id=? where form_id=?
                    """, application.refundId, form.get("form_id"));
            for (String ticket : jdbc.queryForList("""
                    select t.ticket_id from handoff_ticket l join ticket_main t on t.ticket_id=l.ticket_id
                    where l.handoff_id=? and t.status<>'RESOLVED'
                    """, String.class, form.get("handoff_id"))) {
                link(application.refundId, ticket);
            }
        }
    }

    boolean rejectedAfter(RefundPreview preview) {
        return !jdbc.queryForList("""
                select refund_id from refund_application where order_id=? and application_status IN ('REJECTED','CANCELLED')
                    and updated_at>=? limit 1 for update
                """, preview.orderId, preview.createdAt).isEmpty();
    }

    public void lockEnabledAgent(PortalAccount actor) {
        requireAgent(actor);
        if (jdbc.queryForList("select account_id from user_account where account_id=? and enabled=true for update",
                actor.id()).isEmpty()) throw new ResponseStatusException(FORBIDDEN);
    }

    void notice(Object order, Object thread, String event, String body) {
        if (thread!=null) jdbc.update("INSERT INTO review_notice(order_id,thread_id,event_key,body) VALUES(?,?,?,?)",
                order,thread,event,body);
    }

    public void releaseDisabled(String operator) {
        jdbc.update("""
                INSERT INTO address_review_history(request_id,revision,action,actor_id)
                SELECT id,review_version+1,'RELEASE',reviewer FROM order_address_request
                WHERE reviewer=? AND status='PENDING' FOR UPDATE
                """,operator);
        jdbc.update("UPDATE order_address_request SET reviewer=NULL,review_version=review_version+1 WHERE reviewer=? AND status='PENDING'",operator);
        for (String id : jdbc.queryForList("""
                select refund_id from refund_application where reviewer_id=? and review_status in ('PENDING_REVIEW','NEEDS_INFO')
                order by refund_id for update
                """, String.class, operator)) {
            var review = read(id, true);
            jdbc.update("update refund_application set reviewer_id=null,review_version=review_version+1,latest_preview_id=null where refund_id=?", id);
            record(review, "RELEASE", value(review, "status"), null, null, null, UUID.randomUUID().toString());
        }
    }

    void record(Map<String, Object> review, String action, String status, String actor, String opinion,
                Map<String, Object> checks, String key) {
        jdbc.update("""
                insert into refund_review_history(refund_id,revision,actor_id,action,from_status,to_status,opinion,check_snapshot)
                values(?,?,?,?,?,?,?,?)
                """, review.get("refund_id"), review.get("revision"), actor, action,
                "SUBMIT".equals(action) ? null : review.get("status"), status, opinion,
                checks == null ? null : encode(checks));
        audit(value(review, "customer_id"), value(review, "agent_thread_id"), actor,
                "REFUND_REVIEW_" + action, "REFUND_APPLICATION", value(review, "refund_id"), key);
    }

    void audit(String customer, String thread, String actor, String action, String type, String id, String key) {
        jdbc.update("""
                insert into log_operation(id,customer_id,operation_type,biz_type,biz_id,result,request_id,
                    agent_thread_id,actor_id,created_at) values(?,?,?,?,?,'SUCCESS',?,?,?,utc_timestamp(6))
                """, UUID.randomUUID().toString(), customer, action, type, id, key, thread, actor);
    }

    /** 调用方在裁决事务退出后记录稳定失败码，不占用成功请求的幂等键。 */
    public void recordDecisionFailure(PortalAccount actor, String refundId, RuntimeException failure) {
        String code = failure instanceof ResponseStatusException response
                ? "HTTP_" + response.getStatusCode().value() : "REVIEW_OPERATION_FAILED";
        try {
            jdbc.update("""
                    insert into log_operation(id,customer_id,actor_id,operation_type,biz_type,biz_id,
                        result,fail_code,created_at)
                    values(?,?,?,'REFUND_REVIEW_DECISION','REFUND_APPLICATION',?,'FAILED',?,utc_timestamp(6))
                    """, UUID.randomUUID().toString(), actor.id(), actor.id(), refundId, code);
        } catch (RuntimeException auditFailure) {
            LOG.warn("退款审核失败审计未写入：{}", auditFailure.getClass().getSimpleName());
        }
    }

    void linkVerified(TicketPayloads.Draft draft, String ticket) {
        if (draft.refundId() == null) return;
        var ids = jdbc.queryForList("""
                select r.refund_id from refund_application r
                where r.review_id=? and r.customer_id=? and r.order_id=? and r.agent_thread_id=?
                """, String.class, draft.refundId(), draft.customerId(), draft.orderId(), draft.agentThreadId());
        if (ids.isEmpty()) throw new IllegalArgumentException("退款申请与工单的归属不一致");
        link(ids.getFirst(), ticket);
    }

    void resolveTicket(String ticket, String actor, String conclusion, String note) {
        boolean open = Boolean.TRUE.equals(jdbc.queryForObject("""
                select exists(select 1 from refund_ticket t join refund_application r on r.refund_id=t.refund_id
                    where t.ticket_id=? and r.review_status in ('PENDING_REVIEW','NEEDS_INFO'))
                    or exists(select 1 from handoff_ticket t join refund_staff_form f on f.handoff_id=t.handoff_id
                        where t.ticket_id=? and f.status='OPEN')
                """, Boolean.class, ticket, ticket));
        if (open) throw new IllegalStateException("请先处理关联的退款表单或审核");
        String safeConclusion = RefundCommand.optional(conclusion, 500);
        if (safeConclusion == null) throw new IllegalArgumentException("请填写工单处理结论");
        if (jdbc.update("""
                update ticket_main set resolved_by=?,conclusion=?,internal_note=?,resolved_at=utc_timestamp(6)
                where ticket_id=? and resolved_at is null
                """, actor, safeConclusion, RefundCommand.optional(note, 500), ticket) != 1) {
            throw new IllegalStateException("工单不存在或已办结");
        }
    }

    Map<String, Object> resolution(String ticket) {
        return jdbc.queryForList("""
                select resolved_by as actor_id,conclusion,internal_note,resolved_at as created_at
                from ticket_main where ticket_id=? and resolved_at is not null
                """, ticket).stream().findFirst().orElse(Map.of());
    }

    void link(String refund, String ticket) {
        jdbc.update("""
                insert into refund_ticket values(?,?)
                on duplicate key update ticket_id=refund_ticket.ticket_id
                """, refund, ticket);
    }

    public boolean protects(String customer, String thread) {
        return Boolean.TRUE.equals(jdbc.queryForObject("""
                select exists(select 1 from refund_application r
                    where r.customer_id=? and r.agent_thread_id=? and r.review_status in ('PENDING_REVIEW','NEEDS_INFO'))
                    or exists(select 1 from refund_staff_form f where f.customer_id=? and f.thread_id=? and f.status='OPEN')
                """, Boolean.class, customer, thread, customer, thread));
    }

    String hash(Object value) { return RefundCommand.sha256(encode(value)); }

    private String encode(Object value) {
        try {
            return json.writeValueAsString(value);
        } catch (JsonProcessingException failure) {
            throw new IllegalStateException("审核证据无法序列化", failure);
        }
    }

    static String operationKey(PortalAccount actor, UUID key) {
        if (key == null) throw new ResponseStatusException(BAD_REQUEST, "缺少操作编号");
        return actor.id() + ":" + key;
    }

    static String customer(PortalAccount actor) {
        if (!"CUSTOMER".equals(actor.role()) || actor.customerId() == null) throw new ResponseStatusException(FORBIDDEN);
        return actor.customerId();
    }

    private static void requireAgent(PortalAccount actor) {
        if (!"AGENT".equals(actor.role())) throw new ResponseStatusException(FORBIDDEN);
    }

    private void requireReviewer(PortalAccount actor, Map<String, Object> review) {
        requireAgent(actor);
        requireShop(actor, review);
        if (!actor.id().equals(review.get("reviewer_id"))) throw new ResponseStatusException(NOT_FOUND);
    }

    static boolean isOpen(Map<String, Object> review) {
        return List.of("PENDING_REVIEW", "NEEDS_INFO").contains(review.get("status"));
    }

    static void requireVersion(Map<String, Object> row, long version) {
        if (((Number) row.get("version")).longValue() != version) throw conflict("记录版本已变化，请刷新");
    }

    static String required(String raw, int limit, String message) {
        String result = RefundCommand.optional(raw, limit);
        if (result == null) throw new ResponseStatusException(BAD_REQUEST, message);
        return result;
    }

    static String value(Map<String, Object> row, String key) { return (String) row.get(key); }

    static ResponseStatusException conflict(String message) { return new ResponseStatusException(CONFLICT, message); }
}
