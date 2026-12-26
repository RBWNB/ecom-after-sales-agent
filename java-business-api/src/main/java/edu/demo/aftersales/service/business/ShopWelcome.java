package edu.demo.aftersales.service.business;

import edu.demo.aftersales.service.knowledge.KnowledgeIndexSettings;
import edu.demo.aftersales.service.knowledge.KnowledgeScopes;
import edu.demo.aftersales.service.knowledge.KnowledgeSearchSettings;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.HexFormat;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.stream.IntStream;
import java.util.regex.Pattern;
import org.springframework.context.annotation.Profile;
import org.springframework.boot.autoconfigure.condition.ConditionalOnExpression;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.scheduling.annotation.EnableScheduling;
import org.springframework.stereotype.Service;
import org.springframework.web.server.ResponseStatusException;
import static org.springframework.http.HttpStatus.CONFLICT;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/12
 * @Description 按店铺预生成导览，展示前核对来源版本。模型仅生成问候和导览，政策原文由服务端填充。
 */
@Service
@EnableScheduling
@Profile("business-mysql")
@ConditionalOnExpression("'${after-sales.auth.mode:demo}' == 'sa-token' && ${after-sales.customer-orders.enabled:false}")
public class ShopWelcome {
    private final JdbcTemplate jdbc;
    private final KnowledgeScopes scopes;
    private final KnowledgeIndexSettings index;
    private final KnowledgeSearchSettings search;
    private final Map<String, Guide> cache = new ConcurrentHashMap<>();

    /** 内容仅从当前已发布、适用于整店的资料中选取。 */
    public record Topic(String source, String question, String answer) {}
    public record Sources(String revision, List<Topic> topics) {}
    public record Selection(String revision, String greeting, List<Integer> indices) {}
    public record Guide(String revision, String greeting, List<Topic> topics) {}

    // 白名单只允许寒暄和引导词，模型不能在问题前后拼接新的服务承诺。
    private static final Pattern GREETING = Pattern.compile(
            "(?:您好|你好|欢迎光临|欢迎来到本店|很高兴为您服务|我是本店的智能客服|我是智能客服|"
            + "您可以|可以|先|看看|了解一下|这里有|为您推荐|这条常见问题|本店常见问题|从|开始|"
            + "有问题|随时|问我|告诉我|都可以|也可以|聊聊|[，。！～、：？「」 ]|《问题》)+");

    public ShopWelcome(JdbcTemplate jdbc, KnowledgeScopes scopes, KnowledgeIndexSettings index,
                       KnowledgeSearchSettings search) {
        this.jdbc = jdbc;
        this.scopes = scopes;
        this.index = index;
        this.search = search;
    }

    public Sources sources(String shop) {
        var topics = jdbc.query("""
                SELECT faq_id,revision,question,answer FROM faq_shop
                WHERE shop_id=? AND NOT deleted AND char_length(question)<=60 AND char_length(answer)<=400
                ORDER BY updated_at DESC,faq_id LIMIT 8
                """, (rs, n) -> new Topic("faq:" + rs.getString(1) + ":" + rs.getInt(2),
                        rs.getString(3), rs.getString(4)), shop);
        if (search.enabled && index.enabled) {
            // 仅检索已核对索引的通用售后说明，排除专属商品和材料，避免将个案政策推广至全店。
            topics.addAll(jdbc.query("""
                    SELECT v.version_id,d.title,c.text,c.text_hash FROM knowledge_document d
                    JOIN knowledge_version v ON v.version_id=d.current_version_id AND v.document_id=d.document_id
                    JOIN knowledge_task t ON t.version_id=v.version_id AND t.kind='INDEX'
                    JOIN knowledge_chunk c ON c.version_id=v.version_id AND c.parent_id IS NULL
                    WHERE d.scope_id=? AND d.deleted_at IS NULL AND v.state='READY' AND NOT v.stopped AND v.qa_enabled AND v.confirmed_at IS NOT NULL
                      AND t.state='READY' AND t.manifest_hash IS NOT NULL AND t.target_fingerprint=?
                      AND JSON_LENGTH(v.metadata_json,'$.product_refs')=0
                      AND JSON_LENGTH(v.metadata_json,'$.material_refs')=0
                      AND char_length(d.title)<=48 AND char_length(c.text) BETWEEN 1 AND 300
                      AND sha2(c.text,256)=c.text_hash AND d.title REGEXP '售后|使用|保养|配送|物流|质保|退换'
                    ORDER BY v.confirmed_at DESC,c.ordinal,c.chunk_id LIMIT 4
                    """, (rs, n) -> new Topic("doc:" + rs.getString(1) + ":" + rs.getString(4),
                            "了解" + rs.getString(2), rs.getString(3)), "shop:" + shop, index.fingerprint));
        }
        try {
            var digest = MessageDigest.getInstance("SHA-256");
            digest.update(shop.getBytes(StandardCharsets.UTF_8));
            for (var topic : topics) digest.update(topic.source().getBytes(StandardCharsets.UTF_8));
            return new Sources(HexFormat.of().formatHex(digest.digest()), List.copyOf(topics));
        } catch (NoSuchAlgorithmException unavailable) {
            throw new IllegalStateException(unavailable);
        }
    }

    static Guide compose(Sources sources, Selection selected) {
        var ids = selected.indices();
        if (!sources.revision().equals(selected.revision()) || selected.greeting() == null
                || selected.greeting().length() > 72 || !GREETING.matcher(selected.greeting()).matches()
                || selected.greeting().indexOf("《问题》") < 0
                || selected.greeting().indexOf("《问题》") != selected.greeting().lastIndexOf("《问题》") || ids == null || ids.isEmpty() || ids.size() > 3
                || ids.stream().distinct().count() != ids.size()
                || ids.stream().anyMatch(i -> i == null || i < 0 || i >= sources.topics().size())) {
            throw new ResponseStatusException(CONFLICT);
        }
        return new Guide(sources.revision(), selected.greeting().replace("《问题》",
                "「" + sources.topics().get(ids.getFirst()).question() + "」"),
                ids.stream().map(sources.topics()::get).toList());
    }

    public void publish(String shop, Selection selected) {
        cache.put(shop, compose(sources(shop), selected));
    }

    // 单次后台扫描只做本地选取，绝不隐式发起付费生成。
    @Scheduled(fixedDelay = 60000)
    public void prepare() {
        var shops = jdbc.queryForList("SELECT shop_id FROM shop_info", String.class);
        cache.keySet().retainAll(shops);
        for (var shop : shops) {
            var snapshot = sources(shop);
            cache.compute(shop, (key, old) -> {
                if (snapshot.topics().isEmpty()) return null;
                if (old != null && old.revision().equals(snapshot.revision())) return old;
                return compose(snapshot, new Selection(snapshot.revision(), "您好，我是本店的智能客服。您可以先看看《问题》",
                        IntStream.range(0, Math.min(3, snapshot.topics().size())).boxed().toList()));
            });
        }
    }

    public Map<String,Object> customer(String owner, String order) {
        String shop = scopes.orderScope(owner, order).substring("shop:".length());
        var guide = cache.get(shop);
        if (guide == null || !guide.revision().equals(sources(shop).revision())) return Map.of("topics", List.of());
        return Map.of("greeting", guide.greeting(), "topics", guide.topics().stream()
                .map(t -> Map.of("question", t.question(), "answer", t.answer())).toList());
    }
}
