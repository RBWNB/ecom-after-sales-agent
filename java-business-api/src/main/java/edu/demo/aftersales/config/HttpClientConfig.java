package edu.demo.aftersales.config;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.web.reactive.function.client.WebClient;

@Configuration
public class HttpClientConfig {
    @Bean
    WebClient agentWebClient(WebClient.Builder builder, @Value("${agent.base-url}") String baseUrl) {
        return builder.baseUrl(baseUrl).build();
    }
}
