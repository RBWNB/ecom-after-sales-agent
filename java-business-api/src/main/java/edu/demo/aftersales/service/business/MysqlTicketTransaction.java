package edu.demo.aftersales.service.business;

import org.springframework.beans.factory.annotation.Autowired;
import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.time.temporal.ChronoUnit;
import java.util.Map;
import java.util.NoSuchElementException;
import java.util.Objects;
import java.util.UUID;

import com.fasterxml.jackson.databind.ObjectMapper;
import edu.demo.aftersales.entity.ServiceTicket;
import edu.demo.aftersales.entity.SysOperationLog;
import edu.demo.aftersales.entity.TicketMatter;
import edu.demo.aftersales.entity.TicketStatusHistory;
import edu.demo.aftersales.entity.TicketSupplement;
import edu.demo.aftersales.mapper.SalesOrderMapper;
import edu.demo.aftersales.mapper.ServiceTicketMapper;
import edu.demo.aftersales.mapper.SysOperationLogMapper;
import edu.demo.aftersales.mapper.TicketMatterMapper;
import edu.demo.aftersales.mapper.TicketStatusHistoryMapper;
import edu.demo.aftersales.mapper.TicketSupplementMapper;
import org.springframework.context.annotation.Profile;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 原子保存工单、事项指针、补充记录、操作回执和审计，并保持状态推进顺序。
 */
@Service
@Profile("business-mysql")
public class MysqlTicketTransaction {
    @Autowired(required=false)
    private LiveHandoffs handoffs;
    @Autowired(required = false)
    private RefundReviews reviews;
    private final ServiceTicketMapper ticketMapper;
    private final TicketStatusHistoryMapper historyMapper;
    private final SalesOrderMapper orderMapper;
    private final SysOperationLogMapper auditMapper;
    private final TicketMatterMapper matterMapper;
    private final TicketSupplementMapper supplementMapper;
    private final OperationReceipts receipts;
    private final TicketPayloads payloads;

    public MysqlTicketTransaction(ServiceTicketMapper ticketMapper, TicketStatusHistoryMapper historyMapper,
                                  SalesOrderMapper orderMapper, SysOperationLogMapper auditMapper,
                                  TicketMatterMapper matterMapper, TicketSupplementMapper supplementMapper,
                                  OperationReceipts receipts, ObjectMapper objectMapper) {
        this.ticketMapper = ticketMapper;
        this.historyMapper = historyMapper;
        this.orderMapper = orderMapper;
        this.auditMapper = auditMapper;
        this.matterMapper = matterMapper;
        this.supplementMapper = supplementMapper;
        this.receipts = receipts;
        this.payloads = new TicketPayloads(objectMapper);
    }

    @Transactional
    public Map<String, Object> record(TicketPayloads.Draft draft) {
        // 同事项写入先锁事项再锁工单。等待前次事务完成后读取操作回执。
        TicketMatter matter = draft.matterId() == null ? null : matterMapper.selectByIdForUpdate(draft.matterId());
        Map<String, Object> replay = receipts.find(draft.customerId(), TicketPayloads.OPERATION,
                draft.idempotencyKey(), draft.requestHash());
        if (replay != null) return replay;

        ServiceTicket legacy = ticketMapper.selectByCustomerAndKeyForUpdate(draft.customerId(), draft.idempotencyKey());
        if (legacy != null) {
            payloads.requireSameRequest(legacy, draft);
            return TicketPayloads.receipt(legacy, "created", null);
        }
        if (draft.orderId() != null && orderMapper.selectOwnedOrder(draft.orderId(), draft.customerId()) == null) {
            throw new IllegalArgumentException("演示用户无权关联该订单");
        }

        LocalDateTime now = now();
        if (draft.matterId() == null) {
            return insertTicket(draft, null, null, now);
        }
        if ("create".equals(draft.matterAction())) {
            if (matter != null) {
                TicketPayloads.requireSameMatter(matter, draft);
                throw new IllegalStateException("工单事项已存在，请明确续接原事项");
            }
            matter = TicketPayloads.newMatter(draft, now);
            matterMapper.insert(matter);
            return insertTicket(draft, matter, null, now);
        }
        if (matter == null) throw new IllegalArgumentException("工单事项不存在");
        TicketPayloads.requireSameMatter(matter, draft);
        ServiceTicket current = ticketMapper.selectByIdForUpdate(matter.currentTicketId);
        if (current == null || !Objects.equals(matter.matterId, current.matterId)
                || !Objects.equals(matter.customerId, current.customerId)) {
            throw new IllegalStateException("工单事项当前关联不可用");
        }
        TicketPayloads.requireSupplementTarget(current, draft);
        if ("RESOLVED".equals(current.status)) {
            return insertTicket(draft, matter, current.ticketId, now);
        }
        if (!"PENDING".equals(current.status) && !"PROCESSING".equals(current.status)) {
            throw new IllegalStateException("工单状态不支持复用");
        }
        TicketSupplement supplement = TicketPayloads.supplement(current, draft, now);
        supplementMapper.insert(supplement);
        Map<String, Object> result = TicketPayloads.receipt(current, "reused", supplement);
        receipts.save(draft.customerId(), TicketPayloads.OPERATION, draft.idempotencyKey(), draft.requestHash(), result);
        if (handoffs != null) handoffs.link(draft, current.ticketId);
        if (reviews != null) reviews.linkVerified(draft, current.ticketId);
        insertAudit(current, "REUSE_TICKET", draft.idempotencyKey(), now);
        return result;
    }

