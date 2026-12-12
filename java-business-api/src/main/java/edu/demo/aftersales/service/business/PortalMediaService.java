package edu.demo.aftersales.service.business;

import edu.demo.aftersales.entity.PortalAccount;
import edu.demo.aftersales.service.storage.ObjectStorage;
import edu.demo.aftersales.service.storage.StaticImage;
import java.io.IOException;
import java.util.List;
import java.util.Objects;
import java.util.UUID;
import java.util.function.Consumer;
import java.util.function.Supplier;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.web.server.ResponseStatusException;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/11
 * @Description 为本人头像和本店商品图授权，持久暂存上传并事务发布图片绑定。
 */
@Service
@ConditionalOnProperty(name = {"after-sales.portal-media.enabled", "after-sales.customer-orders.enabled"}, havingValue = "true")
public class PortalMediaService {
    private final JdbcTemplate jdbc;
    private final TransactionTemplate transactions;
    private final ObjectStorage storage;
    private final String prefixSuffix;

    public PortalMediaService(JdbcTemplate jdbc, TransactionTemplate transactions,
                              @Qualifier("portalMediaStorage") ObjectStorage storage,
                              @Value("${after-sales.portal-media.smoke-run}") String smokeRun) {
        this.jdbc = jdbc;
        this.transactions = transactions;
        this.storage = storage;
        this.prefixSuffix = smokeRun.isEmpty() ? "" : "smoke/" + UUID.fromString(smokeRun) + "/";
    }

    /** 已授权读取的图片内容。 */
    public record Image(String contentType, byte[] data) {}

    public void setProduct(PortalAccount actor, String product, int version, byte[] original) {
        productVersion(actor, product, version, false);
        replace("product-images/", StaticImage.PHOTO_EDGE, original,
                () -> productVersion(actor, product, version, true),
                id -> jdbc.update("""
                        UPDATE shop_product SET image_asset_id=?,version=version+1,updated_at=UTC_TIMESTAMP(6)
                        WHERE product_id=?
                        """, id, product));
    }

    public String setAvatar(PortalAccount actor, UUID expected, byte[] original) {
        avatarVersion(actor, expected, false);
        return replace("user-avatars/", StaticImage.AVATAR_EDGE, original,
                () -> avatarVersion(actor, expected, true),
                id -> jdbc.update("UPDATE portal_account SET avatar_asset_id=? WHERE account_id=?", id, actor.id()));
    }

    public Image productImage(PortalAccount actor, String product, UUID version) {
        return download("""
                SELECT m.object_key,m.content_type,m.byte_size
                FROM shop_product p JOIN portal_account a ON a.shop_id=p.shop_id
                JOIN portal_media m ON m.asset_id=p.image_asset_id
                WHERE a.account_id=? AND a.enabled AND a.session_generation=? AND a.role='AGENT'
                    AND p.product_id=? AND m.asset_id=? AND m.state='READY'
                """, actor.id(), actor.sessionGeneration(), product, version.toString());
    }

    public Image catalogImage(PortalAccount actor, String product, UUID version) {
        return download("""
                SELECT m.object_key,m.content_type,m.byte_size FROM shop_product p
                JOIN portal_media m ON m.asset_id=p.image_asset_id
                WHERE p.product_id=? AND m.asset_id=? AND m.state='READY'
                AND (p.listed OR EXISTS (SELECT 1 FROM customer_cart_item c
                    WHERE c.customer_id=? AND c.product_id=p.product_id))
                """, product, version.toString(), actor.customerId());
    }

    public Image orderImage(PortalAccount actor, String order, UUID version) {
        return download("""
                SELECT m.object_key,m.content_type,m.byte_size FROM sales_order o
                JOIN store_order_detail d ON d.order_id=o.order_id
                JOIN shop_product p ON p.product_id=d.product_id AND p.shop_id=d.shop_id
                JOIN portal_media m ON m.asset_id=p.image_asset_id
                WHERE o.customer_id=? AND o.order_id=? AND m.asset_id=? AND m.state='READY'
                """, actor.customerId(), order, version.toString());
    }

    public Image avatarImage(PortalAccount actor, UUID version) {
        return download("""
                SELECT m.object_key,m.content_type,m.byte_size FROM portal_account a
                JOIN portal_media m ON m.asset_id=a.avatar_asset_id
                WHERE a.account_id=? AND a.enabled AND a.session_generation=?
                    AND m.asset_id=? AND m.state='READY'
                """, actor.id(), actor.sessionGeneration(), version.toString());
    }

