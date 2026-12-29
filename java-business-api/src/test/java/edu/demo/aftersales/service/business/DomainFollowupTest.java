package edu.demo.aftersales.service.business;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.JdbcTemplate;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/29
 * @Description 用测试替身核对跨会话回访的归属检查与只读查询参数，不连接业务库。
 */
class DomainFollowupTest {
    private final JdbcTemplate db = mock(JdbcTemplate.class);
    private final DomainReads reads = new DomainReads(db, null);

    @Test
    void rejectsUnownedOrUnscopedOrderBeforeReadingCases() {
        assertEquals(false, reads.query("query_order_followup", "u", "o", "new", null).get("ok"));
        verify(db).queryForObject(contains("shop_id is not null"), eq(Boolean.class), eq("u"), eq("o"));
        verifyNoMoreInteractions(db);
    }

    @Test
    void readsOnlyCustomersOrderAcrossThreads() {
        when(db.queryForObject(anyString(), eq(Boolean.class), eq("u"), eq("o"))).thenReturn(true);
        List<Map<String,Object>> ticket = List.of(Map.of("ref", "TK1", "status", "RESOLVED"));
        when(db.queryForList(contains("ticket_main"), eq("u"), eq("o"))).thenReturn(ticket);
        var result = reads.query("query_order_followup", "u", "o", "new", null);
        assertEquals(ticket, result.get("tickets"));
        assertEquals(List.of(), result.get("refunds"));
        verify(db, times(2)).queryForList(contains("where customer_id=? and order_id=?"), eq("u"), eq("o"));
    }
}
