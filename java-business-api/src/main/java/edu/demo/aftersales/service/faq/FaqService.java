package edu.demo.aftersales.service.faq;

import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.NoSuchElementException;
import java.util.Set;

import com.baomidou.mybatisplus.core.conditions.query.QueryWrapper;
import edu.demo.aftersales.dto.FaqModels.Draft;
import edu.demo.aftersales.entity.FaqDocument;
import edu.demo.aftersales.mapper.FaqDocumentMapper;
import edu.demo.aftersales.service.business.FailedBusinessAudit;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.context.annotation.Profile;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.dao.PessimisticLockingFailureException;
import org.springframework.stereotype.Service;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/30
 * @Description 编排FAQ维护与同步重试，投影安全响应并按权威源状态核验候选可用性。
 */
@Service
@Profile("business-mysql")
public class FaqService {
    private static final Logger LOG = LoggerFactory.getLogger(FaqService.class);
    private static final Set<String> CANDIDATE_FIELDS = Set.of("faq_id", "version", "content_version", "content_hash", "index_fingerprint");
    private final FaqDocumentMapper mapper;
    private final FaqContent content;
    private final FaqTransaction transaction;
    private final FaqIndexSettings settings;
    private final FailedBusinessAudit failedAudit;

    public FaqService(FaqDocumentMapper mapper, FaqContent content, FaqTransaction transaction,
                      FaqIndexSettings settings, FailedBusinessAudit failedAudit) {
        this.mapper = mapper;
        this.content = content;
        this.transaction = transaction;
        this.settings = settings;
        this.failedAudit = failedAudit;
    }

    public Map<String, Object> create(Map<String, Object> request, boolean seed) {
        return create(request, seed, null);
    }

    public Map<String, Object> create(Map<String, Object> request, boolean seed, String actorId) {
        try {
            Draft draft = content.draft(request, seed);
            for (int attempt = 0; attempt < 4; attempt++) {
                try { return project(actorId == null ? transaction.create(draft, seed) : transaction.create(draft, seed, actorId)); }
                catch (DuplicateKeyException | PessimisticLockingFailureException race) {
                    FaqDocument previous = mapper.selectOne(new QueryWrapper<FaqDocument>()
                            .eq("maintainer_id", FaqTransaction.ACTOR).eq("create_request_id", draft.requestId()));
                    if (previous != null) {
                        FaqTransaction.sameRequest(previous, draft);
                        return project(previous);
                    }
                    if (attempt == 3) throw new IllegalStateException("FAQ创建发生并发冲突，请重试原请求", race);
                    java.util.concurrent.locks.LockSupport.parkNanos((attempt + 1L) * 10_000_000L);
                }
            }
            throw new IllegalStateException("FAQ创建未完成");
        } catch (RuntimeException failure) { recordFailure(actorId, "CREATE_FAQ", null, failure); throw failure; }
    }

    public Map<String, Object> list(int offset, int limit, boolean includeDeleted) {
        if (offset < 0 || offset > 1_000_000 || limit < 1 || limit > 100) throw new IllegalArgumentException("无效的FAQ分页参数");
        QueryWrapper<FaqDocument> count = new QueryWrapper<>();
        QueryWrapper<FaqDocument> query = new QueryWrapper<>();
        if (!includeDeleted) { count.isNull("deleted_at"); query.isNull("deleted_at"); }
        long total = mapper.selectCount(count);
        query.orderByAsc("created_at", "faq_id").last("LIMIT " + limit + " OFFSET " + offset);
        List<Map<String, Object>> items = mapper.selectList(query).stream().map(this::project).toList();
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("items", items);
        result.put("total", total);
        result.put("next_offset", offset + items.size() < total ? offset + items.size() : null);
        result.put("sync_enabled", settings.enabled());
        return result;
    }

    public Map<String, Object> get(String id) { return project(required(id)); }

    public Map<String, Object> delete(String id) {
        return delete(id, null);
    }

    public Map<String, Object> delete(String id, String actorId) {
        try { return project(actorId == null ? transaction.delete(validId(id)) : transaction.delete(validId(id), actorId)); }
        catch (RuntimeException failure) { recordFailure(actorId, "DELETE_FAQ", id, failure); throw failure; }
    }

    public Map<String, Object> retry(String id) { return project(transaction.retry(validId(id))); }

