package edu.demo.aftersales.config;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.web.reactive.function.client.WebClient;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 配置访问 Python Agent 的 WebClient，统一使用配置中的服务地址。
 */
@Configuration
public class HttpClientConfig {
    @Bean
    WebClient agentWebClient(WebClient.Builder builder, @Value("${agent.base-url}") String baseUrl,
                             @Value("${after-sales.auth.mode:demo}") String mode,
                             @Value("${after-sales.auth.internal-token:}") String internalToken) {
        if ("sa-token".equals(mode)) {
            builder.defaultHeader(PortalAccessFilter.INTERNAL_HEADER, internalToken);
        }
        return builder.baseUrl(baseUrl).build();
    }
}
