package edu.demo.aftersales.service.business;

import java.util.List;
import java.util.Map;
import java.util.concurrent.locks.LockSupport;
import java.util.stream.Collectors;

import com.baomidou.mybatisplus.core.conditions.query.QueryWrapper;
import com.fasterxml.jackson.databind.ObjectMapper;
import edu.demo.aftersales.entity.ServiceTicket;
import edu.demo.aftersales.entity.TicketSupplement;
import edu.demo.aftersales.mapper.ServiceTicketMapper;
import edu.demo.aftersales.mapper.TicketMatterMapper;
import edu.demo.aftersales.mapper.TicketSupplementMapper;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.context.annotation.Profile;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.dao.PessimisticLockingFailureException;
import org.springframework.stereotype.Service;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 处理 MySQL 工单请求、回执重放和确定回滚后的并发重试，投影坐席详情与会话事项。
 */
@Service
@Profile("business-mysql")
public class MysqlTicketService {
    @org.springframework.beans.factory.annotation.Autowired(required = false)
    private RefundReviews reviews;
    private static final Logger LOGGER = LoggerFactory.getLogger(MysqlTicketService.class);
    private static final int MAX_CREATE_ATTEMPTS = 5;
    static final String DEMO_CUSTOMER_ID = TicketPayloads.CUSTOMER_ID;

    private final ServiceTicketMapper ticketMapper;
    private final MysqlTicketTransaction transaction;
    private final FailedBusinessAudit failedAudit;
    private final TicketMatterMapper matterMapper;
    private final TicketSupplementMapper supplementMapper;
    private final OperationReceipts receipts;
    private final TicketPayloads payloads;

    public MysqlTicketService(ServiceTicketMapper ticketMapper, MysqlTicketTransaction transaction,
                              FailedBusinessAudit failedAudit, ObjectMapper objectMapper,
                              TicketMatterMapper matterMapper, TicketSupplementMapper supplementMapper,
                              OperationReceipts receipts) {
        this.ticketMapper = ticketMapper;
        this.transaction = transaction;
        this.failedAudit = failedAudit;
        this.matterMapper = matterMapper;
        this.supplementMapper = supplementMapper;
        this.receipts = receipts;
        this.payloads = new TicketPayloads(objectMapper);
    }

    public Map<String, Object> createTicket(Map<String, Object> request) {
        return createTicket(request, null);
    }

    Map<String, Object> createTicket(Map<String, Object> request, String customerId) {
        try {
            TicketPayloads.Draft draft = customerId == null ? payloads.draft(request) : payloads.draft(request, customerId);
            Map<String, Object> result = createWithRetry(draft);
            if (draft.matterId() != null) return result;
            // 历史调用保留完整工单投影；新事项调用只返回安全的操作回执。
            ServiceTicket ticket = ticketMapper.selectById((String) result.get("ticket_id"));
            return payloads.view(ticket, List.of());
        } catch (RuntimeException failure) {
            String orderId = requestField(request, "order_id");
            recordFailure(customerId, "CREATE_TICKET", orderId == null ? "SERVICE_TICKET" : "SALES_ORDER",
                    orderId, requestField(request, "agent_thread_id"), failure);
            throw failure;
        }
    }

    private Map<String, Object> createWithRetry(TicketPayloads.Draft draft) {
        RuntimeException lastConflict = null;
        for (int attempt = 0; attempt < MAX_CREATE_ATTEMPTS; attempt++) {
            Map<String, Object> replay = receipts.find(draft.customerId(), TicketPayloads.OPERATION,
                    draft.idempotencyKey(), draft.requestHash());
            if (replay != null) return replay;
            try {
                return transaction.record(draft);
            } catch (DuplicateKeyException | PessimisticLockingFailureException race) {
                // 事务代理已确定回滚。后续尝试保留原幂等键和固定请求。
                lastConflict = race;
                if (attempt + 1 < MAX_CREATE_ATTEMPTS) LockSupport.parkNanos((attempt + 1L) * 20_000_000L);
            }
        }
        Map<String, Object> replay = receipts.find(draft.customerId(), TicketPayloads.OPERATION,
                draft.idempotencyKey(), draft.requestHash());
        if (replay != null) return replay;
        throw new IllegalStateException("工单创建发生并发冲突，请稍后重试", lastConflict);
    }

    public Map<String, Object> ticketContext(Map<String, Object> request) {
        return currentMatters(DEMO_CUSTOMER_ID, TicketPayloads.contextThread(request));
    }

    Map<String, Object> ticketContext(Map<String, Object> request, String customerId) {
        return currentMatters(customerId, TicketPayloads.threadId(request));
    }

    private Map<String, Object> currentMatters(String customerId, String threadId) {
        List<Map<String, Object>> matters = matterMapper.selectCurrentTickets(customerId, threadId)
                .stream().map(ticket -> TicketPayloads.matterSummary(ticket, ticket.customerGoal)).toList();
        return Map.of("ok", true, "matters", matters);
    }

    public List<Map<String, Object>> listTickets() {
        return listTickets(false, null);
    }

