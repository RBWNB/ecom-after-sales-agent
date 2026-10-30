package edu.demo.aftersales.service.faq;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.HexFormat;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import edu.demo.aftersales.dto.FaqModels.Draft;
import org.springframework.stereotype.Component;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/30
 * @Description 校验并规范化FAQ创建内容，生成跨语言一致的正文摘要和幂等请求摘要。
 */
@Component
public class FaqContent {
    private static final Set<String> CREATE_FIELDS = Set.of("request_id", "title", "category", "questions",
            "answer", "tags", "source_name", "source_location", "version", "confirmed");
    private final ObjectMapper json;

    public FaqContent(ObjectMapper json) { this.json = json; }

    public Draft draft(Map<String, Object> request, boolean seed) {
        if (request == null || request.keySet().stream().anyMatch(key -> !CREATE_FIELDS.contains(key) && !(seed && key.equals("faq_id")))) {
            throw new IllegalArgumentException("FAQ请求含不允许的字段");
        }
        if (!Boolean.TRUE.equals(request.get("confirmed"))) {
            throw new IllegalArgumentException("请先确认内容已核对且可用于演示回答");
        }
        String id = seed ? required(request, "faq_id", 64) : "FAQ-" + UUID.randomUUID();
        if (seed && !id.matches("FAQ-DEMO-00[1-6]")) throw new IllegalArgumentException("仅允许初始化六条演示来源");
        String requestId = required(request, "request_id", 128);
        if (!requestId.matches("[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}")) throw new IllegalArgumentException("无效的创建请求标识");
        String title = required(request, "title", 200);
        String category = optional(request, "category", 120);
        String questions = optional(request, "questions", 2000);
        String answer = required(request, "answer", 8000);
        String tags = optional(request, "tags", 500);
        String sourceName = required(request, "source_name", 255);
        String sourceLocation = required(request, "source_location", 500);
        String version = required(request, "version", 80);
        String hash = sha256(json(List.of(title, category, questions, answer, tags, sourceName, sourceLocation,
                version, 1, true, "faq-v1")));
        String requestHash = sha256(json(List.of(seed ? id : "", hash, "demo-maintainer", true)));
        return new Draft(id, requestId, requestHash, title, category, questions, answer, tags,
                sourceName, sourceLocation, version, hash);
    }

    private String required(Map<String, Object> request, String key, int max) {
        String result = optional(request, key, max);
        if (result.isEmpty()) throw new IllegalArgumentException("缺少FAQ字段：" + key);
        return result;
    }

    private String optional(Map<String, Object> request, String key, int max) {
        Object raw = request.get(key);
        if (raw == null) return "";
        if (!(raw instanceof String value)) throw new IllegalArgumentException("FAQ字段必须为文本：" + key);
        String result = normalize(value);
        if (result.length() > max) throw new IllegalArgumentException("FAQ字段过长：" + key);
        if (result.indexOf('\0') >= 0) throw new IllegalArgumentException("FAQ字段含无效字符");
        return result;
    }

    /** Fixed Python str.strip whitespace set; Java String.strip differs for NBSP/NEL. */
    static String normalize(String value) {
        String normalized = value.replace("\r\n", "\n").replace('\r', '\n');
        int start = 0, end = normalized.length();
        while (start < end && boundaryWhitespace(normalized.charAt(start))) start++;
        while (end > start && boundaryWhitespace(normalized.charAt(end - 1))) end--;
        return normalized.substring(start, end);
    }

    private static boolean boundaryWhitespace(char value) {
        return (value >= 0x0009 && value <= 0x000d) || (value >= 0x001c && value <= 0x0020)
                || value == 0x0085 || value == 0x00a0 || value == 0x1680
                || (value >= 0x2000 && value <= 0x200a) || value == 0x2028 || value == 0x2029
                || value == 0x202f || value == 0x205f || value == 0x3000;
    }

    private String json(Object value) {
        try { return json.writeValueAsString(value); }
        catch (JsonProcessingException failure) { throw new IllegalStateException("FAQ内容无法规范化", failure); }
    }

    public static String sha256(String value) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(value.getBytes(StandardCharsets.UTF_8)));
        } catch (NoSuchAlgorithmException impossible) { throw new IllegalStateException("SHA-256 unavailable", impossible); }
    }
}
