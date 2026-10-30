package edu.demo.aftersales.service.faq;

import java.time.Duration;
import java.util.Map;
import java.util.Set;

import com.fasterxml.jackson.databind.ObjectMapper;
import edu.demo.aftersales.dto.FaqModels.Claim;
import org.springframework.context.annotation.Profile;
import org.springframework.stereotype.Component;
import org.springframework.web.reactive.function.client.WebClient;
import org.springframework.web.reactive.function.client.WebClientResponseException;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/30
 * @Description 在同步领取事务提交后调用Python索引接口，将外部失败转换为受控错误。
 */
@Component
@Profile("business-mysql")
public class FaqSyncClient {
    private static final Set<String> CONFIG_ERRORS = Set.of("FAQ_SYNC_DISABLED", "FAQ_INDEX_CONFIG_MISMATCH",
            "FAQ_EMBEDDING_NOT_CONFIGURED", "FAQ_EMBEDDING_DIMENSION_MISMATCH");
    private final WebClient client;
    private final ObjectMapper json;

    public FaqSyncClient(WebClient agentWebClient, ObjectMapper json) { this.client = agentWebClient; this.json = json; }

    @SuppressWarnings("unchecked")
    public Map<String, Object> synchronize(Claim claim) {
        try {
            return client.post().uri("/internal/faq-index/sync").bodyValue(claim.request())
                    .retrieve().bodyToMono(Map.class).block(Duration.ofSeconds(60));
        } catch (WebClientResponseException failure) {
            String code = "";
            try { code = json.readTree(failure.getResponseBodyAsString()).path("code").asText(""); }
            catch (Exception ignored) { /* Never propagate provider text into source state or logs. */ }
            if (CONFIG_ERRORS.contains(code)) throw new SyncFailure("INDEX_CONFIGURATION_ERROR", true);
            if (failure.getStatusCode().is4xxClientError()) throw new SyncFailure("INDEX_SYNC_REJECTED", true);
            throw new SyncFailure("SYNC_CONFIRMATION_PENDING", false);
        } catch (RuntimeException failure) {
            throw new SyncFailure("SYNC_CONFIRMATION_PENDING", false);
        }
    }

    /** 索引同步受控错误，区分永久拒绝与需要核查的未知结果。 */
    public static class SyncFailure extends RuntimeException {
        private final String code;
        private final boolean permanent;
        public SyncFailure(String code, boolean permanent) { super(code); this.code = code; this.permanent = permanent; }
        public String code() { return code; }
        public boolean permanent() { return permanent; }
    }
}
