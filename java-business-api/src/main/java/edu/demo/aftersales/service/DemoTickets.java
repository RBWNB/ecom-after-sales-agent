package edu.demo.aftersales.service;

import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.NoSuchElementException;

import com.fasterxml.jackson.databind.ObjectMapper;
import edu.demo.aftersales.entity.ServiceTicket;
import edu.demo.aftersales.entity.TicketMatter;
import edu.demo.aftersales.entity.TicketSupplement;
import edu.demo.aftersales.service.business.TicketPayloads;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/11/05
 * @Description 提供演示内存模式的工单事项、补充及幂等回执，以同一互斥区保证状态一致。
 */
public class DemoTickets {
    private final TicketPayloads payloads = new TicketPayloads(new ObjectMapper());
    private final Map<String, ServiceTicket> tickets = new HashMap<>();
    private final Map<String, TicketMatter> matters = new HashMap<>();
    private final Map<String, List<TicketSupplement>> supplements = new HashMap<>();
    private final Map<String, Operation> operations = new HashMap<>();

    /** 同键只重放已确定的内存结果。 */
    private record Operation(String digest, Map<String, Object> receipt) {}

    public synchronized Map<String, Object> createTicket(Map<String, Object> request) {
        TicketPayloads.Draft draft = payloads.draft(request);
        Operation replay = operations.get(draft.idempotencyKey());
        if (replay != null) {
            if (!replay.digest().equals(draft.requestHash())) {
                throw new IllegalStateException("同一幂等键不能用于不同的工单内容");
            }
            return response(draft, replay.receipt());
        }
        if (draft.orderId() != null && !DemoBusinessService.ORDER_ID.equals(draft.orderId())) {
            throw new IllegalArgumentException("演示用户无权关联该订单");
        }
        LocalDateTime now = LocalDateTime.now(ZoneOffset.UTC);
        Map<String, Object> result = record(draft, now);
        operations.put(draft.idempotencyKey(), new Operation(draft.requestHash(),
                Collections.unmodifiableMap(new LinkedHashMap<>(result))));
        return response(draft, result);
    }

    private Map<String, Object> record(TicketPayloads.Draft draft, LocalDateTime now) {
        if (draft.matterId() == null) return create(draft, null, null, now);
        TicketMatter matter = matters.get(draft.matterId());
        if ("create".equals(draft.matterAction())) {
            if (matter != null) {
                TicketPayloads.requireSameMatter(matter, draft);
                throw new IllegalStateException("工单事项已存在，请明确续接原事项");
            }
            matter = TicketPayloads.newMatter(draft, now);
            return create(draft, matter, null, now);
        }
        if (matter == null) throw new IllegalArgumentException("工单事项不存在");
        TicketPayloads.requireSameMatter(matter, draft);
        ServiceTicket current = tickets.get(matter.currentTicketId);
        TicketPayloads.requireSupplementTarget(current, draft);
        if ("RESOLVED".equals(current.status)) return create(draft, matter, current.ticketId, now);
        TicketSupplement supplement = TicketPayloads.supplement(current, draft, now);
        supplements.computeIfAbsent(current.ticketId, id -> new ArrayList<>()).add(supplement);
        return TicketPayloads.receipt(current, "reused", supplement);
    }

    private Map<String, Object> create(TicketPayloads.Draft draft, TicketMatter matter,
                                      String previousId, LocalDateTime now) {
        ServiceTicket ticket = TicketPayloads.newTicket(draft, previousId, now);
        tickets.put(ticket.ticketId, ticket);
        if (matter != null) {
            matter.currentTicketId = ticket.ticketId;
            matters.put(matter.matterId, matter);
        }
        return TicketPayloads.receipt(ticket, previousId == null ? "created" : "follow_up", null);
    }

    private Map<String, Object> response(TicketPayloads.Draft draft, Map<String, Object> result) {
        if (draft.matterId() != null) return new LinkedHashMap<>(result);
        return view(tickets.get((String) result.get("ticket_id")));
    }

    public synchronized Map<String, Object> ticketContext(Map<String, Object> request) {
        String threadId = TicketPayloads.contextThread(request);
        List<Map<String, Object>> values = matters.values().stream()
                .filter(matter -> threadId.equals(matter.agentThreadId))
                .sorted(Comparator.comparing((TicketMatter matter) -> matter.createdAt).reversed()
                        .thenComparing(matter -> matter.matterId, Comparator.reverseOrder()))
                .map(matter -> TicketPayloads.matterSummary(tickets.get(matter.currentTicketId), matter.originalGoal))
                .toList();
        return Map.of("ok", true, "matters", values);
    }

    public synchronized List<Map<String, Object>> listTickets() {
        return tickets.values().stream()
                .sorted(Comparator.comparing((ServiceTicket ticket) -> ticket.createdAt).reversed()
                        .thenComparing(ticket -> ticket.ticketId, Comparator.reverseOrder()))
                .map(this::view).toList();
    }

    public synchronized Map<String, Object> updateTicketStatus(String ticketId, String nextStatus) {
        ServiceTicket ticket = tickets.get(ticketId);
        if (ticket == null) throw new NoSuchElementException("找不到工单");
        String nextCode = TicketPayloads.statusCode(nextStatus);
        if (!ticket.status.equals(nextCode)) {
            TicketPayloads.requireTransition(ticket.status, nextCode);
            ticket.status = nextCode;
            ticket.updatedAt = LocalDateTime.now(ZoneOffset.UTC);
        }
        return view(ticket);
    }

    private Map<String, Object> view(ServiceTicket ticket) {
        return payloads.view(ticket, supplements.getOrDefault(ticket.ticketId, List.of()));
    }
}
