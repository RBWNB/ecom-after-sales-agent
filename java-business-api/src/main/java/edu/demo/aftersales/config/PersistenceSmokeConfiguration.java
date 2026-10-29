package edu.demo.aftersales.config;

import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import reactor.core.scheduler.Scheduler;
import reactor.core.scheduler.Schedulers;

@Configuration
public class PersistenceSmokeConfiguration {
    @Bean(destroyMethod = "dispose")
    Scheduler jdbcBlockingScheduler() {
        return Schedulers.newBoundedElastic(8, 1000, "jdbc-blocking");
    }
}
