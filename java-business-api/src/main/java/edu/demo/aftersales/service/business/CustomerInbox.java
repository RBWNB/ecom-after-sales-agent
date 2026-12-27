package edu.demo.aftersales.service.business;

import jakarta.validation.Valid;
import jakarta.validation.constraints.*;
import java.time.Instant;
import java.util.*;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/27
 * @Description 核对本人订单并按店铺汇总两种消息来源，已读事务只推进指定来源的已展示进度。
 */
@Service
@ConditionalOnProperty(name="after-sales.auth.mode", havingValue="sa-token")
public class CustomerInbox {
    private final JdbcTemplate jdbc;

    public CustomerInbox(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    /** Python 只提供有效会话和最新正式回复，店铺由 Java 订单决定。 */
    public record Conversation(String order_id, String thread_id, String title, Instant last_activity_at,
                               long sequence, Instant received_at, String preview) {}
    public record Position(@NotBlank String source_type, @NotBlank @Size(max=128) String source_id,
                           @Positive long sequence) {}
    public record Receipt(@NotBlank @Size(max=64) String shop_id,
                          @NotEmpty @Size(max=500) List<@Valid @NotNull Position> read_snapshot) {}
    /** 人工消息同时有实时事件和历史投影，用同一个事件编号匹配已展示内容。 */
    public record Unread(String source_type, String source_id, long sequence, String thread_id, String event_id) {}
    public record Item(String shop_id, String shop_name, String order_id, String thread_id,
                       String last_message, Instant last_message_at, boolean unread, List<Unread> read_snapshot) {}
    public record Inbox(boolean has_unread, long unread_shop_count, List<Item> items) {}

    private record Shop(String id, String name) {}
    private record Source(String type, String id) {}
    private record Reply(Shop shop, Conversation thread, Source source, long sequence, Instant time,
                         String text, String eventId) {
        Unread position() {
            return new Unread(source.type, source.id, sequence, thread.thread_id, eventId);
        }
    }

    @Transactional
    public Inbox load(String customer, List<Conversation> conversations, Receipt receipt) {
        Map<String, Shop> orders = new HashMap<>();
        jdbc.query("""
                SELECT o.order_id, s.shop_id, s.display_name FROM order_main o
                LEFT JOIN shop_info s ON s.shop_id=o.shop_id WHERE o.customer_id=?
                """, rs -> {
            String order = rs.getString(1);
            orders.put(order, rs.getString(2) == null ? new Shop("legacy/" + order, "历史订单（店铺未登记）")
                    : new Shop(rs.getString(2), rs.getString(3)));
        }, customer);
        Map<String, Conversation> threads = new HashMap<>();
        Map<Source, Reply> replies = new HashMap<>();
        for (Conversation row : conversations) {
            Shop shop = orders.get(row.order_id);
            if (shop == null) continue;
            threads.put(row.thread_id, row);
            Source source = new Source("AI", row.thread_id);
            replies.put(source, new Reply(shop, row, source, row.sequence,
                    row.sequence > 0 ? row.received_at : row.last_activity_at,
                    row.sequence > 0 ? row.preview : row.title, null));
        }
        // 同一个人工事件在历史同步后也只从 MySQL 计一次。接待结束不等于顾客已读。
        jdbc.query("""
                SELECT h.id,h.thread_id,h.shop_id,e.seq,e.event_id,e.created_at,LEFT(e.content,100)
                  FROM handoff_session h JOIN handoff_event e ON e.handoff_id=h.id
                 WHERE h.customer_id=? AND e.seq=(
                     SELECT MAX(m.seq) FROM handoff_event m WHERE m.handoff_id=h.id
                       AND m.sender_role='AGENT' AND m.event_type='MESSAGE')
                """, rs -> {
            Conversation thread = threads.get(rs.getString(2));
            if (thread == null) return;
            Shop shop = orders.get(thread.order_id);
            if (rs.getString(3) != null && !shop.id.equals(rs.getString(3))) return;
            Source source = new Source("AGENT", rs.getString(1));
            replies.put(source, new Reply(shop, thread, source, rs.getLong(4), rs.getTimestamp(6).toInstant(),
                    rs.getString(7), "handoff:" + rs.getString(5)));
        }, customer);

        jdbc.query("""
                SELECT n.* FROM review_notice n JOIN order_main o USING(order_id)
                WHERE o.customer_id=? AND n.id=(SELECT MAX(m.id) FROM review_notice m
                    WHERE m.order_id=n.order_id AND m.thread_id=n.thread_id)
                """, rs -> {
            Conversation thread = threads.get(rs.getString("thread_id"));
            if (thread == null || !thread.order_id.equals(rs.getString("order_id"))) return;
            Source source = new Source("REVIEW",thread.thread_id);
            replies.put(source,new Reply(orders.get(thread.order_id),thread,source,rs.getLong("id"),
                    rs.getTimestamp("created_at").toInstant(),rs.getString("body"),rs.getString("event_key")));
        },customer);

        if (receipt != null) acknowledge(customer, replies, receipt);
        Map<Source, Long> read = new HashMap<>();
        jdbc.query("SELECT source_type,source_id,read_sequence FROM customer_message_read WHERE customer_id=?",
                rs -> { read.put(new Source(rs.getString(1),rs.getString(2)),rs.getLong(3)); }, customer);
        return summarize(replies.values(), read);
    }

    private void acknowledge(String customer, Map<Source, Reply> replies, Receipt receipt) {
        // 固定写入顺序，防止多端同时确认不同顺序的快照相互等待。
        var positions = receipt.read_snapshot.stream()
                .sorted(Comparator.comparing(Position::source_type).thenComparing(Position::source_id)).toList();
        for (Position position : positions) {
            Reply reply = replies.get(new Source(position.source_type, position.source_id));
            if (reply == null || !reply.shop.id.equals(receipt.shop_id) || position.sequence > reply.sequence) {
                throw new ResponseStatusException(HttpStatus.CONFLICT, "消息已变化，请刷新后重试");
            }
        }
        jdbc.batchUpdate("""
                INSERT INTO customer_message_read(customer_id,shop_id,source_type,source_id,read_sequence,read_at)
                VALUES(?,?,?,?,?,UTC_TIMESTAMP(6)) AS incoming
                ON DUPLICATE KEY UPDATE
                  read_at=IF(incoming.read_sequence>customer_message_read.read_sequence,incoming.read_at,customer_message_read.read_at),
                  read_sequence=GREATEST(customer_message_read.read_sequence,incoming.read_sequence)
                """, positions, 100, (ps, pos) -> {
            ps.setString(1,customer);
            ps.setString(2,receipt.shop_id);
            ps.setString(3,pos.source_type);
            ps.setString(4,pos.source_id);
            ps.setLong(5,pos.sequence);
        });
    }

    private Inbox summarize(Collection<Reply> replies, Map<Source, Long> read) {
        Map<Shop,List<Reply>> groups = new HashMap<>();
        for (Reply reply : replies) groups.computeIfAbsent(reply.shop, key -> new ArrayList<>()).add(reply);
        List<Item> items = new ArrayList<>();
        for (var group : groups.values()) {
            group.sort(Comparator.comparing(Reply::time).reversed().thenComparing(r -> r.source.id));
            var unread = group.stream().filter(r -> r.sequence > read.getOrDefault(r.source, 0L)).toList();
            Reply target = unread.isEmpty() ? group.getFirst() : unread.getFirst();
            items.add(new Item(target.shop.id, target.shop.name, target.thread.order_id, target.thread.thread_id,
                    target.text, target.time, !unread.isEmpty(), unread.stream().map(Reply::position).toList()));
        }
        items.sort(Comparator.comparing(Item::last_message_at).reversed().thenComparing(Item::shop_id));
        long count = items.stream().filter(Item::unread).count();
        return new Inbox(count > 0, count, items);
    }
}
