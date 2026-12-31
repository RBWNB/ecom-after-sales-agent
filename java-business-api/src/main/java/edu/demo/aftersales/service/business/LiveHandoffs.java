package edu.demo.aftersales.service.business;

import edu.demo.aftersales.service.BusinessNumber;
import static org.springframework.http.HttpStatus.*;

import edu.demo.aftersales.entity.PortalAccount;
import edu.demo.aftersales.service.BusinessService;
import edu.demo.aftersales.service.portal.PortalAudit;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;
import org.springframework.web.server.ResponseStatusException;
import reactor.core.publisher.Flux;
import reactor.core.publisher.Sinks;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/02
 * @Description 在单个业务事务内管理接待归属、排队和有序消息，事务提交后通知在线订阅者。
 */
@Service
@ConditionalOnProperty(name = "after-sales.auth.mode", havingValue = "sa-token")
public class LiveHandoffs {
    private final JdbcTemplate jdbc;
    private final Sinks.Many<String> changes = Sinks.many().multicast().directBestEffort();
    private static final String EVENTS =
            "select e.event_id,e.seq,e.sender_role,e.sender_name,e.content,e.created_at,e.client_id,e.event_type,e.resource_id from "
            + "handoff_event e ";
    public LiveHandoffs(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    @org.springframework.beans.factory.annotation.Value("${after-sales.customer-orders.enabled:false}")
    private boolean scoped;

    @org.springframework.beans.factory.annotation.Value("${LIVE_ASSIST_ENABLED:false}")
    private boolean assist;

    public Flux<String> changes() {
        return changes.asFlux();
    }

    private void changed(String id) {
        TransactionSynchronizationManager.registerSynchronization(new TransactionSynchronization() {
            @Override
            public void afterCommit() {
                synchronized (changes) {
                    changes.tryEmitNext(id);
                }
            }
        });
    }

    public Map<String, Object> current(String customer, String thread) {
        return jdbc.queryForList("select * from handoff_session where customer_id=? and active_thread=?", customer, thread)
                .stream()
                .findFirst()
                .orElse(Map.of());
    }

    private void lockCustomer(String customer) {
        jdbc.queryForObject(
                "select customer_id from user_customer where customer_id=? for update", String.class, customer);
    }

    // 按客户串行化按钮重试和同一会话从工单工具发起的申请。
    @Transactional
    public Map<String, Object> button(
            String customer, String order, String thread, UUID request, BusinessService business) {
        lockCustomer(customer);
        var prior = jdbc.queryForList(
                "select thread_id,handoff_id from handoff_request where customer_id=? and request_id=?", customer,
                request.toString());
        if (!prior.isEmpty()) {
            if (!thread.equals(prior.get(0).get("thread_id")))
                throw new ResponseStatusException(CONFLICT);
            return row(prior.get(0).get("handoff_id").toString(), false);
        }
        var active = current(customer, thread);
        if (active.isEmpty()) {
            business.createTicket(Map.of("user_id", customer, "order_id", order, "agent_thread_id", thread,
                    "issue_type", "人工协助", "customer_goal", "转人工", "idempotency_key", "handoff:" + request));
            active = current(customer, thread);
        }
        jdbc.update("insert into handoff_request values(?,?,?,?)", customer, request.toString(), thread,
                active.get("id"));
        PortalAudit.operation(jdbc, null, customer, "REQUEST_HANDOFF", "HANDOFF",
                active.get("id").toString(), thread, null);
        return active;
    }

    public void link(TicketPayloads.Draft draft, String ticket) {
        String thread = draft.agentThreadId();
        if (thread == null || "REGISTER_ONLY".equals(draft.reception())
                || draft.reception() == null && draft.customerGoal().matches(".*(?:不用|不要|无需|不需要)转人工[。！! ]*$"))
            return;
        lockCustomer(draft.customerId());
        var active = current(draft.customerId(), thread);
        String id = active.isEmpty() ? BusinessNumber.next("H") : active.get("id").toString();
        if (active.isEmpty()) {
            if (scoped) {
                int inserted = jdbc.update("insert into handoff_session(id,customer_id,thread_id,status,shop_id) "
                        + "select ?,?,?,'WAITING',o.shop_id from order_main o "
                        + "where o.shop_id is not null and o.customer_id=? and o.order_id=?", id, draft.customerId(), thread,
                        draft.customerId(), draft.orderId());
                if (inserted != 1) throw new ResponseStatusException(CONFLICT, "订单尚未登记店铺");
            } else {
                jdbc.update("insert into handoff_session(id,customer_id,thread_id,status) values(?,?,?,'WAITING')",
                        id, draft.customerId(), thread);
            }
        }
        jdbc.update("insert into handoff_ticket values(?,?) on duplicate key update "
                    + "ticket_id=handoff_ticket.ticket_id",
                id, ticket);
        if (draft.expectedTicketId() != null && !active.isEmpty()) return;
        String text = "COMPLAINT".equals(draft.issueType()) ? "投诉已登记" : "已申请人工服务";
        system(id,
                text + "（" + ticket + "）"
                        + ("ACTIVE".equals(active.get("status")) ? "，由当前坐席继续处理。"
                                                                   : "，正在等待坐席接入。"));
    }

    private Map<String, Object> row(String id, boolean lock) {
        return jdbc.queryForList("select * from handoff_session where id=?" + (lock ? " for update" : ""), id)
                .stream()
                .findFirst()
                .orElseThrow(() -> new ResponseStatusException(NOT_FOUND));
    }

    private static void require(boolean allowed) {
        if (!allowed)
            throw new ResponseStatusException(FORBIDDEN);
    }

    private void participant(PortalAccount actor, Map<String, Object> h) {
        require(("CUSTOMER".equals(actor.role()) && actor.customerId().equals(h.get("customer_id")))
                || ("AGENT".equals(actor.role()) && actor.id().equals(h.get("operator_id"))
                    && (!scoped || jdbc.queryForObject("select count(*) from user_account where account_id=? "
                            + "and enabled and shop_id=?", Integer.class, actor.id(), h.get("shop_id")) == 1)));
    }

    public List<Map<String, Object>> queue(PortalAccount actor) {
        require("AGENT".equals(actor.role()));
        return jdbc.queryForList("""
                select h.id,h.status,h.created_at,h.last_seq,t.ticket_id,t.customer_goal,t.issue_type,
                       c.display_name as customer_name,o.order_id,o.item_name,o.variant,o.quantity,o.photo_key,
                       o.product_id,p.image_asset_id as image_id,cast(o.paid_amount as char) as amount,
                       o.order_status,d.logistics_status,d.last_event_summary,
                       (select e.content from handoff_event e where e.handoff_id=h.id and e.sender_role='CUSTOMER'
                        order by e.seq desc limit 1) as latest_note
                from handoff_session h join handoff_ticket l on l.handoff_id=h.id
                join ticket_main t on t.ticket_id=l.ticket_id
                join user_customer c on c.customer_id=h.customer_id
                left join order_main o on o.order_id=t.order_id and o.customer_id=h.customer_id
                    and (h.shop_id is null or o.shop_id=h.shop_id)
                left join shop_product p on p.product_id=o.product_id and p.shop_id=o.shop_id
                left join order_logistics d on d.order_id=o.order_id
                where (h.status='WAITING' or (h.status='ACTIVE' and h.operator_id=?))
                  and (?=false or h.shop_id=(select shop_id from user_account where account_id=? and enabled))
                order by h.created_at,h.id,t.created_at
                """, actor.id(), scoped, actor.id());
    }

    @Transactional
    public Map<String, Object> transition(PortalAccount actor, String id, String action, BusinessService business) {
        String shop = null;
        if (scoped && "claim".equals(action)) {
            require("AGENT".equals(actor.role()));
            shop = jdbc.queryForObject("select shop_id from user_account where account_id=? and enabled for update",
                    String.class, actor.id());
        }
        var h = row(id, true);
        if (scoped && "claim".equals(action)) require(shop != null && shop.equals(h.get("shop_id")));
        String status = h.get("status").toString();
        String next;
        String text;
        switch (action) {
            case "claim" -> {
                require("AGENT".equals(actor.role()));
                if (status.equals("ACTIVE") && actor.id().equals(h.get("operator_id")))
                    return h;
                if (!status.equals("WAITING"))
                    throw new ResponseStatusException(CONFLICT);
                next = "ACTIVE";
                text = "坐席" + actor.displayName() + "已接入";
                jdbc.update("update handoff_session set operator_id=? where id=?", actor.id(), id);
                for (var ticket :
                        jdbc.queryForList("select t.ticket_id from ticket_main t join handoff_ticket l on "
                                          + "l.ticket_id=t.ticket_id where l.handoff_id=? and t.status='PENDING'",
                                String.class, id)) {
                    business.updateSharedTicket(ticket, "处理中", actor.id());
                }
            }
            case "cancel" -> {
                require("CUSTOMER".equals(actor.role()));
                participant(actor, h);
                if (status.equals("CANCELLED"))
                    return h;
                if (!status.equals("WAITING"))
                    throw new ResponseStatusException(CONFLICT);
                next = "CANCELLED";
                text = "已取消等待，可以继续向 AI 咨询。";
            }
            case "end" -> {
                require("AGENT".equals(actor.role()));
                participant(actor, h);
                if (status.equals("ENDED"))
                    return h;
                if (!status.equals("ACTIVE"))
                    throw new ResponseStatusException(CONFLICT);
                next = "ENDED";
                text = "本次人工服务已结束，可以继续向 AI 咨询。";
            }
            default -> throw new ResponseStatusException(NOT_FOUND);
        }
        jdbc.update("update handoff_session set status=? where id=?", next, id);
        String operation = switch (action) {
            case "claim" -> "CLAIM_HANDOFF";
            case "cancel" -> "CANCEL_HANDOFF";
            default -> "END_HANDOFF";
        };
        PortalAudit.operation(jdbc, actor.id(), h.get("customer_id").toString(), operation,
                "HANDOFF", id, h.get("thread_id").toString(), null);
        system(id, text);
        return row(id, false);
    }

    private void system(String id, String text) {
        append(id, "SYSTEM", "", "系统", null, text);
    }

    private long append(String id, String role, String sender, String name, String client, String content) {
        return append(id, role, sender, name, client, content, "MESSAGE", null);
    }

    public void refundFormEvent(String handoff, String form) {
        append(handoff, "SYSTEM", "", "系统", null, "坐席已发送退款表单。", "REFUND_FORM", form);
    }

    private long append(String id, String role, String sender, String name, String client, String content,
                        String type, String resourceId) {
        jdbc.update("update handoff_session set last_seq=last_seq+1, updated_at=utc_timestamp(6) where id=?", id);
        long seq = jdbc.queryForObject("select last_seq from handoff_session where id=?", Long.class, id);
        jdbc.update(
                "insert into handoff_event(handoff_id,seq,sender_role,sender_id,sender_name,client_id,content,event_type,resource_id) "
                + "values(?,?,?,?,?,?,?,?,?)",
                id, seq, role, sender, name, client, content, type, resourceId);
        changed(id);
        return seq;
    }

    // 人工聊天直接转发原文。仅独立的当前投诉指令触发业务写入，咨询、转述和假设留给坐席处理。
    private static boolean requestsComplaint(String text) {
        String message = text.strip();
        if (message.matches("(?s).*(?:[？?吗么“”‘’「」]|如果|假设|假如|要是|举例|建议|说过|他说|客服说|取消投诉|不要投诉).*"))
            return false;
        return message.matches("(?:(?:快递|包裹|货|物流)(?:我)?(?:还没收到|没收到|没到|一直没到|没更新|一直没更新)[，,。]\\s*)?(?:我要投诉|帮我投诉|我想投诉|请帮我投诉|请帮我登记投诉|登记投诉)[。！!]?");
    }

    // 仅处理排队期间明确指向本次接待的请求。多单、引用、否定或不确定的指代仍交坐席。
    static String waitingAction(String text) {
        String query = text.strip();
        if (query.length() <= 300 && query.matches("(?:请)?(?:给|为)(?:刚才|刚刚)?(?:这|那)张工单补充[：:]\\s*[^？?！!“”「」\\n]+")
                && !query.matches(".*(?i:TK|RF|取消|撤销|别的|另外|另一|如果|假如|不要|不用|吗|别再|不想|[“”「」\"]).*"))
            return query.substring(Math.max(query.indexOf('：'), query.indexOf(':')) + 1).isBlank() ? "" : "supplement";
        if (query.matches("(?:分别)?查(?:一下)?(?:刚才的|本次的)?退款和投诉进度[。？?]?"))
            return "both";
        if (query.matches("(?:我取消的是退款[，,])?(?:现在)?(?:查(?:一下)?)?(?:这张|刚才的)?(?:工单|投诉)(?:受理号|进度|处理到哪(?:一步)?了)[。？?]?"))
            return "ticket";
        return "";
    }

    private void waitingReply(PortalAccount actor, Map<String, Object> room, UUID client, String text,
                              String action, BusinessService business) {
        String id = room.get("id").toString();
        var tickets = jdbc.queryForList("""
                select t.ticket_id,t.order_id,t.issue_type,t.status,t.matter_id
                from handoff_ticket l join ticket_main t using(ticket_id)
                join order_main o on o.order_id=t.order_id and o.customer_id=t.customer_id
                where l.handoff_id=? and t.customer_id=? and t.agent_thread_id=? and o.shop_id=? limit 2
                """, id, actor.customerId(), room.get("thread_id"), room.get("shop_id"));
        if (tickets.size() != 1) return;
        var ticket = tickets.getFirst();
        if (text.contains("投诉") && !"COMPLAINT".equals(ticket.get("issue_type"))) return;
        String ref = ticket.get("ticket_id").toString();
        if ("supplement".equals(action)) {
            if (ticket.get("matter_id") == null || "RESOLVED".equals(ticket.get("status"))) return;
            var request = new java.util.HashMap<String, Object>();
            request.put("user_id", actor.customerId());
            request.put("agent_thread_id", room.get("thread_id"));
            request.put("order_id", ticket.get("order_id"));
            request.put("issue_type", ticket.get("issue_type"));
            request.put("customer_goal", text.strip());
            request.put("idempotency_key", "supplement:" + id + ":" + client);
            request.put("turn_id", client.toString());
            request.put("matter_id", ticket.get("matter_id"));
            request.put("matter_action", "continue");
            request.put("expected_ticket_id", ref);
            request.put("context_snapshot", Map.of("schema_version", 2, "facts", List.of(),
                    "completed_actions", List.of("已登记工单 " + ref), "unresolved_issues", List.of(text.strip()),
                    "next_action", "由坐席核实顾客补充的情况"));
            business.createTicket(request);
            system(id, "已补充到工单 " + ref + "，仍在等待坐席接入。");
            return;
        }
        String answer = "工单 " + ref + "：" + TicketPayloads.displayStatus(ticket.get("status").toString()) + "。";
        if ("both".equals(action)) {
            var rows = jdbc.queryForList("""
                    select refund_id,application_status,review_status from refund_application
                    where customer_id=? and order_id=? and agent_thread_id=? limit 2
                    """, actor.customerId(), ticket.get("order_id"), room.get("thread_id"));
            if (rows.size() == 1 && "PENDING".equals(rows.getFirst().get("application_status"))
                    && (rows.getFirst().get("review_status") == null
                        || "PENDING_REVIEW".equals(rows.getFirst().get("review_status")))) {
                answer += "模拟退款申请 " + rows.getFirst().get("refund_id") + "：待处理。";
            } else {
                answer += "退款进度请在售后进度中核对。";
            }
        }
        system(id, answer);
    }

    @Transactional
    public long send(PortalAccount actor, String id, UUID client, String text, BusinessService business) {
        if ("CUSTOMER".equals(actor.role())) lockCustomer(actor.customerId());
        var h = row(id, true);
        participant(actor, h);
        if (text == null || text.isBlank() || text.length() > 2000)
            throw new ResponseStatusException(BAD_REQUEST);
        var existing = jdbc.queryForList("select seq,content from handoff_event where handoff_id=? and "
                                         + "sender_role=? and sender_id=? and client_id=?",
                id, actor.role(), actor.id(), client.toString());
        if (!existing.isEmpty()) {
            if (!text.equals(existing.get(0).get("content")))
                throw new ResponseStatusException(CONFLICT);
            return ((Number) existing.get(0).get("seq")).longValue();
        }
        if (!List.of("ACTIVE", "WAITING").contains(h.get("status")))
            throw new ResponseStatusException(CONFLICT);
        long seq = append(id, actor.role(), actor.id(), actor.displayName(), client.toString(), text);
        if (scoped && "WAITING".equals(h.get("status")) && "CUSTOMER".equals(actor.role())) {
            String action = waitingAction(text);
            if (!action.isEmpty()) waitingReply(actor, h, client, text, action, business);
        }
        if ("CUSTOMER".equals(actor.role())
                && requestsComplaint(text)) {
            boolean complaint =
                    jdbc.queryForObject("select count(*) from handoff_ticket l join ticket_main t on "
                                        + "l.ticket_id=t.ticket_id where l.handoff_id=? and t.issue_type='COMPLAINT'",
                            Integer.class, id)
                    > 0;
            if (!complaint) {
                var request = new java.util.HashMap<String,Object>(Map.of("user_id", actor.customerId(), "agent_thread_id", h.get("thread_id"),
                        "issue_type", "投诉", "customer_goal", text, "idempotency_key", "complaint:" + client));
                if (scoped) request.put("order_id", jdbc.queryForObject("select t.order_id from handoff_ticket l "
                        + "join ticket_main t using(ticket_id) where l.handoff_id=? and t.order_id is not null limit 1",
                        String.class, id));
                business.createTicket(request);
            }
        }
        return seq;
    }

    @Transactional(readOnly = true)
    public Map<String, Object> page(PortalAccount actor, String id, long after) {
        var h = row(id, false);
        participant(actor, h);
        require(!"AGENT".equals(actor.role()) || "ACTIVE".equals(h.get("status")));
        return Map.of("handoff", h, "assist_enabled", assist && "AGENT".equals(actor.role()), "events",
                jdbc.queryForList(EVENTS + "where e.handoff_id=? and e.seq>? order by e.seq limit 100", id, after));
    }

    /** 只读取最新连续顾客文字。系统接入事件隔开排队历史，避免把上一轮意图继承到新接待。 */
    @Transactional(readOnly = true)
    public Map<String, String> assistText(PortalAccount actor, String id, long seq) {
        var room = requireOperator(actor, id);
        if (!assist || seq <= 0 || ((Number) room.get("last_seq")).longValue() != seq) return null;
        var events = jdbc.queryForList("""
                select e.sender_role,e.event_type,e.content from handoff_event e
                join handoff_event recent on recent.handoff_id=e.handoff_id and recent.seq=?
                where e.handoff_id=? and e.seq<=? and e.created_at>=recent.created_at-interval 15 second
                order by e.seq desc limit 3
                """, seq, id, seq);
        var texts = events.stream().takeWhile(e -> "CUSTOMER".equals(e.get("sender_role"))
                && "MESSAGE".equals(e.get("event_type"))).map(e -> mask((String) e.get("content"))).toList();
        if (texts.isEmpty() || texts.getFirst().isBlank()) return null;
        return Map.of("latest", texts.getFirst(), "previous",
                mask(String.join("\n", texts.subList(1, texts.size()).reversed())));
    }

    static String mask(String text) {
        String safe = text.replaceAll("\\d{7,}|[\\w.+-]+@[\\w.-]+", "[已隐藏]");
        return safe.substring(safe.offsetByCodePoints(safe.length(), -Math.min(600, safe.codePointCount(0, safe.length()))));
    }

    public Map<String, Object> requireOperator(PortalAccount actor, String id) {
        return operatorRoom(actor, id, false);
    }

    Map<String, Object> lockOperator(PortalAccount actor, String id) {
        return operatorRoom(actor, id, true);
    }

    private Map<String, Object> operatorRoom(PortalAccount actor, String id, boolean lock) {
        require("AGENT".equals(actor.role()));
        var handoff = row(id, lock);
        participant(actor, handoff);
        require("ACTIVE".equals(handoff.get("status")));
        return handoff;
    }

    @Transactional(readOnly = true)
    public List<Map<String, Object>> context(PortalAccount actor, String id, MysqlTicketService tickets) {
        var handoff = requireOperator(actor, id);
        var ids = jdbc.queryForList("select ticket_id from handoff_ticket where handoff_id=?", String.class, id);
        var details = tickets.linkedTickets(ids);
        for (var ticket : details) ticket.put("agent_thread_id", handoff.get("thread_id"));
        return details;
    }

    public List<Map<String, Object>> history(String customer, String thread, long after) {
        return jdbc.queryForList(EVENTS
                        + ("join handoff_session h on h.id=e.handoff_id where h.customer_id=? and h.thread_id=? and "
                           + "e.event_id>? order by e.event_id limit 100"),
                customer, thread, after);
    }

    public void requeueDisabled(String operator) {
        for (String id :
                jdbc.queryForList("select id from handoff_session where operator_id=? and status='ACTIVE' for update",
                        String.class, operator)) {
            jdbc.update("update handoff_session set status='WAITING',operator_id=null where id=?", id);
            system(id, "原坐席暂时无法接待，已重新进入人工队列。");
        }
    }

    public boolean protectedThread(String customer, String thread) {
        return jdbc.queryForObject("select count(*) from handoff_session where customer_id=? and thread_id=? and "
                                   + "(active_thread is not null or updated_at>=utc_timestamp(6)-interval 30 day)",
                       Integer.class, customer, thread)
                > 0;
    }

    @Transactional
    public void purge(String customer, String thread) {
        if (protectedThread(customer, thread))
            throw new ResponseStatusException(CONFLICT);
        jdbc.update("""
                update media_chat_attachment set state='DELETE',retry_at=utc_timestamp(6)+interval 10 minute
                where customer_id=? and thread_id=? and state<>'DELETE'
                """, customer, thread);
        for (String table : List.of("handoff_event", "handoff_ticket", "handoff_request")) {
            jdbc.update("delete d from " + table
                            + " d join handoff_session h on h.id=d.handoff_id where h.customer_id=? and h.thread_id=?",
                    customer, thread);
        }
        jdbc.update("delete from handoff_session where customer_id=? and thread_id=?", customer, thread);
    }

    public void requireTicketShop(String operator, String ticket) {
        if (!scoped || operator == null) return;
        var shops = jdbc.queryForList("select shop_id from user_account where account_id=? and enabled for update", operator);
        require(!shops.isEmpty() && jdbc.queryForObject("select count(*) from ticket_main t join order_main d "
                + "on d.order_id=t.order_id where t.ticket_id=? and d.shop_id=?", Integer.class,
                ticket, shops.getFirst().get("shop_id")) == 1);
    }

    public boolean openTicket(String ticket) {
        return jdbc.queryForObject("select count(*) from handoff_ticket l join handoff_session h on "
                                   + "h.id=l.handoff_id where l.ticket_id=? and h.active_thread is not null",
                       Integer.class, ticket)
                > 0;
    }
}
