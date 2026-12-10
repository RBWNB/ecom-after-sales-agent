package edu.demo.aftersales.service.portal;

import java.util.Map;
import java.util.UUID;
import java.util.concurrent.TimeUnit;

import cloud.tianai.captcha.application.ImageCaptchaApplication;
import cloud.tianai.captcha.application.vo.ImageCaptchaVO;
import cloud.tianai.captcha.common.AnyMap;
import cloud.tianai.captcha.common.constant.CaptchaTypeConstant;
import cloud.tianai.captcha.common.response.ApiResponse;
import cloud.tianai.captcha.validator.common.model.dto.ImageCaptchaTrack;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.web.server.ResponseStatusException;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/10
 * @Description 生成并校验登录滑块验证码，成功校验后签发一次性 ticket；挑战数据和 ticket 使用同一个可配置缓存。
 */
@Service
@ConditionalOnProperty(name = "after-sales.auth.mode", havingValue = "sa-token")
public class LoginCaptcha {
    private static final Logger LOG = LoggerFactory.getLogger(LoginCaptcha.class);
    private static final String TICKET_PREFIX = "ticket:";
    private final boolean enabled;
    private final long ticketTtlSeconds;
    private final ImageCaptchaApplication application;
    private final CaptchaRedisCacheStore redisStore;

    public LoginCaptcha(ObjectProvider<ImageCaptchaApplication> applications,
                        @Value("${after-sales.auth.captcha.enabled:true}") boolean enabled,
                        @Value("${after-sales.auth.captcha.ticket-ttl-seconds:120}") long ticketTtlSeconds) {
        if (ticketTtlSeconds < 30 || ticketTtlSeconds > 600) {
            throw new IllegalArgumentException("验证码 ticket 有效期须在 30 至 600 秒之间");
        }
        this.enabled = enabled;
        this.ticketTtlSeconds = ticketTtlSeconds;
        this.application = applications.getIfAvailable();
        if (enabled && application == null) {
            throw new IllegalStateException("登录验证码已开启但 ImageCaptchaApplication 未装配");
        }
        this.redisStore = application != null && application.getCacheStore() instanceof CaptchaRedisCacheStore store
                ? store : null;
        if (enabled) {
            LOG.info("登录验证码已开启: type=SLIDER, store={}", redisStore == null ? "local" : "redis");
        } else {
            LOG.info("登录验证码未开启");
        }
    }

    /** 生成固定类型的滑块验证码；生成失败按服务不可用处理，前端不得绕过。 */
    public ApiResponse<ImageCaptchaVO> generate() {
        requireEnabled();
        try {
            return application.generateCaptcha(CaptchaTypeConstant.SLIDER);
        } catch (RuntimeException failure) {
            LOG.warn("验证码生成失败: {}", failure.getClass().getSimpleName());
            throw unavailable();
        }
    }

    /** 校验滑块轨迹；成功时签发一次性 ticket，失败保留 tianai 的业务错误码。 */
    public ApiResponse<?> check(String id, ImageCaptchaTrack track) {
        requireEnabled();
        if (id == null || id.isBlank() || track == null) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "验证码参数无效");
        }
        try {
            ApiResponse<?> result = application.matching(id, track);
            if (!result.isSuccess()) {
                return result;
            }
            String ticket = UUID.randomUUID().toString();
            if (!application.getCacheStore().setCache(TICKET_PREFIX + ticket, AnyMap.create(),
                    ticketTtlSeconds, TimeUnit.SECONDS)) {
                throw new IllegalStateException("验证码 ticket 写入失败");
            }
            return ApiResponse.ofSuccess(Map.of("token", ticket));
        } catch (IllegalArgumentException failure) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "验证码参数无效");
        } catch (ResponseStatusException failure) {
            throw failure;
        } catch (RuntimeException failure) {
            LOG.warn("验证码校验失败: {}", failure.getClass().getSimpleName());
            throw unavailable();
        }
    }

    /** 登录前原子消费 ticket；关闭验证码时直接放行，Redis 故障时不得降级放行。 */
    public boolean consumeTicket(String ticket) {
        if (!enabled) {
            return true;
        }
        if (!validTicket(ticket)) {
            return false;
        }
        try {
            return application.getCacheStore().getAndRemoveCache(TICKET_PREFIX + ticket) != null;
        } catch (RuntimeException failure) {
            LOG.warn("验证码 ticket 消费失败: {}", failure.getClass().getSimpleName());
            throw unavailable();
        }
    }

    /** 就绪探测；Redis 模式下必须能完成 PING，避免 Java 健康但登录不可用。 */
    public boolean ready() {
        if (!enabled) {
            return true;
        }
        if (application == null) {
            return false;
        }
        return redisStore == null || redisStore.ping();
    }

    private boolean validTicket(String ticket) {
        if (ticket == null || ticket.length() != 36) {
            return false;
        }
        try {
            UUID.fromString(ticket);
            return true;
        } catch (IllegalArgumentException failure) {
            return false;
        }
    }

    private void requireEnabled() {
        if (!enabled) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        }
    }

    private ResponseStatusException unavailable() {
        return new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "验证码服务暂不可用");
    }
}
