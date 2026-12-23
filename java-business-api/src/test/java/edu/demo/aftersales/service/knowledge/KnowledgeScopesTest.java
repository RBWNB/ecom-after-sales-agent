package edu.demo.aftersales.service.knowledge;

import static org.assertj.core.api.Assertions.*;
import static org.mockito.Mockito.*;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.web.server.ResponseStatusException;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/23
 * @Description 使用模拟 JDBC 检查订单目录的归属校验、范围恢复与无订单模式兼容性。
 */
class KnowledgeScopesTest {
    private final JdbcTemplate jdbc = mock(JdbcTemplate.class);
    private final KnowledgeSettings settings = new KnowledgeSettings(
            true, "sa-token", ".", "shared", 1000, 1000, 10);
    private final KnowledgeScopes scopes = new KnowledgeScopes(jdbc, settings, true);

    @Test void rejectsForeignOrderBeforeLoadingCatalog() {
        assertThatThrownBy(() -> scopes.catalog("other", "O1", () -> {
            throw new AssertionError("must not load");
        })).isInstanceOf(ResponseStatusException.class);
    }

    @Test void bindsOnlyVerifiedShopAndRestoresScope() {
        when(jdbc.queryForList(anyString(), eq(String.class), eq("buyer"), eq("O1"))).thenReturn(List.of("store"));
        var product = Map.<String,Object>of("product_id", "A17", "name", "阅读灯");
        when(jdbc.queryForList(anyString(), eq("buyer"), eq("O1"), eq("store"))).thenReturn(List.of(product));
        when(jdbc.queryForList(anyString(), eq("store"))).thenReturn(List.of(product));
        var result = scopes.catalog("buyer", "O1", () -> Map.of("scope_id", settings.scope()));
        assertThat(result).containsEntry("scope_id", "shop:store").containsEntry("order_product", product)
                .containsEntry("shop_products", List.of(product));
        assertThat(settings.scope()).isEqualTo("shared");
    }

    @Test void standaloneCatalogStaysUnchanged() {
        var standalone = new KnowledgeScopes(jdbc, settings, false);
        assertThat(standalone.catalog(null, null, Map::of)).isEmpty();
        verifyNoInteractions(jdbc);
    }
}
