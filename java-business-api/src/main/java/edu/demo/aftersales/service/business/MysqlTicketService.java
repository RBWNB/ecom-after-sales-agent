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
        try {
            TicketPayloads.Draft draft = payloads.draft(request);
            Map<String, Object> result = createWithRetry(draft);
            if (draft.matterId() != null) return result;
            // 历史调用保留完整工单投影；新事项调用只返回安全的操作回执。
            ServiceTicket ticket = ticketMapper.selectById((String) result.get("ticket_id"));
            return payloads.view(ticket, List.of());
        } catch (RuntimeException failure) {
            String orderId = requestField(request, "order_id");
            recordFailure("CREATE_TICKET", orderId == null ? "SERVICE_TICKET" : "SALES_ORDER",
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
        String threadId = TicketPayloads.contextThread(request);
        List<Map<String, Object>> matters = matterMapper.selectCurrentTickets(DEMO_CUSTOMER_ID, threadId)
                .stream().map(ticket -> TicketPayloads.matterSummary(ticket, ticket.customerGoal)).toList();
        return Map.of("ok", true, "matters", matters);
    }

    public List<Map<String, Object>> listTickets() {
        List<ServiceTicket> tickets = ticketMapper.selectList(new QueryWrapper<ServiceTicket>()
                .eq("customer_id", DEMO_CUSTOMER_ID).orderByDesc("created_at", "ticket_id"));
        List<String> ids = tickets.stream().filter(ticket -> ticket.matterId != null)
                .map(ticket -> ticket.ticketId).toList();
        Map<String, List<TicketSupplement>> supplements = ids.isEmpty() ? Map.of()
                : supplementMapper.selectList(new QueryWrapper<TicketSupplement>()
                        .in("ticket_id", ids).orderByAsc("created_at", "supplement_id"))
                        .stream().collect(Collectors.groupingBy(item -> item.ticketId));
        return tickets.stream().map(ticket -> payloads.view(ticket,
                supplements.getOrDefault(ticket.ticketId, List.of()))).toList();
    }

    public Map<String, Object> updateTicketStatus(String ticketId, String nextStatus) {
        ServiceTicket ticket;
        try {
            if (ticketId == null || ticketId.isBlank()) throw new IllegalArgumentException("缺少工单编号");
            ticket = transaction.advanceStatus(ticketId, TicketPayloads.statusCode(nextStatus));
        } catch (RuntimeException failure) {
            recordFailure("UPDATE_TICKET_STATUS", "SERVICE_TICKET", ticketId, null, failure);
            throw failure;
        }
        List<TicketSupplement> supplements = ticket.matterId == null ? List.of()
                : supplementMapper.selectList(new QueryWrapper<TicketSupplement>()
                        .eq("ticket_id", ticket.ticketId).orderByAsc("created_at", "supplement_id"));
        return payloads.view(ticket, supplements);
    }

    private void recordFailure(String operation, String type, String id, String thread, RuntimeException failure) {
        try {
            failedAudit.record(operation, type, id, thread, failure);
        } catch (RuntimeException auditFailure) {
            LOGGER.warn("工单失败审计未写入：{}", auditFailure.getClass().getSimpleName());
        }
    }

    private static String requestField(Map<String, Object> request, String name) {
        Object value = request == null ? null : request.get(name);
        return value instanceof String text ? text : null;
    }
}
