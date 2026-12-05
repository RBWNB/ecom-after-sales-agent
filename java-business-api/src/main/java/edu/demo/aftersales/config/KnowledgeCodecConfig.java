package edu.demo.aftersales.config;

import edu.demo.aftersales.service.knowledge.KnowledgeSettings;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Configuration;
import org.springframework.context.annotation.Profile;
import org.springframework.http.codec.ServerCodecConfigurer;
import org.springframework.http.codec.multipart.DefaultPartHttpMessageReader;
import org.springframework.http.codec.multipart.MultipartHttpMessageReader;
import org.springframework.web.reactive.config.WebFluxConfigurer;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/05
 * @Description 在multipart解码阶段限制临时落盘体积和分段数，避免读取FilePart前无限接收原件。
 */
@Configuration(proxyBeanMethods=false)
@Profile("business-mysql")
@ConditionalOnProperty(name="knowledge.enabled",havingValue="true")
public class KnowledgeCodecConfig implements WebFluxConfigurer {
    private final KnowledgeSettings settings;
    public KnowledgeCodecConfig(KnowledgeSettings settings) { this.settings=settings; }
    @Override public void configureHttpMessageCodecs(ServerCodecConfigurer codecs) {
        var part=new DefaultPartHttpMessageReader();
        part.setMaxDiskUsagePerPart(settings.maxBytes);
        part.setMaxInMemorySize(65536);
        part.setMaxParts(2);
        codecs.defaultCodecs().multipartReader(new MultipartHttpMessageReader(part));
    }
}
