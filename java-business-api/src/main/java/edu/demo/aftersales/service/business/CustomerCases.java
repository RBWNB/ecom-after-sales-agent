package edu.demo.aftersales.service.business;

import edu.demo.aftersales.entity.PortalAccount;
import jakarta.validation.constraints.*;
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
 * @date 2026/12/28
 * @Description 管理顾客主动提交的保修工单、凭证与退款撤销，按业务行锁串行校验归属和状态。
 */
@Service
@ConditionalOnProperty(name="after-sales.auth.mode",havingValue="sa-token")
public class CustomerCases {
    private final JdbcTemplate db;
    private final RefundReviews reviews;
    private final OperationReceipts receipts;
    private final MysqlTicketTransaction tickets;
    private final TicketPayloads payloads;

    public CustomerCases(JdbcTemplate db, RefundReviews reviews, OperationReceipts receipts,
                         MysqlTicketTransaction tickets, com.fasterxml.jackson.databind.ObjectMapper json) {
        this.db=db;
        this.reviews=reviews;
        this.receipts=receipts;
        this.tickets=tickets;
        this.payloads=new TicketPayloads(json);
    }

    /** 不允许客户端指定顾客、店铺、金额或工单状态。 */
    public record Action(@NotNull UUID request, @NotNull @Pattern(regexp="repair|exchange|withdraw|refund|ticket") String action,
                         @Size(max=400) String note, @Size(max=36) String photo, Long version) {}

    @Transactional
    public Map<String,Object> submit(PortalAccount actor,String id,Action input) {
        String customer=actor.customerId(), action=input.action(), key="case:"+input.request();
        boolean warranty=action.equals("repair") || action.equals("exchange");
        boolean withdraw=action.equals("withdraw");
        String kind=withdraw?"refund":action;
        String note=Objects.toString(input.note(),"").strip();
        String hash=reviews.hash(Arrays.asList(id,action,note,input.photo(),input.version()));
        var row=warranty?order(customer,id):owned(customer,kind,id,true);
        var prior=receipts.find(customer,"CUSTOMER_CASE",key,hash);
        if (prior!=null) return prior;
        if (!withdraw && note.isBlank()) throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        String target=id;
        if (warranty) {
            if (!"ready".equals(row.get("state")) || ((Number)row.get("covered")).intValue()!=1) throw conflict();
            if (!db.queryForList("SELECT ticket_id FROM ticket_main WHERE active_service=? FOR UPDATE",id+":"+action).isEmpty())
                throw conflict();
            var draft=payloads.warranty(customer,id,key,action.equals("repair")?"维修":"换货",note);
            target=tickets.record(draft).get("ticket_id").toString();
            db.update("UPDATE ticket_main SET service_kind=? WHERE ticket_id=?",action,target);
        } else {
            checkOpen(row);
            if (input.photo()!=null && !withdraw) {
                var scope=scope(row,kind,id);
                if (db.queryForList("""
                    SELECT attachment_id FROM media_chat_attachment WHERE customer_id=? AND order_id=?
                    AND thread_id=? AND state='READY' AND attachment_id=? AND request_id=? FOR UPDATE
                    """,customer,scope.order(),scope.thread(),input.photo(),input.request().toString()).isEmpty()) throw conflict();
            }
            if (!withdraw) db.update("INSERT INTO case_evidence(kind,case_id,note,photo) VALUES(?,?,?,?)",
                    kind,id,note,input.photo());
            if (kind.equals("refund")) {
                var review=reviews.read(id,true);
                if (!Objects.equals(input.version(),((Number)review.get("version")).longValue()) || !RefundReviews.isOpen(review))
                    throw conflict();
                // 补证仅追加材料并使旧裁决失效，不能代替退回补充时的顾客重新确认。
                db.update("""
                    UPDATE refund_application SET review_version=review_version+1,updated_at=UTC_TIMESTAMP(6),
                    review_status=IF(?,'CANCELLED',review_status), application_status=IF(?,'CANCELLED',application_status),
                    latest_preview_id=IF(?,NULL,latest_preview_id),customer_message=IF(?,'已由顾客撤销',customer_message)
                    WHERE refund_id=?
                    """,withdraw,withdraw,withdraw,withdraw,id);
                reviews.record(review,withdraw?"WITHDRAW":"EVIDENCE",withdraw?"CANCELLED":review.get("status").toString(),
                        actor.id(),null,null,key);
            } else {
                db.update("UPDATE ticket_main SET updated_at=UTC_TIMESTAMP(6) WHERE ticket_id=?",id);
                reviews.audit(customer,null,actor.id(),"TICKET_EVIDENCE","SERVICE_TICKET",id,key);
            }
        }
        var result=Map.<String,Object>of("id",target);
        receipts.save(customer,"CUSTOMER_CASE",key,hash,result);
        return result;
    }

