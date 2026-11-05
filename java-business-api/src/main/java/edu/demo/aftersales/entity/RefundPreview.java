package edu.demo.aftersales.entity;

import java.math.BigDecimal;
import java.time.LocalDateTime;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

/**
 * @author FlnyXx
 * @version 1.0
 * @date 2026/10/29
 * @Description 退款预检实体，保存资格、金额快照及短期凭据的有效期和消费状态。
 */
@TableName("refund_preview")
public class RefundPreview {
    @TableId(value = "preview_id", type = IdType.INPUT)
    public String previewId;
    public String customerId;
    public String orderId;
    public Boolean eligible;
    public BigDecimal amountSnapshot;
    public String ruleVersion;
    public String reason;
    public String notes;
    // 仅保存预检凭据的SHA-256摘要，不保存可直接提交的原始令牌。
    public String tokenHash;
    public String previewStatus;
    public LocalDateTime createdAt;
    // 数据库时间统一按UTC解释，提交时仍须由Java复验有效期。
    public LocalDateTime expiresAt;
    public LocalDateTime consumedAt;
    public String agentThreadId;
    public String decisionCode;
    // 旧版本预检没有此快照。只读投影可保留旧状态，新提交须重新预检。
    public String decisionSnapshot;
    public String confirmationSnapshot;
    public String terminalCode;
    public LocalDateTime endedAt;
}
