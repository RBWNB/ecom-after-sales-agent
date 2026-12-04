package edu.demo.aftersales.config;

import edu.demo.aftersales.service.portal.PortalAccounts;
import org.springframework.beans.factory.InitializingBean;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.boot.sql.init.dependency.DependsOnDatabaseInitialization;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/01
 * @Description 登录模式完成数据库迁移后初始化管理员。
 */
@Configuration
@ConditionalOnProperty(name = "after-sales.auth.mode", havingValue = "sa-token")
public class PortalConfiguration {
    @Bean
    @DependsOnDatabaseInitialization
    InitializingBean portalAdmin(PortalAccounts accounts,
                                  @Value("${after-sales.auth.admin-username}") String username,
                                  @Value("${after-sales.auth.admin-password}") String password) {
        return () -> accounts.bootstrapAdmin(username, password);
    }
}
