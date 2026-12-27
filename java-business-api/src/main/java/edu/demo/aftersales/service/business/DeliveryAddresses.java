package edu.demo.aftersales.service.business;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/08
 * @Description 按订单和坐席归属审核模拟收货点，核准与更新终点在同一事务内完成。
 */
@Service
@ConditionalOnProperty(name="after-sales.auth.mode", havingValue="sa-token")
public class DeliveryAddresses {
    private final JdbcTemplate jdbc;
    // 预置路线上的三个收货点，以原路线累计距离百分比定位。
    private static final Set<Integer> STOPS = Set.of(82, 91, 100);
    private static final Set<String> ROUTES = Set.of("MC12010462","MC12010999","QH12050318","QH12020826");

    static boolean supported(String route, int stop) {
        return route != null && ROUTES.contains(route) && STOPS.contains(stop);
    }

    public DeliveryAddresses(JdbcTemplate jdbc) { this.jdbc = jdbc; }

    private Map<String,Object> order(String id, String owner, boolean lock) {
        String query = """
                select o.wallet_debit is not null as simulated,o.delivery_stop,o.route_key,s.street,s.lng,s.lat,o.order_id,o.order_status,l.logistics_status,l.last_event_summary,
                       date_format(l.last_event_at,'%Y-%m-%dT%H:%i:%sZ') last_event_at
                from order_main o
                left join order_destination s on s.order_id=o.order_id and s.request_id=0
                left join order_logistics l on l.order_id=o.order_id where o.shop_id is not null and o.order_id=?
                """;
        if (owner != null) query += " and o.customer_id=?";
        if (lock) query += " for update";
        var rows = owner == null ? jdbc.queryForList(query,id) : jdbc.queryForList(query,id,owner);
        if (rows.isEmpty())
            throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        return rows.getFirst();
    }

    private boolean eligible(String id, Map<String,Object> row) {
        String state = String.valueOf(row.get("order_status"));
        String logistics = String.valueOf(row.get("logistics_status"));
        return (ROUTES.contains(id) || row.get("street") != null) && Set.of("WAITING_FOR_SHIPMENT","WAITING_FOR_DELIVERY","PAID").contains(state)
                && Set.of("null","NOT_SHIPPED","PENDING","IN_TRANSIT","STALLED").contains(logistics);
    }

    @Transactional(readOnly=true)
    public Map<String,Object> customer(String owner, String id, String thread) {
        return history(id,thread,order(id,owner,false));
    }

    @Transactional
    public Map<String,Object> showShipment(String owner, String id, String thread) {
        var row = order(id,owner,true);
        jdbc.update("""
                insert into order_shipment_card(order_id,thread_id,shown_at)
                values(?,?,utc_timestamp(6)) on duplicate key update shown_at=utc_timestamp(6)
                """,id,thread);
        return history(id,thread,row);
    }

    private Map<String,Object> history(String id, String thread, Map<String,Object> order) {
        var result = new LinkedHashMap<String,Object>();
        if (order.get("street") != null) {
            result.put("street",order.get("street"));
            result.put("lng",order.get("lng"));
            result.put("lat",order.get("lat"));
        }
        result.put("route_key",order.get("route_key"));
        result.put("stop",order.get("delivery_stop"));
        result.put("eligible",eligible(id,order));
        result.put("pending",Boolean.TRUE.equals(jdbc.queryForObject("""
                select exists(select 1 from order_address_request where order_id=? and status='PENDING')
                """,Boolean.class,id)));
        String query = """
                select id,previous_stop,requested_stop,status,reason,
                       exists(select 1 from order_destination s where s.order_id=order_address_request.order_id
                              and s.request_id=order_address_request.id) as custom,
                       date_format(created_at,'%Y-%m-%dT%H:%i:%s.%fZ') created_at,
                       date_format(reviewed_at,'%Y-%m-%dT%H:%i:%s.%fZ') reviewed_at
                from order_address_request where order_id=?
                """;
        result.put("requests",thread == null ? jdbc.queryForList(query + " order by id desc",id)
                : jdbc.queryForList(query + " and thread_id=? order by id desc",id,thread));
        if (thread != null) {
            var shown = jdbc.queryForList("""
                    select date_format(shown_at,'%Y-%m-%dT%H:%i:%s.%fZ') from order_shipment_card
                    where order_id=? and thread_id=?
                    """,String.class,id,thread);
            if (!shown.isEmpty()) {
                result.put("shipment_at",shown.getFirst());
                result.put("shipment",order);
            }
        }
        return result;
    }

