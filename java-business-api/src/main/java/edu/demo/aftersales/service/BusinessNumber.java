package edu.demo.aftersales.service;

import java.time.LocalDate;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.util.HexFormat;
import java.util.UUID;
import java.util.regex.Pattern;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/09
 * @Description 生成含业务前缀和上海日期的可读编号，识别迁移前的 UUID 引用。
 */
public final class BusinessNumber {
    private static final ZoneId BUSINESS_ZONE = ZoneId.of("Asia/Shanghai");
    private static final Pattern LEGACY = Pattern.compile("(?i)[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}");

    private BusinessNumber() {}

    public static String next(String prefix) {
        String suffix = HexFormat.of().withUpperCase().toHexDigits(UUID.randomUUID().getLeastSignificantBits());
        return prefix + LocalDate.now(BUSINESS_ZONE).format(DateTimeFormatter.BASIC_ISO_DATE) + "-" + suffix;
    }

    public static boolean matches(String value, String prefix) {
        return LEGACY.matcher(value).matches() || value.matches(prefix + "[0-9]{8}-[A-F0-9]{16}");
    }
}