    public Map<String, Object> retry(String id, String actorId) {
        try { return project(transaction.retry(validId(id), actorId)); }
        catch (RuntimeException failure) { recordFailure(actorId, "RETRY_FAQ_SYNC", id, failure); throw failure; }
    }

    public Map<String, Object> validate(Map<String, Object> request) {
        if (request == null || !request.keySet().equals(Set.of("candidates"))
                || !(request.get("candidates") instanceof List<?> values) || values.size() > 10) {
            throw new IllegalArgumentException("无效的FAQ来源核验请求");
        }
        List<Map<String, Object>> result = new ArrayList<>();
        Set<String> seen = new HashSet<>();
        for (Object value : values) {
            if (!(value instanceof Map<?, ?> candidate) || !candidate.keySet().equals(CANDIDATE_FIELDS)
                    || !(candidate.get("faq_id") instanceof String id)) throw new IllegalArgumentException("无效的FAQ候选标识");
            validId(id);
            if (!seen.add(id)) throw new IllegalArgumentException("本轮FAQ候选编号重复");
            FaqDocument row = mapper.selectById(id);
            Object contentVersion = candidate.get("content_version");
            if (row != null && effective(row) && row.sourceVersion.equals(candidate.get("version"))
                    && (contentVersion instanceof Integer || contentVersion instanceof Long)
                    && ((Number) contentVersion).longValue() == row.contentVersion
                    && row.contentHash.equals(candidate.get("content_hash"))
                    && row.indexFingerprint.equals(candidate.get("index_fingerprint"))) result.add(project(row));
        }
        return Map.of("items", result);
    }

    public boolean effective(FaqDocument row) {
        return row.deletedAt == null && Boolean.TRUE.equals(row.confirmed) && Boolean.TRUE.equals(row.synthetic)
                && "READY".equals(row.syncState) && row.desiredRevision.equals(row.syncedRevision)
                && settings.fingerprint().equals(row.indexFingerprint);
    }

    public Map<String, Object> project(FaqDocument row) {
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("faq_id", row.faqId);
        result.put("title", row.title);
        result.put("category", row.category);
        result.put("questions", row.questions);
        result.put("answer", row.answer);
        result.put("tags", row.tags);
        result.put("source_name", row.sourceName);
        result.put("source_location", row.sourceLocation);
        result.put("version", row.sourceVersion);
        result.put("content_version", row.contentVersion);
        result.put("content_hash", row.contentHash);
        result.put("synthetic", row.synthetic);
        result.put("review_status", Boolean.TRUE.equals(row.confirmed) ? "approved" : "unconfirmed");
        result.put("active", row.deletedAt == null);
        result.put("deleted", row.deletedAt != null);
        result.put("desired_revision", row.desiredRevision);
        result.put("synced_revision", row.syncedRevision);
        result.put("index_fingerprint", row.indexFingerprint);
        result.put("sync_state", row.syncState);
        result.put("effective", effective(row));
        result.put("safe_error_code", row.safeErrorCode);
        result.put("attempts", row.attempts);
        result.put("sync_enabled", settings.enabled());
        result.put("created_at", utc(row.createdAt));
        result.put("updated_at", utc(row.updatedAt));
        result.put("deleted_at", utc(row.deletedAt));
        result.put("next_retry_at", utc(row.nextRetryAt));
        return result;
    }

    private FaqDocument required(String id) {
        FaqDocument row = mapper.selectById(validId(id));
        if (row == null) throw new NoSuchElementException("FAQ不存在");
        return row;
    }

    private static String validId(String id) {
        if (id == null || !id.matches("[A-Za-z0-9][A-Za-z0-9_-]{0,63}")) throw new IllegalArgumentException("无效的FAQ编号");
        return id;
    }

    private static String utc(java.time.LocalDateTime value) { return value == null ? null : value.atOffset(ZoneOffset.UTC).toString(); }

    private void recordFailure(String actorId, String operation, String id, RuntimeException failure) {
        try {
            if (actorId == null) failedAudit.recordForActor(FaqTransaction.ACTOR, operation, "FAQ_DOCUMENT", id, null, failure);
            else failedAudit.recordForPortalAccount(actorId, null, operation, "FAQ_DOCUMENT", id, null, failure);
        } catch (RuntimeException auditFailure) { LOG.warn("FAQ失败审计未写入：{}", auditFailure.getClass().getSimpleName()); }
    }
}
