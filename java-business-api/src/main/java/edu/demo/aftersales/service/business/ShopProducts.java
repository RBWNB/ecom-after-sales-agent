package edu.demo.aftersales.service.business;

import java.util.List;
import java.util.Map;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/09
 * @Description 按坐席当前店铺提供商品目录，检查版本后更新上架状态。
 */
@Service
@ConditionalOnProperty(name="after-sales.auth.mode", havingValue="sa-token")
public class ShopProducts {
    private final JdbcTemplate jdbc;

    public ShopProducts(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    public List<Map<String,Object>> list(String actor) {
        return jdbc.queryForList("""
                select p.product_id,p.name,p.variant,p.description,p.price,p.photo_key,p.listed,p.version,
                       p.image_asset_id as image_id
                from shop_product p join portal_account a on a.shop_id=p.shop_id
                where a.account_id=? and a.enabled and a.role='AGENT'
                order by p.name,p.product_id
                """,actor);
    }

    @Transactional
    public void setListing(String actor, String product, boolean listed, int version) {
        // 调店与更新串行化，外店编号和不存在的编号都返回未找到。
        var shop = jdbc.queryForList("""
                select shop_id from portal_account where account_id=? and enabled and role='AGENT' for share
                """,String.class,actor);
        if (shop.isEmpty() || shop.getFirst() == null) throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        var current = jdbc.queryForList(
                "select version from shop_product where product_id=? and shop_id=? for update",
                Integer.class,product,shop.getFirst());
        if (current.isEmpty()) throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        if (current.getFirst() != version) throw new ResponseStatusException(HttpStatus.CONFLICT);
        jdbc.update("""
                update shop_product set listed=?,version=version+1,updated_at=utc_timestamp(6)
                where product_id=?
                """,listed,product);
    }
}
