package edu.demo.aftersales.service.business;

import java.util.concurrent.atomic.AtomicBoolean;
import org.slf4j.LoggerFactory;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.web.server.ResponseStatusException;
import reactor.core.scheduler.Scheduler;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/14
 * @Description 在订单锁下推进模拟发货与配送，处理本人订单的停滞演示和显式签收。
 */
@Service
@ConditionalOnProperty(name="after-sales.auth.mode", havingValue="sa-token")
public class SimulatedShipping {
    private final JdbcTemplate jdbc;
    private final Scheduler scheduler;
    private final TransactionTemplate transaction;
    private final AtomicBoolean running = new AtomicBoolean();

    public SimulatedShipping(JdbcTemplate jdbc, Scheduler jdbcBlockingScheduler, PlatformTransactionManager manager) {
        this.jdbc = jdbc;
        scheduler = jdbcBlockingScheduler;
        transaction = new TransactionTemplate(manager);
    }

    @Scheduled(fixedDelay=3000, initialDelay=3000)
    public void poll() {
        if (!running.compareAndSet(false, true)) return;
        try {
            scheduler.schedule(() -> {
                try {
                    transaction.executeWithoutResult(tx -> advanceDue());
                } catch (RuntimeException e) {
                    LoggerFactory.getLogger(getClass()).warn("模拟发货批次已回滚，下一轮重试 {}", e.getClass().getSimpleName());
                } finally {
                    running.set(false);
                }
            });
        } catch (RuntimeException e) {
            running.set(false);
            throw e;
        }
    }

    // 多实例跳过其他事务正在处理的订单。下一节点按当前事件时间安排，停机期间不会自动签收。
    private void advanceDue() {
        var ids = jdbc.queryForList("""
                SELECT order_id FROM order_main WHERE shipment_due_at<=UTC_TIMESTAMP(6)
                  AND wallet_debit IS NOT NULL AND wallet_returned_at IS NULL
                  AND order_status IN ('WAITING_FOR_SHIPMENT','WAITING_FOR_DELIVERY')
                ORDER BY shipment_due_at,order_id LIMIT 32 FOR UPDATE SKIP LOCKED
                """, String.class);
        for (String id : ids) {
            switch (status(id)) {
                case "NOT_SHIPPED" -> move(id, "IN_TRANSIT", "模拟仓库已发货，包裹正在运输中", true);
                case "IN_TRANSIT" -> move(id, "OUT_FOR_DELIVERY", "模拟包裹已到达配送站，正在派送", true);
                case "OUT_FOR_DELIVERY" -> move(id, "ARRIVED", "模拟包裹已送达，请确认收货", false);
                default -> jdbc.update("UPDATE order_main SET shipment_due_at=NULL WHERE order_id=?", id);
            }
        }
    }

    private String status(String id) {
        return jdbc.queryForObject("SELECT logistics_status FROM order_logistics WHERE order_id=? FOR UPDATE",
                String.class, id);
    }

    @Transactional
    public void act(String customer, String id, String action) {
        var rows = jdbc.queryForList("""
                SELECT order_status FROM order_main WHERE customer_id=? AND order_id=?
                  AND wallet_debit IS NOT NULL FOR UPDATE
                """, String.class, customer, id);
        if (rows.isEmpty()) throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        if (!"WAITING_FOR_DELIVERY".equals(rows.getFirst()) || !jdbc.queryForList("""
                SELECT refund_id FROM refund_application WHERE order_id=? AND application_status IN ('PENDING','APPROVED')
                FOR UPDATE
                """, id).isEmpty()) throw new ResponseStatusException(HttpStatus.CONFLICT);
        switch (action + "/" + status(id)) {
            case "receive/ARRIVED" -> move(id, "DELIVERED", "顾客已确认收货", false);
            case "stall/IN_TRANSIT" -> move(id, "STALLED", "模拟运输停滞，满 72 小时可咨询退款", false);
            case "resume/STALLED" -> move(id, "IN_TRANSIT", "模拟运输已恢复", true);
            default -> throw new ResponseStatusException(HttpStatus.CONFLICT);
        }
    }

    private void move(String id, String logistics, String summary, boolean schedule) {
        jdbc.update("""
                UPDATE order_main SET order_status=?, updated_at=UTC_TIMESTAMP(6),
                       shipment_due_at=IF(?,UTC_TIMESTAMP(6)+INTERVAL 30 SECOND,NULL) WHERE order_id=?
                """, logistics.equals("DELIVERED") ? "DELIVERED" : "WAITING_FOR_DELIVERY", schedule, id);
        jdbc.update("""
                UPDATE order_logistics SET logistics_status=?, last_event_summary=?,
                    last_event_at=UTC_TIMESTAMP(6), updated_at=UTC_TIMESTAMP(6) WHERE order_id=?
                """, logistics, summary, id);
        recordEvent(jdbc, id);
    }

    // 与订单快照共用事务和事件时间，失败时整个状态变更回滚。
    static void recordEvent(JdbcTemplate jdbc, String id) {
        jdbc.update("""
                INSERT INTO order_logistics_event(order_id,event_at,status,summary)
                SELECT order_id,last_event_at,logistics_status,last_event_summary FROM order_logistics WHERE order_id=?
                """, id);
    }
}
