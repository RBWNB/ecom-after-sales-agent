package edu.demo.aftersales.controller;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

import edu.demo.aftersales.entity.PortalAccount;
import edu.demo.aftersales.service.business.RefundReviews;
import java.util.Map;
import org.junit.jupiter.api.Test;
import org.springframework.http.HttpStatus;
import org.springframework.web.reactive.function.client.ClientResponse;
import org.springframework.web.reactive.function.client.WebClient;
import org.springframework.web.server.ResponseStatusException;
import reactor.core.publisher.Mono;
import reactor.core.scheduler.Schedulers;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/28
 * @Description 使用测试响应模拟预审期间物流变化，验证回传前复核拒绝过期建议。
 */
class ReviewAssistanceTest {
    @Test
    void discardsChangedFactsEvenWithSameVersion() {
        var actor = new PortalAccount("agent","tester","测试","AGENT",null,true,"1");
        var reviews = mock(RefundReviews.class);
        when(reviews.detail(actor,"R1")).thenReturn(snapshot("first")).thenReturn(snapshot("changed"));
        WebClient agent = WebClient.builder().exchangeFunction(request -> Mono.just(
                ClientResponse.create(HttpStatus.OK).header("Content-Type","application/json")
                        .body("{\"version\":2,\"revision\":1,\"fingerprint\":\"first\"}").build())).build();
        var controller = new RefundReviewController(reviews,null,agent,Schedulers.immediate(),null,null,null);
        var failure = assertThrows(ResponseStatusException.class,
                () -> controller.assistance(actor,"refund-reviews","R1",false).block());
        assertEquals(HttpStatus.CONFLICT,failure.getStatusCode());
    }

    private Map<String,Object> snapshot(String fingerprint) {
        return Map.of("version",2,"revision",1,"status","PENDING_REVIEW","checks",Map.of("fingerprint",fingerprint));
    }
}
