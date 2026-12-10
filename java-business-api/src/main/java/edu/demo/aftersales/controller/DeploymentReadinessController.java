package edu.demo.aftersales.controller;

import edu.demo.aftersales.service.portal.LoginCaptcha;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Profile;
import org.springframework.dao.DataAccessException;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;
import reactor.core.publisher.Mono;
import reactor.core.scheduler.Scheduler;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/01
 * @Description 通过内部认证探测登录模式的数据库、迁移和管理员初始化状态。
 */
@RestController
@Profile("business-mysql")
@ConditionalOnProperty(name = "after-sales.auth.mode", havingValue = "sa-token")
public class DeploymentReadinessController {
    private final JdbcTemplate jdbc;
    private final LoginCaptcha captcha;
    private final Scheduler scheduler;

    public DeploymentReadinessController(JdbcTemplate jdbc, LoginCaptcha captcha, Scheduler jdbcBlockingScheduler) {
        this.jdbc = jdbc;
        this.captcha = captcha;
        this.scheduler = jdbcBlockingScheduler;
    }

    @GetMapping("/internal/deployment/ready")
    public Mono<ResponseEntity<Void>> ready() {
        ResponseEntity<Void> unavailable = ResponseEntity.status(HttpStatus.SERVICE_UNAVAILABLE).build();
        return Mono.fromCallable(() -> captcha.ready() && jdbc.queryForObject(
                        "SELECT EXISTS (SELECT 1 FROM portal_account WHERE role = 'ADMIN' AND enabled = TRUE)",
                        Boolean.class))
                .subscribeOn(scheduler)
                .map(found -> ResponseEntity.status(found ? HttpStatus.NO_CONTENT : HttpStatus.SERVICE_UNAVAILABLE)
                        .<Void>build())
                .defaultIfEmpty(unavailable)
                .onErrorReturn(DataAccessException.class, unavailable);
    }
}
