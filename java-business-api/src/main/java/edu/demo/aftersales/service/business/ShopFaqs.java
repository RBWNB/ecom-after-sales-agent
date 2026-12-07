package edu.demo.aftersales.service.business;

import java.util.List;
import java.util.Map;
import java.util.UUID;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/07
 * @Description 按坐席当前分店或顾客订单归属读取店铺问答，串行化调店与编辑并检查并发版本。
 */
@Service
@ConditionalOnProperty(name="after-sales.auth.mode", havingValue="sa-token")
public class ShopFaqs {
    private final JdbcTemplate jdbc;

    public ShopFaqs(JdbcTemplate jdbc) { this.jdbc = jdbc; }

    private void checkSeat(String actor, String shop) {
        var shops = jdbc.queryForList("select shop_id from portal_account where account_id=? and enabled for share",
                String.class, actor);
        if (!shops.contains(shop)) throw new ResponseStatusException(HttpStatus.FORBIDDEN);
    }

    private List<Map<String,Object>> entries(String shop) {
        return jdbc.queryForList("""
                select faq_id,question,answer,revision from shop_faq
                where shop_id=? and not deleted order by updated_at desc,faq_id
                """, shop);
    }

    @Transactional
    public List<Map<String,Object>> staff(String actor, String shop) {
        checkSeat(actor, shop);
        return entries(shop);
    }

    public List<Map<String,Object>> customer(String owner, String order) {
        var shops = jdbc.queryForList("""
                select d.shop_id from store_order_detail d join sales_order o using(order_id)
                where o.customer_id=? and o.order_id=?
                """, String.class, owner, order);
        if (shops.isEmpty()) throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        return entries(shops.getFirst());
    }

    @Transactional
    public void save(String actor, String shop, UUID id, int version, String question, String answer) {
        checkSeat(actor, shop);
        if (version == 0) {
            try {
                jdbc.update("""
                        insert into shop_faq(faq_id,shop_id,question,answer,revision,updated_at)
                        values(?,?,?,?,1,utc_timestamp(6))
                        """, id.toString(), shop, question.strip(), answer.strip());
            } catch (org.springframework.dao.DuplicateKeyException duplicate) {
                var existing = jdbc.queryForList("""
                        select question,answer from shop_faq where shop_id=? and faq_id=?
                        and revision=1 and not deleted for share
                        """, shop, id.toString());
                if (existing.isEmpty() || !question.strip().equals(existing.getFirst().get("question"))
                        || !answer.strip().equals(existing.getFirst().get("answer"))) changed(0);
            }
        } else {
            changed(jdbc.update("""
                    update shop_faq set question=?,answer=?,revision=revision+1,updated_at=utc_timestamp(6)
                    where shop_id=? and faq_id=? and revision=? and not deleted
                    """, question.strip(), answer.strip(), shop, id.toString(), version));
        }
    }

    @Transactional
    public void remove(String actor, String shop, UUID id, int version) {
        checkSeat(actor, shop);
        changed(jdbc.update("update shop_faq set deleted=true,revision=revision+1 where shop_id=? and faq_id=? and revision=? and not deleted",
                shop, id.toString(), version));
    }

    private void changed(int count) {
        if (count != 1) throw new ResponseStatusException(HttpStatus.CONFLICT, "条目已变更，请刷新后重试");
    }
}
