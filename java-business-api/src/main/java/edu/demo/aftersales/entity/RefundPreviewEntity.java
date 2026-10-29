package edu.demo.aftersales.entity;

import java.math.BigDecimal;
import java.time.LocalDateTime;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

@TableName("refund_preview")
public class RefundPreviewEntity {
    @TableId(value = "preview_id", type = IdType.INPUT)
    public String previewId;
    public String customerId;
    public String orderId;
    public Boolean eligible;
    public BigDecimal amountSnapshot;
    public String ruleVersion;
    public String reason;
    public String notes;
    public String tokenHash;
    public String previewStatus;
    public LocalDateTime createdAt;
    public LocalDateTime expiresAt;
    public LocalDateTime consumedAt;
    public String agentThreadId;
}
