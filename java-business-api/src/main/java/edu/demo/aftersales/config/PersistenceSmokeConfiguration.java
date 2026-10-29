package edu.demo.aftersales.config;

import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import reactor.core.scheduler.Scheduler;
import reactor.core.scheduler.Schedulers;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 配置业务与持久化验证共用的 JDBC 阻塞线程池，避免阻塞 WebFlux 事件循环。
 */
@Configuration
public class PersistenceSmokeConfiguration {
    @Bean(destroyMethod = "dispose")
    Scheduler jdbcBlockingScheduler() {
        return Schedulers.newBoundedElastic(8, 1000, "jdbc-blocking");
    }
}