    private Map<String,Object> order(String customer,String id) {
        return one(db.queryForList("SELECT "+CustomerAssets.STATE+"""
             AS state,IF(l.logistics_status='DELIVERED' AND l.last_event_at+INTERVAL 1 YEAR>UTC_TIMESTAMP(6),1,0) covered
             FROM order_main o JOIN order_logistics l USING(order_id)
             WHERE o.customer_id=? AND o.order_id=? AND o.shop_id IS NOT NULL FOR UPDATE
             """,customer,id));
    }

    private Map<String,Object> owned(String customer,String kind,String id,boolean lock) {
        String sql=kind.equals("ticket")?
                "SELECT order_id,customer_id,status FROM ticket_main WHERE ticket_id=?":
                "SELECT order_id,customer_id,application_status status FROM refund_application WHERE refund_id=?";
        return one(db.queryForList(sql+" AND customer_id=?"+(lock?" FOR UPDATE":""),id,customer));
    }

    public ChatAttachmentService.Scope uploadScope(PortalAccount actor,String kind,String id) {
        var row=owned(actor.customerId(),kind,id,false);
        checkOpen(row);
        return scope(row,kind,id);
    }

    private void checkOpen(Map<String,Object> row) {
        if (!Set.of("PENDING","PROCESSING").contains(row.get("status"))) throw conflict();
    }

    private ChatAttachmentService.Scope scope(Map<String,Object> row,String kind,String id) {
        return new ChatAttachmentService.Scope((String)row.get("customer_id"),(String)row.get("order_id"),"proof:"+kind+":"+id);
    }

    // 退款凭证仅向已领取的审核人开放，工单沿用同店坐席范围。
    private ChatAttachmentService.Scope authorize(PortalAccount actor,String kind,String id) {
        if ("CUSTOMER".equals(actor.role())) return scope(owned(actor.customerId(),kind,id,false),kind,id);
        if (!"AGENT".equals(actor.role())) throw new ResponseStatusException(HttpStatus.FORBIDDEN);
        String source=kind.equals("ticket")?"ticket_main t":"refund_application t";
        String condition=kind.equals("ticket")?"t.ticket_id=?":"t.reviewer_id=a.account_id AND t.refund_id=?";
        return scope(one(db.queryForList("SELECT t.customer_id,t.order_id FROM "+source+
                " JOIN order_main o USING(order_id) JOIN user_account a ON a.shop_id=o.shop_id"+
                " WHERE a.enabled AND a.account_id=? AND "+condition,actor.id(),id)),kind,id);
    }

    public List<Map<String,Object>> evidence(PortalAccount actor,String kind,String id) {
        authorize(actor,kind,id);
        return db.queryForList("""
            SELECT note,photo,DATE_FORMAT(created_at,'%Y-%m-%dT%H:%i:%sZ') created
            FROM case_evidence WHERE kind=? AND case_id=? ORDER BY id DESC
            """,kind,id);
    }

    public ChatAttachmentService.Scope photoScope(PortalAccount actor,String kind,String id,String photo) {
        var scope=authorize(actor,kind,id);
        one(db.queryForList("SELECT id FROM case_evidence WHERE kind=? AND case_id=? AND photo=?",kind,id,photo));
        return scope;
    }

    private static Map<String,Object> one(List<Map<String,Object>> rows) {
        if (rows.isEmpty()) throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        return rows.getFirst();
    }

    private static ResponseStatusException conflict() { return new ResponseStatusException(HttpStatus.CONFLICT); }
}
