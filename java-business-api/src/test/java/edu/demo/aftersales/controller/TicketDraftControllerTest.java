package edu.demo.aftersales.controller;

import java.util.List;
import java.util.Map;
import java.util.NoSuchElementException;

import edu.demo.aftersales.entity.PortalAccount;
import edu.demo.aftersales.service.business.MysqlTicketService;
import org.junit.jupiter.api.Test;
import org.springframework.http.HttpStatus;
import org.springframework.web.reactive.function.client.ClientResponse;
import org.springframework.web.reactive.function.client.WebClient;
import org.springframework.web.server.ResponseStatusException;
import reactor.core.publisher.Mono;
import reactor.core.scheduler.Schedulers;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/13
 * @Description 以测试替身验证工单草稿的投影、权限和过期保护，不连接业务库或真实模型。
 */
class TicketDraftControllerTest {
    private final MysqlTicketService tickets = mock(MysqlTicketService.class);
    private final PortalAccount actor = new PortalAccount("seat", "test", "test", "AGENT", null, true, "1");
    private final Map<String,Object> snapshot = Map.of("updated_at","v1","status","处理中",
            "customer_goal","咨询","user_id","private","supplements",List.of(Map.of("customer_goal","补充","turn_id","secret")));
    private final WebClient agent = WebClient.builder().exchangeFunction(req -> Mono.just(
            ClientResponse.create(HttpStatus.OK).header("Content-Type", "application/json")
                    .body("{\"provider\":\"mock\",\"conclusion\":\"测试\",\"note\":\"备注\"}").build())).build();
    private final TicketDraftController controller = new TicketDraftController(tickets,agent,Schedulers.immediate());

    @Test void onlyApprovedFields() {
        assertEquals(Map.of("customer_goal","咨询","supplement","补充"), TicketDraftController.context(snapshot));
        when(tickets.assistanceTicket("seat","t")).thenReturn(snapshot);
        assertEquals("测试",controller.draft(actor,"t","v1").block().conclusion());
        verify(tickets,times(2)).assistanceTicket("seat","t");
    }

    @Test void inaccessibleTicket() {
        when(tickets.assistanceTicket("seat","t")).thenThrow(new NoSuchElementException());
        assertEquals(HttpStatus.NOT_FOUND, assertThrows(ResponseStatusException.class,
                () -> controller.draft(actor,"t","v1").block()).getStatusCode());
    }

    @Test void staleSnapshot() {
        when(tickets.assistanceTicket("seat","t")).thenReturn(snapshot).thenReturn(Map.of("status","已处理"));
        assertEquals(HttpStatus.CONFLICT, assertThrows(ResponseStatusException.class,
                () -> controller.draft(actor,"t","v1").block()).getStatusCode());
    }
}
