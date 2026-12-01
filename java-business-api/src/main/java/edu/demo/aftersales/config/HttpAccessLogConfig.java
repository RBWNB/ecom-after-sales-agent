package edu.demo.aftersales.config;

import io.netty.handler.codec.http.QueryStringDecoder;
import org.springframework.boot.web.embedded.netty.NettyServerCustomizer;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import reactor.netty.http.server.logging.AccessLog;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/01
 * @Description 启用 Netty 的 HTTP 访问日志，仅记录请求方法、路径、响应状态及耗时。
 */
@Configuration(proxyBeanMethods = false)
public class HttpAccessLogConfig {
    @Bean
    NettyServerCustomizer httpAccessLog() {
        return server -> server.accessLog(true, request -> AccessLog.create(
                "{} {} status={} duration={}ms", request.method(), pathForLog(request.uri()),
                request.status(), request.duration()));
    }

    private static String pathForLog(CharSequence requestTarget) {
        String target = requestTarget.toString();
        // 保留编码后的路径，并排除查询串及可能含凭据的绝对 URI。
        if (!target.startsWith("/") || target.startsWith("//")) {
            return "-";
        }
        return new QueryStringDecoder(target).rawPath();
    }
}
