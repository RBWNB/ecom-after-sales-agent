package edu.demo.aftersales.config;

import com.baomidou.mybatisplus.extension.plugins.MybatisPlusInterceptor;
import com.baomidou.mybatisplus.extension.plugins.inner.DynamicTableNameInnerInterceptor;
import java.io.IOException;
import java.io.Reader;
import java.io.StringReader;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.Collection;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.regex.Pattern;
import org.flywaydb.core.api.ResourceProvider;
import org.flywaydb.core.api.resource.LoadableResource;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.boot.autoconfigure.flyway.FlywayConfigurationCustomizer;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.core.env.Environment;
import org.springframework.core.env.Profiles;
import org.springframework.core.io.ClassPathResource;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/04
 * @Description 从单个 SQL 文件提供 Flyway 迁移，保留历史脚本名、正文和登录模式边界。
 */
@Configuration(proxyBeanMethods = false)
public class DatabaseMigrations {
    private static final String SQL_PATH = "db/migrations.sql";
    private static final Pattern SECTION = Pattern.compile(
            "^-- @migration (base|portal) (V[1-9][0-9]*__[a-z0-9_]+\\.sql)\\n(.*?)^-- @end$",
            Pattern.MULTILINE | Pattern.DOTALL);

    // 固定身份库继续停在 V7，保留评测夹具、历史校验和及后续升级到登录模式的路径。
    // 只在共享 Mapper 生成 SQL 时转换表标识符，不替换用户参数或登录模式的 JDBC 语句。
    @Bean
    @ConditionalOnProperty(name = "after-sales.auth.mode", havingValue = "demo", matchIfMissing = true)
    MybatisPlusInterceptor demoTableNames() {
        var legacy = Map.of(
                "order_main", "sales_order",
                "ticket_main", "service_ticket",
                "log_operation", "sys_operation_log",
                "log_llm_call", "ai_llm_call_log",
                "faq_global", "faq_document",
                "sys_operation_receipt", "business_operation_receipt");
        var tables = new DynamicTableNameInnerInterceptor();
        tables.setTableNameHandler((sql, table) -> legacy.getOrDefault(table, table));
        var interceptor = new MybatisPlusInterceptor();
        interceptor.addInnerInterceptor(tables);
        return interceptor;
    }

    @Bean
    FlywayConfigurationCustomizer migrationSections(Environment environment) {
        boolean portal = "sa-token".equals(environment.getProperty("after-sales.auth.mode"));
        if (portal && (!environment.acceptsProfiles(Profiles.of("business-mysql"))
                || !environment.getProperty("spring.flyway.enabled", Boolean.class, false))) {
            throw new IllegalStateException("Sa-Token 模式需要启用 Flyway 的 business-mysql 配置");
        }
        return configuration -> configuration.resourceProvider(resources(portal));
    }

    public static ResourceProvider resources(boolean portal) {
        try (var stream = new ClassPathResource(SQL_PATH).getInputStream()) {
            String sql = new String(stream.readAllBytes(), StandardCharsets.UTF_8).replace("\r\n", "\n");
            return new Sections(parseSections(sql, portal));
        } catch (IOException failure) {
            throw new IllegalStateException("无法读取数据库迁移 " + SQL_PATH, failure);
        }
    }

    private static Map<String, LoadableResource> parseSections(String sql, boolean portal) {
        var sections = new LinkedHashMap<String, LoadableResource>();
        var matcher = SECTION.matcher(sql);
        int end = 0;
        int version = 0;
        while (matcher.find()) {
            requireDocumentation(sql.substring(end, matcher.start()));
            String filename = matcher.group(2);
            String statements = matcher.group(3);
            int current = Integer.parseInt(filename.substring(1, filename.indexOf("__")));
            if (current <= version || statements.isBlank()
                    || statements.lines().anyMatch(line -> line.startsWith("-- @"))) {
                throw new IllegalStateException("数据库迁移版本或分段无效 " + filename);
            }
            version = current;
            if (portal || matcher.group(1).equals("base")) {
                sections.put(filename, new SqlSection(filename, statements));
            }
            end = matcher.end();
        }
        requireDocumentation(sql.substring(end));
        if (sections.isEmpty()) {
            throw new IllegalStateException("缺少数据库迁移");
        }
        return sections;
    }

    private static void requireDocumentation(String text) {
        if (text.lines().anyMatch(line -> !line.isBlank()
                && (!line.startsWith("-- ") || line.startsWith("-- @")))) {
            throw new IllegalStateException("数据库迁移区段以外只允许说明性注释");
        }
    }

    /** 只提供当前模式的迁移资源，Flyway 按原文件名识别版本和描述。 */
    private record Sections(Map<String, LoadableResource> entries) implements ResourceProvider {
        @Override
        public LoadableResource getResource(String name) {
            return entries.get(name);
        }

        @Override
        public Collection<LoadableResource> getResources(String prefix, String[] suffixes) {
            return entries.values().stream().filter(resource -> resource.getFilename().startsWith(prefix)
                    && Arrays.stream(suffixes).anyMatch(resource.getFilename()::endsWith)).toList();
        }
    }

    /** 相对路径保留旧脚本名，供 Flyway 写入和校验迁移历史。 */
    private static final class SqlSection extends LoadableResource {
        private final String filename;
        private final String statements;

        private SqlSection(String filename, String statements) {
            this.filename = filename;
            this.statements = statements;
        }

        @Override
        public Reader read() {
            return new StringReader(statements);
        }

        @Override
        public String getFilename() {
            return filename;
        }

        @Override
        public String getRelativePath() {
            return filename;
        }

        @Override
        public String getAbsolutePath() {
            return "classpath:" + SQL_PATH + "#" + filename;
        }

        @Override
        public String getAbsolutePathOnDisk() {
            return getAbsolutePath();
        }
    }
}
