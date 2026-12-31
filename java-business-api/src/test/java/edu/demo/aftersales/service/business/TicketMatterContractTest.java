package edu.demo.aftersales.service.business;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import edu.demo.aftersales.service.DemoTickets;
import org.junit.jupiter.api.Test;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/11/05
 * @Description 验证演示内存模式的事项归属、已确认回执重放、补充及后续单语义。
 */
class TicketMatterContractTest {
    @Test
    void preservesReceiptAndOriginalSnapshotAcrossReuseAndFollowUp() {
        DemoTickets tickets = new DemoTickets();
        String thread = "thread-" + UUID.randomUUID();
        String matter = UUID.randomUUID().toString();
        Map<String, Object> opened = tickets.createTicket(request(thread, matter, "create", "建单时的目标"));
        String original = (String) opened.get("ticket_id");
        assertThat(opened).containsEntry("result_kind", "created");

        Map<String, Object> continuation = request(thread, matter, "continue", "本轮追加诉求");
        Map<String, Object> reused = tickets.createTicket(continuation);
        assertThat(reused).containsEntry("result_kind", "reused").containsEntry("ticket_id", original);
        tickets.updateTicketStatus(original, "PROCESSING");
        tickets.updateTicketStatus(original, "RESOLVED");
        assertThat(tickets.createTicket(continuation)).isEqualTo(reused);

        Map<String, Object> followUp = tickets.createTicket(request(thread, matter, "continue", "请继续跟进"));
        assertThat(followUp).containsEntry("result_kind", "follow_up").containsEntry("previous_ticket_id", original);
        assertThat(tickets.listTickets()).hasSize(2);
        Map<String, Object> details = tickets.listTickets().stream()
                .filter(item -> original.equals(item.get("ticket_id"))).findFirst().orElseThrow();
        assertThat(details).containsEntry("customer_goal", "建单时的目标").containsEntry("status", "已处理");
        assertThat((List<?>) details.get("supplements")).hasSize(1);
        assertThat(tickets.ticketContext(Map.of("user_id", "demo-user", "agent_thread_id", "another-thread")))
                .containsEntry("matters", List.of());
        assertThatThrownBy(() -> tickets.createTicket(request("another-thread", matter, "continue", "越权续接")))
                .isInstanceOf(IllegalArgumentException.class);
        Map<String, Object> changed = new HashMap<>(continuation);
        changed.put("customer_goal", "换了请求内容");
        assertThatThrownBy(() -> tickets.createTicket(changed)).isInstanceOf(IllegalStateException.class);
    }

    @Test
    void onlyExplicitWaitingCommandsTriggerAutomation() {
        assertThat(LiveHandoffs.waitingAction("给刚才那张工单补充：包装破损。")).isEqualTo("supplement");
        assertThat(LiveHandoffs.waitingAction("查投诉受理号。")).isEqualTo("ticket");
        assertThat(LiveHandoffs.waitingAction("分别查刚才的退款和投诉进度。")).isEqualTo("both");
        for (var text : List.of("别给这张工单补充：未收到", "给这张工单补充：  ", "如果查投诉进度",
                "给这张工单补充：tk-other", "给这张工单补充：可以吗？", "给这张工单补充：" + "长".repeat(300),
                "有人说“查投诉进度”", "不用查投诉受理号")) {
            assertThat(LiveHandoffs.waitingAction(text)).isEmpty();
        }
    }

    @Test
    void exactSupplementRejectsClosedOrReplacedTicket() {
        var tickets = new DemoTickets();
        String matter = UUID.randomUUID().toString();
        String thread = "thread-test";
        var opened = tickets.createTicket(request(thread, matter, "create", "配送"));
        String original = (String) opened.get("ticket_id");
        var body = new HashMap<>(request(thread, matter, "continue", "补充包装破损"));
        body.put("expected_ticket_id", "wrong-ticket");
        assertThatThrownBy(() -> tickets.createTicket(body)).isInstanceOf(IllegalArgumentException.class);
        body.put("expected_ticket_id", original);
        tickets.updateTicketStatus(original, "PROCESSING");
        tickets.updateTicketStatus(original, "RESOLVED");
        assertThatThrownBy(() -> tickets.createTicket(body)).isInstanceOf(IllegalArgumentException.class);
        assertThat(tickets.listTickets()).hasSize(1);
        tickets.createTicket(request(thread, matter, "continue", "普通后续事项"));
        assertThatThrownBy(() -> tickets.createTicket(body)).isInstanceOf(IllegalArgumentException.class);
        assertThat(tickets.listTickets()).hasSize(2);
    }

    @Test
    void bindsReceptionToTheIdempotentRequest() {
        var tickets = new DemoTickets();
        var body = new HashMap<>(request("thread-test", UUID.randomUUID().toString(), "create", "我要投诉"));
        body.put("order_id", "OD20261015001");
        body.put("intent_version", 2);
        assertThatThrownBy(() -> tickets.createTicket(body)).isInstanceOf(IllegalArgumentException.class);
        body.put("reception", "REGISTER_ONLY");
        assertThatThrownBy(() -> tickets.createTicket(body)).isInstanceOf(IllegalArgumentException.class);
        body.put("issue_type", "投诉");
        var receipt = tickets.createTicket(body);
        assertThat(tickets.createTicket(body)).isEqualTo(receipt);
        body.put("reception", "QUEUE");
        assertThatThrownBy(() -> tickets.createTicket(body)).isInstanceOf(IllegalStateException.class);
        assertThat(tickets.listTickets()).hasSize(1);
    }

    static Map<String, Object> request(String thread, String matter, String action, String goal) {
        String turn = UUID.randomUUID().toString();
        return Map.of("user_id", "demo-user", "agent_thread_id", thread, "turn_id", turn,
                "matter_id", matter, "matter_action", action, "idempotency_key", UUID.randomUUID().toString(),
                "customer_goal", goal, "issue_type", "人工协助", "context_snapshot", Map.of(
                        "schema_version", 2, "facts", List.of(Map.of("source", "query_order", "summary", "已核对订单归属",
                                "obtained_at", "2026-11-05T00:00:00Z", "turn_id", turn)),
                        "completed_actions", List.of("已核对订单"), "unresolved_issues", List.of("请核实物流"),
                        "next_action", "联系物流并补充反馈"));
    }
}
