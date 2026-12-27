package edu.demo.aftersales.service.business;

import jakarta.validation.constraints.*;
import java.math.BigDecimal;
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
 * @date 2026/12/27
 * @Description 按顾客串行维护地址簿，结算及改址仅从本人已确认的地址版本复制履约快照。
 */
@Service
@ConditionalOnProperty(name="after-sales.auth.mode", havingValue="sa-token")
public class AddressBook {
    private final JdbcTemplate jdbc;

    public AddressBook(JdbcTemplate jdbc) { this.jdbc = jdbc; }

    /** 编辑时留空电话表示沿用已有号码，地图坐标使用高德坐标系。 */
    public record Entry(@Positive Long id, @Positive Integer revision,
                        @NotBlank @Size(max=40) String recipient, @Pattern(regexp="1[3-9][0-9]{9}") String phone,
                        @NotBlank @Size(max=160) String street, @NotNull @Size(max=120) String detail,
                        @DecimalMin("73") @DecimalMax("136") BigDecimal lng,
                        @DecimalMin("3") @DecimalMax("54") BigDecimal lat, boolean primary) {
        @Override public String toString() { return "AddressBook.Entry[redacted]"; }
    }

    static List<Map<String,Object>> entries(JdbcTemplate jdbc, String owner) {
        return jdbc.queryForList("""
                SELECT id,revision,recipient,CONCAT(LEFT(phone,3),'****',RIGHT(phone,4)) AS masked_phone,
                       street,detail,lng,lat,is_default
                FROM customer_delivery_point WHERE customer_id=? AND recipient IS NOT NULL
                ORDER BY is_default DESC,id DESC
                """,owner);
    }

    private void lock(String owner) {
        jdbc.queryForObject("SELECT customer_id FROM user_customer WHERE customer_id=? FOR UPDATE",String.class,owner);
    }

    private void clearDefault(String owner) {
        jdbc.update("UPDATE customer_delivery_point SET is_default=0 WHERE customer_id=? AND is_default=1",owner);
    }

    private static void check(int count) {
        if (count != 1) throw new ResponseStatusException(HttpStatus.CONFLICT);
    }

    @Transactional
    public void save(String owner, Entry e) {
        if ((e.lng()==null)!=(e.lat()==null) || (e.id()==null && e.phone()==null))
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        lock(owner);
        if (e.primary()) clearDefault(owner);
        if (e.id()==null) {
            boolean first = jdbc.queryForObject("""
                    SELECT COUNT(*) FROM customer_delivery_point WHERE customer_id=? AND recipient IS NOT NULL
                    """,Integer.class,owner)==0;
            jdbc.update("""
                    INSERT INTO customer_delivery_point(customer_id,recipient,phone,street,detail,lng,lat,is_default,delivery_stop)
                    VALUES(?,?,?,?,?,?,?,?,100)
                    """,owner,e.recipient().strip(),e.phone(),e.street().strip(),e.detail().strip(),e.lng(),e.lat(),first||e.primary());
        } else {
            check(jdbc.update("""
                    UPDATE customer_delivery_point SET recipient=?,phone=COALESCE(?,phone),street=?,detail=?,lng=?,lat=?,
                        is_default=(is_default OR ?),revision=revision+1
                    WHERE customer_id=? AND id=? AND revision=? AND recipient IS NOT NULL
                    """,e.recipient().strip(),e.phone(),e.street().strip(),e.detail().strip(),e.lng(),e.lat(),
                    e.primary(),owner,e.id(),e.revision()));
        }
    }

    @Transactional
    public void change(String owner, long id, int revision, boolean remove) {
        lock(owner);
        if (remove) {
            check(jdbc.update("""
                    DELETE FROM customer_delivery_point WHERE customer_id=? AND id=? AND revision=? AND recipient IS NOT NULL
                    """,owner,id,revision));
            if (jdbc.queryForObject("SELECT COUNT(*) FROM customer_delivery_point WHERE customer_id=? AND is_default=1",
                    Integer.class,owner)==0)
                jdbc.update("""
                        UPDATE customer_delivery_point SET is_default=1 WHERE customer_id=? AND recipient IS NOT NULL
                        ORDER BY id DESC LIMIT 1
                        """,owner);
        } else {
            clearDefault(owner);
            check(jdbc.update("""
                    UPDATE customer_delivery_point SET is_default=1 WHERE customer_id=? AND id=? AND revision=? AND recipient IS NOT NULL
                    """,owner,id,revision));
        }
    }

    static void snapshot(JdbcTemplate jdbc,String owner,String order,long request,long id,Integer revision) {
        check(jdbc.update("""
                INSERT INTO order_destination(order_id,request_id,recipient,phone,street,detail,lng,lat)
                SELECT ?,?,recipient,phone,street,detail,lng,lat FROM customer_delivery_point
                WHERE customer_id=? AND id=? AND revision=? AND recipient IS NOT NULL
                """,order,request,owner,id,revision));
    }
}