    private Map<String, Object> insertTicket(TicketPayloads.Draft draft, TicketMatter matter,
                                            String previousId, LocalDateTime now) {
        ServiceTicket ticket = TicketPayloads.newTicket(draft, previousId, now);
        ticketMapper.insert(ticket);
        if (matter != null && matterMapper.updateCurrentTicket(matter.matterId, ticket.ticketId) != 1) {
            throw new IllegalStateException("工单事项指针更新失败");
        }
        boolean followUp = previousId != null;
        insertHistory(ticket.ticketId, null, "PENDING", "SYSTEM",
                followUp ? "创建待处理后续工单" : "创建待处理工单", now);
        Map<String, Object> result = TicketPayloads.receipt(ticket, followUp ? "follow_up" : "created", null);
        receipts.save(draft.customerId(), TicketPayloads.OPERATION, draft.idempotencyKey(), draft.requestHash(), result);
        if (handoffs != null) handoffs.link(draft, ticket.ticketId);
        if (reviews != null) reviews.linkVerified(draft, ticket.ticketId);
        insertAudit(ticket, followUp ? "CREATE_FOLLOW_UP_TICKET" : "CREATE_TICKET", draft.idempotencyKey(), now);
        return result;
    }

    @Transactional
    public ServiceTicket advanceStatus(String ticketId, String nextStatus, String operatorId,
                                       String conclusion, String note) {
        if (handoffs != null) handoffs.requireTicketShop(operatorId, ticketId);
        ServiceTicket entry = ticketMapper.selectById(ticketId);
        requireVisible(entry, operatorId);
        // 事项绑定创建后保持不变。先读取归属和锁顺序，再锁定最新状态。
        if (entry.matterId != null) matterMapper.selectByIdForUpdate(entry.matterId);
        ServiceTicket ticket = ticketMapper.selectByIdForUpdate(ticketId);
        requireVisible(ticket, operatorId);
        if (ticket.status.equals(nextStatus)) return ticket;
        TicketPayloads.requireTransition(ticket.status, nextStatus);
        if ("RESOLVED".equals(nextStatus) && handoffs != null && handoffs.openTicket(ticketId)) {
            throw new IllegalStateException("请先结束人工接待");
        }

        if ("RESOLVED".equals(nextStatus) && reviews != null && operatorId != null) {
            reviews.resolveTicket(ticketId, operatorId, conclusion, note);
        }
        LocalDateTime now = now();
        String previous = ticket.status;
        int updated = ticketMapper.advanceStatus(ticket.ticketId, previous, nextStatus, now);
        if (updated != 1) throw new IllegalStateException("工单状态已变化，请刷新后重试");
        ticket.status = nextStatus;
        ticket.updatedAt = now;
        if (operatorId == null) {
            insertHistory(ticket.ticketId, previous, nextStatus, "DEMO_OPERATOR", "演示坐席推进工单", now);
        } else {
            insertHistory(ticket.ticketId, previous, nextStatus, "AGENT", "坐席 " + operatorId + " 推进工单", now);
        }
        insertAudit(ticket, "UPDATE_TICKET_STATUS", ticket.ticketId + ":" + nextStatus, now, operatorId);
        return ticket;
    }

    private static void requireVisible(ServiceTicket ticket, String operatorId) {
        if (ticket == null || operatorId == null && !TicketPayloads.CUSTOMER_ID.equals(ticket.customerId)) {
            throw new NoSuchElementException("找不到工单");
        }
    }

    private void insertHistory(String ticketId, String fromStatus, String toStatus,
                               String actorType, String remark, LocalDateTime now) {
        TicketStatusHistory history = new TicketStatusHistory();
        history.historyId = UUID.randomUUID().toString();
        history.ticketId = ticketId;
        history.fromStatus = fromStatus;
        history.toStatus = toStatus;
        history.actorType = actorType;
        history.remark = remark;
        history.createdAt = now;
        historyMapper.insert(history);
    }

    private void insertAudit(ServiceTicket ticket, String operationType, String requestId, LocalDateTime now) {
        insertAudit(ticket, operationType, requestId, now, null);
    }

    private void insertAudit(ServiceTicket ticket, String operationType, String requestId, LocalDateTime now,
                             String operatorId) {
        SysOperationLog audit = new SysOperationLog();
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
        if (operatorId != null) auditMapper.assignPortalActor(audit.id, operatorId);
    }

    private static LocalDateTime now() {
        return LocalDateTime.now(ZoneOffset.UTC).truncatedTo(ChronoUnit.MICROS);
    }
}
