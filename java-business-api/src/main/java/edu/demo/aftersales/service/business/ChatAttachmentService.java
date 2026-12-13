package edu.demo.aftersales.service.business;

import edu.demo.aftersales.entity.PortalAccount;
import edu.demo.aftersales.service.BusinessNumber;
import edu.demo.aftersales.service.storage.ObjectStorage;
import edu.demo.aftersales.service.storage.StaticImage;
import java.io.IOException;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.HexFormat;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.web.server.ResponseStatusException;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/10
 * @Description 对已核验的订单会话发布照片，分开对象写入与短数据库事务，复用坐席接待的读权限。
 */
@Service
@ConditionalOnProperty(name = {"after-sales.chat-attachments.enabled", "after-sales.customer-orders.enabled"}, havingValue = "true")
public class ChatAttachmentService {
    public static final int MAX_BYTES = StaticImage.MAX_BYTES;
    private static final String PUBLIC_FIELDS = """
            attachment_id,content_type,byte_size,
            date_format(published_at,'%Y-%m-%dT%H:%i:%s.%fZ') published_at
            """;
    private final JdbcTemplate jdbc;
    private final TransactionTemplate transactions;
    private final ObjectStorage storage;
    private final LiveHandoffs handoffs;
    private final String prefix;

    public ChatAttachmentService(JdbcTemplate jdbc, TransactionTemplate transactions,
                                 @Qualifier("chatObjectStorage") ObjectStorage storage, LiveHandoffs handoffs,
                                 @Value("${after-sales.chat-attachments.object-prefix:chat-attachments/}") String prefix) {
        if (!prefix.matches("chat-attachments/(?:smoke/[a-f0-9-]{36}/)?"))
            throw new IllegalArgumentException("聊天附件对象前缀无效");
        this.prefix = prefix;
        this.jdbc = jdbc;
        this.transactions = transactions;
        this.storage = storage;
        this.handoffs = handoffs;
    }

    /** 已核验订单、顾客和会话，作为附件查询的完整键。 */
    public record Scope(String customer, String order, String thread) {}

    /** 仅供鉴权后的 HTTP 响应使用，不投影对象键。 */
    public record Download(String mediaType, byte[] bytes) {}

    public Scope staffScope(PortalAccount actor, String room) {
        var handoff = handoffs.requireOperator(actor, room);
        var orders = jdbc.queryForList("""
                select distinct t.order_id from handoff_ticket h join ticket_main t using(ticket_id)
                join order_main d using(order_id)
                where h.handoff_id=? and t.customer_id=? and d.shop_id=?
                """, String.class, room, handoff.get("customer_id"), handoff.get("shop_id"));
        if (orders.size() != 1) throw missing();
        return new Scope((String) handoff.get("customer_id"), orders.getFirst(), (String) handoff.get("thread_id"));
    }

    public List<Map<String, Object>> list(Scope scope) {
        return jdbc.queryForList("select " + PUBLIC_FIELDS + """
                from media_chat_attachment where customer_id=? and thread_id=? and order_id=? and state='READY'
                order by published_at,attachment_id
                """, scope.customer(), scope.thread(), scope.order());
    }

    public Download download(Scope scope, String id) {
        var rows = jdbc.queryForList("""
                select object_key,content_type,byte_size from media_chat_attachment
                where attachment_id=? and customer_id=? and thread_id=? and order_id=? and state='READY'
                """, id, scope.customer(), scope.thread(), scope.order());
        if (rows.isEmpty()) throw missing();
        var row = rows.getFirst();
        int size = ((Number) row.get("byte_size")).intValue();
        try {
            byte[] result = storage.read((String) row.get("object_key"), size);
            if (result.length != size) throw new IOException("对象大小与附件记录不一致");
            return new Download((String) row.get("content_type"), result);
        } catch (IOException | RuntimeException failure) {
            throw unavailable();
        }
    }

    public Map<String, Object> upload(Scope scope, UUID request, byte[] bytes) {
        var photo = StaticImage.read(bytes, StaticImage.PHOTO_EDGE);
        String digest = sha256(bytes);
        var reservation = transactions.execute(status -> reserve(scope, request, digest, photo));
        if (!reservation.complete()) {
            try {
                storage.put(reservation.key(), photo.bytes(), photo.mediaType());
            } catch (IOException | RuntimeException failure) {
                jdbc.update("""
                        update media_chat_attachment set state='FAILED'
                        where attachment_id=? and state='UPLOADING'
                        """, reservation.id());
                throw unavailable();
            }
            if (jdbc.update("""
                    update media_chat_attachment set state='READY',published_at=utc_timestamp(6),retry_at=null
                    where attachment_id=? and state='UPLOADING'
                    """, reservation.id()) != 1) throw conflict();
        }
        return jdbc.queryForList("select " + PUBLIC_FIELDS + """
                from media_chat_attachment where attachment_id=? and state='READY'
                """, reservation.id()).stream().findFirst().orElseThrow(ChatAttachmentService::missing);
    }

    private Reservation reserve(Scope scope, UUID id, String hash, StaticImage.Photo photo) {
        // INSERT 保留稳定对象键。失败可重试；仍在上传的请求不会启动第二个写入。
        String candidate = BusinessNumber.next("AT");
        String key = prefix + candidate;
        jdbc.update("""
                insert into media_chat_attachment(attachment_id,customer_id,order_id,thread_id,request_id,
                    request_hash,object_key,content_type,byte_size,state,retry_at)
                values(?,?,?,?,?,?,?,?,?,'UPLOADING',utc_timestamp(6)+interval 10 minute)
                on duplicate key update attachment_id=attachment_id
                """, candidate, scope.customer(), scope.order(), scope.thread(), id.toString(),
                hash, key, photo.mediaType(), photo.bytes().length);
        var row = jdbc.queryForList("""
                select attachment_id,order_id,object_key,request_hash,state from media_chat_attachment
                where customer_id=? and thread_id=? and request_id=? for update
                """, scope.customer(), scope.thread(), id.toString()).stream().findFirst()
                .orElseThrow(ChatAttachmentService::conflict);
        if (!hash.equals(row.get("request_hash")) || !scope.order().equals(row.get("order_id"))) throw conflict();
        String saved = (String) row.get("attachment_id");
        if (candidate.equals(saved)) return new Reservation(candidate, key, false);
        String savedKey = (String) row.get("object_key");
        return switch ((String) row.get("state")) {
            case "READY" -> new Reservation(saved, savedKey, true);
            case "FAILED" -> {
                jdbc.update("""
                        update media_chat_attachment set state='UPLOADING',content_type=?,byte_size=?,
                            retry_at=utc_timestamp(6)+interval 10 minute where attachment_id=?
                        """, photo.mediaType(), photo.bytes().length, saved);
                yield new Reservation(saved, savedKey, false);
            }
            default -> throw conflict();
        };
    }

    /** 记录上传所有权及幂等重放标志。 */
    private record Reservation(String id, String key, boolean complete) {}

    private static String sha256(byte[] bytes) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(bytes));
        } catch (NoSuchAlgorithmException failure) {
            throw new IllegalStateException("SHA-256 不可用");
        }
    }

    private static ResponseStatusException missing() {
        return new ResponseStatusException(HttpStatus.NOT_FOUND);
    }

    private static ResponseStatusException conflict() {
        return new ResponseStatusException(HttpStatus.CONFLICT, "附件正在处理或请求已变更");
    }

    private static ResponseStatusException unavailable() {
        return new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "图片服务暂不可用，请稍后重试");
    }
}