    @Transactional
    public void apply(String owner, String id, Integer stop, Long addressId, Integer revision, String thread) {
        var row = order(id,owner,true);
        if (row.get("street") != null) {
            if (addressId==null || stop!=null || !eligible(id,row)
                    || jdbc.queryForObject("SELECT COUNT(*) FROM order_address_request WHERE order_id=? AND status='PENDING'",Integer.class,id)>0)
                throw new ResponseStatusException(HttpStatus.CONFLICT);
            jdbc.update("""
                    INSERT INTO order_address_request(order_id,previous_stop,requested_stop,thread_id,created_at)
                    VALUES(?,100,100,?,UTC_TIMESTAMP(6))
                    """,id,thread);
            long request = jdbc.queryForObject("SELECT LAST_INSERT_ID()",Long.class);
            AddressBook.snapshot(jdbc,owner,id,request,addressId,revision);
            if (jdbc.queryForObject("""
                    SELECT COUNT(*) FROM order_destination a JOIN order_destination b USING(order_id)
                    WHERE a.order_id=? AND a.request_id=0 AND b.request_id=? AND a.street=b.street AND a.detail=b.detail
                    AND a.phone=b.phone AND a.recipient=b.recipient AND a.lng <=> b.lng AND a.lat <=> b.lat
                    """,Integer.class,id,request)>0) throw new ResponseStatusException(HttpStatus.CONFLICT);
            return;
        }
        if (stop==null || addressId!=null || !STOPS.contains(stop)) throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        if (!eligible(id,row) || row.get("delivery_stop").equals(stop)
                || jdbc.queryForObject("select count(*) from order_address_request where order_id=? and status='PENDING'",Integer.class,id)>0)
            throw new ResponseStatusException(HttpStatus.CONFLICT);
        jdbc.update("""
                insert into order_address_request(order_id,previous_stop,requested_stop,thread_id,created_at)
                values(?,?,?,?,utc_timestamp(6))
                """,id,row.get("delivery_stop"),stop,thread);
    }

    public List<Map<String,Object>> queue(String actor) {
        return jdbc.queryForList("""
                select r.id,r.order_id,r.previous_stop,r.requested_stop,d.item_name,
                    (SELECT street FROM order_destination WHERE order_id=r.order_id AND request_id=0) AS old_street,
                    (SELECT street FROM order_destination WHERE order_id=r.order_id AND request_id=r.id) AS new_street
                from order_address_request r
                join order_main d using(order_id)
                join user_account a on a.shop_id=d.shop_id and a.enabled
                where a.account_id=? and r.status='PENDING' order by r.id
                """,actor);
    }

    @Transactional
    public void review(String actor, long request, boolean approve, String reason) {
        var requests = jdbc.queryForList("""
                select r.order_id from order_address_request r join order_main d using(order_id)
                join user_account a on a.shop_id=d.shop_id and a.enabled
                where a.account_id=? and r.id=? for update
                """,String.class,actor,request);
        if (requests.isEmpty()) throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        String id = requests.getFirst();
        var row = order(id,null,true);
        if (approve && !eligible(id,row)) throw new ResponseStatusException(HttpStatus.CONFLICT);
        if (!approve && reason.isBlank()) throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        if (jdbc.update("""
                update order_address_request set status=?,reviewer=?,reason=?,reviewed_at=utc_timestamp(6)
                where id=? and status='PENDING'
                """,approve?"APPROVED":"REJECTED",actor,reason.strip(),request)!=1)
            throw new ResponseStatusException(HttpStatus.CONFLICT);
        if (approve && row.get("street") != null) {
            int changed = jdbc.update("""
                    UPDATE order_destination d JOIN order_destination n ON n.order_id=d.order_id
                    SET d.recipient=n.recipient,d.phone=n.phone,d.street=n.street,d.detail=n.detail,d.lng=n.lng,d.lat=n.lat
                    WHERE d.order_id=? AND d.request_id=0 AND n.request_id=?
                    """,id,request);
            if (changed!=1) throw new ResponseStatusException(HttpStatus.CONFLICT);
        } else if (approve) jdbc.update("""
                update order_main d join order_address_request r on r.order_id=d.order_id
                set d.delivery_stop=r.requested_stop where r.id=?
                """,request);
    }
}
