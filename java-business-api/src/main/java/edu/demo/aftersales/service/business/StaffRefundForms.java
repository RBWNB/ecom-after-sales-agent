package edu.demo.aftersales.service.business;

import edu.demo.aftersales.service.BusinessNumber;
import static edu.demo.aftersales.service.business.RefundReviews.conflict;
import static edu.demo.aftersales.service.business.RefundReviews.customer;
import static edu.demo.aftersales.service.business.RefundReviews.operationKey;
import static edu.demo.aftersales.service.business.RefundReviews.required;
import static edu.demo.aftersales.service.business.RefundReviews.requireVersion;
import static edu.demo.aftersales.service.business.RefundReviews.value;
import static org.springframework.http.HttpStatus.NOT_FOUND;

import edu.demo.aftersales.entity.PortalAccount;
import edu.demo.aftersales.mapper.OrderLogisticsMapper;
import edu.demo.aftersales.mapper.SalesOrderMapper;
import edu.demo.aftersales.service.RefundCommand;
import edu.demo.aftersales.service.RefundPolicy;
import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/03
 * @Description 持久保存人工表单并绑定顾客短期预检，最终提交沿用退款事务。
 */
@Service
@ConditionalOnProperty(name = "after-sales.auth.mode", havingValue = "sa-token")
public class StaffRefundForms {
    private final JdbcTemplate jdbc;
    private final LiveHandoffs handoffs;
    private final RefundReviews reviews;
    private final MysqlRefundTransaction refunds;
    private final OperationReceipts receipts;
    private final SalesOrderMapper orders;
    private final OrderLogisticsMapper logistics;

    public StaffRefundForms(JdbcTemplate jdbc, LiveHandoffs handoffs, RefundReviews reviews,
                            MysqlRefundTransaction refunds, OperationReceipts receipts,
                            SalesOrderMapper orders, OrderLogisticsMapper logistics) {
        this.jdbc = jdbc;
        this.handoffs = handoffs;
        this.reviews = reviews;
        this.refunds = refunds;
        this.receipts = receipts;
        this.orders = orders;
        this.logistics = logistics;
    }

    @Transactional
    public Map<String, Object> send(PortalAccount actor, String handoff, UUID request) {
        reviews.lockEnabledAgent(actor);
        var room = handoffs.requireOperator(actor, handoff);
        String owner = value(room, "customer_id");
        String thread = value(room, "thread_id");
        String order = orderFor(room, owner);
        var owned = orders.selectOwnedOrderForUpdate(order, owner);
        String key = operationKey(actor, request);
        String hash = reviews.hash(List.of(handoff, order));
        handoffs.lockOperator(actor, handoff);
        var prior = receipts.find(owner, "SEND_REFUND_FORM", key, hash);
        if (prior != null) return prior;
        var decision = RefundPolicy.assess(owned, logistics.selectById(order), LocalDateTime.now(ZoneOffset.UTC));
        if (decision != RefundPolicy.Decision.ELIGIBLE) throw conflict(decision.message());
        if (!jdbc.queryForList("select refund_id from refund_application where pending_order_id=? for update", order).isEmpty()) {
            throw conflict("该订单已有在办或已通过的退款申请");
        }
        var open = jdbc.queryForList("select * from staff_refund_form where active_order_id=? for update", order);
        String id;
        if (!open.isEmpty()) {
            var form = open.getFirst();
            if (!thread.equals(form.get("thread_id"))) throw conflict("请在原会话继续填写此订单的退款表单");
            id = value(form, "form_id");
        } else {
            id = BusinessNumber.next("F");
            jdbc.update("""
                    insert into staff_refund_form(form_id,handoff_id,customer_id,order_id,thread_id,sender_id)
                    values(?,?,?,?,?,?)
                    """, id, handoff, owner, order, thread, actor.id());
            handoffs.refundFormEvent(handoff, id);
            reviews.audit(owner, thread, actor.id(), "SEND_REFUND_FORM", "REFUND_FORM", id, key);
        }
        var result = Map.<String, Object>of("form_id", id);
        receipts.save(owner, "SEND_REFUND_FORM", key, hash, result);
        return result;
    }

    public List<Map<String, Object>> listing(PortalAccount actor, String thread, String order) {
        return jdbc.queryForList("""
                select f.form_id,f.order_id,f.status,f.version,f.refund_id,f.created_at,p.reason,p.notes
                from staff_refund_form f left join refund_preview p on p.preview_id=f.latest_preview_id and f.status='OPEN'
                where f.customer_id=? and f.thread_id=? and f.order_id=? order by f.created_at desc limit 50
                """, customer(actor), thread, order);
    }

    @Transactional
    public Map<String, Object> cancel(PortalAccount actor, String order, String id, long version, UUID request) {
        var form = reviews.form(id, customer(actor), true);
        if (!order.equals(form.get("order_id"))) throw new ResponseStatusException(NOT_FOUND);
        return cancelLocked(actor, form, version, request);
    }

    @Transactional
    public Map<String, Object> withdraw(PortalAccount actor, String handoff, String id, long version, UUID request) {
        reviews.lockEnabledAgent(actor);
        var room = handoffs.lockOperator(actor, handoff);
        var form = reviews.form(id, value(room, "customer_id"), true);
        if (!room.get("thread_id").equals(form.get("thread_id"))) throw new ResponseStatusException(NOT_FOUND);
        return cancelLocked(actor, form, version, request);
    }

