package edu.demo.aftersales.service.smoke;

import static edu.demo.aftersales.dto.PersistenceSmokeModels.*;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.security.SecureRandom;
import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.util.Base64;
import java.util.HexFormat;
import java.util.UUID;

import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import edu.demo.aftersales.entity.RefundApplication;
import edu.demo.aftersales.entity.RefundPreview;
import edu.demo.aftersales.entity.SalesOrder;
import edu.demo.aftersales.mapper.RefundApplicationMapper;
import edu.demo.aftersales.mapper.RefundPreviewMapper;
import edu.demo.aftersales.mapper.SalesOrderMapper;
import edu.demo.aftersales.mapper.SysOperationLogMapper;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.dao.PessimisticLockingFailureException;
import org.springframework.http.HttpStatus;
import org.springframework.context.annotation.Profile;
import org.springframework.stereotype.Service;
import org.springframework.web.server.ResponseStatusException;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 实现独立持久化验证的预检、幂等重放及回滚检查，验证规则与正式演示业务分开。
 */
@Service
@Profile("persistence-smoke")
public class PersistenceSmokeService {
    private static final String DEMO_CUSTOMER_ID = "demo-user";
    private static final String SMOKE_RULE_VERSION = "PERSISTENCE-SMOKE-1";
    private static final SecureRandom RANDOM = new SecureRandom();

    private final SalesOrderMapper orderMapper;
    private final RefundPreviewMapper previewMapper;
    private final RefundApplicationMapper applicationMapper;
    private final SysOperationLogMapper operationLogMapper;
    private final RefundSubmissionTransaction submissionTransaction;

    public PersistenceSmokeService(SalesOrderMapper orderMapper, RefundPreviewMapper previewMapper,
                                   RefundApplicationMapper applicationMapper, SysOperationLogMapper operationLogMapper,
                                   RefundSubmissionTransaction submissionTransaction) {
        this.orderMapper = orderMapper;
        this.previewMapper = previewMapper;
        this.applicationMapper = applicationMapper;
        this.operationLogMapper = operationLogMapper;
        this.submissionTransaction = submissionTransaction;
    }

    public OrderView getDemoOrder(String orderId) {
        SalesOrder order = orderMapper.selectOwnedOrder(orderId, DEMO_CUSTOMER_ID);
        if (order == null) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, "演示订单不存在");
        }
        return toOrderView(order);
    }

    public PreviewView createPreview(PreviewRequest request) {
        SalesOrder order = orderMapper.selectOwnedOrder(request.orderId(), DEMO_CUSTOMER_ID);
        if (order == null) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, "演示订单不存在");
        }
        if (order.paidAmount == null || order.paidAmount.signum() <= 0) {
            throw new ResponseStatusException(HttpStatus.UNPROCESSABLE_ENTITY, "演示订单金额无效");
        }

        byte[] tokenBytes = new byte[32];
        RANDOM.nextBytes(tokenBytes);
        String token = Base64.getUrlEncoder().withoutPadding().encodeToString(tokenBytes);
        LocalDateTime now = LocalDateTime.now(ZoneOffset.UTC);
        RefundPreview preview = new RefundPreview();
        preview.previewId = UUID.randomUUID().toString();
        preview.customerId = DEMO_CUSTOMER_ID;
        preview.orderId = order.orderId;
        preview.eligible = true;
        preview.amountSnapshot = order.paidAmount;
        preview.ruleVersion = SMOKE_RULE_VERSION;
        preview.reason = request.reason().trim();
        preview.notes = request.notes() == null ? "" : request.notes().trim();
        preview.tokenHash = sha256(token);
        preview.previewStatus = "ELIGIBLE";
        preview.createdAt = now;
        preview.expiresAt = now.plusMinutes(10);
        previewMapper.insert(preview);

        return new PreviewView(preview.previewId, preview.orderId, preview.amountSnapshot, preview.ruleVersion,
                token, preview.expiresAt.toString());
    }

    public RefundView submit(String idempotencyKey, SubmitRequest request) {
        validateIdempotencyKey(idempotencyKey);
        String normalizedReason = request.reason().trim();
        String normalizedNotes = request.notes() == null ? "" : request.notes().trim();
        String tokenHash = sha256(request.previewToken());
        String requestHash = sha256(frame(tokenHash, normalizedReason, normalizedNotes));

        RefundApplication existing = applicationMapper.selectByIdempotencyKey(idempotencyKey);
        if (existing != null) {
            return replayOrConflict(existing, requestHash);
        }

        try {
            RefundSubmissionTransaction.SubmissionResult result = submissionTransaction.submit(DEMO_CUSTOMER_ID, tokenHash,
                    normalizedReason, normalizedNotes, idempotencyKey, requestHash, false);
            return toRefundView(result.application(), result.replayed());
        } catch (DuplicateKeyException | PessimisticLockingFailureException duplicateOrDeadlock) {
            RefundApplication raced = applicationMapper.selectByIdempotencyKey(idempotencyKey);
            if (raced == null) {
                throw duplicateOrDeadlock;
            }
            return replayOrConflict(raced, requestHash);
        }
    }

    public RollbackView verifyRollback(String orderId) {
        PreviewView preview = createPreview(new PreviewRequest(orderId, "rollback probe", "rollback probe"));
        String idempotencyKey = "rollback-" + UUID.randomUUID();
        String tokenHash = sha256(preview.previewToken());
        String requestHash = sha256(frame(tokenHash, "rollback probe", "rollback probe"));
        try {
            submissionTransaction.submit(DEMO_CUSTOMER_ID, tokenHash, "rollback probe", "rollback probe",
                    idempotencyKey, requestHash, true);
            throw new IllegalStateException("Rollback probe unexpectedly committed");
        } catch (RefundSubmissionTransaction.RollbackProbeException expected) {
            RefundPreview after = previewMapper.selectById(preview.previewId());
            return new RollbackView(idempotencyKey, applicationMapper.countByIdempotencyKey(idempotencyKey),
                    operationLogMapper.countSuccessfulRefundAuditByRequestId(idempotencyKey),
                    after == null ? "MISSING" : after.previewStatus, Thread.currentThread().getName());
        }
    }

    private RefundView replayOrConflict(RefundApplication existing, String requestHash) {
        if (!existing.requestHash.equals(requestHash)) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "同一幂等键不能用于不同的退款内容");
        }
        return toRefundView(existing, true);
    }

    private OrderView toOrderView(SalesOrder order) {
        return new OrderView(order.orderId, order.customerId, order.itemName, order.paidAmount,
                order.orderStatus, Thread.currentThread().getName());
    }

    private RefundView toRefundView(RefundApplication application, boolean replayed) {
        return new RefundView(application.refundId, application.orderId, application.amount,
                application.applicationStatus, replayed, Thread.currentThread().getName());
    }

    private void validateIdempotencyKey(String key) {
        if (key == null || key.isBlank() || key.length() > 128) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "Idempotency-Key 必须为 1 到 128 个字符");
        }
    }

    private String frame(String... values) {
        StringBuilder framed = new StringBuilder();
        for (String value : values) {
            String safe = value == null ? "" : value;
            framed.append(safe.length()).append(':').append(safe);
        }
        return framed.toString();
    }

    private String sha256(String value) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256")
                    .digest(value.getBytes(StandardCharsets.UTF_8)));
        } catch (NoSuchAlgorithmException impossible) {
            throw new IllegalStateException("SHA-256 is unavailable", impossible);
        }
    }
}
