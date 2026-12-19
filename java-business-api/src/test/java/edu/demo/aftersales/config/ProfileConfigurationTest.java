package edu.demo.aftersales.config;

import edu.demo.aftersales.AfterSalesApplication;
import edu.demo.aftersales.service.storage.LocalObjectStorage;
import edu.demo.aftersales.service.storage.OssObjectStorage;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.boot.test.context.ConfigDataApplicationContextInitializer;
import org.springframework.boot.test.context.runner.ReactiveWebApplicationContextRunner;
import org.springframework.core.env.ConfigurableEnvironment;
import org.springframework.core.env.StandardEnvironment;

import javax.sql.DataSource;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;

import static org.assertj.core.api.Assertions.assertThat;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/15
 * @Description 验证内存模式启动及各 MySQL 配置来源，使用临时开发配置且不连接数据库。
 */
class ProfileConfigurationTest {
    private final ReactiveWebApplicationContextRunner runner = new ReactiveWebApplicationContextRunner()
            .withInitializer(context -> {
                var sources = context.getEnvironment().getPropertySources();
                sources.remove(StandardEnvironment.SYSTEM_ENVIRONMENT_PROPERTY_SOURCE_NAME);
                sources.remove(StandardEnvironment.SYSTEM_PROPERTIES_PROPERTY_SOURCE_NAME);
                new ConfigDataApplicationContextInitializer().initialize(context);
            });

    @Test
    void memoryDemoStartsWithoutJdbc() {
        runner.withPropertyValues("spring.config.location=classpath:/application.yml")
                .withUserConfiguration(AfterSalesApplication.class).run(context -> {
                    assertThat(context).hasNotFailed().doesNotHaveBean(DataSource.class);
                    assertThat(context.getEnvironment().getProperty("spring.datasource.url")).isNull();
                });
    }

    @ParameterizedTest
    @ValueSource(strings = {"business-mysql", "persistence-smoke"})
    void standaloneMysqlUsesScriptSettings(String profile) {
        runner.withPropertyValues("spring.profiles.active=" + profile,
                "spring.config.location=classpath:/application.yml", "MYSQL_JDBC_URL=jdbc:mysql://localhost/test_only",
                "MYSQL_USER=test_only").run(context -> {
            var env = context.getEnvironment();
            checkMysql(env);
            assertThat(env.getProperty("spring.datasource.url")).isEqualTo("jdbc:mysql://localhost/test_only");
            assertThat(env.getProperty("spring.datasource.username")).isEqualTo("test_only");
            assertThat(env.containsProperty("faq.index.model")).isEqualTo(profile.equals("business-mysql"));
        });
    }

    @ParameterizedTest
    @ValueSource(booleans = {false, true})
    void devUsesLocalSettingsEvenWithDemoEnvironment(boolean live, @TempDir Path dir) throws IOException {
        // Redirect only the import directory so the real developer files are never read.
        var resources = Path.of("src/main/resources");
        for (String name : new String[]{"application.yml", "application-dev.yml", "application-business-mysql.yml"}) {
            Files.writeString(dir.resolve(name), Files.readString(resources.resolve(name))
                    .replace("file:./runtime/dev/config/", dir.toUri().toString()));
        }
        Files.writeString(dir.resolve("java.properties"), "spring.datasource.url=jdbc:mysql://localhost/dev_only\n");
        if (live) {
            Files.writeString(dir.resolve("knowledge.properties"), "knowledge.index.mode=store-live\n");
        }
        runner.withPropertyValues("spring.config.location=" + dir.toUri(), "spring.profiles.active=dev",
                "MYSQL_JDBC_URL=jdbc:mysql://localhost/demo").run(context -> {
            var env = context.getEnvironment();
            checkMysql(env);
            assertThat(env.getActiveProfiles()).contains("business-mysql");
            assertThat(env.getProperty("spring.datasource.url")).isEqualTo("jdbc:mysql://localhost/dev_only");
            assertThat(env.containsProperty("spring.datasource.username")).isFalse();
            assertThat(env.getProperty("knowledge.index.mode")).isEqualTo(live ? "store-live" : "fake");
        });
    }

    @Test
    void chatUsesImportedOssSettingsWithoutChangingOtherMedia(@TempDir Path dir) throws IOException {
        // 测试凭证只用于初始化客户端，不访问云端。
        Files.writeString(dir.resolve("java.properties"), """
                spring.config.import=media.properties
                after-sales.chat-attachments.storage=local
                after-sales.portal-media.storage=local
                """);
        Files.writeString(dir.resolve("media.properties"), """
                spring.config.import=oss-test.env[.properties]
                after-sales.chat-attachments.storage=oss
                """);
        Files.writeString(dir.resolve("oss-test.env"), """
                OSS_ACCESS_KEY_ID=test-only
                OSS_ACCESS_KEY_SECRET=test-only
                """);
        runner.withPropertyValues("spring.config.location=classpath:/application.yml," + dir.resolve("java.properties").toUri(),
                        "after-sales.customer-orders.enabled=true", "after-sales.chat-attachments.enabled=true",
                        "after-sales.portal-media.enabled=true")
                .withUserConfiguration(ChatAttachmentConfig.class, PortalMediaConfig.class).run(context -> {
                    assertThat(context).hasNotFailed();
                    assertThat(context.getBean("chatObjectStorage")).isInstanceOf(OssObjectStorage.class);
                    assertThat(context.getBean("portalMediaStorage")).isInstanceOf(LocalObjectStorage.class);
                });
    }

    private void checkMysql(ConfigurableEnvironment env) {
        assertThat(env.getProperty("spring.flyway.enabled")).isEqualTo("true");
        assertThat(env.getProperty("spring.datasource.hikari.minimum-idle")).isEqualTo("0");
        assertThat(env.getProperty("spring.autoconfigure.exclude")).isNull();
    }
}
