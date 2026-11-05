package edu.demo.aftersales.service;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.security.SecureRandom;
import java.util.Base64;
import java.util.HexFormat;
import java.util.Map;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/11/05
 * @Description 规范化显式退款确认或取消的请求内容，跨事务传递令牌摘要与幂等键。
 */
public record RefundCommand(String orderId, String tokenHash, String key, String reason, String notes) {
    private static final SecureRandom RANDOM = new SecureRandom();

    public static RefundCommand parse(Map<String, Object> request, boolean submit) {
        String key = required(request, "idempotency_key", 128, "缺少退款操作幂等键");
        String token = required(request, "preview_token", 64, "缺少退款预检凭据");
        String reason = submit ? required(request, "reason", 60, "退款原因不能为空") : "";
        String notes = submit ? bounded(request.get("notes"), "", 200) : "";
        return new RefundCommand(orderId(request), sha256(token), key, reason, notes);
    }

    public static String orderId(Map<String, Object> request) {
        return required(request, "order_id", 40, "缺少订单标识");
    }

    public static String tokenHash(Map<String, Object> request) {
        return sha256(required(request, "preview_token", 64, "缺少退款预检凭据"));
    }

    public static String createToken() {
        byte[] token = new byte[32];
        RANDOM.nextBytes(token);
        return Base64.getUrlEncoder().withoutPadding().encodeToString(token);
    }

    /** 旧申请摘要的计算方式不变，以便升级后重放已提交记录。 */
    public String legacyHash() { return sha256(frame(tokenHash, reason, notes)); }

    public String receiptHash() { return sha256(frame(orderId, tokenHash, reason, notes)); }

    public static String bounded(Object raw, String fallback, int maxLength) {
        if (raw == null) return fallback;
        if (!(raw instanceof String value)) throw new IllegalArgumentException("请求字段必须为文本");
        String text = value.trim();
        if (text.length() > maxLength) throw new IllegalArgumentException("输入字段过长");
        return text;
    }

    public static String optional(Object raw, int maxLength) {
        String value = bounded(raw, "", maxLength);
        return value.isEmpty() ? null : value;
    }

    private static String required(Map<String, Object> request, String name, int maxLength, String message) {
        String value = optional(request.get(name), maxLength);
        if (value == null) throw new IllegalArgumentException(message);
        return value;
    }

    private static String frame(String... values) {
        StringBuilder result = new StringBuilder();
        for (String value : values) result.append(value.length()).append(':').append(value);
        return result.toString();
    }

    public static String sha256(String value) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256")
                    .digest(value.getBytes(StandardCharsets.UTF_8)));
        } catch (NoSuchAlgorithmException impossible) {
            throw new IllegalStateException("SHA-256 不可用", impossible);
        }
    }
}
