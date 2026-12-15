package edu.demo.aftersales.config;

import edu.demo.aftersales.AfterSalesApplication;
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

    private void checkMysql(ConfigurableEnvironment env) {
        assertThat(env.getProperty("spring.flyway.enabled")).isEqualTo("true");
        assertThat(env.getProperty("spring.datasource.hikari.minimum-idle")).isEqualTo("0");
        assertThat(env.getProperty("spring.autoconfigure.exclude")).isNull();
    }
}
