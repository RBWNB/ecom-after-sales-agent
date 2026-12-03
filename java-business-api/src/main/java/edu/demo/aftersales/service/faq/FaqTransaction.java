package edu.demo.aftersales.service.faq;

import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.util.Map;
import java.util.NoSuchElementException;
import java.util.UUID;

import edu.demo.aftersales.dto.FaqModels.Claim;
import edu.demo.aftersales.dto.FaqModels.Draft;
import edu.demo.aftersales.entity.FaqDocument;
import edu.demo.aftersales.entity.SysOperationLog;
import edu.demo.aftersales.mapper.FaqDocumentMapper;
import edu.demo.aftersales.mapper.SysOperationLogMapper;
import org.springframework.context.annotation.Profile;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/30
 * @Description 以短事务管理FAQ源记录、同步领取与确认及业务审计，事务内不调用外部索引。
 */
@Service
@Profile("business-mysql")
public class FaqTransaction {
    static final String ACTOR = "demo-maintainer";
    private final FaqDocumentMapper mapper;
    private final SysOperationLogMapper audit;
    private final FaqIndexSettings settings;

    public FaqTransaction(FaqDocumentMapper mapper, SysOperationLogMapper audit, FaqIndexSettings settings) {
        this.mapper = mapper;
        this.audit = audit;
        this.settings = settings;
    }

    @Transactional
    public FaqDocument create(Draft draft, boolean seed) {
        return create(draft, seed, null);
    }

    @Transactional
    public FaqDocument create(Draft draft, boolean seed, String actorId) {
        FaqDocument previous = mapper.selectByRequestForUpdate(ACTOR, draft.requestId());
        if (previous != null) {
            sameRequest(previous, draft);
            return previous;
        }
        if (seed) {
            previous = mapper.selectForUpdate(draft.faqId());
            if (previous != null) {
                if (!previous.contentHash.equals(draft.contentHash())) throw new IllegalStateException("演示来源已存在且内容不同");
                return previous; // A seed replay can never resurrect its tombstone.
            }
        }
        LocalDateTime now = now();
        FaqDocument row = new FaqDocument();
        row.faqId = draft.faqId();
        row.maintainerId = ACTOR;
        row.createRequestId = draft.requestId();
        row.requestHash = draft.requestHash();
        row.title = draft.title();
        row.category = draft.category();
        row.questions = draft.questions();
        row.answer = draft.answer();
        row.tags = draft.tags();
        row.sourceName = draft.sourceName();
        row.sourceLocation = draft.sourceLocation();
        row.sourceVersion = draft.version();
        row.contentVersion = 1;
        row.contentHash = draft.contentHash();
        row.synthetic = true;
        row.confirmed = true;
        row.desiredRevision = 1L;
        row.syncedRevision = 0L;
        row.indexFingerprint = settings.fingerprint();
        row.syncState = "PENDING";
        row.attempts = 0;
        row.nextRetryAt = now;
        row.createdAt = row.updatedAt = now;
        mapper.insert(row);
        recordAudit(row.faqId, "CREATE_FAQ", "faq-create:" + row.faqId, now, actorId);
        return row;
    }

    public static void sameRequest(FaqDocument row, Draft draft) {
        if (!row.requestHash.equals(draft.requestHash())) throw new IllegalStateException("同一请求标识不能用于不同FAQ内容");
    }

    @Transactional
    public FaqDocument delete(String id) {
        return delete(id, null);
    }

    @Transactional
    public FaqDocument delete(String id, String actorId) {
        FaqDocument row = requiredLocked(id);
        if (row.deletedAt != null) return row;
        LocalDateTime now = now();
        mapper.markDeleted(id, ACTOR, now);
        recordAudit(id, "DELETE_FAQ", "faq-delete:" + id, now, actorId);
        return mapper.selectById(id);
    }

    @Transactional
    public FaqDocument retry(String id) {
        return retry(id, null);
    }

    @Transactional
    public FaqDocument retry(String id, String actorId) {
        FaqDocument row = requiredLocked(id);
        LocalDateTime now = now();
        if ("RUNNING".equals(row.syncState) && row.leaseUntil != null && row.leaseUntil.isAfter(now)) return row;
        if (!row.indexFingerprint.equals(settings.fingerprint())) {
            mapper.retarget(id, settings.fingerprint(), now);
        } else {
            mapper.resetRetry(id, now);
        }
        if (actorId != null) recordAudit(id, "RETRY_FAQ_SYNC", null, now, actorId);
        return mapper.selectById(id);
    }

    @Transactional
    public Claim claim(LocalDateTime now) {
        mapper.recoverExhausted(now);
        // Configuration changes do not authorize an automatic whole-corpus rebuild.
        // A caller must explicitly request per-record recovery to retarget a source.
        FaqDocument row = mapper.selectClaimable(now, settings.fingerprint());
        if (row == null) return null;
        String token = UUID.randomUUID().toString();
        mapper.claim(row.faqId, token, now.plusSeconds(90), now);
        return new Claim(row.faqId, row.desiredRevision, row.contentHash, row.indexFingerprint,
                token, row.deletedAt == null ? "UPSERT" : "DELETE", row.attempts + 1);
    }

    @Transactional
    public boolean acknowledge(Claim claim, Map<String, Object> receipt, LocalDateTime now) {
        if (!matchesReceipt(claim, receipt)) {
            fail(claim, "INDEX_RECEIPT_MISMATCH", true, now);
            return false;
        }
        return mapper.acknowledge(claim.faqId(), claim.revision(), claim.contentHash(), claim.indexFingerprint(),
                claim.leaseToken(), now) == 1;
    }

    public static boolean matchesReceipt(Claim claim, Map<String, Object> receipt) {
        if (receipt == null || !Boolean.TRUE.equals(receipt.get("ok"))) return false;
        Object revision = receipt.get("revision");
        return (revision instanceof Integer || revision instanceof Long)
                && ((Number) revision).longValue() == claim.revision()
                && claim.operationId().equals(receipt.get("operation_id"))
                && claim.faqId().equals(receipt.get("faq_id"))
                && claim.action().equals(receipt.get("action"))
                && claim.contentHash().equals(receipt.get("content_hash"))
                && claim.indexFingerprint().equals(receipt.get("index_fingerprint"));
    }

    @Transactional
    public void fail(Claim claim, String code, boolean permanent, LocalDateTime now) {
        boolean exhausted = permanent || claim.attempts() >= 3;
        mapper.fail(claim.faqId(), claim.revision(), claim.contentHash(), claim.indexFingerprint(), claim.leaseToken(),
                exhausted ? "FAILED" : "RETRY_WAIT", code,
                exhausted ? null : now.plusSeconds(claim.attempts() * 2L), now);
    }

    private FaqDocument requiredLocked(String id) {
        FaqDocument row = mapper.selectForUpdate(id);
        if (row == null) throw new NoSuchElementException("FAQ不存在");
        return row;
    }

    private void recordAudit(String id, String type, String request, LocalDateTime now, String actorId) {
        SysOperationLog row = new SysOperationLog();
        row.id = UUID.randomUUID().toString();
        row.customerId = ACTOR;
        row.operationType = type;
        row.bizType = "FAQ_DOCUMENT";
        row.bizId = id;
        row.result = "SUCCESS";
        row.requestId = request;
        row.createdAt = now;
        audit.insert(row);
        if (actorId != null) audit.assignPortalActor(row.id, actorId);
    }

    private static LocalDateTime now() { return LocalDateTime.now(ZoneOffset.UTC); }
}
