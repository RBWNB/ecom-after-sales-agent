package edu.demo.aftersales.service.knowledge;

import java.util.HashMap;
import java.util.Map;
import java.util.function.Supplier;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Profile;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/07
 * @Description 从坐席绑定、本人订单或后台版本推导文档范围，仅在同步 JDBC 任务内使用。
 */
@Service
@Profile("business-mysql")
public class KnowledgeScopes {
    private final JdbcTemplate jdbc;
    private final boolean shops;
    private final KnowledgeSettings settings;

    public KnowledgeScopes(JdbcTemplate jdbc, KnowledgeSettings settings,
                           @Value("${after-sales.customer-orders.enabled:false}") boolean shops) {
        this.jdbc=jdbc; this.settings=settings; this.shops=shops;
    }

    @Transactional
    public <T> T seat(String actor, String shop, Supplier<T> task) {
        if (shop == null && !shops) return task.get();
        if (!shops || shop == null || !jdbc.queryForList(
                "select shop_id from user_account where account_id=? and enabled for share",String.class,actor).contains(shop))
            throw new ResponseStatusException(HttpStatus.FORBIDDEN);
        return settings.withScope("shop:"+shop,task);
    }

    public String orderScope(String owner,String order) {
        var rows=jdbc.queryForList("select o.shop_id from order_main o where o.shop_id is not null and o.customer_id=? and o.order_id=?",String.class,owner,order);
        if (!shops || rows.size()!=1) throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        return "shop:"+rows.getFirst();
    }

    public <T> T search(String owner,String order,Supplier<T> task) {
        if (!shops) return task.get();
        return settings.withScope(orderScope(owner,order),task);
    }

    /** 仅认证订单检索附带商品信息。保留下单时的名称，也识别同店其他商品以免套用当前订单。 */
    @Transactional(readOnly = true)
    public Map<String, Object> catalog(String owner, String order, Supplier<Map<String, Object>> load) {
        if (!shops) return load.get();
        String scope = orderScope(owner, order);
        var result = new HashMap<>(settings.withScope(scope, load));
        String shop = scope.substring("shop:".length());
        var items = jdbc.queryForList("""
                SELECT p.product_id, o.item_name AS name
                FROM order_main o JOIN shop_product p ON p.product_id=o.product_id AND p.shop_id=o.shop_id
                WHERE o.customer_id=? AND o.order_id=? AND o.shop_id=?
                """, owner, order, shop);
        result.put("shop_products", jdbc.queryForList(
                "SELECT product_id, name FROM shop_product WHERE shop_id=?", shop));
        if (items.size() == 1) result.put("order_product", items.getFirst());
        return result;
    }

    public <T> T version(String id,Supplier<T> task) {
        if (!shops) return task.get();
        var rows=jdbc.queryForList("select d.scope_id from knowledge_document d join knowledge_version v using(document_id) join shop_info s on d.scope_id=concat('shop:',s.shop_id) where v.version_id=?",String.class,id);
        if (rows.size()!=1) throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        return settings.withScope(rows.getFirst(),task);
    }

    public void poll(boolean index,Supplier<Boolean> work) {
        if (!shops) { work.get(); return; }
        var scopes=jdbc.queryForList("""
                select distinct d.scope_id from knowledge_task t join knowledge_version v using(version_id)
                join knowledge_document d using(document_id) join shop_info s on d.scope_id=concat('shop:',s.shop_id)
                where (t.state='PENDING' or (t.state='RUNNING' and t.lease_until<utc_timestamp(6))) and (t.kind='PARSE')=?
                """,String.class,!index);
        for (String scope:scopes) settings.withScope(scope,work);
    }
}
