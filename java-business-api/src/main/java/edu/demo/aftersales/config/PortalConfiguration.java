package edu.demo.aftersales.config;

import edu.demo.aftersales.service.portal.PortalAccounts;
import org.springframework.beans.factory.InitializingBean;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.boot.autoconfigure.flyway.FlywayConfigurationCustomizer;
import org.springframework.boot.sql.init.dependency.DependsOnDatabaseInitialization;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.core.env.Environment;
import org.springframework.core.env.Profiles;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/01
 * @Description 在启用登录的 MySQL 配置中追加账号迁移并初始化管理员。
 */
@Configuration
@ConditionalOnProperty(name = "after-sales.auth.mode", havingValue = "sa-token")
public class PortalConfiguration {
    @Bean
    FlywayConfigurationCustomizer portalMigrations(Environment environment) {
        if (!environment.acceptsProfiles(Profiles.of("business-mysql"))
                || !environment.getProperty("spring.flyway.enabled", Boolean.class, false)) {
            throw new IllegalStateException("Sa-Token 模式需要启用 Flyway 的 business-mysql 配置");
        }
        return configuration -> configuration.locations("classpath:db/migration", "classpath:db/portal");
    }

    @Bean
    @DependsOnDatabaseInitialization
    InitializingBean portalAdmin(PortalAccounts accounts,
                                  @Value("${after-sales.auth.admin-username}") String username,
                                  @Value("${after-sales.auth.admin-password}") String password) {
        return () -> accounts.bootstrapAdmin(username, password);
    }
}
