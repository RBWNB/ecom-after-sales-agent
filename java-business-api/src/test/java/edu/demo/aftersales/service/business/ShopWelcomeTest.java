package edu.demo.aftersales.service.business;

import java.util.List;
import org.junit.jupiter.api.Test;
import org.springframework.web.server.ResponseStatusException;
import static org.junit.jupiter.api.Assertions.*;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/12
 * @Description 用固定候选检查欢迎语选取与旧版本失效，不连接真实模型。
 */
class ShopWelcomeTest {
    private final ShopWelcome.Sources sources = new ShopWelcome.Sources("v2", List.of(
            new ShopWelcome.Topic("faq:1", "使用", "使用说明"),
            new ShopWelcome.Topic("faq:2", "保养", "保养说明")));

    @Test void selectsOnlyCurrentSources() {
        var guide = ShopWelcome.compose(sources, new ShopWelcome.Selection("v2", "您好，先看看《问题》", List.of(1)));
        assertEquals("您好，先看看「保养」", guide.greeting());
        assertEquals("保养说明", guide.topics().getFirst().answer());
    }

    @Test void rejectsChangedOrInventedSources() {
        for (var input : List.of(new ShopWelcome.Selection("v1", "您好，先看看《问题》", List.of(0)),
                new ShopWelcome.Selection("v2", "您好，先看看《问题》", List.of(2)),
                new ShopWelcome.Selection("v2", "您好，先看看《问题》", List.of(1, 1)),
                new ShopWelcome.Selection("v2", "保证明天送达《问题》", List.of(0)))) {
            assertThrows(ResponseStatusException.class, () -> ShopWelcome.compose(sources, input));
        }
    }
}