    private Map<String, Object> cancelLocked(PortalAccount actor, Map<String, Object> form, long version, UUID request) {
        String id = value(form, "form_id");
        String owner = value(form, "customer_id");
        String key = operationKey(actor, request);
        String hash = reviews.hash(List.of(id, version));
        var prior = receipts.find(owner, "CANCEL_REFUND_FORM", key, hash);
        if (prior != null) return prior;
        requireVersion(form, version);
        if (!"OPEN".equals(form.get("status"))) throw conflict("该表单已处理");
        jdbc.update("update staff_refund_form set status='CANCELLED',version=version+1,latest_preview_id=null where form_id=?", id);
        reviews.audit(owner, value(form, "thread_id"), actor.id(), "CANCEL_REFUND_FORM", "REFUND_FORM", id, key);
        var result = Map.<String, Object>of("form_id", id, "status", "CANCELLED");
        receipts.save(owner, "CANCEL_REFUND_FORM", key, hash, result);
        return result;
    }

    public List<Map<String, Object>> staffListing(PortalAccount actor, String handoff) {
        var room = handoffs.requireOperator(actor, handoff);
        return jdbc.queryForList("""
                select form_id,order_id,status,version from staff_refund_form
                where customer_id=? and thread_id=? and status='OPEN'
                """, room.get("customer_id"), room.get("thread_id"));
    }

    @Transactional(readOnly = true)
    public Map<String, Object> facts(PortalAccount actor, String handoff) {
        var room = handoffs.requireOperator(actor, handoff);
        String owner = value(room, "customer_id");
        String orderId = orderFor(room, owner);
        var order = orders.selectOwnedOrder(orderId, owner);
        var shipment = logistics.selectById(orderId);
        var now = LocalDateTime.now(ZoneOffset.UTC);
        var decision = RefundPolicy.assess(order, shipment, now);
        if (order == null) throw new ResponseStatusException(NOT_FOUND);
        handoffs.requireOperator(actor, handoff);
        var result = new java.util.LinkedHashMap<>(RefundPolicy.snapshot(order, shipment, now, decision));
        result.put("order_id", orderId);
        result.put("item", order.itemName);
        result.put("decision_message", decision.message());
        return result;
    }

    /** 接待关联的工单确定订单。旧版无订单工单仅在顾客确有唯一订单时兼容。 */
    private String orderFor(Map<String, Object> room, String owner) {
        var linked = jdbc.queryForList("""
                select distinct t.order_id from live_handoff_ticket l join service_ticket t using(ticket_id)
                where l.handoff_id=? and t.customer_id=? and t.order_id is not null limit 2
                """, String.class, room.get("id"), owner);
        if (linked.isEmpty() && room.get("shop_id") == null) {
            linked = jdbc.queryForList("select order_id from sales_order where customer_id=? limit 2",
                    String.class, owner);
        }
        if (linked.size() != 1) throw conflict("无法确定本次接待的订单");
        String order = linked.getFirst();
        if (room.get("shop_id") != null && jdbc.queryForList(
                "select order_id from sales_order where order_id=? and shop_id=?",
                String.class, order, room.get("shop_id")).isEmpty()) throw new ResponseStatusException(NOT_FOUND);
        return order;
    }

    /** Agent 在会话锁中调用，短期凭据仅经内部响应返回。 */
    @Transactional
    public Map<String, Object> prepare(String owner, String thread, String order, String id,
                                       boolean revision, long version, String reason, String notes) {
        if (orders.selectOwnedOrderForUpdate(order, owner) == null) throw new ResponseStatusException(NOT_FOUND);
        var row = revision ? reviews.read(id, true) : reviews.form(id, owner, true);
        String threadKey = revision ? "agent_thread_id" : "thread_id";
        boolean unboundHistorical = revision && "LEGACY".equals(row.get("source")) && row.get(threadKey) == null;
        if (!owner.equals(row.get("customer_id")) || (!thread.equals(row.get(threadKey)) && !unboundHistorical)
                || !order.equals(row.get("order_id"))) {
            throw new ResponseStatusException(NOT_FOUND);
        }
        requireVersion(row, version);
        if (!(revision ? "NEEDS_INFO" : "OPEN").equals(row.get("status"))) throw conflict("表单状态已变化");
        var result = refunds.previewForReview(owner, order, required(reason, 60, "请填写退款原因"),
                RefundCommand.bounded(notes, "", 200), thread, null, revision ? id : null);
        if (Boolean.TRUE.equals(result.get("eligible"))) {
            Object preview = result.get("preview_id");
            if (jdbc.update("""
                    update refund_preview set form_id=?,review_id=?,binding_version=?
                    where preview_id=? and binding_version is null
                    """, revision ? null : id, revision ? id : null, version, preview) != 1) {
                throw new IllegalStateException("退款预检不存在或已绑定");
            }
            jdbc.update(revision
                    ? "update refund_application set latest_preview_id=? where refund_id=?"
                    : "update staff_refund_form set latest_preview_id=? where form_id=?", preview, id);
        }
        return result;
    }
}
