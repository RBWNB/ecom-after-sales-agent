package edu.demo.aftersales.service.business;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.Objects;
import edu.demo.aftersales.entity.PortalAccount;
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

    private final RefundReviews reviews;
    private final OperationReceipts receipts;

    public DeliveryAddresses(JdbcTemplate jdbc, RefundReviews reviews, OperationReceipts receipts) {
        this.jdbc = jdbc;
        this.reviews = reviews;
        this.receipts = receipts;
    }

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
            jdbc.update("""
                    INSERT INTO order_destination(order_id,request_id,recipient,phone,street,detail,lng,lat)
                    SELECT order_id,?,recipient,phone,street,detail,lng,lat FROM order_destination
                    WHERE order_id=? AND request_id=0
                    """,-request,id);
            event(request,0,"SUBMIT",null,null);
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
        event(jdbc.queryForObject("SELECT LAST_INSERT_ID()",Long.class),0,"SUBMIT",null,null);
    }

    private void event(long request,long version,String action,String actor,String note) {
        jdbc.update("INSERT INTO address_review_history(request_id,revision,action,actor_id,opinion) VALUES(?,?,?,?,?)",
                request,version,action,actor,note);
    }

    private Map<String,Object> application(String actor,long request,boolean lock) {
        return jdbc.queryForList("""
                SELECT r.id,r.order_id,r.status,r.reviewer,r.review_version version,r.review_version revision,
                       r.previous_stop,r.requested_stop,r.created_at,r.thread_id,d.customer_id,d.item_name,
                       CONCAT(p.street,' ',p.detail) old_street,CONCAT(n.street,' ',n.detail) new_street,
                       n.street IS NOT NULL custom,
                       IF(n.street IS NULL,s.street IS NULL AND r.previous_stop=d.delivery_stop,
                           p.street IS NOT NULL AND BINARY s.street=BINARY p.street AND BINARY s.detail=BINARY p.detail
                           AND s.phone=p.phone AND BINARY s.recipient=BINARY p.recipient
                           AND s.lng <=> p.lng AND s.lat <=> p.lat) unchanged,
                       SHA2(JSON_ARRAY(n.recipient,n.phone,n.street,n.detail,n.lat,n.lng,r.requested_stop),256) target_hash
                FROM order_address_request r JOIN order_main d USING(order_id)
                JOIN user_account a ON a.shop_id=d.shop_id AND a.enabled AND a.account_id=?
                LEFT JOIN order_destination p ON p.order_id=r.order_id AND p.request_id=-r.id
                LEFT JOIN order_destination n ON n.order_id=r.order_id AND n.request_id=r.id
                LEFT JOIN order_destination s ON s.order_id=r.order_id AND s.request_id=0
                WHERE r.id=?
                """ + (lock?" FOR UPDATE":""),actor,request).stream().findFirst()
                .orElseThrow(()->new ResponseStatusException(HttpStatus.NOT_FOUND));
    }

    private Map<String,Object> checks(Map<String,Object> request,Map<String,Object> order) {
        var facts = new LinkedHashMap<String,Object>();
        for (String key : List.of("order_status","logistics_status","last_event_at")) facts.put(key,order.get(key));
        boolean allowed = eligible(order.get("order_id").toString(),order)
                && request.get("unchanged") instanceof Number match && match.intValue()==1 && "PENDING".equals(request.get("status"));
        facts.put("eligible",allowed);
        facts.put("decision_message",allowed?"可继续核对收货点，改派费用需人工确认":"申请已结束或当前配送状态、地址不允许改址");
        facts.put("rule","仅限未进入派送且原收货点未变更的有效订单");
        facts.put("rule_version","address-v1");
        facts.put("fingerprint",reviews.hash(List.of(request.get("id"),request.get("version"),request.get("target_hash"),facts)));
        return facts;
    }

    @Transactional(readOnly=true)
    public Map<String,Object> detail(PortalAccount actor,long request) {
        var row = application(actor.id(),request,false);
        if (!actor.id().equals(row.get("reviewer"))) throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        row.put("checks",checks(row,order(row.get("order_id").toString(),null,false)));
        for (String key : List.of("customer_id","thread_id","target_hash","unchanged")) row.remove(key);
        row.put("history",jdbc.queryForList("""
                SELECT revision,action,actor_id,opinion,created_at FROM address_review_history
                WHERE request_id=? ORDER BY event_id
                """,request));
        return row;
    }

    @Transactional
    public Map<String,Object> change(PortalAccount actor,long request,long version,UUID operation,
                                     String action,String opinion,String fingerprint) {
        if (!Set.of("claim","release","approve","reject").contains(action))
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        reviews.lockEnabledAgent(actor);
        String key = RefundReviews.operationKey(actor,operation);
        String note = Objects.toString(opinion,"").strip();
        if (note.length()>300 || ("reject".equals(action) && note.isBlank()))
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        String id = application(actor.id(),request,false).get("order_id").toString();
        // 与发货、退款和顾客申请共用订单锁，然后重读申请，避免旧快照覆盖新的履约地址。
        var order = order(id,null,true);
        var row = application(actor.id(),request,true);
        String customer = row.get("customer_id").toString();
        String hash = reviews.hash(List.of(request,version,action,note,Objects.toString(fingerprint,"")));
        var prior = receipts.find(customer,"ADDRESS_REVIEW",key,hash);
        if (prior!=null) return prior;
        RefundReviews.requireVersion(row,version);
        boolean claim = action.equals("claim");
        if (!"PENDING".equals(row.get("status")) || (claim ? row.get("reviewer")!=null : !actor.id().equals(row.get("reviewer"))))
            throw new ResponseStatusException(HttpStatus.CONFLICT);
        String status = "PENDING";
        if (claim || action.equals("release")) {
            jdbc.update("UPDATE order_address_request SET reviewer=?,review_version=review_version+1 WHERE id=?",
                    claim?actor.id():null,request);
        } else {
            boolean approve = action.equals("approve");
            var facts = checks(row,order);
            if (approve && (!Boolean.TRUE.equals(facts.get("eligible")) || !facts.get("fingerprint").equals(fingerprint)))
                throw new ResponseStatusException(HttpStatus.CONFLICT,"配送依据已变化");
            if (approve && order.get("street")!=null) {
                if (jdbc.update("""
                        UPDATE order_destination d JOIN order_destination n ON n.order_id=d.order_id
                        SET d.recipient=n.recipient,d.phone=n.phone,d.street=n.street,d.detail=n.detail,d.lng=n.lng,d.lat=n.lat
                        WHERE d.order_id=? AND d.request_id=0 AND n.request_id=?
                        """,id,request)!=1) throw new ResponseStatusException(HttpStatus.CONFLICT);
            } else if (approve) {
                jdbc.update("UPDATE order_main SET delivery_stop=? WHERE order_id=?",row.get("requested_stop"),id);
            }
            status = approve?"APPROVED":"REJECTED";
            jdbc.update("""
                    UPDATE order_address_request SET status=?,reason=?,reviewed_at=UTC_TIMESTAMP(6),
                    review_version=review_version+1 WHERE id=?
                    """,status,note,request);
            reviews.notice(id,row.get("thread_id"),"address-reviewed-"+request,(approve?"改址申请已通过。":"改址申请已驳回。")+note);
        }
        String event = action.toUpperCase(java.util.Locale.ROOT);
        event(request,version+1,event,actor.id(),note);
        reviews.audit(customer,(String)row.get("thread_id"),actor.id(),"ADDRESS_"+event,"ADDRESS_REQUEST",String.valueOf(request),key);
        var result = Map.<String,Object>of("id",request,"version",version+1,"status",status);
        receipts.save(customer,"ADDRESS_REVIEW",key,hash,result);
        return result;
    }
}
