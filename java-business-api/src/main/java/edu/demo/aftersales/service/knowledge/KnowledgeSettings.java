package edu.demo.aftersales.service.knowledge;

import java.nio.file.Path;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/12/05
 * @Description 保存知识库能力开关、服务端范围和导入上限，默认关闭且只允许登录模式。
 */
@Component
public class KnowledgeSettings {
    public final boolean enabled;
    public final Path storage;
    public final String scope;
    private final ThreadLocal<String> activeScope = new ThreadLocal<>();

    String scope() { return activeScope.get() == null ? scope : activeScope.get(); }

    <T> T withScope(String value, java.util.function.Supplier<T> work) {
        String previous = activeScope.get();
        activeScope.set(value);
        try { return work.get(); }
        finally { if (previous == null) activeScope.remove(); else activeScope.set(previous); }
    }

    public final int maxBytes, maxCharacters, maxBlocks;
    public KnowledgeSettings(@Value("${knowledge.enabled:false}") boolean enabled,
            @Value("${after-sales.auth.mode:demo}") String mode,
            @Value("${knowledge.storage-path:./data/knowledge-originals}") String storage,
            @Value("${knowledge.scope-id:default-store}") String scope,
            @Value("${knowledge.max-bytes:10485760}") int maxBytes,
            @Value("${knowledge.max-characters:500000}") int maxCharacters,
            @Value("${knowledge.max-blocks:1000}") int maxBlocks) {
        if (enabled && !"sa-token".equals(mode)) throw new IllegalStateException("知识库须使用登录模式");
        if (maxBytes < 1 || maxBytes > 10485760 || maxCharacters < 1 || maxCharacters > 500000
                || maxBlocks < 1 || maxBlocks > 1000 || !scope.matches("[A-Za-z0-9_-]{1,80}"))
            throw new IllegalArgumentException("知识库配置超出安全边界");
        this.enabled=enabled; this.storage=Path.of(storage).toAbsolutePath().normalize(); this.scope=scope;
        this.maxBytes=maxBytes; this.maxCharacters=maxCharacters; this.maxBlocks=maxBlocks;
    }
}