    private String productVersion(PortalAccount actor, String product, int version, boolean lock) {
        // 与调店、上下架保持账号先于商品的加锁顺序。
        String shop = require(jdbc.queryForList("""
                SELECT shop_id FROM portal_account
                WHERE account_id=? AND enabled AND session_generation=? AND role='AGENT' AND shop_id IS NOT NULL
                """ + (lock ? " FOR SHARE" : ""), String.class, actor.id(), actor.sessionGeneration()));
        var current = require(jdbc.queryForList("""
                SELECT version,image_asset_id FROM shop_product WHERE product_id=? AND shop_id=?
                """ + (lock ? " FOR UPDATE" : ""), product, shop));
        if (((Number) current.get("version")).intValue() != version) throw stale();
        return (String) current.get("image_asset_id");
    }

    private String avatarVersion(PortalAccount actor, UUID expected, boolean lock) {
        var account = require(jdbc.queryForList("""
                SELECT avatar_asset_id FROM portal_account
                WHERE account_id=? AND enabled AND session_generation=?
                """ + (lock ? " FOR UPDATE" : ""), actor.id(), actor.sessionGeneration()));
        String current = (String) account.get("avatar_asset_id");
        if (!Objects.equals(current, expected == null ? null : expected.toString())) throw stale();
        return current;
    }

    private String replace(String prefix, int size, byte[] original,
                           Supplier<String> lockBinding, Consumer<String> bind) {
        if (original == null) {
            transactions.executeWithoutResult(transaction -> publish(lockBinding, bind, null));
            return null;
        }
        var image = StaticImage.read(original, size);
        String id = UUID.randomUUID().toString();
        String key = prefix + prefixSuffix + id;
        jdbc.update("""
                INSERT INTO portal_media(asset_id,object_key,content_type,byte_size,state,retry_at)
                VALUES (?,?,?,?,'STAGED',UTC_TIMESTAMP(6)+INTERVAL 30 MINUTE)
                """, id, key, image.mediaType(), image.bytes().length);
        try {
            transactions.executeWithoutResult(transaction -> {
                // 上传只锁暂存资源，坐席和商品行在对象上传后才锁定。
                require(jdbc.queryForList("""
                        SELECT asset_id FROM portal_media WHERE asset_id=? AND state='STAGED' FOR UPDATE
                        """, String.class, id));
                try {
                    storage.put(key, image.bytes(), image.mediaType());
                } catch (IOException error) {
                    throw unavailable();
                }
                publish(lockBinding, bind, id);
            });
        } catch (RuntimeException failure) {
            // 未知提交结果只允许加速回收仍处于暂存状态的对象。
            try {
                jdbc.update("UPDATE portal_media SET retry_at=UTC_TIMESTAMP(6) WHERE asset_id=? AND state='STAGED'", id);
            } catch (RuntimeException cleanupFailure) {
                failure.addSuppressed(cleanupFailure);
            }
            throw failure;
        }
        return id;
    }

    private void publish(Supplier<String> lockBinding, Consumer<String> bind, String id) {
        String old = lockBinding.get();
        if (id != null) {
            jdbc.update("UPDATE portal_media SET state='READY',retry_at=NULL WHERE asset_id=?", id);
        }
        if (id != null || old != null) bind.accept(id);
        if (old != null) {
            jdbc.update("UPDATE portal_media SET state='DELETE',retry_at=UTC_TIMESTAMP(6) WHERE asset_id=?", old);
        }
    }

    private Image download(String query, Object... scope) {
        var row = require(jdbc.queryForList(query, scope));
        int size = ((Number) row.get("byte_size")).intValue();
        try {
            byte[] data = storage.read((String) row.get("object_key"), size);
            if (data.length != size) throw unavailable();
            return new Image((String) row.get("content_type"), data);
        } catch (IOException error) {
            throw unavailable();
        }
    }

    private static <T> T require(List<T> rows) {
        if (rows.isEmpty()) throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        return rows.getFirst();
    }

    private static ResponseStatusException stale() {
        return new ResponseStatusException(HttpStatus.CONFLICT, "图片或商品已更新，请重新查看");
    }

    private static ResponseStatusException unavailable() {
        return new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "图片存储暂不可用，请稍后重试");
    }
}
