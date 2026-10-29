package edu.demo.aftersales.service.business;

import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.util.NoSuchElementException;
import java.util.UUID;

import edu.demo.aftersales.entity.ServiceTicketEntity;
import edu.demo.aftersales.entity.SysOperationLogEntity;
import edu.demo.aftersales.entity.TicketStatusHistoryEntity;
import edu.demo.aftersales.mapper.SalesOrderMapper;
import edu.demo.aftersales.mapper.ServiceTicketMapper;
import edu.demo.aftersales.mapper.SysOperationLogMapper;
import edu.demo.aftersales.mapper.TicketStatusHistoryMapper;
import org.springframework.context.annotation.Profile;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/** Keeps each ticket change, its history entry and its success audit atomic. */
@Service
@Profile("business-mysql")
public class MysqlTicketTransaction {
    private final ServiceTicketMapper ticketMapper;
    private final TicketStatusHistoryMapper historyMapper;
    private final SalesOrderMapper orderMapper;
    private final SysOperationLogMapper auditMapper;

    public MysqlTicketTransaction(ServiceTicketMapper ticketMapper, TicketStatusHistoryMapper historyMapper,
                                  SalesOrderMapper orderMapper, SysOperationLogMapper auditMapper) {
        this.ticketMapper = ticketMapper;
        this.historyMapper = historyMapper;
        this.orderMapper = orderMapper;
        this.auditMapper = auditMapper;
    }

    @Transactional
    public ServiceTicketEntity create(MysqlTicketService.TicketDraft draft) {
        ServiceTicketEntity previous = ticketMapper.selectByCustomerAndKeyForUpdate(
                draft.customerId(), draft.idempotencyKey());
        if (previous != null) {
            MysqlTicketService.ensureSameRequest(previous, draft.requestHash());
            return previous;
        }
        if (draft.orderId() != null
                && orderMapper.selectOwnedOrder(draft.orderId(), draft.customerId()) == null) {
            throw new IllegalArgumentException("演示用户无权关联该订单");
        }

        LocalDateTime now = LocalDateTime.now(ZoneOffset.UTC);
        ServiceTicketEntity ticket = new ServiceTicketEntity();
        ticket.ticketId = "TK-" + UUID.randomUUID();
        ticket.customerId = draft.customerId();
        ticket.orderId = draft.orderId();
        ticket.issueType = draft.issueType();
        ticket.priority = draft.priority();
        ticket.status = "PENDING";
        ticket.customerGoal = draft.customerGoal();
        ticket.contextSnapshot = draft.contextSnapshot();
        ticket.idempotencyKey = draft.idempotencyKey();
        ticket.requestHash = draft.requestHash();
        ticket.agentThreadId = draft.agentThreadId();
        ticket.createdAt = now;
        ticket.updatedAt = now;
        ticketMapper.insert(ticket);

        insertHistory(ticket.ticketId, null, "PENDING", "SYSTEM", "创建待处理工单", now);
        insertAudit(ticket, "CREATE_TICKET", draft.idempotencyKey(), now);
        return ticket;
    }

    @Transactional
    public ServiceTicketEntity advanceStatus(String ticketId, String nextStatus) {
        ServiceTicketEntity ticket = ticketMapper.selectByIdForUpdate(ticketId);
        if (ticket == null || !MysqlTicketService.DEMO_CUSTOMER_ID.equals(ticket.customerId)) {
            throw new NoSuchElementException("找不到工单 " + ticketId);
        }
        if (ticket.status.equals(nextStatus)) return ticket;
        boolean valid = ("PENDING".equals(ticket.status) && "PROCESSING".equals(nextStatus))
                || ("PROCESSING".equals(ticket.status) && "RESOLVED".equals(nextStatus));
        if (!valid) {
            throw new IllegalArgumentException("工单状态只能按“待处理 → 处理中 → 已处理”推进");
        }

        LocalDateTime now = LocalDateTime.now(ZoneOffset.UTC);
        String previous = ticket.status;
        int updated = ticketMapper.advanceStatus(ticket.ticketId, previous, nextStatus, now);
        if (updated != 1) throw new IllegalStateException("工单状态已变化，请刷新后重试");
        ticket.status = nextStatus;
        ticket.updatedAt = now;
        insertHistory(ticket.ticketId, previous, nextStatus, "DEMO_OPERATOR", "演示坐席推进工单", now);
        insertAudit(ticket, "UPDATE_TICKET_STATUS", ticket.ticketId + ":" + nextStatus, now);
        return ticket;
    }

    private void insertHistory(String ticketId, String fromStatus, String toStatus,
                               String actorType, String remark, LocalDateTime now) {
        TicketStatusHistoryEntity history = new TicketStatusHistoryEntity();
        history.historyId = UUID.randomUUID().toString();
        history.ticketId = ticketId;
        history.fromStatus = fromStatus;
        history.toStatus = toStatus;
        history.actorType = actorType;
        history.remark = remark;
        history.createdAt = now;
        historyMapper.insert(history);
    }

    private void insertAudit(ServiceTicketEntity ticket, String operationType,
                             String requestId, LocalDateTime now) {
        SysOperationLogEntity audit = new SysOperationLogEntity();
        audit.id = UUID.randomUUID().toString();
        audit.customerId = ticket.customerId;
        audit.operationType = operationType;
        audit.bizType = "SERVICE_TICKET";
        audit.bizId = ticket.ticketId;
        audit.result = "SUCCESS";
        audit.requestId = requestId;
        audit.agentThreadId = ticket.agentThreadId;
        audit.createdAt = now;
        auditMapper.insert(audit);
    }
}