    public List<Map<String, Object>> listSharedTickets(String operator) {
        return listTickets(true, operator);
    }

    @org.springframework.beans.factory.annotation.Value("${after-sales.customer-orders.enabled:false}")
    private boolean scoped;

    private List<Map<String, Object>> listTickets(boolean shared, String operator) {
        return listTickets(shared, operator, null);
    }

    /** 复用坐席列表的店铺过滤，在数据库内限定单张工单。 */
    public Map<String, Object> assistanceTicket(String operator, String ticketId) {
        return listTickets(true, operator, ticketId).stream().findFirst()
                .orElseThrow(java.util.NoSuchElementException::new);
    }

    private List<Map<String, Object>> listTickets(boolean shared, String operator, String ticketId) {
        List<ServiceTicket> tickets = ticketMapper.selectList(new QueryWrapper<ServiceTicket>()
                .eq(ticketId != null, "ticket_id", ticketId)
                .apply(shared && scoped, "exists(select 1 from sales_order d join portal_account p "
                        + "on p.shop_id=d.shop_id where d.order_id=service_ticket.order_id and p.enabled and p.account_id={0})", operator)
                .eq(!shared, "customer_id", DEMO_CUSTOMER_ID).orderByDesc("created_at", "ticket_id"));
        List<String> ids = tickets.stream().filter(ticket -> ticket.matterId != null)
                .map(ticket -> ticket.ticketId).toList();
        Map<String, List<TicketSupplement>> supplements = ids.isEmpty() ? Map.of()
                : supplementMapper.selectList(new QueryWrapper<TicketSupplement>()
                        .in("ticket_id", ids).orderByAsc("created_at", "supplement_id"))
                        .stream().collect(Collectors.groupingBy(item -> item.ticketId));
        return tickets.stream().map(ticket -> view(ticket, supplements.getOrDefault(ticket.ticketId, List.of()), shared))
                .toList();
    }

    /** 只读取本次接待关联的工单及补充记录。 */
    List<Map<String, Object>> linkedTickets(List<String> ids) {
        if (ids.isEmpty()) return List.of();
        var supplements = supplementMapper.selectList(new QueryWrapper<TicketSupplement>()
                .in("ticket_id", ids).orderByAsc("created_at", "supplement_id"))
                .stream().collect(Collectors.groupingBy(item -> item.ticketId));
        return ticketMapper.selectList(new QueryWrapper<ServiceTicket>().in("ticket_id", ids)
                .orderByAsc("created_at", "ticket_id")).stream()
                .map(ticket -> payloads.view(ticket, supplements.getOrDefault(ticket.ticketId, List.of()))).toList();
    }

    public Map<String, Object> updateTicketStatus(String ticketId, String nextStatus) {
        return updateTicketStatus(ticketId, nextStatus, null);
    }

    public Map<String, Object> updateTicketStatus(String ticketId, String nextStatus, String operatorId) {
        return updateTicketStatus(ticketId, nextStatus, operatorId, null, null);
    }

    public Map<String, Object> updateTicketStatus(String ticketId, String nextStatus, String operatorId,
                                                   String conclusion, String note) {
        ServiceTicket ticket;
        try {
            if (ticketId == null || ticketId.isBlank()) throw new IllegalArgumentException("缺少工单编号");
            ticket = transaction.advanceStatus(ticketId, TicketPayloads.statusCode(nextStatus), operatorId, conclusion, note);
        } catch (RuntimeException failure) {
            recordFailure(operatorId, "UPDATE_TICKET_STATUS", "SERVICE_TICKET", ticketId, null, failure);
            throw failure;
        }
        List<TicketSupplement> supplements = ticket.matterId == null ? List.of()
                : supplementMapper.selectList(new QueryWrapper<TicketSupplement>()
                        .eq("ticket_id", ticket.ticketId).orderByAsc("created_at", "supplement_id"));
        return view(ticket, supplements, operatorId != null);
    }

    private Map<String, Object> view(ServiceTicket ticket, List<TicketSupplement> supplements, boolean staff) {
        var result = payloads.view(ticket, supplements);
        if (staff && reviews != null && "RESOLVED".equals(ticket.status)) {
            result.put("resolution", reviews.resolution(ticket.ticketId));
        }
        return result;
    }

    private void recordFailure(String actorId, String operation, String type, String id, String thread, RuntimeException failure) {
        try {
            if (actorId == null) {
                failedAudit.record(operation, type, id, thread, failure);
            } else if (reviews != null && "UPDATE_TICKET_STATUS".equals(operation)) {
                failedAudit.recordForPortalAccount(actorId, null, operation, type, id, thread, failure);
            } else {
                failedAudit.recordForActor(actorId, operation, type, id, thread, failure);
            }
        } catch (RuntimeException auditFailure) {
            LOGGER.warn("工单失败审计未写入：{}", auditFailure.getClass().getSimpleName());
        }
    }

    private static String requestField(Map<String, Object> request, String name) {
        Object value = request == null ? null : request.get(name);
        return value instanceof String text ? text : null;
    }
}
