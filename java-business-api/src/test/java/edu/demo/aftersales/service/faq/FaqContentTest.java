package edu.demo.aftersales.service.faq;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.util.HashMap;
import java.util.Map;

import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.Test;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/30
 * @Description FAQ内容规范化测试，验证显式确认、字段限制及跨语言摘要一致性。
 */
class FaqContentTest {
    private final FaqContent content = new FaqContent(new ObjectMapper());

    static Map<String, Object> request(String key) {
        Map<String, Object> value = new HashMap<>();
        value.put("request_id", key);
        value.put("title", "演示规则");
        value.put("category", "售后");
        value.put("questions", "怎么处理？");
        value.put("answer", "这是演示答复。\n保留原文。");
        value.put("tags", "演示");
        value.put("source_name", "维护者录入");
        value.put("source_location", "manual:demo");
        value.put("version", "demo-v1");
        value.put("confirmed", true);
        return value;
    }

    @Test
    void canonicalHashIsStableAcrossRequestsAndPreservesUnicodeQuotesAndNewlines() {
        Map<String, Object> first = request("first");
        first.put("title", "  演示规则  ");
        first.put("answer", "这是演示答复。\r\n保留原文。\r\n");
        var left = content.draft(first, false);
        var right = content.draft(request("second"), false);
        assertThat(left.contentHash()).isEqualTo(right.contentHash());
        assertThat(left.requestHash()).isEqualTo(right.requestHash());
        assertThat(left.faqId()).isNotEqualTo(right.faqId());
        assertThat(left.answer()).isEqualTo("这是演示答复。\n保留原文。");
        // Independently specified compact JSON, also used by the Python side.
        assertThat(left.contentHash()).isEqualTo(FaqContent.sha256(
                "[\"演示规则\",\"售后\",\"怎么处理？\",\"这是演示答复。\\n保留原文。\",\"演示\",\"维护者录入\",\"manual:demo\",\"demo-v1\",1,true,\"faq-v1\"]"));
    }

    @Test
    void requiresExplicitConfirmationAndRejectsClientAuthorityFields() {
        Map<String, Object> request = request("one");
        request.put("confirmed", "true");
        assertThatThrownBy(() -> content.draft(request, false)).isInstanceOf(IllegalArgumentException.class);
        request.put("confirmed", true);
        request.put("synthetic", false);
        assertThatThrownBy(() -> content.draft(request, false)).isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void doesNotSilentlyTruncateOrStringifyBodies() {
        Map<String, Object> request = request("one");
        request.put("answer", "a".repeat(8001));
        assertThatThrownBy(() -> content.draft(request, false)).isInstanceOf(IllegalArgumentException.class);
        request.put("answer", 42);
        assertThatThrownBy(() -> content.draft(request, false)).isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void seedIdsAreRestrictedAndOrdinaryCreationCannotSetIds() {
        Map<String, Object> request = request("seed-one");
        request.put("faq_id", "FAQ-DEMO-001");
        assertThat(content.draft(request, true).faqId()).isEqualTo("FAQ-DEMO-001");
        assertThatThrownBy(() -> content.draft(request, false)).isInstanceOf(IllegalArgumentException.class);
        request.put("faq_id", "FAQ-DEMO-999");
        assertThatThrownBy(() -> content.draft(request, true)).isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void matchesThePythonGoldenHash() {
        Map<String, Object> value = request("golden");
        value.put("title", "模拟退款"); value.put("category", "退款"); value.put("questions", "会真实退款吗？");
        value.put("answer", "本项目只模拟退款申请，不会发生真实资金转账。"); value.put("tags", "模拟、退款");
        value.put("source_name", "演示材料"); value.put("source_location", "演示材料#模拟退款");
        value.put("version", "demo-policy-v0.1");
        assertThat(content.draft(value, false).contentHash())
                .isEqualTo("3f318b6bc207b078fb409558db8f43a3abe69ae07b890bdcf5a3c1829750499d");
    }

    @Test
    void unicodeBoundaryWhitespaceUsesTheSameFixedSetAsPython() {
        Map<String, Object> value = request("unicode");
        value.put("title", "\u00a0\u0085演示规则\u3000");
        value.put("answer", "\u202f这是演示答复。\r\n保留原文。\r\n\u2007");
        assertThat(content.draft(value, false).contentHash()).isEqualTo(content.draft(request("plain"), false).contentHash());
    }
}
